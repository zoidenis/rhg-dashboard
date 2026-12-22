"""B2B customers (NIPT): what each business customer with an Albanian NIPT buys, from Simphony's receipts.

Phase 1 (22 Dec 2026): the read, the parse and the store, with a sample for the administrator. The screen follows
once the parser has been checked on real receipts (Settings → B2B customers → Read a sample).

Source, only read: Simphony's BI API getPOSJournalLogDetails, by location and business date.
  1. searchCriteria "where contains(revenueCenters.logDetails.journalTxt,'NUIS')": the checks printed with a NUIS;
  2. every journal entry of those checks (types 128/129), asked by guest check id; where the API refuses that
     criterion, the entries that carry NIVF, EIC or NSLF are asked for instead (FETCH_MODES), so the parts that hold
     them are found either way;
  3. the parts of one print (same check, same transLcl) are joined in their order: Simphony cuts an entry at about
     1,600 characters and the NIVF and EIC often sit in the last part;
  4. parsed: buyer name, NUIS, NIVF, NSLF, invoice number, EIC, total, tender (tmedNum 9050 Account, 9051 Banknote
     with buyer, 9052 Card with buyer; the check's tenders kept by Simphony ↔ Billy are used first);
  5. only the last print of a check is kept (a check reopened and billed again is one receipt).

Stored in data/b2b.db: receipts (unique location + business date + guest check id), clients (the normalized NIPT,
its most frequent name, the first day seen) and the days read (when, and whether the read worked), so the screen
never shows a day that was not read as current. No employee is kept: the lines of a receipt that name the waiter or
operator are not stored, and are hidden in the sample too.
"""
import json
import re
import sqlite3
import threading
import time
import traceback
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta

import billy
import locintel
import simphony
import store

DB_PATH = store.DATA_DIR / "b2b.db"
CFG_PATH = store.DATA_DIR / "b2b.json"
PARSER_VERSION = 1             # a day read by an older parser is read again
DEFAULTS = {"enabled": False, "from": "2026-01-01", "read_time": "06:30", "per_run": 1500}
TYPES = {128, 129}
TENDERS = {"9050": "account", "9051": "cash", "9052": "card"}
TENDER_WORDS = (("account", "account"), ("banknote_with_buyer", "cash"), ("card_with_buyer", "card"))
INTERCOMPANY = {"L91520027A"}  # RHG: intercompany, out of the KPIs
NUIS_RE = re.compile(r"^[A-Z]\d{8}[A-Z]$")
UUID = r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}"
EMPLOYEE_LINE = re.compile(r"kamarier|banakier|operator|punonj|server|cashier|kasier|empl|waiter|shites|shitës",
                           re.I)
FETCH_MODES = ("ids", "keywords")
_lock = threading.Lock()
_conn = None
_job = {"state": "idle", "at": 0, "done": 0, "total": 0, "errors": []}


