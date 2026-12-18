"""The exceptions register: every exception the controls find is kept, with an owner, a due date and a status,
until the data shows it is gone.

  * A control run (sync) hands over what it finds for a scope (a source, a company, the locations it read). A new
    finding opens an item (Open), with an owner from Email recipients (the role of its type, at its location,
    else the company) and a due date by severity. One found again keeps its history and gets its last seen,
    value and detail updated.
  * An item of that scope the run no longer finds is closed as verified: the data says it is fixed. An owner
    who marks it fixed puts it in "Awaiting verification"; the next run closes it, or opens it again with a note.
    A closed item that comes back is reopened and counted.
  * Owners move their items (In progress, Fixed – verify, Dismissed with a reason), comment and can hand an item to
    someone else; every change is in its history and in the audit trail.
  * A daily email to every owner lists their open items, overdue first; items overdue beyond the escalation days
    go to the management roles in Cc.
  * Items tracked by hand (source "manual", what the Action center held): a person opens one from any screen
    (Track) or in the register (New item); no run closes it, its owner marks it Done or Dismissed. Tracking
    something already in the register hands that item over instead of opening a second one.
  * The Executive Action Center (identity) is the one place over both registers: it sets the SLA matrix (days by
    department and severity) that gives a new item its due date here, lists the items with their owners and
    progress, and changes them through /internal/register (service token). When its combined daily email is on,
    this register's own digest is not sent, so an owner gets one email for every tower.
Kept in data/exceptions.db. Nothing is written to Business Central or Simphony.
Same file in Finance and Purchasing: each tower's server names its controls, owners and mailer (configure).
"""
import html
import json
import re
import sqlite3
import threading
import time
import traceback
from datetime import date, datetime, timedelta

import uuid

import requests

import auth
import config
import recipients
import store

DB_PATH = store.DATA_DIR / "exceptions.db"
STATUSES = ("Open", "In progress", "Awaiting verification", "Closed", "Dismissed")
ACTIVE = ("Open", "In progress", "Awaiting verification")
SEVERITY = ("critical", "warning", "info")
SLA = {"critical": 2, "warning": 5, "info": 10}
# source → label, and type → the role that owns it (Email recipients roles)
SOURCES = {"negative_stock": "Negative stock", "discharge": "Received vs discharged", "sales_rec": "Simphony ↔ BC",
           "data_quality": "Data quality", "receipts_rec": "Takings POS ↔ BC", "billy_rec": "Simphony ↔ Billy",
           "sevenrooms": "SevenRooms ↔ Simphony", "ap_ar": "Payables & receivables", "statements": "P&L and balance sheet",
           "gl": "G/L control", "treasury": "Cash & treasury", "manual": "Tracked by hand"}
OWNER_ROLE = {
    ("negative_stock", "stock"): "stock_manager", ("negative_stock", "cost"): "cost_controller",
    ("negative_stock", "purchasing"): "purchasing_manager",
    ("discharge", "*"): "cost_controller",
    # the sales reconciliation: import and posting of the POS sales to the chief accountant, the takings to finance,
    # the menu item mapping (BC item, recipe) to the cost controller
    ("sales_rec", "not_imported"): "accounting", ("sales_rec", "import_diff"): "accounting",
    ("sales_rec", "not_posted"): "accounting", ("sales_rec", "invoice_diff"): "accounting",
    ("sales_rec", "service_charge"): "accounting", ("sales_rec", "vat_diff"): "accounting",
    ("sales_rec", "unpaid"): "finance", ("sales_rec", "*"): "cost_controller",
    # Data quality & reconciliation: the checks of a closed month and the postings after its freeze
    ("data_quality", "*"): "accounting",
    # takings POS ↔ BC: the money to finance (treasury), the tender mapping and the tips to the chief accountant
    ("receipts_rec", "unmapped"): "accounting", ("receipts_rec", "tips"): "accounting", ("receipts_rec", "*"): "finance",
    # Simphony ↔ Billy: the fiscalization of the checks and the sales book to the chief accountant
    ("billy_rec", "*"): "accounting",
    # SevenRooms ↔ Simphony: a reservation's tables against the checks (the takings of the restaurant) to finance
    ("sevenrooms", "*"): "finance",
    # the rules of the Finance screens (what Exceptions showed): suppliers and customers, cash to finance; the
    # statements and the ledger to the chief accountant
    ("ap_ar", "*"): "finance", ("treasury", "*"): "finance", ("statements", "*"): "accounting", ("gl", "*"): "accounting",
    # tracked by hand: the person who tracks it, else finance
    ("manual", "*"): "finance",
}
ROLE_LABEL = {"stock_manager": "Stock manager", "cost_controller": "Cost controller",
              "purchasing_manager": "Purchasing manager", "finance": "Finance", "accounting": "Chief accountant"}
DEFAULT_ROLE = "cost_controller"
TOWER = {"name": "Finance", "link": "/finance/#register", "mailer": None}
_lock = threading.Lock()
_conn = None


def configure(sources=None, owner_role=None, role_label=None, default_role=None, tower=None, link=None, mailer=None):
    """The tower's controls and owners (Purchasing names its own; Finance keeps the ones above) and its mailer:
    mailer(to, cc, subject, html, text)."""
    global DEFAULT_ROLE
    if sources is not None:
        SOURCES.clear(); SOURCES.update(sources); SOURCES.setdefault("manual", "Tracked by hand")
    if owner_role is not None:
        OWNER_ROLE.clear(); OWNER_ROLE.update(owner_role)
    if role_label is not None:
        ROLE_LABEL.clear(); ROLE_LABEL.update(role_label)
    if default_role:
        DEFAULT_ROLE = default_role
    TOWER.update({k: v for k, v in (("name", tower), ("link", link), ("mailer", mailer)) if v})


def _directory():
    fn = getattr(recipients, "directory", None) or getattr(recipients, "load")
    try:
        return fn() or {}
    except Exception:                                              # noqa: BLE001
        return {}


# ---------------------------------------------------------------- the Executive Action Center's policy (identity)
# role of the owner → department of the Action Center; severity here → its severity
DEPARTMENT_OF_ROLE = {"purchasing_coordinator": "Purchasing", "purchasing_manager": "Purchasing", "inputer": "Finance",
                      "finance": "Finance", "accounting": "Finance", "cost_controller": "Finance",
                      "stock_manager": "Warehouse", "operations": "Operations", "unit_manager": "Operations",
                      "head_chef": "Operations", "executive_chef": "Operations", "coo": "Executive",
                      "cfo": "Executive", "ceo": "Executive", "management": "Executive", "others": "Executive"}
SEVERITY_AC = {"critical": "critical", "warning": "high", "info": "low"}
_policy = {"at": 0.0, "value": None}


def policy(max_age=300):
    """{"sla": {department: {severity: days}}, "combined_digest": bool} from the Action Center; None when identity
    cannot be reached (the register then keeps its own SLA and digest)."""
    if time.time() - _policy["at"] < max_age:
        return _policy["value"]
    try:
        r = requests.get(f"{auth.IDENTITY_URL}/internal/actioncenter/policy", timeout=5,
                         headers={"X-Service-Token": auth.SERVICE_TOKEN})
        value = r.json() if r.ok else None
    except (requests.RequestException, ValueError):
        value = _policy["value"]
    _policy.update(at=time.time(), value=value)
    return value


