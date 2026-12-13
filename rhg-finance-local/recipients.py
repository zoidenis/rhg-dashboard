"""Who receives each report, company by company: the directory kept in Purchasing
(Settings → Email recipients by company), read here through Purchasing's /internal/recipients.

For every company, the people in each role (finance, chief accountant, cost controller, operations ...),
plus a row for the whole group added to every company; each report goes to the roles set for it. When a
company has nobody in the roles of a report, the report keeps the addresses of its own Settings card.
If Purchasing cannot be reached, the last directory read is used, else the general addresses.
People set for a location get, for the reports cut by location, an email of their location only.
"""
import re
import threading
import time

import requests

import auth
import config

GROUP = "*"
EMAIL_RE = re.compile(r"^[^@\s,;<>]+@[^@\s,;<>]+\.[^@\s,;<>]+$")
_cache = {"at": 0.0, "value": None, "error": ""}
_lock = threading.Lock()


def parse(text):
    good, bad = [], []
    for part in re.split(r"[,;\s]+", text or ""):
        part = part.strip()
        if part:
            (good if EMAIL_RE.match(part) else bad).append(part)
    return good, bad


def directory(max_age=60):
    """The directory from Purchasing, cached a minute; None when it was never reached."""
    with _lock:
        if _cache["value"] is not None and time.time() - _cache["at"] < max_age:
            return _cache["value"]
    try:
        r = requests.get(f"{config.PURCHASING_URL}/internal/recipients", timeout=10,
                         headers={"X-Service-Token": auth.SERVICE_TOKEN})
        if not r.ok:
            raise RuntimeError(f"Purchasing answered {r.status_code}.")
        value = r.json()
        with _lock:
            _cache.update(at=time.time(), value=value, error="")
        return value
    except (requests.RequestException, ValueError, RuntimeError) as exc:
        with _lock:
            _cache["error"] = str(exc)[:200]
            return _cache["value"]


def save(data, actor):
    """Saves the directory in Purchasing for a Finance user; returns the new directory."""
    r = requests.post(f"{config.PURCHASING_URL}/internal/recipients", timeout=20,
                      headers={"X-Service-Token": auth.SERVICE_TOKEN, "Content-Type": "application/json"},
                      json={"data": data, "actor": actor})
    try:
        j = r.json()
    except ValueError:
        j = {}
    if not r.ok:
        raise ValueError(j.get("error") or f"Purchasing answered {r.status_code}.")
    with _lock:
        _cache.update(at=time.time(), value=j, error="")
    return j


def last_error():
    return _cache["error"]


def _covers(scope, company, location=""):
    """An account's access (Administration → Accounts): with a location, does it hold that location of the company;
    without, does it hold the whole company (an account limited to some locations gets their emails, not the
    company's)."""
    comps = (scope or {}).get("companies", "*")
    if comps != "*" and str(company or "").strip().upper() not in {str(c).strip().upper() for c in comps}:
        return False
    locs = next((v for k, v in ((scope or {}).get("locations") or {}).items() if str(k).strip().upper() == str(company or "").strip().upper()), "*")
    if not location:
        return locs == "*"
    return locs != "*" and str(location).strip().upper() in {str(x).strip().upper() for x in locs}


def _admin(d, roles, company, location=""):
    """The pulse accounts of roles of Administration whose access covers the company (or that location of it)."""
    ap = d.get("admin_people") or {}
    return [a["email"] for r in roles for a in ap.get(r) or [] if a.get("email") and _covers(a.get("scope"), company, location)]


def admin_locations(d, report, company):
    """The locations of a company that accounts limited to some locations hold, in the roles of Administration of a
    report: each gets that location's email."""
    route = (d.get("routing") or {}).get(report) or {}
    roles = [r for side in ("to", "cc") for r in (route.get("admin") or {}).get(side) or []]
    out = set()
    for r in roles:
        for a in (d.get("admin_people") or {}).get(r) or []:
            sc = a.get("scope") or {}
            locs = next((v for k, v in (sc.get("locations") or {}).items() if str(k).strip().upper() == str(company or "").strip().upper()), "*")
            if locs != "*" and _covers(sc, company, (locs or [""])[0]):
                out.update(locs)
    return out


def _by(route, company, location=""):
    """The people set on a report for one company (or one location of it): {to, cc, exclude}."""
    key = str(company or "").strip().upper() + ("|" + str(location).strip().upper() if location else "")
    return next((v for k, v in (route.get("by") or {}).items() if str(k).strip().upper() == key and isinstance(v, dict)), {})


