"""The screens of pulse, as a tree the roles are built from: tower → menu item → tabs.

A role holds screen permissions ("finance.s.kartela.ap", "purchasing.s.compare.savings", "platform.s.executive.sales");
the data rights the towers' servers check ("finance.ap.view", "finance.view" ...) follow from the screens a role
holds (GRANTS below), so a role is built by ticking screens and actions, never data rights.

Every screen also says whether it shows the whole company ("company") or can be cut to locations ("location").
A person whose access is limited to some locations of a company (Admin → Accounts → access) does not get the
company screens of that company: they are hidden in the menus and refused by the servers.

The tab keys are the data-t of the tower's tab bars; menu keys are the data-view of the menu buttons; layout.js uses
them to hide what a role does not hold.
"""

# (menu key, label, menu group, tab bar id or None, [(tab key, label, kind, grants)], kind, grants)
# kind: "company" or "location"; grants: data rights the screen needs on the server (besides the tower's view).
FINANCE = [
    ("overview", "Executive overview", "Overview", "ovFTabs", [
        ("overview", "Overview", "company", ["finance.pl.view", "finance.bs.view", "finance.cash.view",
                                             "finance.ap.view", "finance.ar.view"]),
        ("loc", "Location intelligence", "location", ["finance.pl.view"]),
        ("today", "Today", "location", [])]),
    ("group", "Group view", "Overview", None, [], "company", ["finance.pl.view", "finance.bs.view"]),
    ("sales", "Sales", "Marketing & Sales", "slTabs", [
        ("main", "Sales", "location", []),
        ("loc", "Location intelligence", "location", []),
        ("prices", "Menu prices", "location", []),
        ("menu", "Menu engineering", "location", []),
        ("menucost", "Menu & food cost", "location", []),
        ("chanprofit", "Channel profitability", "location", []),
        # Price simulator (Geri, 24 Nov 2026): a new price on one channel or more, its sales and margin, and the price
        # Pulse suggests per item and channel from the class, the cost target, the commission and the competitors
        ("pricing", "Price simulator", "location", []),
        # the plan for a future period with targets, out of the simulator into a tab of its own (Geri, 13 Dec 2026, v2.1)
        ("priceplan", "Price plan", "location", []),
        # the sales BC cannot post for want of stock (open assembly orders), and what today's Simphony sales will block
        ("stockstop", "Blocked by stock", "location", []),
        # SevenRooms reservations, covers and feedback against Simphony's checks
        ("sevenrooms", "SevenRooms ↔ Simphony", "location", []),
        # Live target (Geri, 22 Dec 2026): each restaurant's sales of the day against its daily target from the approved
        # budget, for the restaurant managers (their restaurants only)
        ("livetarget", "Live target", "location", []),
        # Bonus management (Geri, 22 Nov 2026): every unit's monthly bonus scorecard, plans and payout. Restricted: the
        # CEO and the Administrator only (permissions.RESTRICTED); a company screen, refused to a person limited to
        # some locations
        ("bonus", "Bonus management", "company", [])]),
    # Marketing (Geri, 23 Nov 2026): nl360's RHG Performance dashboard read into pulse: ads, Google Business Profile, organic
    # social, by brand and month (marketing.py)
    ("marketing", "Marketing", "Marketing & Sales", "mkTabs", [
        # Campaigns (Geri, 25 Nov 2026): did the campaigns work? nl360 against Simphony's sales (mkkpi.py)
        ("campaigns", "Campaigns", "company", []),
        ("overview", "Overview", "company", []),
        ("ads", "Ads", "company", []),
        ("gbp", "Google Business Profile", "company", []),
        ("social", "Social media", "company", []),
        ("data", "Data & connection", "company", [])]),
    # People & Productivity: Odoo HR (workforce, attendances, planning) against Simphony's sales and BC's personnel cost
    ("people", "People & Productivity", "People & Productivity", "ppTabs", [
        ("workforce", "Workforce", "location", []),
        ("productivity", "Labour productivity", "location", []),
        ("scheduling", "Scheduling & attendance", "location", []),
        ("personnel", "Personnel cost", "location", ["finance.pl.view"]),
        ("quality", "HR data quality", "location", [])]),
    # Operations & Food Safety: Crunchtime Ops Execution (checklists, food safety logs, waste and yield, sensors)
    ("opsexec", "Operations & Food Safety", "Operations & Food Safety", "oxTabs", [
        ("overview", "Overview", "location", []),
        ("checklists", "Checklists & tasks", "location", []),
        ("foodsafety", "Food safety", "location", []),
        ("waste", "Waste & yield", "location", []),
        ("forms", "Forms & coverage", "location", [])]),
    ("pl", "Financial statements", "Statements", "stTabs", [
        ("pl", "Profit & loss", "company", ["finance.pl.view"]),
        ("bs", "Balance sheet", "company", ["finance.bs.view"]),
        ("liquidity", "Liquidity & capital", "company", ["finance.bs.view"]),
        ("treasury", "Cash flow & treasury", "company", ["finance.treasury.view", "finance.cash.view"])]),
    ("gl", "G/L entries", "Statements", None, [], "company", ["finance.gl.view"]),
    ("cash", "Cash & bank", "Working capital", "clTabs", [
        ("main", "Cash & bank", "company", ["finance.cash.view"]),
        ("loc", "Location intelligence", "location", ["finance.cash.view"])]),
    ("kartela", "Kartela", "Working capital", "kaTabs", [
        ("ap", "Accounts payable", "company", ["finance.ap.view"]),
        ("ar", "Accounts receivable", "company", ["finance.ar.view"]),
        ("loc", "Location intelligence", "location", ["finance.ap.view", "finance.ar.view"]),
        ("sup", "Suppliers & stock", "company", ["finance.ap.view"])]),
    ("fiscal", "Fiscal vs BC", "Working capital", "fbTabs", [
        ("fiscal", "Fiscal purchases vs BC", "company", ["finance.ap.view"]),
        ("fsales", "Fiscal sales vs BC", "company", ["finance.ar.view"])]),
    ("inventory", "Inventory", "Working capital", "invTabs", [
        ("overview", "Overview", "company", ["finance.inventory.view"]),
        ("loc", "Location intelligence", "location", ["finance.inventory.view"]),
        ("sku", "SKU planning", "location", ["finance.inventory.view"]),
        # stock above the maximum or not moving, to a location short of it (Geri, 14 Dec 2026)
        ("transfers", "Transfer suggestions", "location", ["finance.inventory.view"]),
        ("typology", "Typology & turnover", "location", ["finance.inventory.view"]),
        ("recipes", "Recipe integrity", "location", ["finance.inventory.view"]),   # cut to their locations (14 Dec 2026)
        ("discharge", "Received vs discharged", "location", ["finance.inventory.view"]),
        # Item cards: stock by location (every warehouse, for everyone holding it) and the card checks (company)
        ("itemmaster", "Item cards", "location", ["finance.inventory.view"]),
        ("movement", "Movement & dead stock", "location", ["finance.inventory.view"]),
        ("stockcount", "Stock count analysis", "location", ["finance.inventory.view"]),
        # count differences by category against the waste allowance, every month (the SIN KPI workbook, automated)
        ("shrinkage", "Shrinkage KPIs", "location", ["finance.inventory.view"]),
        ("stockwc", "Stock & working capital", "company", ["finance.inventory.view", "purchasing.view"]),
        ("invcharts", "Inventory charts", "location", ["finance.inventory.view"])]),
    ("budget", "Budget & forecast", "Planning", "bgTabs", [
        ("budget", "Budget & forecast", "company", ["finance.pl.view"]),
        ("loc", "Location intelligence", "location", ["finance.pl.view"]),
        ("build", "Build the budget", "company", ["finance.pl.view"])]),
    ("assets", "Fixed assets", "Planning", "faTabs", [
        ("main", "Fixed assets", "company", ["finance.assets.view"]),
        ("loc", "Location intelligence", "location", ["finance.assets.view"])]),
    ("closing", "Month-end close", "Control", None, [], "company", []),
    ("register", "Exceptions register", "Control", None, [], "location", []),
    ("salesrec", "Simphony ↔ BC", "Control", None, [], "location", []),
    ("receipts", "Takings POS ↔ BC", "Control", None, [], "location", ["finance.cash.view"]),
    ("billyrec", "Simphony ↔ Billy", "Control", None, [], "location", []),
    ("emcpriv", "EMC privileges", "Control", None, [], "company", []),
    ("gaps", "Data quality & reconciliation", "System", None, [], "company", []),
    ("settings", "Settings", "System", None, [], "company", []),
]