def sla_days(severity, role):
    """Days to the due date of an item of this severity owned by this role: the Action Center's SLA matrix, else
    the register's own (critical 2, warning 5, info 10)."""
    p = policy() or {}
    dept = DEPARTMENT_OF_ROLE.get(role or "") or (p.get("admin_departments") or {}).get(str(role or "")[6:]) or "Finance"
    try:
        return int((p.get("sla") or {})[dept][SEVERITY_AC.get(severity, "high")])
    except (KeyError, TypeError, ValueError):
        return SLA.get(severity, SLA["warning"])


def _db():
    global _conn
    if _conn is None:
        DB_PATH.parent.mkdir(exist_ok=True)
        _conn = sqlite3.connect(DB_PATH, check_same_thread=False)
        _conn.execute("PRAGMA journal_mode=WAL")
        _conn.executescript("""
            CREATE TABLE IF NOT EXISTS ex (
                id TEXT PRIMARY KEY, source TEXT, kind TEXT, company TEXT, location TEXT, subject TEXT, title TEXT,
                detail TEXT, severity TEXT, value REAL, role TEXT, owner TEXT, owner_set INTEGER DEFAULT 0,
                status TEXT, first_seen TEXT, last_seen TEXT, due TEXT, closed_at TEXT, closed_by TEXT, note TEXT,
                reopened INTEGER DEFAULT 0, history TEXT);
            CREATE INDEX IF NOT EXISTS ex_scope ON ex (source, company, status);
            CREATE TABLE IF NOT EXISTS runs (source TEXT, company TEXT, at TEXT, found INTEGER, opened INTEGER,
                                             closed INTEGER, reopened INTEGER);
            CREATE TABLE IF NOT EXISTS meta (k TEXT PRIMARY KEY, v TEXT);
        """)
        if "extra" not in [r[1] for r in _conn.execute("PRAGMA table_info(ex)").fetchall()]:
            _conn.execute("ALTER TABLE ex ADD COLUMN extra TEXT DEFAULT '{}'")     # what a screen needs (rule, records)
            _conn.commit()
    return _conn


def _now():
    return datetime.now().isoformat(timespec="seconds")


def _in_scope(scope, company, location):
    """Does an account's access (Administration → Accounts) cover this company and location?"""
    comps = (scope or {}).get("companies", "*")
    if comps != "*" and str(company or "").upper() not in {str(c).upper() for c in comps}:
        return False
    locs = next((v for k, v in ((scope or {}).get("locations") or {}).items() if str(k).upper() == str(company or "").upper()), "*")
    return locs == "*" or not location or str(location).upper() in {str(x).upper() for x in locs}


def owner_of(source, kind, company, location):
    """(role, "email, email") of a finding: the role of its type, as the Executive Action Center's responsibility
    matrix sets it (a role of Administration: its accounts whose access covers the company and location; or a role
    of Email recipients), else this register's rule; the people of a role of Email recipients at the location,
    else at the company (the company row and the group row)."""
    p = policy() or {}
    rules = p.get("owner_rules") or {}
    target = rules.get(f"{TOWER['name']}|{source}|{kind}") or rules.get(f"{TOWER['name']}|{source}|*") or ""
    if target.startswith("admin:"):
        name = target[6:]
        emails = [a["email"] for a in (p.get("admin_people") or {}).get(name, []) if _in_scope(a.get("scope"), company, location)]
        return target, ", ".join(dict.fromkeys(emails))
    role = target[4:] if target.startswith("dir:") else (OWNER_ROLE.get((source, kind)) or OWNER_ROLE.get((source, "*")) or DEFAULT_ROLE)
    d = _directory()
    emails = []
    locs = next((v for k, v in (d.get("locations") or {}).items() if str(k).upper() == str(company or "").upper()), {})
    row = next((v for k, v in locs.items() if str(k).upper() == str(location or "").upper()), {}) if location else {}
    emails = recipients.parse(row.get(role, ""))[0]
    if not emails:
        people = {str(k).strip().upper(): v for k, v in (d.get("people") or {}).items()}
        for c in (company, recipients.GROUP):
            emails += recipients.parse((people.get(str(c or "").strip().upper()) or {}).get(role, ""))[0]
    return role, ", ".join(dict.fromkeys(emails))


def _row(r):
    keys = ("id", "source", "kind", "company", "location", "subject", "title", "detail", "severity", "value", "role",
            "owner", "owner_set", "status", "first_seen", "last_seen", "due", "closed_at", "closed_by", "note",
            "reopened", "history", "extra")
    x = dict(zip(keys, r))
    x["history"] = json.loads(x["history"] or "[]")
    try:
        x["extra"] = json.loads(x.get("extra") or "{}")
    except ValueError:
        x["extra"] = {}
    x["manual"] = x["source"] == "manual"
    return x


COLS = "id, source, kind, company, location, subject, title, detail, severity, value, role, owner, owner_set, status, " \
       "first_seen, last_seen, due, closed_at, closed_by, note, reopened, history, extra"