# ---------------------------------------------------------------- settings
def settings():
    try:
        s = json.loads(CFG_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        s = {}
    return {**DEFAULTS, **{k: s[k] for k in DEFAULTS if k in s}}


def save(patch, actor=""):
    s = settings()
    if "enabled" in patch:
        s["enabled"] = bool(patch["enabled"])
    if patch.get("from"):
        date.fromisoformat(str(patch["from"])[:10])
        s["from"] = str(patch["from"])[:10]
    if patch.get("read_time"):
        if not re.match(r"^([01]\d|2[0-3]):[0-5]\d$", str(patch["read_time"])):
            raise ValueError("The read time is HH:MM.")
        s["read_time"] = str(patch["read_time"])
    CFG_PATH.write_text(json.dumps(s, indent=1), encoding="utf-8")
    store.audit("b2b settings", "settings", actor, {}, s, "")
    return s


# ---------------------------------------------------------------- the file
def _db():
    global _conn
    if _conn is None:
        DB_PATH.parent.mkdir(exist_ok=True)
        _conn = sqlite3.connect(DB_PATH, check_same_thread=False)
        _conn.execute("PRAGMA journal_mode=WAL")
        _conn.executescript("""
            CREATE TABLE IF NOT EXISTS b2b_receipts (
                loc_ref TEXT, bus_dt TEXT, check_id TEXT, company TEXT, chk_num TEXT, rvc TEXT, trans_lcl TEXT,
                buyer TEXT, nuis TEXT, nuis_ok INTEGER, nivf TEXT, nslf TEXT, inv_no TEXT, eic TEXT, total REAL,
                tender TEXT, fiscal TEXT, prints INTEGER, parser INTEGER, at REAL,
                PRIMARY KEY (loc_ref, bus_dt, check_id));
            CREATE INDEX IF NOT EXISTS b2b_r_day ON b2b_receipts (bus_dt);
            CREATE INDEX IF NOT EXISTS b2b_r_nuis ON b2b_receipts (nuis);
            CREATE TABLE IF NOT EXISTS b2b_clients (
                nuis TEXT PRIMARY KEY, name TEXT, names INTEGER, first_seen TEXT, last_seen TEXT, receipts INTEGER);
            CREATE TABLE IF NOT EXISTS b2b_days (
                loc_ref TEXT, bus_dt TEXT, ok INTEGER, error TEXT, receipts INTEGER, mode TEXT, parser INTEGER, at REAL,
                PRIMARY KEY (loc_ref, bus_dt));
        """)
    return _conn


# ---------------------------------------------------------------- reading the journal
def _entries(j):
    """Every journal entry of an answer, with its revenue centre, whatever the nesting: any object that carries a
    journalTxt (the answer of 20 Dec 2026 at Le District was empty, so the shape is not taken for granted)."""
    out = []

    def walk(x, rvc):
        if isinstance(x, dict):
            rvc = x.get("rvcNum", rvc)
            if "journalTxt" in x:
                out.append(dict(x, rvcNum=x.get("rvcNum", rvc)))
                return
            for v in x.values():
                walk(v, rvc)
        elif isinstance(x, list):
            for v in x:
                walk(v, rvc)
    walk(j or {}, None)
    return out


def _search(ref, day, criteria):
    return _entries(simphony.call("getPOSJournalLogDetails", {"locRef": ref, "busDt": day, "searchCriteria": criteria}))


def _type(e):
    try:
        return int(e.get("type") or e.get("logType") or e.get("typ") or 0)
    except (TypeError, ValueError):
        return 0


def read_day(ref, day):
    """(entries of the checks printed with a NUIS, the fetch mode used). Raises simphony.SimphonyError."""
    hits = _search(ref, day, "where contains(revenueCenters.logDetails.journalTxt,'NUIS')")
    ids = sorted({str(e.get("guestCheckId")) for e in hits if e.get("guestCheckId") not in (None, "")})
    if not ids:
        return [], "none"
    entries, mode = [], "ids"
    try:
        for i in range(0, len(ids), 40):
            part = ",".join(ids[i:i + 40])
            entries += _search(ref, day, f"where revenueCenters.logDetails.guestCheckId in ({part})")
        if not entries:
            raise simphony.SimphonyError("empty")
    except simphony.SimphonyError:
        mode, entries = "keywords", list(hits)
        for word in ("NIVF", "EIC", "NSLF", "TOTAL"):
            entries += _search(ref, day, f"where contains(revenueCenters.logDetails.journalTxt,'{word}')")
    want = set(ids)
    seen, out = set(), []
    for e in entries:
        if str(e.get("guestCheckId")) not in want or (_type(e) and _type(e) not in TYPES):
            continue
        k = (str(e.get("guestCheckId")), e.get("transLcl") or e.get("transUTC"), e.get("seqNum"), e.get("journalTxt"))
        if k not in seen:
            seen.add(k)
            out.append(e)
    return out, mode


def prints(entries):
    """{check id: [(transLcl, joined text, entry)]}: the parts of one print joined in order, the prints by time."""
    by = defaultdict(list)
    for n, e in enumerate(entries):
        by[(str(e.get("guestCheckId")), str(e.get("transLcl") or e.get("transUTC") or ""))].append((n, e))
    out = defaultdict(list)
    for (cid, t), parts in by.items():
        parts.sort(key=lambda x: (_num(x[1].get("seqNum") or x[1].get("lineNum")), x[0]))
        out[cid].append((t, "".join(str(p.get("journalTxt") or "") for _, p in parts), parts[-1][1], len(parts)))
    for cid in out:
        out[cid].sort(key=lambda x: x[0])
    return out


def _num(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return 0.0


# ---------------------------------------------------------------- parsing a receipt
def _amount(s):
    s = s.strip().replace(" ", "")
    if re.search(r",\d{2}$", s):                    # 1.234,50
        s = s.replace(".", "").replace(",", ".")
    else:                                           # 1,234.50
        s = s.replace(",", "")
    try:
        return float(s)
    except ValueError:
        return None


def _after(label, text, pattern):
    m = re.search(r"(?:" + label + r")\W{0,6}(" + pattern + r")", text, re.I)
    return m.group(1) if m else ""


def parse(text, own_nuis=()):
    """The fields of one printed receipt. Tolerant: a field not found is empty, never guessed."""
    t = text.replace("\r", "\n")
    own = {x.upper() for x in own_nuis}
    lines = [l.strip() for l in t.split("\n") if l.strip()]
    nuis_all = [m.group(1).upper() for m in re.finditer(r"N\W?U\W?I\W?S\W{0,6}([A-Za-z]\W?\d{8}\W?[A-Za-z])", t)]
    nuis_all = [re.sub(r"\W", "", n) for n in nuis_all]
    buyer_nuis = [n for n in nuis_all if n not in own]
    # a NUIS printed under the buyer's heading wins over any other that is not the seller's
    m = re.search(r"(?:bler[eë]si|klienti|buyer|customer)[^\n]{0,80}?\n?[^\n]{0,80}?N\W?U\W?I\W?S\W{0,6}"
                  r"([A-Za-z]\W?\d{8}\W?[A-Za-z])", t, re.I)
    nuis = re.sub(r"\W", "", m.group(1)).upper() if m else (buyer_nuis[0] if buyer_nuis else "")
    if not nuis:                                    # a NUIS-like token that is not well formed: kept, flagged
        m = re.search(r"N\W?U\W?I\W?S\W{0,6}([A-Za-z0-9]{6,14})", t)
        cand = m.group(1).upper() if m else ""
        nuis = "" if cand in own else cand
    name = ""
    m = re.search(r"(?:bler[eë]si|klienti|emri|buyer|customer)\W{0,6}([^\n]{2,80})", t, re.I)
    if m and not re.match(r"N\W?U\W?I\W?S", m.group(1).strip(), re.I):
        name = m.group(1).strip()
    if not name and nuis:                           # the line just before the buyer's NUIS
        for i, l in enumerate(lines):
            if nuis in re.sub(r"\W", "", l.upper()) and i:
                prev = lines[i - 1]
                if not re.search(r"\d{5,}|nuis|nivf|nslf|eic", prev, re.I):
                    name = prev
                break
    name = re.sub(r"\s{2,}", " ", re.sub(r"N\W?U\W?I\W?S.*$", "", name, flags=re.I)).strip(" :-|")[:80]
    nivf = _after(r"\bNIVF|\bFIC", t, UUID).lower()
    eic = _after(r"\bEIC", t, UUID).lower()
    nslf = _after(r"\bNSLF|\bIIC", t, r"[0-9A-Fa-f]{32}").upper()
    m = re.search(r"(?:nr\.?\s*(?:i\s*)?fatur[eë]s?|invoice\s*no\.?)\W{0,6}(\S+)", t, re.I)
    inv_no = m.group(1) if m else ""
    if not inv_no:
        m = re.search(r"\b(\d{1,9}/20\d{2}/[a-z]{2}\d{3}[a-z]{2}\d{3})\b", t, re.I)
        inv_no = m.group(1) if m else ""
    total = None
    for m in re.finditer(r"(?:^|\n)\s*(?:total[ei]?|totali|shuma\s+totale|gjithsej)\b[^\d\n-]{0,20}(-?[\d.,\s]{1,16}\d)",
                         t, re.I):
        total = _amount(m.group(1))                 # the last total line of the print
    tender = ""
    low = t.lower()
    for word, kind in TENDER_WORDS:
        if word in low.replace(" ", "_"):
            tender = kind
    return {"buyer": name, "nuis": nuis, "nuis_ok": bool(NUIS_RE.match(nuis or "")), "nivf": nivf, "nslf": nslf,
            "inv_no": inv_no[:40], "eic": eic, "total": total, "tender": tender, "fiscal": fiscal_status(nivf, inv_no, eic)}


def fiscal_status(nivf, inv_no, eic):
    if not nivf:
        return "NO_NIVF"
    if not (inv_no and eic):
        return "NIVF_NO_EIC"
    return "OK"


def own_nuis():
    try:
        return {a.get("nuis", "").upper() for a in billy.info().get("accounts") or [] if a.get("nuis")}
    except Exception:                                              # noqa: BLE001
        return set()


def _check_tenders(ref, day):
    """{check id: tender kind} from the checks Simphony ↔ Billy keeps (tmedNum 9050/9051/9052)."""
    try:
        import billyrec
        out = {}
        for c in billyrec.checks_held(ref, day, day):
            kinds = {TENDERS[k] for k in (c.get("tenders") or {}) if k in TENDERS}
            if kinds:
                out[str(c.get("id"))] = "/".join(sorted(kinds))
        return out
    except Exception:                                              # noqa: BLE001
        return {}


def receipts(ref, day, entries, own=None):
    """One receipt per check: the last print that carries a NUIS."""
    own = own if own is not None else own_nuis()
    tend = _check_tenders(ref, day)
    out = []
    for cid, ps in prints(entries).items():
        with_nuis = [p for p in ps if re.search(r"N\W?U\W?I\W?S", p[1])]
        if not with_nuis:
            continue
        t, text, e, _n = with_nuis[-1]
        r = parse(text, own)
        r.update(check_id=cid, chk_num=str(e.get("chkNum") or ""), rvc=str(e.get("rvcNum") or ""), trans_lcl=t[:19],
                 prints=len(with_nuis), tender=tend.get(cid) or r["tender"])
        out.append(r)
    return out


# ---------------------------------------------------------------- the sample (Settings, administrator)
def _mask(text):
    return "\n".join("[employee line hidden]" if EMPLOYEE_LINE.search(l) else l for l in text.replace("\r", "\n").split("\n"))


PROBE_WORDS = ("NUIS", "Nuis", "NIPT", "Nipt", "NIVF", "EIC")


def _shape(x, depth=0):
    """The keys of an answer, a level or two deep, without its values."""
    if isinstance(x, dict):
        return {k: (_shape(v, depth + 1) if depth < 2 and isinstance(v, (dict, list)) else type(v).__name__)
                for k, v in list(x.items())[:25]}
    if isinstance(x, list):
        return [f"{len(x)} items"] + ([_shape(x[0], depth + 1)] if x and depth < 2 else [])
    return type(x).__name__


def probe(ref, day):
    """What the journal of a day holds, for the administrator: the answer's shape, how many entries and checks there
    are without any criterion, a few entries (employee lines hidden), and what each search word finds."""
    out = {}
    t0 = time.time()
    try:
        raw = simphony.call("getPOSJournalLogDetails", {"locRef": ref, "busDt": day}) or {}
    except simphony.SimphonyError as exc:
        return {"error": str(exc)[:400]}
    es = _entries(raw)
    out["shape"] = _shape(raw) if raw else "empty answer (no content)"
    out["all"] = {"entries": len(es), "checks": len({e.get("guestCheckId") for e in es if e.get("guestCheckId")}),
                  "types": dict(Counter(str(_type(e)) for e in es).most_common(12)),
                  "fields": sorted({k for e in es[:50] for k in e}), "seconds": round(time.time() - t0, 1)}
    longest = sorted(es, key=lambda e: -len(str(e.get("journalTxt") or "")))[:3]
    out["examples"] = [{"type": _type(e), "check": e.get("guestCheckId"), "trans": e.get("transLcl"),
                        "text": _mask(str(e.get("journalTxt") or ""))[:1500]} for e in longest]
    hits = {}
    for w in PROBE_WORDS:
        low = [e for e in es if w in str(e.get("journalTxt") or "")]
        try:
            n = len(_search(ref, day, f"where contains(revenueCenters.logDetails.journalTxt,'{w}')"))
            hits[w] = {"search": n, "in_day": len(low)}
        except simphony.SimphonyError as exc:
            hits[w] = {"search": None, "error": str(exc)[:200], "in_day": len(low)}
    out["words"] = hits
    return out


def sample(ref, day, n=5):
    """What the read and the parser make of one location and day, for checking the parser: nothing is stored."""
    t0 = time.time()
    out = {"ref": ref, "day": day}
    try:
        hits = _search(ref, day, "where contains(revenueCenters.logDetails.journalTxt,'NUIS')")
        out["nuis_entries"] = len(hits)
        out["fields"] = sorted({k for e in hits[:20] for k in e})
        out["types"] = dict(Counter(str(_type(e)) for e in hits))
        entries, mode = read_day(ref, day)
    except simphony.SimphonyError as exc:
        return dict(out, ok=False, error=str(exc), seconds=round(time.time() - t0, 1))
    own = own_nuis()
    ps = prints(entries)
    recs = {r["check_id"]: r for r in receipts(ref, day, entries, own)}
    out.update(ok=True, mode=mode, entries=len(entries), checks=len(ps), seconds=round(time.time() - t0, 1),
               own_nuis=sorted(own), samples=[])
    if not ps:                            # nothing found: what the journal of the day holds, to see why
        out["probe"] = probe(ref, day)
    for cid in list(ps)[:n]:
        last = ps[cid][-1]
        out["samples"].append({"check_id": cid, "prints": len(ps[cid]), "parts": last[3],
                               "text": _mask(last[1])[:6000], "parsed": recs.get(cid)})
    return out


# ---------------------------------------------------------------- the store
def store_day(ref, day, recs, mode, company=""):
    now = time.time()
    with _lock:
        db = _db()
        db.execute("DELETE FROM b2b_receipts WHERE loc_ref=? AND bus_dt=?", (ref, day))
        db.executemany("INSERT INTO b2b_receipts VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                       [(ref, day, r["check_id"], company, r["chk_num"], r["rvc"], r["trans_lcl"], r["buyer"], r["nuis"],
                         int(r["nuis_ok"]), r["nivf"], r["nslf"], r["inv_no"], r["eic"], r["total"], r["tender"],
                         r["fiscal"], r["prints"], PARSER_VERSION, now) for r in recs])
        db.execute("INSERT OR REPLACE INTO b2b_days VALUES (?,?,?,?,?,?,?,?)",
                   (ref, day, 1, "", len(recs), mode, PARSER_VERSION, now))
        db.commit()


