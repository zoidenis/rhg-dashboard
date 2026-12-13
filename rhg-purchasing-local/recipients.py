"""Who receives each report, company by company.

One directory for both towers: for every Business Central company (SALT, TBM, RKS Revo Hospitality Group,
Zoi Greece, ...) the people in each role (purchasing coordinator, cost controller, finance, ...), plus a
row for the whole group that is added to every company. Each report goes to the roles set for it, To or
Cc. The directory lives here, next to the mail server; Finance reads it through /internal/recipients and
saves through the same path.

When a company has nobody in the roles of a report, the report keeps the addresses set in its own
Settings, as before the directory existed. When it has people in Cc only, the general To stays.

People can also be set for a location of a company (a restaurant, the warehouse). The reports that
can be cut by location (LOCATION_REPORTS) then send each such location its own email with only that
location's figures, to the location's people in the same roles; the company email is unchanged.
"""
import json
import re
import threading
from datetime import datetime

import store

FILE = store.DATA_DIR / "recipients.json"
_lock = threading.Lock()
GROUP = "*"
EMAIL_RE = re.compile(r"^[^@\s,;<>]+@[^@\s,;<>]+\.[^@\s,;<>]+$")

ROLES = [("purchasing_coordinator", "Purchasing coordinator"),
         ("purchasing_manager", "Purchasing manager"),
         ("cost_controller", "Cost controller"),
         ("finance", "Finance · payables and receivables"),
         ("accounting", "Chief accountant · fiscal"),
         ("inputer", "Inputer · invoice entry in BC"),
         ("stock_manager", "Stock manager"),
         ("operations", "Operations manager"),
         ("unit_manager", "Unit manager · restaurant"),
         ("head_chef", "Head chef"),
         ("executive_chef", "Executive chef"),
         ("coo", "COO"),
         ("cfo", "CFO"),
         ("ceo", "CEO"),
         ("management", "Management"),
         ("others", "Others")]
# key, label, tower, To roles, Cc roles (the defaults; changed in Settings). The inputer, who enters
# the invoices in BC, is in Cc of the two reports that list invoices missing or posted without a PO.
REPORTS = [("purchasing_daily", "Invoices without a PO · daily", "Purchasing",
            ["purchasing_coordinator"], ["purchasing_manager", "cost_controller", "inputer"]),
           ("purchasing_weekly", "Purchasing report · weekly", "Purchasing",
            ["purchasing_manager", "purchasing_coordinator"], ["cost_controller", "stock_manager"]),
           ("savings_monthly", "Price savings · monthly", "Purchasing",
            ["purchasing_manager", "purchasing_coordinator"], ["cost_controller"]),
           # the whole report; each purchaser gets their own suppliers' lines (Settings → Purchasers)
           ("price_changes", "Purchase price changes · weekly", "Purchasing", ["purchasing_manager"], ["cost_controller"]),
           ("arap_daily", "Payables and receivables exceptions · daily", "Finance", ["finance"], ["accounting"]),
           ("cost_weekly", "Cost control · weekly", "Finance", ["cost_controller"], ["purchasing_manager", "stock_manager"]),
           # the three owners of a line below zero: receipt not posted, recipe wrong, sold without purchase; at a
           # location its unit manager and head chef (first Cc moves up to To when the location has nobody in To)
           ("negative_daily", "Negative stock by location and item · daily", "Finance",
            ["stock_manager", "cost_controller", "purchasing_manager"], ["unit_manager", "head_chef", "purchasing_coordinator"]),
           # the items whose quantity stops the sales from posting (open assembly orders) and today's Simphony
           # sales at risk: cost control and operations; at a location its unit manager, head chef and stock manager
           ("stockstop_daily", "Sales blocked by stock · daily", "Finance",
            ["cost_controller", "operations"], ["stock_manager", "unit_manager", "head_chef"]),
           # SevenRooms ↔ Simphony: yesterday's reservations against the checks, the cases, today's book; the
           # restaurant's unit manager and operations, finance in Cc (the cases are takings)
           ("sevenrooms_daily", "Reservations against Simphony · daily", "Finance",
            ["unit_manager", "operations"], ["finance", "head_chef"]),
           ("fiscal_daily", "Fiscal invoices against BC · daily", "Finance", ["accounting"], ["finance", "inputer"]),
           # the cash and bank accounts and their checks (bankgl.py): the chief accountant and finance, the CFO in Cc
           ("cash_daily", "Cash & bank checks · daily", "Finance", ["accounting", "finance"], ["cfo"]),
           # Simphony ↔ Billy: checks not fiscalized, invoices late or without FIC, checks open > 4 h; at a restaurant its
           # unit manager (first Cc moves up when the restaurant has nobody in To)
           ("billy_daily", "Fiscalization Simphony ↔ Billy · daily", "Finance", ["accounting"], ["finance", "unit_manager", "operations"]),
           ("brand_performance", "Brand performance · weekly and monthly", "Finance",
            [], ["finance", "operations"]),
           ("sales_weekly", "Sales against last year and budget · weekly", "Finance",
            ["unit_manager", "operations"], ["head_chef", "executive_chef", "coo", "cfo", "ceo", "others"]),
           ("pl_monthly", "P&L memo · monthly", "Finance", ["cfo", "ceo"], ["coo", "finance", "accounting", "management"])]