def sync(source, company, findings, locations=None, actor="control run", in_scope=None, tracks=None):
    """findings: [{"subject", "kind", "title", "detail", "severity", "value", "location"}] of one run. locations: the
    locations the run read (None = the whole company); in_scope(item) → bool: the items the run covered (its days);
    only items of that scope are closed when not found. tracks(subject) → bool: the subjects of this source that an
    item tracked by hand can follow (an exception someone pressed Track on): such an item closes too when the
    exception is no longer found by a whole-company run."""
    if source == "manual":                                         # tracked by hand: no run closes them
        return {"found": 0, "opened": 0, "closed": 0, "reopened": 0}
    now, today = _now(), date.today()
    opened = closed = reopened = 0
    seen, best = set(), {}
    for f in findings:                                             # one finding per item and location: the largest
        k = (f.get("location") or "", str(f["subject"]))
        if k not in best or abs(float(f.get("value") or 0)) > abs(float(best[k].get("value") or 0)):
            best[k] = f
    findings = list(best.values())
    with _lock:
        db = _db()
        for f in findings:
            loc = f.get("location") or ""
            eid = f"{source}:{company}:{loc}:{f['subject']}"
            seen.add(eid)
            sev = f.get("severity") if f.get("severity") in SEVERITY else "warning"
            old = db.execute(f"SELECT {COLS} FROM ex WHERE id=?", (eid,)).fetchone()
            extra = json.dumps(f.get("extra") or {})
            if old is None:
                role, owner = owner_of(source, f.get("kind") or "", company, loc)
                hist = [{"ts": now, "by": actor, "to": "Open", "note": "Found"}]
                db.execute(f"INSERT INTO ex ({COLS}) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,0,'Open',?,?,?,NULL,NULL,'',0,?,?)",
                           (eid, source, f.get("kind") or "", company, loc, str(f["subject"]), f.get("title") or "",
                            f.get("detail") or "", sev, float(f.get("value") or 0), role, owner, now, now,
                            (today + timedelta(days=sla_days(sev, role))).isoformat(), json.dumps(hist), extra))
                opened += 1
                continue
            x = _row(old)
            hist = x["history"]
            status, due, rp = x["status"], x["due"], x["reopened"]
            if status == "Closed":
                status, rp, due = "Open", rp + 1, (today + timedelta(days=sla_days(sev, x["role"]))).isoformat()
                hist.append({"ts": now, "by": actor, "to": "Open", "note": "Found again after it was closed"})
                reopened += 1
            elif status == "Awaiting verification":
                status = "Open"
                hist.append({"ts": now, "by": actor, "to": "Open", "note": "Still found after it was marked fixed"})
            if status != x["status"] and x["status"] == "Closed":
                db.execute("UPDATE ex SET closed_at=NULL, closed_by=NULL, note='' WHERE id=?", (eid,))
            role, owner = x["role"], x["owner"]
            if not x["owner_set"]:
                role, owner = owner_of(source, f.get("kind") or x["kind"], company, loc)
            db.execute("UPDATE ex SET kind=?, title=?, detail=?, severity=?, value=?, role=?, owner=?, status=?, "
                       "last_seen=?, due=?, reopened=?, history=?, extra=? WHERE id=?",
                       (f.get("kind") or x["kind"], f.get("title") or x["title"], f.get("detail") or "", sev,
                        float(f.get("value") or 0), role, owner, status, now, due, rp, json.dumps(hist[-60:]), extra, eid))
        q = f"SELECT {COLS} FROM ex WHERE source=? AND company=? AND status IN ('Open','In progress','Awaiting verification')"
        for r in db.execute(q, (source, company)).fetchall():
            x = _row(r)
            if x["id"] in seen or (locations is not None and x["location"] not in locations) \
                    or (in_scope is not None and not in_scope(x)):
                continue
            x["history"].append({"ts": now, "by": actor, "to": "Closed", "note": "Verified: no longer found in the data"})
            db.execute("UPDATE ex SET status='Closed', closed_at=?, closed_by=?, note=?, history=? WHERE id=?",
                       (now, actor, "Verified by the data", json.dumps(x["history"][-60:]), x["id"]))
            closed += 1
        if tracks is not None and locations is None and in_scope is None:
            found = {str(f["subject"]) for f in findings}
            for r in db.execute(f"SELECT {COLS} FROM ex WHERE source='manual' AND company=? AND status IN (?,?,?)",
                                (company, *ACTIVE)).fetchall():
                x = _row(r)
                if not x["subject"] or x["subject"] in found or not tracks(x["subject"]):
                    continue
                x["history"].append({"ts": now, "by": actor, "to": "Closed",
                                     "note": "Verified: the exception it tracks is no longer found in the data"})
                db.execute("UPDATE ex SET status='Closed', closed_at=?, closed_by=?, note=?, history=? WHERE id=?",
                           (now, actor, "Verified by the data", json.dumps(x["history"][-60:]), x["id"]))
                closed += 1
        db.execute("INSERT INTO runs VALUES (?,?,?,?,?,?,?)", (source, company, now, len(findings), opened, closed, reopened))
        db.execute("DELETE FROM runs WHERE rowid NOT IN (SELECT rowid FROM runs ORDER BY rowid DESC LIMIT 500)")
        db.commit()
    return {"found": len(findings), "opened": opened, "closed": closed, "reopened": reopened}


def companies_of(source):
    """The companies with active items of a source."""
    with _lock:
        return [r[0] for r in _db().execute("SELECT DISTINCT company FROM ex WHERE source=? AND status IN (?,?,?)",
                                            (source, *ACTIVE)).fetchall()]


def retire(source, company, test, note, actor="control run"):
    """Closes the active items of a source that test(item) says the control no longer reads (an invoice posted
    before its window, a price rise of a month gone): not verified by the data, so the note says why."""
    now, n = _now(), 0
    with _lock:
        db = _db()
        for r in db.execute(f"SELECT {COLS} FROM ex WHERE source=? AND company=? AND status IN (?,?,?)",
                            (source, company, *ACTIVE)).fetchall():
            x = _row(r)
            if not test(x):
                continue
            x["history"].append({"ts": now, "by": actor, "to": "Closed", "note": note})
            db.execute("UPDATE ex SET status='Closed', closed_at=?, closed_by=?, note=?, history=? WHERE id=?",
                       (now, actor, note[:300], json.dumps(x["history"][-60:]), x["id"]))
            n += 1
        db.commit()
    return n


def get(eid):
    with _lock:
        r = _db().execute(f"SELECT {COLS} FROM ex WHERE id=?", (eid,)).fetchone()
    return _row(r) if r else None


def update(eid, patch, actor):
    """An owner's change: status (In progress, Awaiting verification, Dismissed, Open), owner, comment."""
    now = _now()
    with _lock:
        db = _db()
        r = db.execute(f"SELECT {COLS} FROM ex WHERE id=?", (eid,)).fetchone()
        if r is None:
            raise KeyError("This exception is no longer in the register.")
        x = _row(r)
        comment = str(patch.get("comment") or "").strip()[:1000]
        status = patch.get("status")
        sets = {}
        if status and status != x["status"]:
            if x["manual"]:                                        # by hand: its owner says when it is done
                if status not in ("Open", "In progress", "Closed", "Dismissed"):
                    raise ValueError("An item tracked by hand can be Open, In progress, Done or Dismissed.")
            elif status not in ("Open", "In progress", "Awaiting verification", "Dismissed"):
                raise ValueError("A status can be Open, In progress, Awaiting verification or Dismissed; the data closes an item.")
            if status == "Dismissed" and not comment:
                raise ValueError("Say why it is dismissed.")
            if x["status"] in ("Closed",) and status != "Open":
                raise ValueError("A closed item can only be opened again.")
            sets["status"] = status
            if status in ("Dismissed", "Closed"):
                sets.update(closed_at=now, closed_by=actor, note=comment)
            elif x["status"] in ("Closed", "Dismissed"):
                sev = x["severity"] if x["severity"] in SLA else "warning"
                sets.update(closed_at=None, closed_by=None, note="",
                            due=(date.today() + timedelta(days=sla_days(sev, x["role"]))).isoformat())
            x["history"].append({"ts": now, "by": actor, "to": status, "note": comment})
        elif comment:
            x["history"].append({"ts": now, "by": actor, "to": x["status"], "note": comment})
        if patch.get("due"):
            try:
                sets["due"] = date.fromisoformat(str(patch["due"])[:10]).isoformat()
            except ValueError:
                raise ValueError("The due date must be a date, e.g. 2026-11-20.") from None
            if sets["due"] != x["due"]:
                x["history"].append({"ts": now, "by": actor, "to": x["status"], "note": f"Due: {sets['due']}"})
        if "owner" in patch and str(patch["owner"]).strip() != x["owner"]:
            good, bad = recipients.parse(str(patch["owner"]))
            if bad:
                raise ValueError("Not an email address: " + ", ".join(bad))
            sets.update(owner=", ".join(good), owner_set=1 if good else 0)
            x["history"].append({"ts": now, "by": actor, "to": x["status"], "note": f"Owner: {', '.join(good) or 'back to the role'}"})
            if not good:
                sets["owner"] = owner_of(x["source"], x["kind"], x["company"], x["location"])[1]
        if not sets and not comment:
            return x
        sets["history"] = json.dumps(x["history"][-60:])
        db.execute(f"UPDATE ex SET {', '.join(k + '=?' for k in sets)} WHERE id=?", (*sets.values(), eid))
        db.commit()
        r = db.execute(f"SELECT {COLS} FROM ex WHERE id=?", (eid,)).fetchone()
    store.audit("exception", eid, actor, {"status": x["status"]}, {k: v for k, v in sets.items() if k != "history"}, comment)
    return _row(r)