PURCHASING = [
    ("overview", "Overview", "Overview", "ovTabs", [
        ("overview", "Overview", "location", ["purchasing.spend.view"]),
        ("loc", "Location intelligence", "location", ["purchasing.spend.view"]),
        ("today", "Today", "location", ["purchasing.spend.view"])]),
    # Live operations in two tabs (Geri, 22 Nov 2026): the requisitions and orders carried out, by location; the
    # purchase orders against the quantities the system recommended (poreco.py)
    ("live", "Live operations", "Overview", "lvTabs", [
        ("carried", "Requisitions carried out", "location", ["purchasing.spend.view"]),
        ("poreco", "Orders vs recommendation", "company", ["purchasing.spend.view"])]),
    ("reqs", "Buying", "Buying & prices", "byTabs", [
        ("reqs", "Requisitions", "location", ["purchasing.orders.view"]),
        ("po", "Purchase orders", "location", ["purchasing.orders.view"]),
        # the import purchase approval form, from BC to the signatures (Geri, 9 Dec 2026; importpo.py)
        ("importpo", "Import orders", "company", ["purchasing.orders.view"]),
        ("invoices", "Invoices", "location", ["purchasing.invoices.view"]),
        ("streams", "Purchase types", "location", ["purchasing.spend.view"]),
        ("services", "Services & CAPEX", "location", ["purchasing.spend.view"]),
        ("buyloc", "Location intelligence", "location", ["purchasing.spend.view"]),
        ("buycharts", "Purchasing charts", "location", ["purchasing.spend.view"])]),
    ("compare", "Prices & contracts", "Buying & prices", "pcTabs", [
        ("compare", "Comparisons", "location", ["purchasing.prices.view"]),
        ("contracts", "Contract prices", "location", ["purchasing.prices.view"]),
        ("savings", "Price savings", "location", ["purchasing.prices.view"]),
        ("prices", "Price changes", "location", ["purchasing.prices.view"]),
        ("locations", "Location prices", "location", ["purchasing.prices.view"]),
        ("items", "Item history", "location", ["purchasing.prices.view"]),
        ("negotiations", "Negotiations", "company", ["purchasing.prices.view"]),
        # two suppliers' prices for the same items (Geri, 10 Dec 2026; supcmp.py)
        ("supcmp", "Supplier comparison", "company", ["purchasing.prices.view"])]),
    ("register", "Exceptions register", "Control", None, [], "location", []),
    # documents left half-way: invoices posted without a purchase order and transfers shipped and not received.
    # Moved here from Finance (Geri, 22 Nov 2026); Invoices without PO, a screen of its own before, is its first tab
    ("doccontrol", "Document control", "Control", "dkTabs", [
        ("nopo", "Invoices without PO", "company", ["purchasing.invoices.view"]),
        ("transit", "Transfers in transit", "location", [])]),
    ("feed", "Posting follow-up", "Control", None, [], "location", ["purchasing.invoices.view"]),
    ("suppliers", "Supplier performance", "Performance", "spTabs", [
        ("suppliers", "Supplier performance", "location", ["purchasing.spend.view"]),
        ("suploc", "Location intelligence", "location", ["purchasing.spend.view"]),
        ("supco", "Whole company", "location", ["purchasing.spend.view"])]),
    ("purchasers", "Purchaser performance", "Performance", None, [], "company", ["purchasing.spend.view"]),
    ("users", "User performance", "Performance", None, [], "company", []),
    ("reports", "Reports", "Performance", None, [], "location", []),
    ("quality", "Data quality", "System", None, [], "location", ["purchasing.quality.view"]),
    ("gaps", "Data availability", "System", None, [], "company", []),
    ("settings", "Settings", "System", None, [], "company", []),
]