# the reports that also go out location by location, with that location's figures only
LOCATION_REPORTS = {"purchasing_daily", "purchasing_weekly", "savings_monthly", "cost_weekly", "sales_weekly",
                    "pl_monthly", "negative_daily", "stockstop_daily", "sevenrooms_daily", "billy_daily"}
ROLE_KEYS = {k for k, _ in ROLES}
REPORT_KEYS = {r[0] for r in REPORTS}


def parse(text):
    good, bad = [], []
    for part in re.split(r"[,;\s]+", text or ""):
        part = part.strip()
        if part:
            (good if EMAIL_RE.match(part) else bad).append(part)
    return good, bad


def load():
    with _lock:
        try:
            d = json.loads(FILE.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            d = {}
    d.setdefault("people", {})
    d.setdefault("locations", {})
    routing = d.get("routing") or {}
    d["routing"] = {k: {"to": list((routing.get(k) or {}).get("to", to)), "cc": list((routing.get(k) or {}).get("cc", cc)),
                        "extra": _extra((routing.get(k) or {}).get("extra")),
                        "admin": _admin_roles((routing.get(k) or {}).get("admin")),
                        "exclude": _emails((routing.get(k) or {}).get("exclude")),
                        "by": _by_clean((routing.get(k) or {}).get("by"))}
                    for k, _, _, to, cc in REPORTS}
    return d


def _emails(v):
    """Addresses taken off a report (they would get it from a role): lower case, valid only."""
    return [e for e in dict.fromkeys(str(x).strip().lower() for x in (v or []) if isinstance(x, str)) if EMAIL_RE.match(e)]


def _by_clean(v):
    """{"COMPANY" or "COMPANY|LOCATION": {to, cc, exclude}}: the people set on a report for one company or location."""
    out = {}
    for k, x in (v if isinstance(v, dict) else {}).items():
        k = "|".join(p.strip() for p in str(k).split("|", 1))[:130]
        if not k or k.startswith("|") or not isinstance(x, dict):
            continue
        to = _emails(x.get("to"))
        cc = [e for e in _emails(x.get("cc")) if e not in to]
        ex = [e for e in _emails(x.get("exclude")) if e not in to and e not in cc]
        if to or cc or ex:
            out[k] = {"to": to, "cc": cc, "exclude": ex}
    return out


def _admin_roles(v):
    """The roles of Administration (pulse accounts) a report goes to besides the roles here: {"to": [names], "cc": [names]}."""
    v = v if isinstance(v, dict) else {}
    to = [str(r).strip()[:80] for r in dict.fromkeys(v.get("to") or []) if isinstance(r, str) and r.strip()]
    cc = [str(r).strip()[:80] for r in dict.fromkeys(v.get("cc") or []) if isinstance(r, str) and r.strip() and r.strip() not in to]
    return {"to": to, "cc": cc}


def administration():
    """{"roles": [{name, department}], "people": {role: [{email, scope}]}} of identity's Administration (through the
    Action Center's policy, cached); empty when identity cannot be reached."""
    try:
        import exreg                                    # here: exreg imports this file
        p = exreg.policy() or {}
    except Exception:                                   # noqa: BLE001
        p = {}
    people = p.get("admin_people") or {}
    deps = p.get("admin_departments") or {}
    return {"roles": [{"name": n, "department": deps.get(n) or ""} for n in sorted(people)], "people": people,
            "names": p.get("account_names") or {}}


def with_admin(d):
    """The directory with the accounts of the roles of Administration, as resolve_in and location_targets_in read it."""
    return dict(d, admin_people=administration()["people"])


def _extra(v):
    """The people a report goes to by name besides its roles: {"to": [emails], "cc": [emails]} (every company email)."""
    v = v if isinstance(v, dict) else {}
    to = [e for e in dict.fromkeys(v.get("to") or []) if isinstance(e, str) and EMAIL_RE.match(e)]
    cc = [e for e in dict.fromkeys(v.get("cc") or []) if isinstance(e, str) and EMAIL_RE.match(e) and e not in to]
    return {"to": to, "cc": cc}


def public():
    """The directory and what it means, for both towers' screens and for Finance's reports."""
    d = load()
    adm = administration()
    return {"people": d["people"], "locations": d["locations"], "routing": d["routing"], "group": GROUP,
            "admin_roles": adm["roles"], "admin_people": adm["people"], "names": adm.get("names") or {},
            "roles": [{"key": k, "label": label} for k, label in ROLES],
            "reports": [{"key": k, "label": label, "tower": tower, "default": {"to": to, "cc": cc},
                         "by_location": k in LOCATION_REPORTS}
                        for k, label, tower, to, cc in REPORTS],
            "updated_at": d.get("updated_at"), "updated_by": d.get("updated_by")}


def save(patch, actor):
    """patch: {"people": {company: {role: "emails"}}, "locations": {company: {location: {role: "emails"}}},
    "routing": {report: {"to": [roles], "cc": [roles], "extra": {"to": [emails], "cc": [emails]}}}}. Raises ValueError on an
    address that is not one."""
    bad = []

    def roles_of(roles):
        row = {}
        for role, text in (roles if isinstance(roles, dict) else {}).items():
            if role not in ROLE_KEYS:
                continue
            good, wrong = parse(str(text or "")[:600])
            bad.extend(wrong)
            if good:
                row[role] = ", ".join(dict.fromkeys(good))
        return row
    people, locations = {}, {}
    for company, roles in (patch.get("people") or {}).items():
        company = str(company).strip()[:80]
        row = roles_of(roles) if company else {}
        if row:
            people[company] = row
    for company, locs in (patch.get("locations") or {}).items():
        company = str(company).strip()[:80]
        if not company or company == GROUP or not isinstance(locs, dict):
            continue
        for loc, roles in locs.items():
            loc = str(loc).strip()[:40]
            row = roles_of(roles) if loc else {}
            if row:
                locations.setdefault(company, {})[loc] = row
    if bad:
        raise ValueError("Not an email address: " + ", ".join(bad[:8]))
    routing = {}
    for k, _, _, to, cc in REPORTS:
        r = (patch.get("routing") or {}).get(k)
        if not isinstance(r, dict):
            routing[k] = {"to": to, "cc": cc}
            continue
        t = [x for x in dict.fromkeys(r.get("to") or []) if x in ROLE_KEYS]
        c = [x for x in dict.fromkeys(r.get("cc") or []) if x in ROLE_KEYS and x not in t]
        ex = r.get("extra") if isinstance(r.get("extra"), dict) else {}
        for side in ("to", "cc"):
            for e in ex.get(side) or []:
                good, wrong = parse(str(e)[:120])
                bad.extend(wrong)
        if bad:
            raise ValueError("Not an email address: " + ", ".join(bad[:8]))
        routing[k] = {"to": t, "cc": c, "admin": _admin_roles(r.get("admin")), "exclude": _emails(r.get("exclude")), "by": _by_clean(r.get("by")), "extra": _extra({side: [x.strip().lower() for x in ex.get(side) or [] if isinstance(x, str)]
                                                          for side in ("to", "cc")})}
    before = load()
    d = {"people": people, "locations": locations, "routing": routing, "updated_at": datetime.now().isoformat(timespec="seconds"),
         "updated_by": actor}
    with _lock:
        tmp = FILE.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(d, indent=1, ensure_ascii=False), encoding="utf-8")
        tmp.replace(FILE)
    store.audit("settings", "email recipients by company", actor,
                {"people": before.get("people"), "locations": before.get("locations"), "routing": before.get("routing")},
                {"people": people, "locations": locations, "routing": routing})
    return public()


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
    return resolve_in(with_admin(load()), report, companies, general_to, general_cc, promote_cc)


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
    return location_targets_in(with_admin(load()), report, company)