def resolve_in(d, report, companies, general_to=(), general_cc=(), promote_cc=True):
    """{"to", "cc", "source"} of one report for the companies it covers (one, or the companies of a brand).
    The same function sits in both towers' recipients.py; keep the two alike."""
    people = {str(k).strip().upper(): v for k, v in (d.get("people") or {}).items()}
    route = (d.get("routing") or {}).get(report) or {"to": [], "cc": []}

    def emails(roles):
        out = []
        for c in [*companies, GROUP]:
            row = people.get(str(c or "").strip().upper()) or {}
            for role in roles:
                out += parse(row.get(role, ""))[0]
        return list(dict.fromkeys(out))
    adm = route.get("admin") or {}                      # roles of Administration: their accounts covering the company
    to = emails(route.get("to") or []) + [e for c in companies for e in _admin(d, adm.get("to") or [], c)]
    cc = emails(route.get("cc") or []) + [e for c in companies for e in _admin(d, adm.get("cc") or [], c)]
    ex = route.get("extra") or {}                       # the people set by name on the report, every company email
    xcc = {e.lower() for e in ex.get("cc") or [] if isinstance(e, str)}
    to = list(dict.fromkeys(to + [e for e in ex.get("to") or [] if isinstance(e, str)]))
    to = [e for e in to if e.lower() not in xcc]          # set in Cc by name: Cc, even when a role puts them in To
    cc = list(dict.fromkeys(cc + [e for e in ex.get("cc") or [] if isinstance(e, str)]))
    drop = {e.lower() for e in route.get("exclude") or [] if isinstance(e, str)}   # taken off this report
    for c in companies:                                 # set for that company: added, or taken off its email only
        b = _by(route, c)
        bcc = {e.lower() for e in b.get("cc") or []}
        to = [e for e in list(dict.fromkeys(to + list(b.get("to") or []))) if e.lower() not in bcc]
        cc = list(dict.fromkeys(cc + list(b.get("cc") or [])))
        drop |= {e.lower() for e in b.get("exclude") or []}
    to, cc = [e for e in to if e.lower() not in drop], [e for e in cc if e.lower() not in drop]
    general_to, general_cc = list(general_to or []), list(general_cc or [])
    if not to and not cc:
        return {"to": general_to, "cc": [x for x in general_cc if x not in general_to], "source": "general"}
    if not to:
        to = general_to or (cc[:1] if promote_cc else [])
    return {"to": to, "cc": [x for x in cc if x not in to], "source": "company"}

def resolve(report, companies, general_to=(), general_cc=(), promote_cc=True):
    d = directory()
    if not d:
        general_to, general_cc = list(general_to or []), list(general_cc or [])
        return {"to": general_to, "cc": [x for x in general_cc if x not in general_to], "source": "general"}
    return resolve_in(d, report, companies, general_to, general_cc, promote_cc)


def location_targets_in(d, report, company):
    """[(location, to, cc)]: the locations of a company that have people in the roles of a report (or accounts of its
    roles of Administration limited to them), for the reports cut by location. Nobody in To: the first Cc moves up.
    Same function in both towers."""
    if report not in {"purchasing_daily", "purchasing_weekly", "savings_monthly", "cost_weekly", "sales_weekly", "pl_monthly", "negative_daily", "stockstop_daily", "sevenrooms_daily", "billy_daily"}:
        return []
    route = (d.get("routing") or {}).get(report) or {"to": [], "cc": []}
    adm = route.get("admin") or {}
    locs = next((v for k, v in (d.get("locations") or {}).items() if str(k).strip().upper() == str(company or "").strip().upper()), {})
    names = {str(l).strip().upper(): l for l in locs}
    for l in admin_locations(d, report, company):
        names.setdefault(str(l).strip().upper(), l)
    pre = str(company or "").strip().upper() + "|"           # the locations with people set for them by name
    for k in (route.get("by") or {}):
        if str(k).strip().upper().startswith(pre):
            names.setdefault(str(k).strip().upper()[len(pre):], str(k).split("|", 1)[1])
    out = []
    for key, loc in sorted(names.items()):
        row = next((v for k, v in locs.items() if str(k).strip().upper() == key), {})
        to = list(dict.fromkeys([e for r in route.get("to") or [] for e in parse(row.get(r, ""))[0]] + _admin(d, adm.get("to") or [], company, loc)))
        cc = list(dict.fromkeys([e for r in route.get("cc") or [] for e in parse(row.get(r, ""))[0]] + _admin(d, adm.get("cc") or [], company, loc)))
        b = _by(route, company, loc)                     # set for that location: added, or taken off its email
        bcc = {e.lower() for e in b.get("cc") or []}
        to = [e for e in list(dict.fromkeys(to + list(b.get("to") or []))) if e.lower() not in bcc]
        cc = list(dict.fromkeys(cc + list(b.get("cc") or [])))
        drop = {e.lower() for e in (route.get("exclude") or []) + (b.get("exclude") or []) if isinstance(e, str)}
        to, cc = [e for e in to if e.lower() not in drop], [e for e in cc if e.lower() not in drop]
        if not to:
            to, cc = cc[:1], cc[1:]
        if to:
            out.append((loc, to, [x for x in cc if x not in to]))
    return out

def location_targets(report, company):
    d = directory()
    return location_targets_in(d, report, company) if d else []
