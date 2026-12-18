"""Executive Action Center: the one place where every automated control of pulse ends, with its owner, its
deadline and its progress, for the CEO, the CFO and the heads of Finance, Purchasing, Warehouse, Sales and Operations.

It sits over what already exists and does not replace it:
  * the Exceptions registers of Finance and Purchasing (the controls of the towers: negative stock, received vs
    discharged, Simphony ↔ BC, takings, Billy, SevenRooms, payables and receivables, statements, purchase orders,
    prices and contracts, invoices without PO, items tracked by hand), read through /internal/register;
  * Unicorn's registers: the actions of approved decisions and the proposals waiting for approval.
Each item keeps living where it was found: a status change, a comment, a new owner or deadline made here is sent
back to its register (/internal/register/update), which keeps its history.

Two matrices drive it:
  * the SLA matrix: days to the deadline by department and severity. The towers' registers read it
    (/internal/actioncenter/policy) to date every new item; "Apply the SLA" re-dates the open items nobody
    re-dated by hand;
  * the responsibility matrix: the role that owns each type of item (the registers' rules) and the people in
    each role, by company and restaurant (Settings → Email recipients by company, kept in Purchasing), who are
    pulse accounts (matched by their email).

Escalation: an item past its deadline goes to the head of its department after `level1_days`, and to the
executives after `level2_days`. The combined daily email (one per owner, every tower and Unicorn together, a
reminder for what is due tomorrow, the escalations in Cc) replaces the registers' own digests when it is on.

Kept in data/actioncenter.json (the matrices, the email settings, the runs). Nothing is written to Business
Central or any other source system.
"""
import hashlib
import html
import json
import threading
import time
import traceback
from datetime import date, datetime, timedelta

import requests

import config
import store
import unicorn_registers as ureg

FILE = config.BASE_DIR / "data" / "actioncenter.json"
FINANCE_URL = config.get("FINANCE_URL", "http://finance:8766").rstrip("/")
PURCHASING_URL = config.get("PURCHASING_URL", "http://purchasing:8765").rstrip("/")
PUBLIC_URL = (config.get("PUBLIC_URL", "https://dashboard.rhg.al") or "").rstrip("/")
TOWERS = {"finance": ("Finance", FINANCE_URL), "purchasing": ("Purchasing", PURCHASING_URL)}

DEPARTMENTS = ["Finance", "Purchasing", "Warehouse", "Sales", "Operations", "Executive"]
SEVERITIES = ["critical", "high", "medium", "low"]
DEFAULT_SLA = {d: {"critical": 2, "high": 5, "medium": 7, "low": 10} for d in DEPARTMENTS}
DEPARTMENT_OF_ROLE = {"purchasing_coordinator": "Purchasing", "purchasing_manager": "Purchasing", "inputer": "Finance",
                      "finance": "Finance", "accounting": "Finance", "cost_controller": "Finance",
                      "stock_manager": "Warehouse", "operations": "Operations", "unit_manager": "Operations",
                      "head_chef": "Operations", "executive_chef": "Operations", "coo": "Executive",
                      "cfo": "Executive", "ceo": "Executive", "management": "Executive", "others": "Executive"}
DEPARTMENT_OF_CAPABILITY = {"financial": "Finance", "purchasing": "Purchasing", "inventory": "Warehouse",
                            "restaurant": "Operations", "operations": "Operations", "people": "Operations",
                            "executive": "Executive", "data": "Finance"}
# the department of a role of Administration (Admin → Roles: its department) in the Action Center
DEPARTMENT_OF_ADMIN = {"finance": "Finance", "purchasing": "Purchasing", "sales": "Sales", "operations": "Operations",
                       "hr": "Operations", "warehouse": "Warehouse", "inventory": "Warehouse", "management": "Executive"}
SEVERITY_OF_REGISTER = {"critical": "critical", "warning": "high", "info": "low"}
ACTIVE = ("Open", "In progress", "Awaiting verification", "Awaiting approval")
DEFAULTS = {
    "sla": DEFAULT_SLA,
    "escalation": {"level1_days": 1, "level2_days": 3,
                   "heads": {"Finance": "cfo", "Purchasing": "purchasing_manager", "Warehouse": "coo",
                             "Sales": "coo", "Operations": "coo", "Executive": "ceo"},
                   "executives": ["ceo", "cfo"]},
    "digest": {"enabled": False, "time": "08:30", "reminder_days": 1},
    # the department of a role of Administration in the Action Center when it differs from its department there
    "role_departments": {"Food safety manager": "Operations"},
}
_lock = threading.RLock()
_cache = {}