def store_error(ref, day, error):
    with _lock:
        db = _db()
        db.execute("INSERT OR REPLACE INTO b2b_days VALUES (?,?,?,?,?,?,?,?)",
                   (ref, day, 0, str(error)[:300], 0, "", PARSER_VERSION, time.time()))
        db.commit()


def rebuild_clients():
    """The clients from the receipts: the normalized NIPT, the name it carries most often, the first day seen."""
    with _lock:
        db = _db()
        rows = db.execute("SELECT nuis, buyer, bus_dt FROM b2b_receipts WHERE nuis<>''").fetchall()
        by = defaultdict(lambda: {"names": Counter(), "first": "9999", "last": "", "n": 0})
        for nuis, name, day in rows:
            x = by[nuis.upper()]
            if name:
                x["names"][name.strip().upper()] += 1
            x["first"], x["last"], x["n"] = min(x["first"], day), max(x["last"], day), x["n"] + 1
        db.execute("DELETE FROM b2b_clients")
        db.executemany("INSERT INTO b2b_clients VALUES (?,?,?,?,?,?)",
                       [(k, (v["names"].most_common(1) or [("", 0)])[0][0], len(v["names"]), v["first"], v["last"], v["n"])
                        for k, v in by.items()])
        db.commit()


def days_to_read(ref, latest, s=None):
    """The closed business days of a location not yet read by this parser, oldest first."""
    s = s or settings()
    a = date.fromisoformat(s["from"])
    b = date.fromisoformat(latest) - timedelta(days=1) if latest else date.today() - timedelta(days=2)
    with _lock:
        done = {d for d, ok, p in _db().execute("SELECT bus_dt, ok, parser FROM b2b_days WHERE loc_ref=?", (ref,))
                if ok and p >= PARSER_VERSION}
    out, d = [], a
    while d <= b:
        if d.isoformat() not in done:
            out.append(d.isoformat())
        d += timedelta(days=1)
    return out


