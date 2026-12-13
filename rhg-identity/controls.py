"""Controls: every automated control of pulse in one section of its own (Geri, 13 Dec 2026), as tabs.

Each tab is a screen of a tower (Finance or Purchasing), shown inside the page as it is in the tower (its address
?embed=view), with one bar of filters for all of them (company, restaurant, period) and its cases in the Executive
Action Center beside it. A tab is shown to whoever holds its screen: the role gives the screens, and an account can be
given or refused a tab of its own (Admin → Accounts → Controls), without a role made for one person.

Nothing here reads a source system: the overview counts the Action Center's items (the towers' registers) and the
towers' control runs.
"""
from datetime import date

# (key, label, group, tower, hash of the tower's screen, screen permissions (any of them shows the tab), register
#  sources of its findings in the Action Center, what it checks)
CONTROLS = [
    ("closing", "Month-end close", "Close & exceptions", "finance", "closing", ["finance.s.closing"], [],
     "The closing tasks of the month, ticked and signed off."),
    ("register", "Exceptions · Finance", "Close & exceptions", "finance", "register", ["finance.s.register"],
     ["finance:*"], "Every finding of Finance's controls, its owner and deadline."),
    ("pregister", "Exceptions · Purchasing", "Close & exceptions", "purchasing", "register", ["purchasing.s.register"],
     ["purchasing:*"], "Every finding of Purchasing's controls, its owner and deadline."),
    ("salesrec", "Simphony ↔ BC", "Sales & cash", "finance", "salesrec", ["finance.s.salesrec"], ["finance:sales_rec"],
     "Simphony's sales against what was imported and posted in Business Central, day by day."),
    ("receipts", "Takings POS ↔ BC", "Sales & cash", "finance", "receipts", ["finance.s.receipts"], ["finance:receipts_rec"],
     "The takings of the tills by tender against the cash and bank postings."),
    ("billyrec", "Simphony ↔ Billy", "Sales & cash", "finance", "billyrec", ["finance.s.billyrec"], ["finance:billy_rec"],
     "Every check fiscalized in Billy, on time, and the sales book."),
    ("sevenrooms", "SevenRooms ↔ Simphony", "Sales & cash", "finance", "sales/sevenrooms", ["finance.s.sales.sevenrooms"],
     ["finance:sevenrooms"], "Reservations and their tables against Simphony's checks."),
    ("fiscal", "Fiscal purchases vs BC", "Fiscal", "finance", "fiscal", ["finance.s.fiscal.fiscal"], [],
     "The purchase invoices fiscalized in the Tax Administration against Business Central."),
    ("fsales", "Fiscal sales vs BC", "Fiscal", "finance", "fsales", ["finance.s.fiscal.fsales"], [],
     "The sales invoices fiscalized against Business Central."),
    ("discharge", "Received vs discharged", "Stock & menu", "finance", "discharge", ["finance.s.inventory.discharge"],
     ["finance:discharge", "finance:negative_stock"], "What each location received against what its sales discharged; stock below zero."),
    ("recipes", "Recipe integrity", "Stock & menu", "finance", "recipes", ["finance.s.inventory.recipes"], [],
     "Menu items without a recipe or with a recipe that does not add up."),
    ("stockstop", "Blocked by stock", "Stock & menu", "finance", "sales/stockstop", ["finance.s.sales.stockstop"], [],
     "The sales Business Central cannot post for want of stock."),
    ("doccontrol", "Document control", "Purchasing documents", "purchasing", "doccontrol",
     ["purchasing.s.doccontrol.nopo", "purchasing.s.doccontrol.transit"], ["purchasing:invoices"],
     "Invoices posted without a purchase order and transfers shipped, not received."),
    ("feed", "Posting follow-up", "Purchasing documents", "purchasing", "feed", ["purchasing.s.feed"], [],
     "Invoices received and not yet posted, by inputer."),
    ("emcpriv", "EMC privileges", "Access & data", "finance", "emcpriv", ["finance.s.emcpriv"], [],
     "Who holds which privileges in Simphony's EMC."),
    ("gaps", "Data quality · Finance", "Access & data", "finance", "gaps", ["finance.s.gaps"], ["finance:data_quality"],
     "The checks of a closed month and the postings made after it was frozen."),
    ("quality", "Data quality · Purchasing", "Access & data", "purchasing", "quality", ["purchasing.s.quality"], [],
     "Items, vendors and documents with missing or wrong data."),
]
GROUPS = ["Close & exceptions", "Sales & cash", "Fiscal", "Stock & menu", "Purchasing documents", "Access & data"]
BY_KEY = {c[0]: c for c in CONTROLS}
# the screens an account can be given or refused one by one (Admin → Accounts → Controls)
OVERRIDABLE = sorted({p for c in CONTROLS for p in c[5]})