PLATFORM = [
    ("control", "Control center", "Platform", None, [], "company", []),
    ("executive", "Executive dashboard", "Platform", "tabs", [
        ("overview", "Executive KPIs", "company", ["finance.view", "finance.pl.view", "finance.bs.view",
                                                   "purchasing.view"]),
        ("sales", "Sales", "company", ["finance.view", "finance.pl.view"]),
        ("labor", "Labour cost", "company", ["finance.view", "finance.pl.view"]),
        ("food", "Food cost", "company", ["finance.view", "finance.pl.view"]),
        ("budget", "Budget", "company", ["finance.view", "finance.pl.view"]),
        ("balance", "Balance & capital", "company", ["finance.view", "finance.bs.view"]),
        ("purchasing", "Purchasing", "company", ["purchasing.view"]),
        ("locations", "Location intelligence", "location", ["finance.view"]),
        # Audit (Geri, 22 Nov 2026): each restaurant against its budget, the costs over it, the items whose dearer
        # prices took the margin, and the decisions for the CEO, COO and CFO
        ("audit", "Audit", "company", ["finance.view", "finance.pl.view"]),
        # Location intelligence in parts (Geri, 14 Nov 2026): the tab itself is the restaurants (squares, Compare, each
        # restaurant's operations from Simphony); each part below adds one layer. Not tabs of the page: the keys
        # "locations.<part>" only give the permissions platform.s.executive.locations.<part>.
        ("locations.company_sales", "Location intelligence · whole company: sales", "company", ["finance.view"]),
        ("locations.company_pl", "Location intelligence · whole company: P&L", "company",
         ["finance.view", "finance.pl.view"]),
        ("locations.pl", "Location intelligence · P&L by restaurant", "location", ["finance.view", "finance.pl.view"]),
        ("locations.bc_sales", "Location intelligence · sales posted in BC", "location", ["finance.view"]),
        ("locations.purch_inv", "Location intelligence · purchasing and inventory", "location", ["finance.view"])]),
    # Executive Action Center: every control's items with their owner, SLA deadline and progress (actioncenter.py)
    ("actions", "Executive Action Center", "Platform", "acTabs", [
        ("executive", "Executive view", "company", []),
        ("departments", "Departments", "company", []),
        ("mine", "My items", "location", []),
        ("unicorn", "Unicorn's tasks", "company", []),
        ("matrix", "SLA & responsibility matrix", "company", [])]),
    # Contracts & SOPs (/documents): RHG-KONTRATA and RHG-Politika on SharePoint, by their columns. Confidential: the
    # Administrator role does not get it by itself (permissions.NOT_FOR_ADMIN); a role gets it only when ticked.
    ("documents", "Contracts & SOPs", "Platform", "dcTabs", [
        ("contracts", "Contracts", "company", []),
        ("policies", "Policies & SOPs", "company", []),
        ("libraries", "Libraries", "company", [])]),
    # Tenders & procurement (/tenders): the public tenders of APP that RHG could bid for (tenders.py)
    ("tenders", "Tenders & procurement", "Platform", "tdTabs", [
        ("tenders", "Tenders", "company", []),
        ("winners", "Who wins", "company", []),
        ("keywords", "Keywords (change them)", "company", [])]),
]
# the parts of Location intelligence (Executive dashboard), as above
LI_PARTS = ("company_sales", "company_pl", "pl", "bc_sales", "purch_inv")