def locations():
    reg = {r["ref"]: r for r in locintel.registry()}
    out = []
    for l in simphony.locations():
        if not locintel.in_use(l):
            continue
        r = reg.get(l["locRef"]) or {}
        if locintel.is_franchise(r):
            continue
        out.append({"ref": l["locRef"], "name": r.get("name") or l["name"], "company": r.get("company") or "",
                    "currency": locintel.currency_for(l["locRef"], l.get("currency"))})
    return out


def run(latest_fn, limit=None, progress=None):
    """Reads the days not yet read, oldest first, at most limit (per_run) days in all."""
    s = settings()
    limit = limit or int(s.get("per_run") or 1500)
    own = own_nuis()
    todo = []
    for loc in locations():
        try:
            latest = latest_fn(loc["ref"])
        except Exception:                                          # noqa: BLE001
            latest = None
        todo += [(loc, d) for d in days_to_read(loc["ref"], latest, s)]
    todo.sort(key=lambda x: x[1])
    todo = todo[:limit]
    _job.update(state="running", at=time.time(), done=0, total=len(todo), errors=[])
    for loc, day in todo:
        try:
            entries, mode = read_day(loc["ref"], day)
            store_day(loc["ref"], day, receipts(loc["ref"], day, entries, own), mode, loc["company"])
        except Exception as exc:                                   # noqa: BLE001
            store_error(loc["ref"], day, exc)
            _job["errors"] = (_job["errors"] + [f"{loc['ref']} {day}: {str(exc)[:160]}"])[-20:]
        _job["done"] += 1
        if progress:
            progress(_job["done"], _job["total"])
    rebuild_clients()
    _job.update(state="done", finished=time.time())
    return dict(_job)