def update_many(ids, patch, actor):
    """The same change to several items (a case of the Action Center): {updated, failed: [{id, error}]}."""
    done, failed = 0, []
    for eid in dict.fromkeys(ids):
        try:
            update(eid, patch, actor)
            done += 1
        except (KeyError, ValueError) as exc:
            failed.append({"id": eid, "error": str(exc).strip("'\"")})
    return {"updated": done, "failed": failed}


PRIORITY_SEVERITY = {"Critical": "critical", "High": "warning", "Medium": "warning", "Low": "info"}


def find_active(company, subject):
    """The active item of a company about this subject (a rule's code, a document, an item…), from any control."""
    with _lock:
        r = _db().execute(f"SELECT {COLS} FROM ex WHERE UPPER(company)=? AND subject=? AND status IN (?,?,?) "
                          "ORDER BY source='manual'", (str(company or "").upper(), str(subject), *ACTIVE)).fetchone()
    return _row(r) if r else None


def tracked_keys(company=None):
    """The subjects of the active items (of a company): what the screens show as already tracked."""
    with _lock:
        if company:
            rows = _db().execute("SELECT subject FROM ex WHERE UPPER(company)=? AND status IN (?,?,?)",
                                 (str(company).upper(), *ACTIVE)).fetchall()
        else:
            rows = _db().execute("SELECT subject FROM ex WHERE status IN (?,?,?)", ACTIVE).fetchall()
    return {r[0] for r in rows if r[0]}


def track(payload, actor, actor_email=""):
    """Track something by hand (a screen's Track, the register's New item, an exception sent by email). payload as
    the Action center took it: title, description, source_exception (the key), bc_document, document_type, company,
    location, impact, priority, owner, due_date, management_comment. Already in the register (found by a control or
    tracked before): that item gets the owner and the comment instead."""
    company = str(payload.get("company") or "")
    key = str(payload.get("source_exception") or payload.get("bc_document") or "").strip()[:200]
    comment = str(payload.get("management_comment") or "").strip()[:1000]
    good, bad = recipients.parse(str(payload.get("owner") or ""))
    if bad:                         # a name (Settings → owners), not an address: kept in the history, the role owns it
        comment = (comment + " · " if comment else "") + "Suggested owner: " + ", ".join(bad)[:120]
    if key:
        x = find_active(company, key)
        if x:
            patch = {"comment": comment or "Tracked again from the screen"}
            if good:
                patch["owner"] = ", ".join(good)
            return update(x["id"], patch, actor)
    now, today = _now(), date.today()
    sev = PRIORITY_SEVERITY.get(payload.get("priority"), "warning")
    loc = str(payload.get("location") or "")[:80]
    subject = key or uuid.uuid4().hex[:10]
    eid = f"manual:{company}:{loc}:{subject}"
    try:
        due = date.fromisoformat(str(payload.get("due_date") or "")[:10]).isoformat()
    except ValueError:
        due = (today + timedelta(days=SLA[sev])).isoformat()
    me, _ = recipients.parse(actor_email or "")
    if good:
        role, owner, owner_set = "", ", ".join(good), 1
    elif me:
        role, owner, owner_set = "", ", ".join(me), 1             # who tracks it owns it until handed over
    else:
        (role, owner), owner_set = owner_of("manual", str(payload.get("document_type") or ""), company, loc), 0
    hist = [{"ts": now, "by": actor, "to": "Open", "note": comment or "Tracked by hand"}]
    extra = {k: payload.get(k) for k in ("bc_document", "document_type", "supplier", "priority", "confidence", "evidence")
             if payload.get(k)}
    with _lock:
        db = _db()
        if db.execute("SELECT 1 FROM ex WHERE id=?", (eid,)).fetchone():
            eid += ":" + uuid.uuid4().hex[:6]
        db.execute(f"INSERT INTO ex ({COLS}) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,'Open',?,?,?,NULL,NULL,'',0,?,?)",
                   (eid, "manual", str(payload.get("document_type") or "")[:60], company, loc, subject,
                    str(payload.get("title") or "Untitled")[:160], str(payload.get("description") or "")[:2000], sev,
                    abs(float(payload.get("impact") or 0)), role, owner, owner_set, now, now, due, json.dumps(hist),
                    json.dumps(extra)))
        db.commit()
    store.audit("exception", eid, actor, {}, {"status": "Open", "title": payload.get("title") or ""}, comment)
    return get(eid)


ACTION_STATUS = {"New": "Open", "Acknowledged": "Open", "Overdue": "Open", "In progress": "In progress",
                 "Waiting for information": "In progress", "Waiting for approval": "In progress",
                 "Resolved": "Closed", "Dismissed": "Dismissed"}