TOWERS = (("finance", "Finance & Inventory", FINANCE), ("purchasing", "Purchasing", PURCHASING),
          ("platform", "Platform", PLATFORM))


def catalogue():
    """[{app, label, menus: [{key, label, group, bar, kind, tabs: [{key, label, kind}]}]}] for the admin and layout.js."""
    out = []
    for app, label, menus in TOWERS:
        ms = []
        for key, mlabel, group, bar, tabs, *rest in menus:
            m = {"key": f"{app}.s.{key}", "view": key, "label": mlabel, "group": group, "bar": bar,
                 "kind": rest[0] if rest else None,
                 "tabs": [{"key": f"{app}.s.{key}.{t[0]}", "tab": t[0], "label": t[1], "kind": t[2]} for t in tabs]}
            ms.append(m)
        out.append({"app": app, "label": label, "menus": ms})
    return out


def _all():
    """{permission: (label, kind, grants)} of every screen that can be ticked (menus without tabs, and tabs)."""
    out = {}
    for app, label, menus in TOWERS:
        for key, mlabel, group, bar, tabs, *rest in menus:
            if tabs:
                for t in tabs:
                    out[f"{app}.s.{key}.{t[0]}"] = (f"{label} › {mlabel} › {t[1]}", t[2], list(t[3]))
            else:
                out[f"{app}.s.{key}"] = (f"{label} › {mlabel}", rest[0], list(rest[1]))
    return out


SCREENS = _all()


def grants(perms):
    """The data rights that follow from the screens held: the tower's view right for each tower with a screen, and
    the screens' own grants."""
    out = set()
    for p in perms:
        s = SCREENS.get(p)
        if not s:
            continue
        app = p.split(".", 1)[0]
        if app in ("finance", "purchasing"):
            out.add(f"{app}.view")
        out.update(s[2])
    return out


def company_screens():
    return {p for p, s in SCREENS.items() if s[1] == "company"}