def status():
    s = settings()
    with _lock:
        db = _db()
        per = db.execute("SELECT loc_ref, MAX(CASE WHEN ok=1 THEN bus_dt END), MAX(CASE WHEN ok=1 THEN at END), "
                         "SUM(ok=0), SUM(receipts) FROM b2b_days GROUP BY loc_ref").fetchall()
        n = db.execute("SELECT COUNT(*), COUNT(DISTINCT nuis) FROM b2b_receipts").fetchone()
    return {"settings": s, "job": dict(_job), "receipts": n[0], "clients": n[1],
            "locations": [{"ref": r, "last_day": d, "last_read": datetime.fromtimestamp(a).isoformat(timespec="minutes")
                           if a else None, "failed_days": f or 0, "receipts": c or 0} for r, d, a, f, c in per]}


def start(latest_fn):
    """Every day at the read time (after the business days close), when turned on in Settings."""
    def loop():
        done = None
        while True:
            try:
                s = settings()
                now = datetime.now()
                if s["enabled"] and done != now.date():
                    hh, mm = (int(x) for x in s["read_time"].split(":"))
                    at = now.replace(hour=hh, minute=mm, second=0, microsecond=0)
                    if at <= now <= at + timedelta(hours=6):
                        done = now.date()
                        run(latest_fn)
            except Exception:                                      # noqa: BLE001
                traceback.print_exc()
                _job.update(state="failed")
            time.sleep(60)
    threading.Thread(target=loop, daemon=True, name="b2b-daily").start()


def start_now(latest_fn):
    if _job.get("state") == "running":
        return dict(_job)
    _job.update(state="running", at=time.time(), done=0, total=0, errors=[])

    def go():
        try:
            run(latest_fn)
        except Exception as exc:                                   # noqa: BLE001
            traceback.print_exc()
            _job.update(state="failed", errors=[str(exc)[:200]])
    threading.Thread(target=go, daemon=True, name="b2b-now").start()
    return dict(_job)