# ---------------------------------------------------------------- settings
def _read():
    try:
        return json.loads(FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _write(d):
    FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(FILE)


def settings():
    d = _read()
    s = json.loads(json.dumps(DEFAULTS))
    for dept, row in (d.get("sla") or {}).items():
        if dept in s["sla"]:
            for sev, v in (row or {}).items():
                if sev in SEVERITIES and isinstance(v, int) and 0 < v <= 180:
                    s["sla"][dept][sev] = v
    e = d.get("escalation") or {}
    for k in ("level1_days", "level2_days"):
        if isinstance(e.get(k), int) and 0 <= e[k] <= 60:
            s["escalation"][k] = e[k]
    s["escalation"]["heads"].update({k: v for k, v in (e.get("heads") or {}).items() if k in DEPARTMENTS and v})
    if isinstance(e.get("executives"), list) and e["executives"]:
        s["escalation"]["executives"] = [str(x) for x in e["executives"]][:10]
    g = d.get("digest") or {}
    s["digest"]["enabled"] = bool(g.get("enabled"))
    if isinstance(g.get("time"), str) and len(g["time"]) == 5 and g["time"][2] == ":":
        s["digest"]["time"] = g["time"]
    if isinstance(g.get("reminder_days"), int) and 0 <= g["reminder_days"] <= 7:
        s["digest"]["reminder_days"] = g["reminder_days"]
    s["owner_rules"] = {k: v for k, v in (d.get("owner_rules") or {}).items()
                        if isinstance(v, str) and (v.startswith("admin:") or v.startswith("dir:"))}
    if isinstance(d.get("role_departments"), dict):
        s["role_departments"] = {k: v for k, v in d["role_departments"].items() if v in DEPARTMENTS}
    s["updated_at"], s["updated_by"] = d.get("updated_at"), d.get("updated_by")
    s["last_digest"] = d.get("last_digest")
    return s


def save_settings(patch, actor):
    """patch: {"sla": {dept: {sev: days}}, "escalation": {...}, "digest": {...}} (any part)."""
    with _lock:
        d = _read()
        if "sla" in patch:
            sla = {}
            for dept in DEPARTMENTS:
                row = (patch["sla"] or {}).get(dept) or {}
                sla[dept] = {}
                for sev in SEVERITIES:
                    try:
                        v = int(row.get(sev, DEFAULT_SLA[dept][sev]))
                    except (TypeError, ValueError) as exc:
                        raise ValueError(f"SLA {dept} · {sev}: a number of days.") from exc
                    if not 0 < v <= 180:
                        raise ValueError(f"SLA {dept} · {sev}: between 1 and 180 days.")
                    sla[dept][sev] = v
            d["sla"] = sla
        if "escalation" in patch:
            e = patch["escalation"] or {}
            out = {}
            for k in ("level1_days", "level2_days"):
                try:
                    out[k] = int(e.get(k, DEFAULTS["escalation"][k]))
                except (TypeError, ValueError) as exc:
                    raise ValueError("Escalation: days as numbers.") from exc
            if out["level2_days"] < out["level1_days"]:
                raise ValueError("Escalation: the executives come after the head of department.")
            out["heads"] = {k: str(v)[:90] for k, v in (e.get("heads") or {}).items() if k in DEPARTMENTS and v}
            out["executives"] = [str(x)[:90] for x in (e.get("executives") or DEFAULTS["escalation"]["executives"])][:10]
            d["escalation"] = out
        if "digest" in patch:
            g = patch["digest"] or {}
            t = str(g.get("time") or "08:30")
            try:
                datetime.strptime(t, "%H:%M")
            except ValueError as exc:
                raise ValueError("Email time: HH:MM, e.g. 08:30.") from exc
            d["digest"] = {"enabled": bool(g.get("enabled")), "time": t,
                           "reminder_days": max(0, min(7, int(g.get("reminder_days") or 1)))}
        d["updated_at"], d["updated_by"] = store.now(), actor
        _write(d)
    store.audit("action center settings", actor, "", {k: patch.get(k) for k in ("sla", "escalation", "digest") if k in patch})
    return settings()


def admin_roles():
    """The roles of Administration (Admin → Roles & permissions) with their department and their active accounts
    (email, name, access scope): a role of the responsibility matrix as people are given it in Administration."""
    import auth
    people = {}
    for r in store.q("SELECT * FROM users WHERE active=1"):
        if r["email"]:
            people.setdefault(r["role"], []).append({"email": r["email"].strip().lower(), "name": r["name"],
                                                     "username": r["username"], "scope": auth.effective_scope(r)})
    out, chosen = [], settings()["role_departments"]
    for r in store.q("SELECT name, department FROM roles ORDER BY name"):
        own = DEPARTMENT_OF_ADMIN.get((r["department"] or "").strip().lower(), "Executive")
        out.append({"name": r["name"], "department": r["department"] or "Other",
                    "ac_department": chosen.get(r["name"]) or own, "default_department": own,
                    "people": sorted(people.get(r["name"], []), key=lambda p: p["name"])})
    return out


def policy():
    """What the towers' registers read: the SLA matrix, whether the combined email replaces theirs, the owner
    of each type of item set in the responsibility matrix and the accounts of the roles of Administration."""
    s = settings()
    A = admin_roles()
    return {"sla": s["sla"], "combined_digest": s["digest"]["enabled"], "owner_rules": s["owner_rules"],
            "admin_people": {r["name"]: [{"email": p["email"], "scope": p["scope"]} for p in r["people"]] for r in A},
            "admin_departments": {r["name"]: r["ac_department"] for r in A},
            # the name of every pulse account with an email (the email lists of the towers show names)
            "account_names": {e: u["name"] for e, u in users().items()}}


def save_owner_rule(tower, source, kind, target, actor):
    """The owner of a type of item: "admin:<role of Administration>", "dir:<role of Email recipients>", or ""
    for the register's own rule. The registers take it within 5 minutes; "Apply" hands over the open items."""
    if tower not in [n for n, _ in TOWERS.values()] or not source:
        raise ValueError("Unknown register or type of item.")
    if target and not (target.startswith("admin:") or target.startswith("dir:")):
        raise ValueError("Choose a role of Administration or of Email recipients.")
    if target.startswith("admin:") and target[6:] not in {r["name"] for r in admin_roles()}:
        raise ValueError("That role is not in Administration.")
    key = f"{tower}|{source}|{kind or '*'}"
    with _lock:
        d = _read()
        rules = d.get("owner_rules") or {}
        if target:
            rules[key] = target[:120]
        else:
            rules.pop(key, None)
        d["owner_rules"], d["updated_at"], d["updated_by"] = rules, store.now(), actor
        _write(d)
    store.audit("action center owner rule", actor, key, {"owner": target or "the register's rule"})
    return settings()["owner_rules"]


def save_role_department(role, dept, actor):
    """The department of the Action Center a role of Administration belongs to (its SLA row and head of department);
    "" goes back to the department it has in Administration."""
    if role not in {r["name"] for r in admin_roles()}:
        raise ValueError("That role is not in Administration.")
    if dept and dept not in DEPARTMENTS:
        raise ValueError("Unknown department.")
    with _lock:
        d = _read()
        cur = dict(settings()["role_departments"])
        if dept:
            cur[role] = dept
        else:
            cur.pop(role, None)
        d["role_departments"], d["updated_at"], d["updated_by"] = cur, store.now(), actor
        _write(d)
    store.audit("action center role department", actor, role, {"department": dept or "as in Administration"})
    return {r["name"]: r["ac_department"] for r in admin_roles()}


def role_label(role, labels):
    if str(role).startswith("admin:"):
        return role[6:]
    return labels.get(role, role or "")


def department_of(role, default, admin=None):
    if str(role).startswith("admin:"):
        return (admin or {}).get(role[6:], "Executive")
    return DEPARTMENT_OF_ROLE.get(role or "", default)


# ---------------------------------------------------------------- reading the registers
def _tower(key, max_age=60):
    name, base = TOWERS[key]
    with _lock:
        c = _cache.get(key)
        if c and time.time() - c["at"] < max_age:
            return c["value"]
    try:
        r = requests.get(base + "/internal/register", timeout=25, headers={"X-Service-Token": config.SERVICE_TOKEN})
        value = r.json() if r.ok else {"error": f"{name} answered {r.status_code}"}
    except (requests.RequestException, ValueError) as exc:
        old = (_cache.get(key) or {}).get("value")
        value = dict(old, stale=True) if old and not old.get("error") else {"error": f"{name} could not be reached: {str(exc)[:120]}"}
    with _lock:
        _cache[key] = {"at": time.time(), "value": value}
    return value


def forget():
    with _lock:
        _cache.clear()


def users():
    """{email (lower): {username, name, role, scope}} of the active pulse accounts (scope: what their access covers)."""
    import auth
    out = {}
    for r in store.q("SELECT * FROM users WHERE active=1"):
        if r["email"]:
            out[r["email"].strip().lower()] = {"username": r["username"], "name": r["name"], "role": r["role"],
                                               "scope": auth.effective_scope(r)}
    return out


def _directory():
    """Settings → Email recipients by company (Purchasing): the people in each role, by company and location."""
    with _lock:
        c = _cache.get("directory")
        if c and time.time() - c["at"] < 120:
            return c["value"]
    try:
        r = requests.get(PURCHASING_URL + "/internal/recipients", timeout=15,
                         headers={"X-Service-Token": config.SERVICE_TOKEN})
        value = r.json() if r.ok else None
    except (requests.RequestException, ValueError):
        value = None
    if value is None:
        value = (_cache.get("directory") or {}).get("value") or {}
    with _lock:
        _cache["directory"] = {"at": time.time(), "value": value}
    return value


def _emails(text):
    """The email addresses in a text: "a@rhg.al, b@rhg.al" or "Fabian Kuka <fkuka@rhg.al>" (an owner chosen from the
    pulse accounts in Unicorn or here); the name and the brackets are not part of the address."""
    import re
    return list(dict.fromkeys(m.lower() for m in re.findall(r"[A-Za-z0-9._%+'-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+", text or "")))


def _in_scope(scope, company, location=""):
    """Does an account's access (Administration → Accounts) cover this company and location?"""
    comps = (scope or {}).get("companies", "*")
    if comps != "*" and str(company or "").upper() not in {str(c).upper() for c in comps}:
        return False
    locs = next((v for k, v in ((scope or {}).get("locations") or {}).items()
                 if str(k).upper() == str(company or "").upper()), "*")
    return locs == "*" or not location or str(location).upper() in {str(x).upper() for x in locs}


def role_people(role, company, location=""):
    """The emails in a role for a company. "admin:<role>": the accounts of that role of Administration whose access
    covers the company (and location); otherwise a role of Email recipients (its location row first, else the
    company and the whole-group rows)."""
    if str(role or "").startswith("admin:"):
        name = role[6:]
        return list(dict.fromkeys(p["email"] for r in admin_roles() if r["name"] == name
                                  for p in r["people"] if _in_scope(p["scope"], company, location)))
    d = _directory()
    locs = next((v for k, v in (d.get("locations") or {}).items() if str(k).upper() == str(company or "").upper()), {})
    if location:
        row = next((v for k, v in locs.items() if str(k).upper() == str(location).upper()), {})
        got = _emails(row.get(role, ""))
        if got:
            return got
    people = {str(k).strip().upper(): v for k, v in (d.get("people") or {}).items()}
    out = []
    for c in (company, "*"):
        out += _emails((people.get(str(c or "").strip().upper()) or {}).get(role, ""))
    return list(dict.fromkeys(out))


def _due_from_sla(first_seen, dept, sev, sla):
    try:
        return (date.fromisoformat(str(first_seen)[:10]) + timedelta(days=sla[dept][sev])).isoformat()
    except (ValueError, KeyError, TypeError):
        return None


def _finish(x, today, s, U):
    """Overdue, escalation level, owners as accounts: the parts every item shares."""
    esc = s["escalation"]
    x["active"] = x["status"] in ACTIVE
    due = x.get("due") or ""
    x["overdue"] = x["active"] and bool(due) and due < today
    x["days_overdue"] = (date.fromisoformat(today) - date.fromisoformat(due)).days if x["overdue"] else 0
    soon = (date.fromisoformat(today) + timedelta(days=s["digest"]["reminder_days"])).isoformat()
    x["due_soon"] = x["active"] and bool(due) and today <= due <= soon
    x["escalation"] = 2 if x["days_overdue"] >= max(1, esc["level2_days"]) else 1 if x["days_overdue"] >= max(1, esc["level1_days"]) else 0
    x["on_time"] = (bool(x.get("closed_at")) and bool(due) and str(x["closed_at"])[:10] <= due) if x["status"] == "Closed" else None
    owners = x.get("owners") or []
    x["owner_accounts"] = [dict(U[o], email=o) for o in owners if o in U]
    x["owners_without_account"] = [o for o in owners if o not in U]
    return x


def collect(scope=None):
    """Every item of the registers and of Unicorn, unified. scope: the person's access (companies, locations)."""
    s, today, U = settings(), date.today().isoformat(), users()
    admin_dept = {r["name"]: r["ac_department"] for r in admin_roles()}
    items, sources, errors, runs = [], {}, [], []
    for key, (name, _base) in TOWERS.items():
        d = _tower(key) or {}
        if d.get("error"):
            errors.append(d["error"])
            continue
        if d.get("stale"):
            errors.append(f"{name}: showing the last list read; the tower did not answer just now")
        roles = d.get("roles") or {}
        for src, label in (d.get("sources") or {}).items():
            sources[f"{key}:{src}"] = f"{name} · {label}"
        runs += [dict(r, tower=name) for r in d.get("runs") or []]
        for r in d.get("items") or []:
            dept = department_of(r.get("role") or "", "Finance" if key == "finance" else "Purchasing", admin_dept)
            sev = SEVERITY_OF_REGISTER.get(r.get("severity"), "high")
            st = "Closed" if r["status"] == "Closed" else r["status"]
            x = {"uid": f"{key}:{r['id']}", "origin": key, "tower": name, "ref": r["id"],
                 "source": f"{key}:{r['source']}", "source_label": f"{name} · {(d.get('sources') or {}).get(r['source'], r['source'])}",
                 "department": dept, "kind": r.get("kind") or "", "company": r.get("company") or "",
                 "location": r.get("location") or "", "title": r.get("title") or "", "detail": r.get("detail") or "",
                 "severity": sev, "value": r.get("value"), "role": r.get("role") or "",
                 "role_label": role_label(r.get("role") or "", roles),
                 "owners": _emails(r.get("owner")), "owner_set_by_hand": bool(r.get("owner_set")),
                 "status": st, "first_seen": (r.get("first_seen") or "")[:10], "due": r.get("due") or "",
                 "sla_due": _due_from_sla(r.get("first_seen"), dept, sev, s["sla"]),
                 "closed_at": r.get("closed_at"), "closed_by": r.get("closed_by"), "note": r.get("note") or "",
                 "age": r.get("age"), "reopened": r.get("reopened") or 0, "history": r.get("history") or [],
                 "link": d.get("link") or "", "manual": r.get("source") == "manual",
                 "last_seen": (r.get("last_seen") or "")[:10], "evidence": r.get("evidence") or {}}
            items.append(_finish(x, today, s, U))
    # Unicorn: the actions of approved decisions, the proposals waiting for a person
    sources.update({"unicorn:action": "Unicorn · approved decision", "unicorn:proposal": "Unicorn · proposal waiting for approval"})
    try:
        F = {f["id"]: f for f in ureg.findings(None, limit=2000)}
        D = {d["id"]: d for d in ureg.decisions(limit=1000)}
        for a in ureg.actions(limit=1000):
            d = D.get(a["decision_id"]) or {}
            f = F.get(d.get("finding_id")) or {}
            dept = "Sales" if str(f.get("rule") or "").startswith("sales.") else DEPARTMENT_OF_CAPABILITY.get(f.get("capability"), "Executive")
            sev = f.get("severity") if f.get("severity") in SEVERITIES else "medium"
            st = {"Done": "Closed", "Cancelled": "Dismissed"}.get(a["status"], a["status"])
            own = _emails(a["owner"]) or [e for e, u in U.items() if a["owner"] and a["owner"].strip().lower() in
                                          (u["name"].lower(), u["username"].lower())]
            x = {"uid": f"unicorn:A{a['id']}", "origin": "unicorn", "tower": "Unicorn", "ref": a["id"],
                 "source": "unicorn:action", "source_label": "Unicorn · approved decision", "department": dept,
                 "kind": f.get("rule") or "", "company": a["company"] or f.get("company") or "",
                 "location": a["location"] or "", "title": a["title"],
                 "detail": (f"KPI {a['metric']}: {a['baseline']} → target {a['target']}"
                            + (f", latest {a['latest']} ({a['latest_at']})" if a["latest"] is not None else "")) if a["metric"] else (d.get("rationale") or "")[:300],
                 "severity": sev, "value": d.get("impact"), "role": "", "role_label": a["owner"],
                 "owners": own, "owner_text": a["owner"], "status": st, "first_seen": (a["created_at"] or "")[:10],
                 "due": a["due"], "sla_due": a["due"], "closed_at": a["closed_at"], "closed_by": a["closed_by"],
                 "note": (a["notes"][-1]["text"] if a["notes"] else ""), "age": None, "reopened": 0,
                 "history": a["notes"][-6:], "link": "/unicorn#decisions", "manual": False, "evidence": {"reason": "Unicorn's findings keep their place as a code or a name, not said which: not opened from here yet."},
                 "kpi": {"metric": a["metric"], "unit": a["unit"], "baseline": a["baseline"], "target": a["target"],
                         "latest": a["latest"], "effect": a["effect"]}}
            items.append(_finish(x, today, s, U))
        for d in D.values():
            if d["status"] != "Proposed":
                continue
            f = F.get(d["finding_id"]) or {}
            sev = f.get("severity") if f.get("severity") in SEVERITIES else "medium"
            x = {"uid": f"unicorn:D{d['id']}", "origin": "unicorn", "tower": "Unicorn", "ref": d["id"],
                 "source": "unicorn:proposal", "source_label": "Unicorn · proposal waiting for approval",
                 "department": "Executive", "kind": f.get("rule") or "", "company": f.get("company") or "",
                 "location": f.get("location") or "", "title": d["title"], "detail": (d["rationale"] or "")[:400],
                 "severity": sev, "value": d["impact"], "role": "", "role_label": d["approver_role"] or "Executive",
                 "owners": [], "status": "Awaiting approval", "first_seen": (d["proposed_at"] or "")[:10],
                 "due": _due_from_sla(d["proposed_at"], "Executive", sev, s["sla"]) or "", "sla_due": None,
                 "closed_at": None, "closed_by": None, "note": "", "age": None, "reopened": 0, "history": [],
                 "link": "/unicorn#decisions", "manual": False, "evidence": {"reason": "Unicorn's findings keep their place as a code or a name, not said which: not opened from here yet."}}
            items.append(_finish(x, today, s, U))
        sources.update({"unicorn:action": "Unicorn · approved decision", "unicorn:proposal": "Unicorn · proposal waiting"})
    except Exception as exc:                                        # noqa: BLE001
        traceback.print_exc()
        errors.append(f"Unicorn: {str(exc)[:160]}")
    if scope and scope.get("companies", "*") != "*":
        comps = {c.upper() for c in scope["companies"]}
        items = [x for x in items if not x["company"] or x["company"].upper() in comps]
    for co, locs in ((scope or {}).get("locations") or {}).items():
        allowed = {str(v).upper() for v in locs}
        items = [x for x in items if x["company"].upper() != co.upper() or not x["location"] or x["location"].upper() in allowed]
    return {"items": items, "sources": sources, "errors": errors, "runs": sorted(runs, key=lambda r: r.get("at") or "", reverse=True),
            "settings": s, "today": today}


RANK = {"critical": 0, "high": 1, "medium": 2, "low": 3}


def stats(items, today=None):
    """The executive figures: totals, by department, by owner, on-time closing in the last 30 days."""
    today = today or date.today().isoformat()
    d30 = (date.fromisoformat(today) - timedelta(days=30)).isoformat()
    d7 = (date.fromisoformat(today) - timedelta(days=7)).isoformat()
    act = [x for x in items if x["active"]]
    closed30 = [x for x in items if x["status"] == "Closed" and str(x.get("closed_at") or "")[:10] >= d30]

    def block(xs, cl):
        timed = [x for x in cl if x["on_time"] is not None]
        ages = sorted((date.fromisoformat(str(x["closed_at"])[:10]) - date.fromisoformat(x["first_seen"])).days
                      for x in cl if x.get("closed_at") and x.get("first_seen"))
        return {"open": len(xs), "lines": sum(x.get("n") or 1 for x in xs), "overdue": sum(x["overdue"] for x in xs),
                "critical": sum(x["severity"] == "critical" for x in xs),
                "due_soon": sum(x["due_soon"] for x in xs), "escalated": sum(x["escalation"] > 0 for x in xs),
                "awaiting_approval": sum(x["status"] == "Awaiting approval" for x in xs),
                "no_owner": sum(1 for x in xs if not x["owners"] and x["status"] != "Awaiting approval"),
                "closed_7": sum(1 for x in cl if str(x.get("closed_at") or "")[:10] >= d7),
                "closed_30": len(cl),
                "on_time_pct": round(sum(1 for x in timed if x["on_time"]) / len(timed) * 100) if timed else None,
                "median_days_to_close": ages[len(ages) // 2] if ages else None,
                "oldest_days": max(((date.fromisoformat(today) - date.fromisoformat(x["first_seen"])).days
                                    for x in xs if x.get("first_seen")), default=None)}
    out = {"total": block(act, closed30), "departments": {}, "owners": []}
    for dept in DEPARTMENTS:
        out["departments"][dept] = block([x for x in act if x["department"] == dept],
                                         [x for x in closed30 if x["department"] == dept])
    owners = {}
    for x in items:
        keys = x["owners"] or (["(role) " + (x["role_label"] or "nobody")] if x["status"] != "Awaiting approval" else [])
        for o in keys:
            O = owners.setdefault(o, {"owner": o, "name": "", "open": 0, "overdue": 0, "critical": 0, "closed_30": 0,
                                      "on_time": 0, "timed": 0, "departments": set()})
            O["departments"].add(x["department"])
            if x["active"]:
                O["open"] += 1
                O["overdue"] += x["overdue"]
                O["critical"] += x["severity"] == "critical"
            elif x in closed30:
                O["closed_30"] += 1
                if x["on_time"] is not None:
                    O["timed"] += 1
                    O["on_time"] += bool(x["on_time"])
    U = users()
    for o in owners.values():
        o["name"] = (U.get(o["owner"]) or {}).get("name") or ""
        o["account"] = o["owner"] in U
        o["departments"] = sorted(o["departments"])
        o["on_time_pct"] = round(o["on_time"] / o["timed"] * 100) if o["timed"] else None
    out["owners"] = sorted((o for o in owners.values() if o["open"] or o["closed_30"]),
                           key=lambda o: (-o["overdue"], -o["open"], o["owner"]))
    return out


# ---------------------------------------------------------------- cases: the items of one control at one place for one owner
STATUS_ORDER = ("Open", "In progress", "Awaiting verification")


def _group_key(x):
    """The items that make one case: same control (register source), company, restaurant and owners. Only the open
    items of the towers' registers; Unicorn's actions and the items tracked by hand stay one by one."""
    if not x["active"] or x["origin"] not in TOWERS or x.get("manual") or x["status"] == "Awaiting approval":
        return None
    return (x["origin"], x["source"], x["company"].upper(), (x.get("location") or "").upper(),
            tuple(sorted(x["owners"])), "" if x["owners"] else x.get("role") or "")


def grouped(items, today=None, s=None, U=None):
    """Items of one control × place × owner as one case (2 lines or more): 4,000 lines become a few hundred cases.
    The case carries its lines; it is closed when every line is (the data closes each one)."""
    today = today or date.today().isoformat()
    buckets, out = {}, []
    for x in items:
        k = _group_key(x)
        if k is None:
            out.append(x)
        else:
            buckets.setdefault(k, []).append(x)
    s, U = s or settings(), U if U is not None else users()
    for k, xs in buckets.items():
        if len(xs) == 1:
            out.append(xs[0])
            continue
        xs = sort_items(xs)
        f = xs[0]
        label = f["source_label"].split(" · ", 1)[-1]
        counts = {}
        for x in xs:
            counts[x["status"]] = counts.get(x["status"], 0) + 1
        status = next((st for st in STATUS_ORDER if st in counts), f["status"])
        hist, seen = [], set()
        for h in sorted((h for x in xs for h in x.get("history") or []), key=lambda h: str(h.get("ts") or h.get("at") or "")):
            hk = (str(h.get("ts") or h.get("at") or "")[:16], h.get("by"), h.get("to"), h.get("note") or h.get("text"))
            if hk not in seen:
                seen.add(hk)
                hist.append(h)
        dues = [x["due"] for x in xs if x.get("due")]
        slas = [x["sla_due"] for x in xs if x.get("sla_due")]
        vals = [x["value"] for x in xs if isinstance(x.get("value"), (int, float))]
        where = f.get("location") or f["company"]
        g = {"uid": "grp:" + hashlib.sha1(json.dumps(k).encode()).hexdigest()[:14], "group": True, "origin": f["origin"],
             "tower": f["tower"], "ref": None, "source": f["source"], "source_label": f["source_label"],
             "group_label": label, "department": f["department"],
             "kind": f["kind"] if all(x["kind"] == f["kind"] for x in xs) else "",
             "company": f["company"], "location": f.get("location") or "",
             "title": f"{label}: {len(xs)} items at {where}",
             "detail": "; ".join(x["title"] for x in xs[:3]) + (f"; and {len(xs) - 3} more" if len(xs) > 3 else ""),
             "severity": min((x["severity"] for x in xs), key=lambda v: RANK.get(v, 9)),
             "value": sum(vals) if vals else None, "role": f.get("role") or "", "role_label": f.get("role_label") or "",
             "owners": list(f["owners"]), "owner_set_by_hand": any(x.get("owner_set_by_hand") for x in xs),
             "status": status, "status_counts": counts, "first_seen": min((x["first_seen"] for x in xs if x.get("first_seen")), default=""),
             "due": min(dues) if dues else "", "sla_due": min(slas) if slas else None, "closed_at": None, "closed_by": None,
             "note": next((x["note"] for x in xs if x.get("note")), ""),
             "age": max((x["age"] for x in xs if isinstance(x.get("age"), (int, float))), default=None),
             "reopened": sum(x.get("reopened") or 0 for x in xs), "history": hist[-12:], "link": f.get("link") or "",
             "manual": False, "n": len(xs), "members": [x["uid"] for x in xs], "lines": xs}
        out.append(_finish(g, today, s, U))
    return out


def lines_of(x):
    """The lines a case stands for (an item alone is its own line)."""
    return x["lines"] if x.get("group") else [x]


def sort_items(items):
    return sorted(items, key=lambda x: (not x["active"], -x["escalation"], not x["overdue"], RANK.get(x["severity"], 9),
                                        x.get("due") or "9999", -(abs(x["value"] or 0))))


# ---------------------------------------------------------------- Open source (design standard v1.4, 18 Dec 2026)
# Each item carries the evidence its register read from its own structured fields (exreg.evidence: section, place,
# dates). Here the person's permissions and access decide whether the link is offered: the section of the location
# dialog (Inventory, Finance, Sales, Purchasing) or the company screen, for the company, place and dates of the
# item, never today's filters. Only addresses inside pulse are built; the towers check the same again when read.
SECTION_LABEL = {"inv": "Inventory", "fin": "Finance", "sal": "Sales", "pur": "Purchasing", "view": "Finance"}
SECTION_TOWER = {"inv": "/finance/", "fin": "/finance/", "sal": "/finance/", "pur": "/purchasing/", "view": "/finance/"}
# (all of these, and one of these when any is listed)
SECTION_NEED = {"inv": (("finance.view", "finance.inventory.view"), ()),
                "fin": (("finance.view", "finance.s.overview.loc"), ()),
                "sal": (("finance.view",), ("finance.s.sales.main", "finance.s.sales.loc")),
                "pur": (("purchasing.view",), ()),
                "view": (("finance.view",), ())}
VIEW_LABEL = {"pl": "Financial statements", "treasury": "Cash flow & treasury", "gl": "G/L entries",
              "gaps": "Data quality & reconciliation", "ap": "Payables", "ar": "Receivables"}


def _holds(user, section, extra=""):
    P = set((user or {}).get("permissions") or [])
    need, one = SECTION_NEED[section]
    return all(p in P for p in need) and (not one or any(p in P for p in one)) and (not extra or extra in P)


def goto(x, user):
    """Where "Open source" takes this item, for this person: {state: ok | denied | none, ...}."""
    from urllib.parse import urlencode
    ev = x.get("evidence") or {}
    sec = ev.get("section") or ""
    base = {"field": ev.get("field") or "", "basis": ev.get("basis") or "", "from": ev.get("from") or "",
            "to": ev.get("to") or "", "doc": ev.get("doc") or ""}
    if not sec or sec not in SECTION_NEED:
        return dict(base, state="none", reason=ev.get("reason") or "No verified destination for this type of item yet.")
    label = SECTION_LABEL[sec] if sec != "view" else VIEW_LABEL.get(ev.get("view"), "Finance")
    if not _holds(user, sec, ev.get("view_perm") or ""):
        return dict(base, state="denied", section=sec, label=label, reason=f"Your role does not include {label}.")
    if not x.get("company"):
        return dict(base, state="none", section=sec, label=label, reason="The item names no company.")
    if sec == "view":
        q = urlencode({"company": x["company"], "mode": "range", "period": f"{ev['from']}..{ev['to']}"})
        return dict(base, state="ok", section=sec, label=label,
                    links=[{"loc": "", "href": f"{SECTION_TOWER[sec]}?{q}#{ev['view']}", "dialog": False}])
    links = []
    for loc in ev.get("locs") or []:
        if not _in_scope((user or {}).get("scope"), x["company"], loc):
            links.append({"loc": loc, "denied": "Outside your access."})
            continue
        q = {ev.get("key") or "bc": loc, "first": sec, "company": x["company"], "from": ev["from"], "to": ev["to"]}
        if ev.get("vs_from") and ev.get("vs_to"):
            q.update(vs_from=ev["vs_from"], vs_to=ev["vs_to"])
        links.append({"loc": loc, "href": f"{SECTION_TOWER[sec]}#loc={urlencode(q)}", "dialog": True})
    if not any(l.get("href") for l in links):
        return dict(base, state="denied", section=sec, label=label, links=links, reason="The location is outside your access.")
    return dict(base, state="ok", section=sec, label=label, links=links)


def with_goto(items, user):
    """Every item and line gets its Open source; a case of several lines gets one only when every line goes to the
    same section, place and dates (else each line keeps its own; no place is chosen for the case)."""
    for x in items:
        for l in lines_of(x):
            l["goto"] = goto(l, user)
        if x.get("group"):
            G = [l["goto"] for l in x["lines"]]
            sig = {(g.get("state"), g.get("section"), tuple(k.get("href") or "" for k in g.get("links") or [])) for g in G}
            if len(sig) == 1:
                x["goto"] = dict(G[0], doc="")              # one place and dates; the items are its lines
            else:
                ok = sum(1 for g in G if g.get("state") == "ok")
                x["goto"] = {"state": "lines", "reason": f"The lines go to different places or dates: {ok} of {len(G)} "
                                                         "open from their own row below."}
    return items


# ---------------------------------------------------------------- changing an item
def may_change(user, x, can):
    """The owner, a role that manages the Action Center, or the tower's own action right."""
    me = (user.get("email") or "").strip().lower()
    if me and me in x["owners"]:
        return True
    if can(user, "actioncenter.manage"):
        return True
    return can(user, {"finance": "finance.actions.manage", "purchasing": "purchasing.actions.manage",
                      "unicorn": "unicorn.decisions.approve"}[x["origin"]])


def find(uid, scope=None):
    """An item, or a case (grp:…) as the list shows it now."""
    items = collect(scope)["items"]
    if str(uid).startswith("grp:"):
        items = grouped(items)
    return next((x for x in items if x["uid"] == uid), None)


def update(uid, patch, user, can):
    """status (In progress, Awaiting verification, Dismissed, Open, Closed for items by hand), comment, owner
    (an email of a pulse account), due. Goes back to the register the item came from."""
    x = find(uid, user.get("scope"))
    if not x:
        raise ValueError("This item is not in the Action Center, or not in your access.")
    if x.get("group"):                                              # a case: the same change to each of its lines
        p = _check(x, patch, user, can)
        failed = _send(x["lines"], p, user)
        if len(failed) == len(x["lines"]):
            raise ValueError(failed[0]["error"])
    else:
        _apply(x, patch, user, can)
        failed = []
    if x["origin"] in TOWERS:
        with _lock:
            _cache.pop(x["origin"], None)
    y = find(uid, user.get("scope"))
    return dict(y, failed=failed) if y else {"uid": uid, "gone": True, "failed": failed}


def _check_owner(x, owner, U):
    """An item goes only to a pulse account whose access covers its company and restaurant (else they never see it)."""
    o = (owner or "").strip().lower()
    if o not in U:
        raise ValueError("Assign it to a pulse account with an email (Administration → Accounts).")
    if not _in_scope(U[o]["scope"], x["company"], x.get("location") or ""):
        raise ValueError(f"The access of {U[o]['name']} does not cover {x['company']}"
                         + (f" · {x['location']}" if x.get("location") else "") + ".")
    return o


def assign(uids, owner, due, comment, user, can, notify=False):
    """Hands items over to one pulse account (delegation of what has no owner by the SLA matrix): the owner is set
    by hand in the register, so the matrix no longer moves it. Returns {assigned, failed, emailed}."""
    uids = [str(u) for u in dict.fromkeys(uids or []) if u][:300]
    if not uids:
        raise ValueError("Choose the items to assign.")
    U = users()
    o = (owner or "").strip().lower()
    if o not in U:
        raise ValueError("Assign it to a pulse account with an email (Administration → Accounts).")
    if due:
        try:
            date.fromisoformat(str(due))
        except ValueError as exc:
            raise ValueError("The deadline as a date.") from exc
    items = collect(user.get("scope"))["items"]
    by_uid = {x["uid"]: x for x in items}
    if any(u.startswith("grp:") for u in uids):
        by_uid.update({g["uid"]: g for g in grouped(items) if g.get("group")})
    note = (comment or "").strip()[:500] or f"Assigned to {U[o]['name']}"
    patch = {"owner": o, "due": due or None, "comment": note}
    done, failed, touched, ready = [], [], set(), {}
    for uid in uids:
        x = by_uid.get(uid)
        try:
            if not x:
                raise ValueError("Not in the Action Center, or not in your access.")
            p = _check(x, patch, user, can, U)
            for line in lines_of(x):
                ready.setdefault(line["origin"], []).append((line, p))
        except (ValueError, PermissionError, RuntimeError) as exc:
            failed.append({"uid": uid, "title": (x or {}).get("title", uid), "error": str(exc)})
    for origin, pairs in ready.items():
        bad = {f["uid"] for f in _send([ln for ln, _ in pairs], pairs[0][1], user, U, failed)}
        done += [ln for ln, _ in pairs if ln["uid"] not in bad]
        touched.add(origin)
    with _lock:
        for t in touched:
            _cache.pop(t, None)
    emailed = False
    if notify and done:
        body, text = _digest_html(U[o]["name"], sort_items([dict(x, owners=[o]) for x in done]))
        actor = user.get("name") or user["username"]
        try:
            _send_mail([o], [], f"[pulse] {actor} assigned you {len(done)} item(s)", body, text)
            emailed = True
        except Exception as exc:                                    # noqa: BLE001
            failed.append({"uid": "", "title": "Email", "error": f"not sent: {str(exc)[:160]}"})
    store.audit("action center assign", user["username"], o, {"items": len(done), "failed": len(failed)})
    return {"assigned": len(done), "failed": failed, "emailed": emailed, "owner": U[o]["name"]}


def _check(x, patch, user, can, U=None):
    """May this person make this change to this item (or case)? The patch as it goes to the register."""
    if not may_change(user, x, can):
        raise PermissionError("Only its owner, a role that manages the Action Center or the tower's actions changes it.")
    if x["status"] == "Awaiting approval":
        raise ValueError("A proposal is approved or refused in Unicorn → Decisions & actions.")
    if patch.get("due") and not (can(user, "actioncenter.manage") or can(user, {"finance": "finance.actions.manage",
                                 "purchasing": "purchasing.actions.manage", "unicorn": "unicorn.decisions.approve"}[x["origin"]])):
        raise PermissionError("The deadline comes from the SLA; only a manager moves it.")
    if x["origin"] in TOWERS and patch.get("status") == "Dismissed" and not str(patch.get("comment") or "").strip():
        raise ValueError("Say why it is dismissed.")
    if patch.get("owner"):
        patch = dict(patch, owner=_check_owner(x, patch["owner"], U if U is not None else users()))
    return patch


def _send(xs, patch, user, U=None, failed=None):
    """The change to items of one origin, in their register (one call for a tower's lines). The lines it could not
    change: [{uid, title, error}] (added to `failed` when given)."""
    failed = failed if failed is not None else []
    if not xs:
        return failed
    origin = xs[0]["origin"]
    actor = f"{user.get('name') or user['username']} <{user.get('email') or user['username']}>"
    bad = []
    if origin in TOWERS:
        name, base = TOWERS[origin]
        body = {"actor": actor, "patch": {k: patch[k] for k in ("status", "comment", "owner", "due") if patch.get(k) not in (None, "")}}
        body.update({"ids": [x["ref"] for x in xs]} if len(xs) > 1 else {"id": xs[0]["ref"]})
        try:
            r = requests.post(base + "/internal/register/update", timeout=30 + len(xs) // 10, json=body,
                              headers={"X-Service-Token": config.SERVICE_TOKEN})
            j = r.json() if r.content else {}
        except (requests.RequestException, ValueError) as exc:
            raise RuntimeError(f"{name} could not be reached: {exc}") from exc
        if not r.ok:
            if len(xs) == 1:
                raise ValueError(j.get("error") or f"{name} answered {r.status_code}.")
            bad = [{"id": x["ref"], "error": j.get("error") or f"{name} answered {r.status_code}."} for x in xs]
        else:
            bad = j.get("failed") or []
            if len(xs) == 1 and bad:
                raise ValueError(bad[0].get("error") or "Not changed.")
    else:
        st = {"Closed": "Done", "Dismissed": "Cancelled"}.get(patch.get("status"), patch.get("status"))
        if st and st not in ureg.ACTION_STATUSES:
            raise ValueError("An action is Open, In progress, Done or Cancelled.")
        U = U if U is not None else users()
        owner = patch.get("owner")
        if owner and owner.lower() in U:
            owner = U[owner.lower()]["name"] + " <" + owner.lower() + ">"
        for x in xs:
            try:
                ureg.update_action(x["ref"], actor, st or None, patch.get("comment"), owner or None, patch.get("due") or None)
            except (ValueError, KeyError) as exc:
                if len(xs) == 1:
                    raise ValueError(str(exc)) from exc
                bad.append({"id": x["ref"], "error": str(exc)})
    by_ref = {str(x["ref"]): x for x in xs}
    for b in bad:
        x = by_ref.get(str(b.get("id"))) or {}
        failed.append({"uid": x.get("uid", ""), "title": x.get("title", str(b.get("id"))), "error": b.get("error") or "Not changed."})
    store.audit("action center", user["username"], xs[0]["uid"] if len(xs) == 1 else f"{origin}: {len(xs)} lines",
                {k: patch.get(k) for k in ("status", "owner", "due") if patch.get(k)})
    return failed


def _apply(x, patch, user, can, U=None):
    _send([x], _check(x, patch, user, can, U), user, U)


def notify_action(aid, user):
    """An email to the owner of a Unicorn action now (a finding delegated to them): True, or the reason it was not sent."""
    x = next((i for i in collect()["items"] if i["uid"] == f"unicorn:A{aid}"), None)
    if not x or not x["owners"]:
        return "the owner has no pulse account with an email"
    U = users()
    body, text = _digest_html((U.get(x["owners"][0]) or {}).get("name") or x["owners"][0], [x])
    try:
        _send_mail(x["owners"], [], f"[pulse] {user.get('name') or user['username']} delegated to you: {x['title']}"[:180], body, text)
        return True
    except Exception as exc:                                        # noqa: BLE001
        return f"not sent: {str(exc)[:160]}"


# ---------------------------------------------------------------- one item out: Excel, PDF or email
def _cell(v):
    """A value of the item's card as text (left-aligned like the others): numbers with thousands."""
    if v is None:
        return ""
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return f"{v:,.0f}" if float(v).is_integer() or abs(v) >= 100 else f"{v:,.2f}"
    return str(v)


def item_table(x, user):
    """One item as a workbook (Purchasing builds the file, as every export of pulse): its card and its history."""
    sev = {"critical": "Critical", "high": "High", "medium": "Medium", "low": "Low"}.get(x["severity"], x["severity"])
    owners = ", ".join(a["name"] for a in x.get("owner_accounts") or []) or ", ".join(x["owners"]) or "nobody yet"
    rows = [["Item", x["title"]], ["What", x.get("detail") or ""], ["From", f"{x['tower']} · {x['source_label']}"],
            ["Company", x["company"]], ["Restaurant / location", x.get("location") or ""], ["Department", x["department"]],
            ["Severity", sev], ["Status", x["status"]], ["Owner", owners], ["Role", x.get("role_label") or ""],
            ["Deadline", x.get("due") or ""], ["SLA deadline", x.get("sla_due") or ""],
            ["Days late", x.get("days_overdue") or 0 if x.get("overdue") else 0], ["Escalation", f"L{x['escalation']}" if x.get("escalation") else ""],
            ["Value", x.get("value") if x.get("value") is not None else ""], ["Found", x.get("first_seen") or ""],
            ["Closed", str(x.get("closed_at") or "")[:16]], ["Latest note", x.get("note") or ""]]
    if x.get("group"):
        rows[0][0] = "Case"
        rows += [["Lines", x["n"]], ["By status", ", ".join(f"{k} {v}" for k, v in x["status_counts"].items())]]
    k = x.get("kpi") or {}
    if k.get("metric"):
        rows += [["KPI", k["metric"]], ["Baseline", k.get("baseline")], ["Latest", k.get("latest")], ["Effect", k.get("effect")],
                 ["Target", k.get("target")]]
    hist = [[str(h.get("ts") or h.get("at") or "")[:16].replace("T", " "), h.get("by") or "", h.get("to") or "",
             h.get("note") or h.get("text") or ""] for h in x.get("history") or []]
    who = user.get("name") or user.get("username") or ""
    sheets = [{"title": "Case" if x.get("group") else "Item", "header": ["Field", "Value"], "rows": [[a, _cell(b)] for a, b in rows],
               "formats": ["text", "text"], "widths": [24, 90]}]
    if x.get("group"):
        sheets.append({"title": "Lines", "header": ["Item", "What", "Severity", "Status", "Deadline", "Days late", "Value", "Found", "Latest note", "Code"],
                       "rows": [[ln["title"], ln.get("detail") or "", ln["severity"], ln["status"], ln.get("due") or "",
                                 ln.get("days_overdue") or 0, ln.get("value") if ln.get("value") is not None else "",
                                 ln.get("first_seen") or "", ln.get("note") or "", ln["uid"]] for ln in x["lines"]],
                       "formats": ["text", "text", "text", "text", "text", "int", "num", "text", "text", "text"],
                       "widths": [40, 60, 10, 18, 12, 9, 14, 12, 40, 16]})
    sheets.append({"title": "History", "header": ["When", "By", "Status", "Note"], "rows": hist or [["", "", "", "No history yet"]],
                   "formats": ["text", "text", "text", "text"], "widths": [18, 30, 18, 80]})
    return {"name": f"Action {x['company']} {x.get('location') or ''} {x['title']}"[:110].strip(),
            "sheets": sheets,
            "notes": [f"Executive Action Center · {x['title']}", f"Exported by {who} on {date.today().isoformat()}.",
                      "Read from pulse's registers (Finance, Purchasing, Unicorn); nothing was changed in any system."]}


def _visible(uid, user):
    x = find(uid, user.get("scope"))
    if not x:
        raise ValueError("This item is not in the Action Center, or not in your access.")
    return x


def build_file(table, fmt, user, what):
    """(file name, content type, bytes): a workbook (or its PDF) built by Purchasing, as every export of pulse."""
    try:
        r = requests.post(PURCHASING_URL + "/internal/export/table", timeout=60, headers={"X-Service-Token": config.SERVICE_TOKEN},
                          json={"table": table, "format": "pdf" if fmt == "pdf" else "xlsx", "actor": user.get("username") or ""})
    except requests.RequestException as exc:
        raise RuntimeError(f"Purchasing could not be reached to build the file: {exc}") from exc
    if not r.ok:
        raise ValueError((r.json() if r.content else {}).get("error") or f"Purchasing answered {r.status_code}.")
    import re as _re
    m = _re.search(r'filename="([^"]+)"', r.headers.get("Content-Disposition", ""))
    store.audit(what + " export", user["username"], table.get("name", "")[:120], {"format": fmt})
    return (m.group(1) if m else "export." + ("pdf" if fmt == "pdf" else "xlsx")), r.headers.get("Content-Type"), r.content


def send_file(table, fmt, to, note, copy_me, user, *, source, title, detail, rows, where, what, need=None):
    """The same file by email with a note of the sender (Purchasing sends it, the file attached): {to, cc, file}.
    Only to active Pulse accounts whose access includes `need` (the item's company and location), or the sender's
    whole access when none is given: a file is never sent outside, or to someone who may not see it (audit R08)."""
    import re as _re2
    import auth                                       # here: auth is not needed to read the Action Center
    emails = [x for x in _re2.split(r"[,;\s]+", ", ".join(map(str, to)) if isinstance(to, list) else str(to or "")) if x]
    auth.check_recipients(emails, {"scope": need} if need else user)
    me = (user.get("email") or "").strip().lower()
    who = user.get("name") or user.get("username") or ""
    e = html.escape
    note = str(note or "").strip()[:2000]
    navy, ink, muted = "#08303f", "#0e2733", "#5c7482"
    body = f"""<!doctype html><html><head><meta charset="utf-8"></head><body style="margin:0;background:#ecebeb;font-family:Figtree,Segoe UI,Arial,sans-serif;color:{ink}">
<table role="presentation" width="100%" cellspacing="0" cellpadding="0" style="background:#ecebeb"><tr><td align="center" style="padding:24px 12px">
<table role="presentation" width="100%" cellspacing="0" cellpadding="0" style="max-width:640px">
<tr><td style="background:{navy};color:#fff;padding:16px 22px;border-radius:12px 12px 0 0"><div style="font-size:12px;opacity:.75">pulse · {e(source)}</div>
<div style="font-size:18px;font-weight:700;margin-top:4px">{e(title)}</div></td></tr>
<tr><td style="background:#fff;padding:18px 22px;border-radius:0 0 12px 12px">
<p style="margin:0 0 10px;font-size:14px">{e(who)} sent you this{(' from ' + e(me)) if me else ''}; the {('PDF' if fmt == 'pdf' else 'Excel file')} is attached.</p>
{f"<div style='white-space:pre-wrap;background:#f6f8f9;border-left:3px solid #0c475e;padding:10px 14px;margin:0 0 14px;font-size:14px'>{e(note)}</div>" if note else ""}
<p style="margin:0 0 10px;font-size:13px;color:{ink}">{e(detail or '')}</p>
<table role="presentation" cellspacing="0" cellpadding="0" style="font-size:13px">{''.join(f"<tr><td style='padding:3px 14px 3px 0;color:{muted}'>{e(a)}</td><td style='padding:3px 0'>{e(str(b))}</td></tr>" for a, b in rows)}</table>
<p style="margin:16px 0 0;font-size:12px;color:{muted}">Open it in pulse: {e(where)}. Nothing was changed in any system by this email.</p>
</td></tr></table></td></tr></table></body></html>"""
    text = f"{who} sent you this: {title}\n{detail or ''}\n" + "\n".join(f"{a}: {b}" for a, b in rows) + (f"\n\n{note}" if note else "")
    try:
        r = requests.post(PURCHASING_URL + "/internal/export/email", timeout=90, headers={"X-Service-Token": config.SERVICE_TOKEN},
                          json={"table": table, "format": "pdf" if fmt == "pdf" else "xlsx",
                                "to": ", ".join(map(str, to)) if isinstance(to, list) else str(to or ""),
                                "cc": me if copy_me and me else "", "subject": f"[pulse] {title}"[:180],
                                "html": body, "text": text, "reply_to": me, "actor": user.get("username") or ""})
        j = r.json() if r.content else {}
    except (requests.RequestException, ValueError) as exc:
        raise RuntimeError(f"Purchasing could not be reached to send it: {exc}") from exc
    if not r.ok:
        raise ValueError(j.get("error") or f"Purchasing answered {r.status_code}.")
    store.audit(what + " email", user["username"], table.get("name", "")[:120], j.get("sent") or {})
    return j.get("sent") or {}


def export_item(uid, fmt, user):
    """(file name, content type, bytes) of one item as Excel or PDF."""
    return build_file(item_table(_visible(uid, user), user), fmt, user, "action center")


def send_item(uid, to, fmt, note, copy_me, user):
    """One item by email, the file attached (Excel or PDF), with a note of the sender: {to, cc, file}."""
    x = _visible(uid, user)
    rows = [("Company", x["company"] + (" · " + x["location"] if x.get("location") else "")), ("From", f"{x['tower']} · {x['source_label']}"),
            ("Status", x["status"]), ("Owner", ", ".join(a["name"] for a in x.get("owner_accounts") or []) or ", ".join(x["owners"]) or "nobody yet"),
            ("Deadline", (x.get("due") or "–") + (f" · {x['days_overdue']} days late" if x.get("overdue") else ""))]
    need = {"companies": [x["company"]], "locations": {x["company"]: [x["location"]]} if x.get("location") else {}}
    return send_file(item_table(x, user), fmt, to, note, copy_me, user, source="Executive Action Center", title=x["title"],
                     detail=x.get("detail"), rows=rows, where="Executive Action Center", what="action center", need=need)


def apply_sla(actor):
    out = {}
    for key, (name, base) in TOWERS.items():
        try:
            r = requests.post(base + "/internal/register/apply-sla", timeout=60, json={"actor": actor},
                              headers={"X-Service-Token": config.SERVICE_TOKEN})
            out[name] = (r.json() or {}).get("changed") if r.ok else f"answered {r.status_code}"
        except (requests.RequestException, ValueError) as exc:
            out[name] = f"not reached: {str(exc)[:80]}"
    forget()
    store.audit("action center apply sla", actor, "", out)
    return out


# ---------------------------------------------------------------- the responsibility matrix
def matrix():
    """The roles by department, the people in each role by company and location (with their pulse account), and
    which role owns which type of item in each register."""
    d = _directory()
    U = users()
    roles = [{"key": r["key"], "label": r["label"], "department": DEPARTMENT_OF_ROLE.get(r["key"], "Executive")}
             for r in d.get("roles") or []]
    people = []
    for co, row in (d.get("people") or {}).items():
        for role, text in (row or {}).items():
            for e in _emails(text):
                people.append({"company": co, "location": "", "role": role, "email": e,
                               "account": U.get(e, {}).get("name") or "", "username": U.get(e, {}).get("username") or ""})
    for co, locs in (d.get("locations") or {}).items():
        for loc, row in (locs or {}).items():
            for role, text in (row or {}).items():
                for e in _emails(text):
                    people.append({"company": co, "location": loc, "role": role, "email": e,
                                   "account": U.get(e, {}).get("name") or "", "username": U.get(e, {}).get("username") or ""})
    A = admin_roles()
    admin_dept = {r["name"]: r["ac_department"] for r in A}
    rules_set = settings()["owner_rules"]
    owner_rules = []
    for key in TOWERS:
        t = _tower(key) or {}
        name = TOWERS[key][0]
        labels = dict(t.get("roles") or {})
        counts = {}
        for x in t.get("items") or []:
            if x["status"] in ACTIVE:
                counts[(x["source"], x.get("kind") or "")] = counts.get((x["source"], x.get("kind") or ""), 0) + 1
        for rr in t.get("owner_rules") or []:
            k = f"{name}|{rr['source']}|{rr['kind']}"
            cur = rules_set.get(k) or ""
            role = cur[6:] if cur.startswith("admin:") else cur[4:] if cur.startswith("dir:") else rr["role"]
            label = cur[6:] if cur.startswith("admin:") else labels.get(role, role)
            n = sum(v for (s_, k_), v in counts.items() if s_ == rr["source"] and (rr["kind"] == "*" or k_ == rr["kind"]))
            owner_rules.append({"tower": name, "source": rr["source"], "kind": rr["kind"],
                                "source_label": (t.get("sources") or {}).get(rr["source"], rr["source"]),
                                "default_role": rr["role"], "default_label": labels.get(rr["role"], rr["role"]),
                                "owner": cur, "owner_label": label, "set": bool(cur),
                                "department": department_of(cur or rr["role"], "Finance", admin_dept), "items": n})
    return {"roles": roles, "people": sorted(people, key=lambda p: (p["company"] != "*", p["company"], p["location"], p["role"])),
            "admin_roles": [{k: r[k] for k in ("name", "department", "ac_department", "default_department")}
                            | {"people": [{"name": p["name"], "email": p["email"], "access": _scope_text(p["scope"])} for p in r["people"]]}
                            for r in A],
            "owner_rules": owner_rules,
            "accounts": [{"email": e, "name": u["name"], "username": u["username"], "role": u["role"]} for e, u in sorted(U.items(), key=lambda kv: kv[1]["name"])],
            "updated_at": d.get("updated_at"), "updated_by": d.get("updated_by")}


def _scope_text(scope):
    comps = (scope or {}).get("companies", "*")
    if comps == "*":
        return "every company"
    locs = (scope or {}).get("locations") or {}
    return "; ".join(f"{c}" + (f" ({', '.join(locs[c])})" if c in locs else "") for c in comps)


def save_people(company, location, role, emails, actor):
    """Puts these emails in a role of a company (or of one of its locations) in the shared directory."""
    d = _directory()
    if not d:
        raise RuntimeError("The directory in Purchasing could not be read.")
    if role not in {r["key"] for r in d.get("roles") or []}:
        raise ValueError("Unknown role.")
    emails = [e for e in dict.fromkeys(e.strip().lower() for e in emails if "@" in e)]
    patch = {"people": json.loads(json.dumps(d.get("people") or {})), "locations": json.loads(json.dumps(d.get("locations") or {})),
             "routing": d.get("routing") or {}}
    if location:
        patch["locations"].setdefault(company, {}).setdefault(location, {})[role] = ", ".join(emails)
    else:
        patch["people"].setdefault(company, {})[role] = ", ".join(emails)
    try:
        r = requests.post(PURCHASING_URL + "/internal/recipients", timeout=20, json={"data": patch, "actor": actor},
                          headers={"X-Service-Token": config.SERVICE_TOKEN})
        j = r.json() if r.content else {}
    except (requests.RequestException, ValueError) as exc:
        raise RuntimeError(f"Purchasing could not be reached: {exc}") from exc
    if not r.ok:
        raise ValueError(j.get("error") or f"Purchasing answered {r.status_code}.")
    with _lock:
        _cache.pop("directory", None)
    store.audit("action center matrix", actor, f"{company}/{location or '*'}/{role}", {"emails": emails})
    return matrix()


# ---------------------------------------------------------------- the combined daily email
def _send_mail(to, cc, subject, body, text):
    r = requests.post(PURCHASING_URL + "/internal/mail", timeout=90,
                      headers={"X-Service-Token": config.SERVICE_TOKEN},
                      json={"to": to, "cc": cc, "subject": subject, "html": body, "text": text,
                            "source": "Executive Action Center", "attachments": [], "reply_to": ""})
    j = r.json() if r.content else {}
    if not r.ok:
        raise RuntimeError(j.get("error") or f"Purchasing answered {r.status_code}.")


def _digest_html(owner_name, items):
    e = html.escape
    navy, ink, muted, line, red, amber = "#08303f", "#0e2733", "#5c7482", "#d9dcdd", "#c0392b", "#b26a00"
    td = f"padding:6px 8px;border-bottom:1px solid #f0f1f2;font-size:12px;color:{ink};vertical-align:top"
    groups = [("Past the deadline", [x for x in items if x["overdue"]]), ("Due soon", [x for x in items if x["due_soon"]]),
              ("Open", [x for x in items if not x["overdue"] and not x["due_soon"]])]
    parts = []
    for name, xs in groups:
        if not xs:
            continue
        rows = "".join(
            f"<tr><td style='{td};white-space:nowrap;color:{red if x['overdue'] else amber if x['severity'] == 'critical' else muted}'>"
            f"{e(x['severity'].title())}{' · ' + str(x['days_overdue']) + ' d late' if x['overdue'] else ''}</td>"
            f"<td style='{td}'>{e(x['department'])}<div style='color:{muted}'>{e(x['source_label'])}</div></td>"
            f"<td style='{td}'>{e(x['company'])}{' · ' + e(x['location']) if x['location'] else ''}</td>"
            f"<td style='{td}'><b>{e(x['title'])}</b><div style='color:{muted}'>{e((x['detail'] or '')[:240])}</div></td>"
            f"<td style='{td};white-space:nowrap'>{e(x['status'])}</td><td style='{td};white-space:nowrap'>{e(x['due'] or '')}</td></tr>"
            for x in xs[:80])
        parts.append(f"<h3 style='font-size:14px;color:{ink};margin:18px 0 6px'>{e(name)} ({len(xs)})</h3>"
                     f"<table role='presentation' cellspacing='0' cellpadding='0' style='width:100%;border-collapse:collapse;border:1px solid {line}'>{rows}</table>")
    over = sum(x["overdue"] for x in items)
    link = (f"<p style='margin:18px 0 0'><a href='{e(PUBLIC_URL)}/actions#mine' style='background:#0c475e;color:#fff;"
            "text-decoration:none;padding:10px 18px;border-radius:8px;font-size:13px;font-weight:600'>Open my items</a></p>") if PUBLIC_URL else ""
    body = f"""<!doctype html><html><head><meta charset="utf-8"></head><body style="margin:0;background:#ecebeb;font-family:Figtree,Segoe UI,Arial,sans-serif">
<table role="presentation" width="100%" cellspacing="0" cellpadding="0"><tr><td align="center" style="padding:24px 12px">
<table role="presentation" width="100%" cellspacing="0" cellpadding="0" style="max-width:920px">
<tr><td style="background:{navy};color:#fff;padding:18px 22px;border-radius:12px 12px 0 0">
<div style="font-size:11px;letter-spacing:.12em;color:#a0d8ea">REVO HOSPITALITY GROUP · PULSE · EXECUTIVE ACTION CENTER</div>
<div style="font-size:20px;font-weight:700;margin-top:4px">{e(owner_name)}, your open items</div>
<div style="font-size:12px;color:#cfe3ea;margin-top:4px">{len(items)} open · {over} past the deadline · {date.today():%d %b %Y}</div></td></tr>
<tr><td style="background:#fff;padding:20px 22px;border-radius:0 0 12px 12px">
<p style="font-size:13px;color:{ink};margin:0">Every item comes from a control of pulse (Finance, Purchasing) or from a decision approved in Unicorn. Deadlines follow the SLA of your department; an item past its deadline goes to the head of the department and then to the executives.</p>
{''.join(parts)}{link}
<p style="color:{muted};font-size:11px;margin:22px 0 0;border-top:1px solid {line};padding-top:12px">Sent by pulse to the owners of open items (the responsibility matrix: Settings → Email recipients by company). Nothing was changed in Business Central or any other system.</p>
</td></tr></table></td></tr></table></body></html>"""
    text = f"Your open items: {len(items)}, {over} past the deadline.\n" + "\n".join(
        f"- [{'LATE ' + str(x['days_overdue']) + 'd' if x['overdue'] else x['status']}] {x['department']} · {x['company']} {x['location']}: {x['title']} (due {x['due']})"
        for x in items[:200])
    return body, text


def send_digests(actor="scheduler", test_to=None):
    """One email per owner of open items (every register and Unicorn); escalations in Cc: the head of the
    department after level1_days late, the executives after level2_days. test_to: one owner's email to these."""
    data = collect()
    s, U = data["settings"], users()
    esc = s["escalation"]
    by = {}
    for x in data["items"]:
        if not x["active"] or x["status"] == "Awaiting approval":
            continue
        for o in x["owners"]:
            by.setdefault(o, []).append(x)
    if test_to:
        if not by:
            raise ValueError("No open item has an owner yet: fill the responsibility matrix.")
        pick = next(iter(sorted(by, key=lambda o: -len(by[o]))))
        by = {pick: by[pick]}
    sent = []
    for who, xs in sorted(by.items()):
        xs = sort_items(xs)
        cc = []
        for x in xs:
            if x["escalation"] >= 1:
                cc += role_people(esc["heads"].get(x["department"], "coo"), x["company"])
            if x["escalation"] >= 2:
                for r in esc["executives"]:
                    cc += role_people(r, x["company"])
        cc = [c for c in dict.fromkeys(cc) if c != who]
        name = (U.get(who) or {}).get("name") or who
        body, text = _digest_html(name, xs)
        over = sum(x["overdue"] for x in xs)
        subject = f"[pulse] Your items: {len(xs)} open, {over} past the deadline"
        try:
            if test_to:
                _send_mail(test_to, [], "[TEST] " + subject + f" ({who})", body, text)
            else:
                _send_mail([who], cc, subject, body, text)
            sent.append({"owner": who, "items": len(xs), "overdue": over, "cc": [] if test_to else cc, "status": "sent"})
        except Exception as exc:                                    # noqa: BLE001
            sent.append({"owner": who, "items": len(xs), "status": "failed", "detail": str(exc)[:200]})
    with _lock:
        d = _read()
        d["last_digest"] = {"at": store.now(), "by": actor, "test": bool(test_to), "sent": sent[:200]}
        _write(d)
    store.audit("action center email" + (" (test)" if test_to else ""), actor, "", {"sent": len(sent)})
    return sent


_state = {"done": None}


def loop():
    time.sleep(int(config.get("ACTIONCENTER_START_DELAY", "240")))
    while True:
        try:
            s = settings()
            if s["digest"]["enabled"]:
                now = datetime.now()
                hh, mm = (int(v) for v in s["digest"]["time"].split(":"))
                start = now.replace(hour=hh, minute=mm, second=0, microsecond=0)
                today = now.date().isoformat()
                last = (s.get("last_digest") or {})
                # digest_day is written before the send and only here: a test sent later the same day replaces
                # last_digest, and a restart after it sent the day's emails again
                done_today = _read().get("digest_day") == today or \
                    ((last.get("at") or "")[:10] == today and not last.get("test"))
                if start <= now <= start + timedelta(hours=6) and not done_today and _state["done"] != now.date():
                    _state["done"] = now.date()
                    with _lock:
                        d = _read()
                        d["digest_day"] = today
                        _write(d)
                    send_digests()
        except Exception:                                           # noqa: BLE001
            traceback.print_exc()
        time.sleep(60)


def start():
    threading.Thread(target=loop, daemon=True, name="action-center").start()