def clean_overrides(v):
    """{"add": [...], "remove": [...]} of control tabs (their keys), valid ones only; tabs, not single screens."""
    v = v if isinstance(v, dict) else {}
    add = [k for k in dict.fromkeys(v.get("add") or []) if k in BY_KEY]
    rem = [k for k in dict.fromkeys(v.get("remove") or []) if k in BY_KEY and k not in add]
    return {"add": add, "remove": rem}


def apply_overrides(perms, ov):
    """A role's permissions with an account's own tabs given or taken away (before the data rights follow)."""
    held = set(perms or [])
    ov = clean_overrides(ov)
    for k in ov["add"]:
        held.update(BY_KEY[k][5])
    for k in ov["remove"]:
        held.difference_update(BY_KEY[k][5])
    return held


def holds(perms, c):
    return any(p in perms for p in c[5])


def tabs_for(perms):
    """The control tabs a person sees, in order."""
    P = set(perms or [])
    return [{"key": c[0], "label": c[1], "group": c[2], "tower": c[3], "hash": c[4], "about": c[7]}
            for c in CONTROLS if holds(P, c)]


def _match(source, wanted):
    origin = source.split(":", 1)[0]
    return any(w == source or w == origin + ":*" for w in wanted)


def overview(items, runs, tabs, company="", location="", today=None):
    """Each tab with its findings in the Action Center (open lines and cases, late, critical, owners) and the latest
    run of its control, and a state: ok, watch (open lines within their deadline) or problem (late or critical).
    items: the Action Center's lines (not grouped), cut here to the company and restaurant of the filters."""
    import actioncenter                                   # here: auth imports this file for the tabs alone
    today = today or date.today().isoformat()
    co, loc = (company or "").upper(), (location or "").upper()
    live = [x for x in items if x.get("active") and (not co or x["company"].upper() == co)
            and (not loc or (x.get("location") or "").upper() == loc)]
    out = []
    for t in tabs:
        c = BY_KEY[t["key"]]
        wanted = c[6]
        lines = [x for x in live if wanted and _match(x["source"], wanted)]
        cases = actioncenter.grouped(lines, today) if lines else []
        owners = {}
        for x in lines:
            for a in x.get("owner_accounts") or []:
                owners[a["name"]] = owners.get(a["name"], 0) + 1
        rs = [r for r in runs if wanted and (not co or str(r.get("company") or "").upper() == co)
              and _match(f"{'purchasing' if r.get('tower') == 'Purchasing' else 'finance'}:{r.get('source')}", wanted)]
        late = sum(1 for x in lines if x.get("overdue"))
        crit = sum(1 for x in lines if x.get("severity") == "critical")
        state = "none" if not wanted else "problem" if late or crit else "watch" if lines else "ok"
        out.append(dict(t, cases=len(cases), lines=len(lines), late=late, critical=crit,
                        owners=sorted(owners, key=lambda n: -owners[n])[:3],
                        oldest_due=min((x["due"] for x in lines if x.get("due")), default=None),
                        last_run=max((r.get("at") or "" for r in rs), default=None) or None, state=state,
                        sources=[w for w in wanted if not w.endswith(":*")]))
    return out


def places(items, scope=None):
    """{company: [restaurants]} the filters offer: where the controls found something, within the person's access."""
    out = {}
    for x in items:
        if x.get("company") and x.get("location"):
            out.setdefault(x["company"], set()).add(x["location"])
    for co, locs in ((scope or {}).get("locations") or {}).items():
        if co in out and locs != "*":
            allowed = {str(v).upper() for v in locs}
            out[co] = {v for v in out[co] if v.upper() in allowed}
    return {co: sorted(v) for co, v in sorted(out.items())}