def migrate_actions(actions, tag="actions"):
    """Once: the actions of the Action center (store's actions.json, kept as it was) become items tracked by hand,
    with their status, owner, due date and history. Returns how many were moved (0 when done before)."""
    with _lock:
        db = _db()
        if db.execute("SELECT 1 FROM meta WHERE k=?", ("migrated:" + tag,)).fetchone():
            return 0
        n = 0
        for a in actions or []:
            eid = f"manual:{a.get('company') or ''}:{a.get('location') or ''}:action-{a.get('id')}"
            if db.execute("SELECT 1 FROM ex WHERE id=?", (eid,)).fetchone():
                continue
            st = ACTION_STATUS.get(a.get("status"), "Open")
            sev = PRIORITY_SEVERITY.get(a.get("priority"), "warning")
            good, _ = recipients.parse(str(a.get("owner") or ""))
            hist = [{"ts": h.get("ts") or "", "by": h.get("actor") or "", "to": ACTION_STATUS.get(h.get("to"), h.get("to") or ""),
                     "note": h.get("comment") or ""} for h in a.get("history") or []]
            hist.append({"ts": _now(), "by": "Pulse", "to": st, "note": "Moved from the Action center"
                         + (f" (owner there: {a.get('owner')})" if a.get("owner") and not good else "")})
            if a.get("management_comment"):
                hist.append({"ts": _now(), "by": "Pulse", "to": st, "note": "Management comment: " + str(a["management_comment"])[:500]})
            if a.get("resolution_comment"):
                hist.append({"ts": _now(), "by": "Pulse", "to": st, "note": "Resolution: " + str(a["resolution_comment"])[:500]})
            role, owner = ("", ", ".join(good)) if good else owner_of("manual", a.get("document_type") or "", a.get("company") or "", a.get("location") or "")
            done = st in ("Closed", "Dismissed")
            last = (a.get("history") or [{}])[-1].get("ts") or a.get("created_at") or _now()
            extra = {k: a.get(k) for k in ("bc_document", "document_type", "supplier", "priority", "confidence", "evidence", "id") if a.get(k)}
            db.execute(f"INSERT INTO ex ({COLS}) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,0,?,?)",
                       (eid, "manual", str(a.get("document_type") or "")[:60], a.get("company") or "", a.get("location") or "",
                        str(a.get("source_exception") or a.get("bc_document") or "action-" + str(a.get("id")))[:200],
                        str(a.get("title") or "Untitled")[:160], str(a.get("description") or "")[:2000], sev,
                        abs(float(a.get("impact") or 0)), role, owner, 1 if good else 0, st,
                        a.get("created_at") or _now(), last, a.get("due_date") or date.today().isoformat(),
                        last if done else None, "Action center" if done else None,
                        str(a.get("resolution_comment") or "")[:500] if done else "", json.dumps(hist[-60:]), json.dumps(extra)))
            n += 1
        db.execute("INSERT INTO meta VALUES (?,?)", ("migrated:" + tag, _now() + f" · {n}"))
        db.commit()
    return n


def counts_by_location(company):
    """{LOCATION: {"open", "critical", "overdue", "value"}} of the active items of a company (location upper case)."""
    today = date.today().isoformat()
    with _lock:
        rows = _db().execute("SELECT location, severity, due, value FROM ex WHERE UPPER(company)=? AND status IN (?,?,?)",
                             (str(company or "").upper(), *ACTIVE)).fetchall()
    out = {}
    for loc, sev, due, value in rows:
        o = out.setdefault(str(loc or "").upper(), {"open": 0, "critical": 0, "overdue": 0, "value": 0.0})
        o["open"] += 1
        o["critical"] += sev == "critical"
        o["overdue"] += bool(due) and due < today
        o["value"] += abs(value or 0)
    return out


def query(status="active", owner="", source="", company="", location="", q="", allow=None, limit=500):
    """The items of a filter, the counts and the owners' table. allow(company, location) → bool: what a person
    limited to some companies or locations may see; None = everything."""
    today = date.today().isoformat()
    with _lock:
        rows = [_row(r) for r in _db().execute(f"SELECT {COLS} FROM ex").fetchall()]
        runs = _db().execute("SELECT source, company, MAX(at) FROM runs GROUP BY source, company").fetchall()
    if allow is not None:
        rows = [x for x in rows if allow(x["company"], x["location"])]
    for x in rows:
        x["overdue"] = x["status"] in ACTIVE and bool(x["due"]) and x["due"] < today
        end = (x["closed_at"] or "")[:10] if x["status"] in ("Closed", "Dismissed") else today
        x["age"] = (date.fromisoformat(end or today) - date.fromisoformat(x["first_seen"][:10])).days
    week = (date.today() - timedelta(days=7)).isoformat()
    active = [x for x in rows if x["status"] in ACTIVE]
    closed7 = [x for x in rows if x["status"] == "Closed" and (x["closed_at"] or "") >= week]
    ages = sorted(x["age"] for x in rows if x["status"] == "Closed" and x["closed_at"])
    kpis = {"open": len(active), "overdue": sum(1 for x in active if x["overdue"]),
            "new_today": sum(1 for x in rows if x["first_seen"][:10] == today),
            "awaiting": sum(1 for x in active if x["status"] == "Awaiting verification"),
            "closed_7": len(closed7), "reopened": sum(1 for x in active if x["reopened"]),
            "median_days": ages[len(ages) // 2] if ages else None,
            "value_open": round(sum(abs(x["value"]) for x in active), 0)}
    owners = {}
    for x in rows:
        for o in (x["owner"] or "(nobody)").split(", "):
            O = owners.setdefault(o, {"owner": o, "open": 0, "overdue": 0, "oldest": 0, "closed_7": 0, "value": 0.0})
            if x["status"] in ACTIVE:
                O["open"] += 1
                O["overdue"] += x["overdue"]
                O["oldest"] = max(O["oldest"], x["age"])
                O["value"] += abs(x["value"])
            elif x["status"] == "Closed" and (x["closed_at"] or "") >= week:
                O["closed_7"] += 1
    sel = rows
    if status == "active":
        sel = [x for x in sel if x["status"] in ACTIVE]
    elif status == "overdue":
        sel = [x for x in sel if x["overdue"]]
    elif status in STATUSES:
        sel = [x for x in sel if x["status"] == status]
    if owner:
        sel = [x for x in sel if owner.lower() in (x["owner"] or "(nobody)").lower()]
    if source:
        sel = [x for x in sel if x["source"] == source]
    if company:
        sel = [x for x in sel if x["company"] == company]
    if location:
        sel = [x for x in sel if x["location"] == location]
    if q:
        ql = q.lower()
        sel = [x for x in sel if ql in (x["title"] + " " + x["subject"] + " " + x["detail"]).lower()]
    rank = {"critical": 0, "warning": 1, "info": 2}
    sel.sort(key=lambda x: (not x["overdue"], x["status"] not in ACTIVE, rank.get(x["severity"], 3), -abs(x["value"])))
    return {"kpis": kpis, "owners": sorted((o for o in owners.values() if o["open"] or o["closed_7"]),
                                           key=lambda o: (-o["overdue"], -o["open"])),
            "items": sel[:limit], "total": len(sel), "statuses": STATUSES, "sources": SOURCES,
            "roles": ROLE_LABEL, "sla": SLA,
            "companies": sorted({x["company"] for x in rows}), "locations": sorted({x["location"] for x in rows if x["location"]}),
            "runs": [{"source": s, "company": c, "at": a} for s, c, a in runs]}


def for_action_center(days=45):
    """What the Executive Action Center lists: the active items and those closed or dismissed in the last `days`,
    with this tower's labels (/internal/register)."""
    since = (date.today() - timedelta(days=days)).isoformat()
    d = query("all", limit=100000)
    items = [{k: x[k] for k in ("id", "source", "kind", "company", "location", "subject", "title", "detail", "severity",
                                "value", "role", "owner", "owner_set", "status", "first_seen", "last_seen", "due",
                                "closed_at", "closed_by", "note", "reopened", "overdue", "age", "last_seen")}
             | {"history": x["history"][-6:], "evidence": evidence(x)}
             for x in d["items"] if x["status"] in ACTIVE or (x["closed_at"] or "") >= since]
    return {"tower": TOWER["name"], "link": TOWER["link"], "sources": SOURCES, "roles": ROLE_LABEL,
            "statuses": STATUSES, "items": items, "runs": d["runs"],
            "owner_rules": [{"source": s_, "kind": k_, "role": r_} for (s_, k_), r_ in OWNER_ROLE.items()]}


def _sla_base(x):
    """The day its SLA counts from: when it was found, or the last time it was opened again after it was closed or
    dismissed (found again by the control, or opened again by a person), as the register dated it then."""
    base, prev = x["first_seen"][:10], None
    for h in x["history"]:
        to = h.get("to")
        if to == "Open" and prev in ("Closed", "Dismissed") and h.get("ts"):
            base = str(h["ts"])[:10]
        prev = to or prev
    return base


def apply_sla(actor="Executive Action Center"):
    """Applies the Action Center's matrices to every active item: the owner of the responsibility matrix to those
    nobody handed over by hand, then the due date of the SLA matrix (first seen, or opened again, + days) to those
    nobody re-dated by hand. Returns how many items changed."""
    n, now = 0, _now()
    with _lock:
        db = _db()
        for r in db.execute(f"SELECT {COLS} FROM ex WHERE status IN (?,?,?)", ACTIVE).fetchall():
            x = _row(r)
            sets = {}
            if not x["owner_set"] and not x["manual"]:
                role, owner = owner_of(x["source"], x["kind"], x["company"], x["location"])
                if (role, owner) != (x["role"], x["owner"]):
                    sets.update(role=role, owner=owner)
                    x["history"].append({"ts": now, "by": actor, "to": x["status"], "note": f"Owner by the matrix: {owner or 'nobody in ' + role}"})
                    x["role"] = role
            if not any("Due:" in (h.get("note") or "") for h in x["history"]):
                due = (date.fromisoformat(_sla_base(x)) + timedelta(days=sla_days(x["severity"], x["role"]))).isoformat()
                if due != x["due"]:
                    sets["due"] = due
                    x["history"].append({"ts": now, "by": actor, "to": x["status"], "note": f"SLA due date {due}"})
            if sets:
                sets["history"] = json.dumps(x["history"][-60:])
                db.execute(f"UPDATE ex SET {', '.join(k + '=?' for k in sets)} WHERE id=?", (*sets.values(), x["id"]))
                n += 1
        db.commit()
    return n


# ---------------------------------------------------------------- findings of the controls
def from_negative(r):
    """Findings of a negative stock report (negstock.analyse)."""
    out = []
    for x in r["lines"]:
        out.append({"subject": x["item"], "kind": x["owner"], "location": x["location"], "extra": {"as_of": r["as_of"]},
                    "title": f"{x['desc'] or x['item']} below zero: {x['qty']:g} {x['unit']}",
                    "detail": f"{x['cause']}. {x['why']}", "severity": "critical" if (x["days"] or 99) > 3 else "warning",
                    "value": abs(x["value"])})
    return out


def from_discharge(du):
    """Findings of Received vs discharged (recipeuse.analyse): its interventions."""
    labels = {"not_received": "Discharged, not received", "not_used": "Received, not discharged",
              "over": "Discharged far more than received", "under": "Discharged far less than received"}
    out = []
    for a in du["interventions"]:
        out.append({"subject": a["item"], "kind": a["status"], "location": a["location"],
                    "title": f"{a['desc'] or a['item']}: {labels.get(a['status'], a['status']).lower()}"
                             + (f" (↔ {a['pair']})" if a.get("pair") else ""),
                    "detail": a["action"], "severity": "critical" if a["status"] in ("not_received", "over") else "warning",
                    "value": abs(a["value"] or 0), "extra": {"from": du.get("from"), "to": du.get("as_of")}})
    return out


# ---------------------------------------------------------------- where an item opens (Action Center → Open source)
# The section of the shared location dialog (or the company screen) that explains an item, the key of its place and
# the dates of its evidence, read only from the item's structured fields: its source, type, subject code, extra and
# location, and the day the control last found it (last_seen). Never from its title or description. Design standard
# v1.4, 18 Dec 2026; the matrix of every type is in the project doc design-standard-v1-progress.md.
#   section: inv | fin | sal | pur (the dialog), view (a company screen of Finance), "" (no verified destination)
#   key: the registry key its location is (bc: BC location code, dept: BC department, ref: Simphony reference,
#        any: a BC location code or, for a restaurant with none, its Simphony reference)
#   loc / locs: its place (locs when one item covers several places: one link each)
#   from, to (and vs_from, vs_to): the dates of the evidence; a balance at a date has from == to
#   field: which fields gave the destination; reason: why there is none
_DAY = re.compile(r"^(\d{4}-\d{2}-\d{2})(\s|$)")
_MON = re.compile(r"^(\d{4}-\d{2})(\s|$)")


def _month_of(day, whole=False):
    """The month of a day: from its first day to that day (whole: to the month's end, never past today)."""
    d = date.fromisoformat(day[:10])
    start = d.replace(day=1)
    end = (start.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1) if whole else d
    return start.isoformat(), min(end, date.today()).isoformat()


def _month_before(a, b):
    """The same days of the month before (the comparison of a month in progress)."""
    da, db = date.fromisoformat(a), date.fromisoformat(b)
    pa = (da.replace(day=1) - timedelta(days=1)).replace(day=1)
    last = da.replace(day=1) - timedelta(days=1)
    return pa.isoformat(), min(pa + (db - da), last).isoformat()


def evidence(x):
    src, kind, subj = x.get("source") or "", x.get("kind") or "", str(x.get("subject") or "")
    ex, loc, seen = x.get("extra") or {}, (x.get("location") or "").strip(), (x.get("last_seen") or "")[:10]
    out = {"section": "", "key": "", "loc": loc, "locs": [], "from": "", "to": "", "vs_from": "", "vs_to": "",
           "view": "", "view_perm": "", "field": "", "basis": "", "reason": "", "doc": ""}

    def no(reason, field=""):
        return dict(out, reason=reason, field=field)

    def place(section, key, a, b, field, basis, vs=None, locs=None):
        L = [str(v).strip() for v in (locs or [loc]) if str(v or "").strip()]
        if not L:
            return no("The item names no location, so no location's section can be opened.", field)
        return dict(out, section=section, key=key, loc=L[0] if len(L) == 1 else "", locs=L, field=field, basis=basis,
                    **{"from": a, "to": b}, vs_from=(vs or ["", ""])[0], vs_to=(vs or ["", ""])[1])

    def view(name, perm, a, b, field, basis):
        return dict(out, section="view", view=name, view_perm=perm, field=field, basis=basis, **{"from": a, "to": b})
    if src == "manual":
        return no("Tracked by hand: it carries no evidence of its own (company, place and dates of a control).")
    # ---- Finance register
    if src == "negative_stock":
        day = ex.get("as_of") or seen
        if not day:
            return no("The date of the stock balance is not recorded.", "extra.as_of / last_seen")
        return dict(place("inv", "bc", day, day, "location (BC location) · extra.as_of, else last_seen",
                          f"stock at the end of {day}"), doc=subj)
    if src == "discharge":
        if not (ex.get("from") and ex.get("to")):
            return no("The period the control read is not recorded on this item (found before 18 Dec 2026).", "extra.from/to")
        return dict(place("inv", "bc", ex["from"], ex["to"], "location (BC location) · extra.from/to",
                          f"received and discharged {ex['from']} to {ex['to']}"), doc=subj)
    if src in ("sales_rec", "billy_rec", "sevenrooms"):
        m = _DAY.match(subj)
        if not m:
            return no("A case of the whole company (an item mapping or the sales book), with no single day of evidence.",
                      "subject")
        d = m.group(1)
        # the place is the registry's BC location, or (no BC location) the Simphony reference or the BC customer: the
        # dialog finds it by the BC location first, then the reference, and says Not configured when neither links
        return place("sal", "any", d, d, "location (BC location, else Simphony reference) · the day the subject code starts with",
                     f"the business day {d}")
    if src == "receipts_rec":
        m = _DAY.match(subj)
        if kind != "not_received" or not m:
            return no("Only takings not received are kept by day; this type has no single day of evidence.", "kind, subject")
        d = m.group(1)
        return place("fin", "dept", d, d, "location (BC department) · the day the subject code starts with",
                     f"the takings of {d}")
    if src == "data_quality":
        m = _MON.match(subj)
        if not m:
            return no("The month of the check is not recorded.", "subject")
        a, b = _month_of(m.group(1) + "-01", whole=True)
        return view("gaps", "finance.s.gaps", a, b, "the month the subject code starts with",
                    f"the checks of {m.group(1)}, company-wide")
    if src in ("statements", "treasury", "gl"):
        if not seen:
            return no("The day of the control is not recorded.", "last_seen")
        a, b = _month_of(seen)
        name, perm = {"statements": ("pl", "finance.s.pl.pl"), "treasury": ("treasury", "finance.s.pl.treasury"),
                      "gl": ("gl", "finance.s.gl")}[src]
        return view(name, perm, a, b, "last_seen (the control reads the month in progress)",
                    f"the month to {b}, company-wide")
    if src == "ap_ar":
        side = "ap" if subj.startswith("ap-") else "ar" if subj.startswith("ar-") else ""
        if not side:
            return no("The subject code does not say payables or receivables.", "subject")
        if x.get("status") not in ACTIVE:
            return no("The screen shows today's open entries; the state of a closed case is not kept.", "status")
        a, b = _month_of(seen or date.today().isoformat())
        return view(side, f"finance.s.kartela.{side}", a, b, "subject (ap- / ar-) · open today",
                    "the open entries as of today, company-wide")
    # ---- Purchasing register
    if src == "orders":
        if not seen:
            return no("The day of the control is not recorded.", "last_seen")
        a, b = _month_of(seen)
        return dict(place("pur", "bc", a, b, "location (the order's BC location) · last_seen",
                          f"the order as last found on {seen}; spend of its month", vs=_month_before(a, b)),
                    doc=ex.get("document") or "")
    if src == "prices":
        if not subj.startswith("price-") or not ex.get("period"):
            return no("Only price rises carry the month they were read for; this type does not.", "subject, extra.period")
        a, b = _month_of(ex["period"], whole=True)
        return dict(place("pur", "bc", a, b, "extra.locations, else location · extra.period",
                          f"prices of the month from {a}", vs=_month_before(a, b), locs=ex.get("locations")),
                    doc=ex.get("document") or "")
    if src == "invoices":
        p = ex.get("posting") or ""
        if not p:
            return no("The posting date of the invoice is not recorded.", "extra.posting")
        if subj.startswith(("noloc-", "nosup-")):
            return no("The invoice's lines carry no location, so no location's section can be opened.", "subject")
        return dict(place("pur", "bc", p[:10], p[:10], "extra.locations, else location · extra.posting",
                          f"the invoice posted on {p[:10]}", locs=ex.get("locations")), doc=ex.get("document") or "")
    if src == "requisitions":
        return no("A requisition line: the location dialog has no requisitions section.", "source")
    return no("No verified destination for this type of item yet.", "source")


# ---------------------------------------------------------------- the owners' daily email
def _digest(owner, items, public_url):
    e = html.escape
    navy, ink, muted, line, red, amber = "#08303f", "#0e2733", "#5c7482", "#d9dcdd", "#c0392b", "#b26a00"
    td = f"padding:6px 8px;border-bottom:1px solid #f0f1f2;font-size:12px;color:{ink};vertical-align:top"
    over = [x for x in items if x["overdue"]]
    rows = "".join(
        f"<tr><td style='{td};color:{red if x['overdue'] else amber if x['severity'] == 'critical' else muted};white-space:nowrap'>"
        f"{'Overdue' if x['overdue'] else x['severity'].title()}</td><td style='{td}'>{e(x['company'])} · {e(x['location'])}</td>"
        f"<td style='{td}'><b>{e(x['title'])}</b><div style='color:{muted}'>{e(x['detail'][:300])}</div></td>"
        f"<td style='{td};white-space:nowrap'>{e(x['status'])}</td><td style='{td};white-space:nowrap'>{e(x['due'] or '')}</td>"
        f"<td style='{td};text-align:right'>{x['age']} d</td></tr>" for x in items[:150])
    link = (f"<p style='margin:18px 0 0'><a href='{e(public_url)}{e(TOWER['link'])}' style='background:#0c475e;color:#fff;"
            f"text-decoration:none;padding:10px 18px;border-radius:8px;font-size:13px;font-weight:600'>Open the register</a></p>") if public_url else ""
    body = f"""<!doctype html><html><head><meta charset="utf-8"></head><body style="margin:0;background:#ecebeb;font-family:Figtree,Segoe UI,Arial,sans-serif">
<table role="presentation" width="100%" cellspacing="0" cellpadding="0"><tr><td align="center" style="padding:24px 12px">
<table role="presentation" width="100%" cellspacing="0" cellpadding="0" style="max-width:900px">
<tr><td style="background:{navy};color:#fff;padding:18px 22px;border-radius:12px 12px 0 0">
<div style="font-size:11px;letter-spacing:.12em;color:#a0d8ea">REVO HOSPITALITY GROUP · PULSE</div>
<div style="font-size:20px;font-weight:700;margin-top:4px">Your open exceptions</div>
<div style="font-size:12px;color:#cfe3ea;margin-top:4px">{len(items)} open · {len(over)} overdue · {date.today():%d %b %Y}</div></td></tr>
<tr><td style="background:#fff;padding:20px 22px;border-radius:0 0 12px 12px">
<p style="font-size:13px;color:{ink};margin:0 0 12px">Each item a control found closes by itself when Business Central or Simphony no longer show it: mark it in progress, or fixed so the next run can verify it. An item tracked by hand closes when you mark it done. All from the register.</p>
<table role="presentation" cellspacing="0" cellpadding="0" style="width:100%;border-collapse:collapse;border:1px solid {line}">
<tr>{''.join(f"<th style='text-align:left;padding:6px 8px;background:#e4f3f9;font-size:11.5px'>{h}</th>" for h in ('', 'Where', 'Exception', 'Status', 'Due', 'Age'))}</tr>{rows}</table>
{f"<p style='font-size:12px;color:{muted}'>{len(items) - 150} more in the register.</p>" if len(items) > 150 else ''}{link}
<p style="color:{muted};font-size:11px;margin:22px 0 0;border-top:1px solid {line};padding-top:12px">Sent by Pulse RHG to the owners of open exceptions (Settings → Email recipients by company). Nothing was changed in Business Central or Simphony.</p>
</td></tr></table></td></tr></table></body></html>"""
    text = f"Your open exceptions: {len(items)}, {len(over)} overdue.\n" + "\n".join(
        f"- [{'OVERDUE' if x['overdue'] else x['status']}] {x['company']} {x['location']}: {x['title']} (due {x['due']})" for x in items[:150])
    return body, text


def settings():
    s = store.get_settings().get("exception_register") or {}
    try:
        esc = max(0, int(float(s.get("escalate_days") or 3)))
    except ValueError:
        esc = 3
    return {"controls": s.get("controls", True) not in (False, "false", "0", ""), "enabled": bool(s.get("enabled")),
            "time": s.get("time") or "08:15", "escalate_days": esc, "escalate_roles": s.get("escalate_roles") or "coo, cfo"}


def oldest_open_day(source, company):
    """The oldest day (YYYY-MM-DD at the start of the subject) of the active items of a source, or None."""
    with _lock:
        rows = _db().execute("SELECT subject FROM ex WHERE source=? AND company=? AND status IN (?,?,?)",
                             (source, company, *ACTIVE)).fetchall()
    days = sorted(s[:10] for (s,) in rows if s and len(s) >= 10 and s[4] == "-" and s[7] == "-")
    return days[0] if days else None


def synced_today(source, company):
    with _lock:
        r = _db().execute("SELECT MAX(at) FROM runs WHERE source=? AND company=?", (source, company)).fetchone()
    return bool(r and r[0] and r[0][:10] == date.today().isoformat())


def recent_runs(limit=20):
    with _lock:
        rows = _db().execute("SELECT * FROM runs ORDER BY rowid DESC LIMIT ?", (limit,)).fetchall()
    return [dict(zip(("source", "company", "at", "found", "opened", "closed", "reopened"), r)) for r in rows]


def send_digests(test_to=None, owner=None, actor="scheduler"):
    """One email per owner of active items; escalation: items overdue beyond escalate_days put the management roles
    of their company in Cc. test_to: send only one owner's email (owner, else the first) to these addresses."""
    s = settings()
    data = query("active", limit=100000)
    by = {}
    for x in data["items"]:
        for o in (x["owner"] or "").split(", "):
            if o:
                by.setdefault(o, []).append(x)
    if test_to:
        pick = owner if owner in by else next(iter(sorted(by)), None)
        if pick is None:
            raise ValueError("No open item has an owner yet: set the roles in Settings → Email recipients by company.")
        by = {pick: by[pick]}
    public = (config.PUBLIC_URL or "").rstrip("/")
    d = _directory()
    people = {str(k).strip().upper(): v for k, v in (d.get("people") or {}).items()}
    roles = [r.strip() for r in s["escalate_roles"].replace(";", ",").split(",") if r.strip()]
    limit = (date.today() - timedelta(days=s["escalate_days"])).isoformat()
    sent = []
    for who, items in sorted(by.items()):
        cc = []
        for x in items:
            if x["overdue"] and x["due"] < limit:
                for c in (x["company"], recipients.GROUP):
                    for r in roles:
                        cc += recipients.parse((people.get(str(c).upper()) or {}).get(r, ""))[0]
        cc = [c for c in dict.fromkeys(cc) if c != who]
        body, text = _digest(who, items, public)
        over = sum(1 for x in items if x["overdue"])
        subject = f"[Pulse RHG] Your exceptions: {len(items)} open, {over} overdue"
        try:
            mail = TOWER["mailer"]
            if mail is None:
                raise RuntimeError("No mail server is set for this tower.")
            if test_to:
                mail(test_to, [], "[TEST] " + subject + f" ({who})", body, text)
            else:
                mail([who], cc, subject, body, text)
            sent.append({"to": ", ".join(test_to) if test_to else who, "owner": who, "items": len(items),
                         "overdue": over, "cc": [] if test_to else cc, "status": "sent"})
        except Exception as exc:                                   # noqa: BLE001
            sent.append({"to": who, "owner": who, "items": len(items), "status": "failed", "detail": str(exc)[:200]})
    store.audit("email", "exception register digests" + (" (test)" if test_to else ""), actor, {}, {"sent": len(sent)}, "")
    return sent


_state = {"done": None, "controls": None, "job": None}
_job_lock = threading.Lock()
# the day of the last daily run, on disk: kept in memory only, every restart of the tower (a deploy, a crash) within
# the eight hours after the time sent the digests again
DAY_FILE = store.DATA_DIR / "exreg_daily.json"


def _day_done():
    try:
        return json.loads(DAY_FILE.read_text(encoding="utf-8")).get("day")
    except (OSError, ValueError, AttributeError):
        return None


def _mark_day(day):
    tmp = DAY_FILE.with_suffix(".json.tmp")
    tmp.write_text(json.dumps({"day": day}), encoding="utf-8")
    tmp.replace(DAY_FILE)


def run_controls(actor="scheduler", force=False):
    """The controls of the day, through the function the server gave (it reads Business Central and syncs); a
    company already synced today by the negative stock email is not read again unless forced."""
    fn = _state["controls"]
    if fn is None:
        return []
    return fn(actor, force)


def start_job(actor):
    """Run the controls now (and nothing else), in the background; one at a time."""
    with _job_lock:
        j = _state["job"]
        if j and j["state"] == "running":
            return j
        j = _state["job"] = {"state": "running", "started": _now(), "by": actor, "result": None}

    def go():
        try:
            j["result"] = run_controls(actor, force=True)
            j["state"] = "done"
        except Exception as exc:                                   # noqa: BLE001
            traceback.print_exc()
            j.update(state="failed", error=str(exc)[:300])
        j["ended"] = _now()
    threading.Thread(target=go, daemon=True, name="exception-controls").start()
    return j


def job():
    return _state["job"]


def loop():
    while True:
        try:
            s = settings()
            now = datetime.now()
            hh, _, mm = s["time"].partition(":")
            start = now.replace(hour=int(hh or 8), minute=int(mm or 0), second=0, microsecond=0)
            if (s["controls"] or s["enabled"]) and start <= now <= start + timedelta(hours=8) \
                    and _state["done"] != now.date() and _day_done() != now.date().isoformat():
                _state["done"] = now.date()
                _mark_day(now.date().isoformat())          # before the run: a crash in it does not send twice
                if s["controls"]:
                    run_controls()
                if s["enabled"] and not (policy() or {}).get("combined_digest"):
                    send_digests()
        except Exception:                                          # noqa: BLE001
            traceback.print_exc()
        time.sleep(60)


def start(controls=None):
    """controls(actor, force) → [results]: the server's daily control run."""
    _state["controls"] = controls
    threading.Thread(target=loop, daemon=True, name="exception-register").start()
