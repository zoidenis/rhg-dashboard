"""The permission catalogue for every RHG application.

A permission is "<app>.<area>.<action>". Roles are named bundles of them, so a
new report is added by listing its permissions here - no change to the apps.

The two control towers used to carry their own role tables, and they disagreed:
Finance had a "closing" right Purchasing never had. Those tables are merged here,
and the old role names keep working so existing accounts map across cleanly.
"""

# ---------------------------------------------------------------- catalogue
PERMISSIONS = {
    # --- Finance & Inventory
    "finance.view":            "Open the Finance control tower",
    "finance.pl.view":         "Profit and loss",
    "finance.bs.view":         "Balance sheet",
    "finance.ap.view":         "Payables and ageing",
    "finance.ar.view":         "Receivables and ageing",
    "finance.cash.view":       "Cash and bank",
    "finance.treasury.view":   "Treasury",
    "finance.assets.view":     "Fixed assets",
    "finance.inventory.view":  "Inventory and stock",
    "finance.gl.view":         "General ledger detail",
    "finance.actions.manage":  "Create and update finance actions",
    "finance.closing.manage":  "Tick and sign off closing tasks",
    "finance.settings.manage": "Change thresholds and owners",
    "finance.export":          "Export finance data",

    # --- Purchasing
    "purchasing.view":            "Open the Purchasing control tower",
    "purchasing.spend.view":      "Spend and suppliers",
    "purchasing.prices.view":     "Price movements",
    "purchasing.orders.view":     "Purchase orders",
    "purchasing.invoices.view":   "Invoices",
    "purchasing.quality.view":    "Quality and compliance",
    "purchasing.actions.manage":  "Create and update purchasing actions",
    "purchasing.settings.manage": "Change purchasing thresholds",
    "purchasing.export":          "Export purchasing data",
    "purchasing.negotiations.edit": "Enter proposed prices and negotiation scenarios",
    "purchasing.importpo.prepare": "Prepare import order forms and send them for approval",
    "purchasing.importpo.verify":  "Verify the consumption of an import order form (Cost Controller)",
    "purchasing.importpo.approve": "Approve import order forms (Head of purchasing) and set their thresholds",
    "purchasing.importpo.cfo":     "Approve import order forms as CFO (exceptions and large orders)",
    "finance.budget.edit":        "Build and change the budget (draft, send for review)",
    "finance.budget.approve":     "Approve or reopen the budget, the version exported for Business Central",

    # --- Layout of the towers (drag and drop, hiding sections)
    "layout.personal":       "Rearrange and hide sections for yourself",
    "layout.roles.manage":   "Set the sections each role sees, and their order",

    # --- Unicorn, the business analyst (morning brief and chat; for management)
    "unicorn.use":           "Talk to Unicorn, the business analyst: the morning brief and the chat",
    "unicorn.decisions.approve": "Approve or refuse Unicorn's proposals, own and close the actions and findings",
    "unicorn.rules.manage":  "Change Unicorn's rules library: thresholds, policies, approved decisions",
    "actioncenter.manage":   "Executive Action Center: change the SLA matrix, the responsibility matrix and the emails",

    # --- Scheduled reports (any screen of pulse sent by email, as each recipient sees it)
    "reports.manage":        "Schedule screens as email reports and choose who receives them",

    # --- Microsoft 365 (read with the Entra ID app; a link opens only what the person's own account may see)
    "m365.home.view":        "RHG Home: the SharePoint navigation register in the Control center",

    # --- RHG Work (/work/: tasks, requests, routines, projects). Who sees what inside it is set there, by membership
    "work.use":              "Open RHG Work",
    "work.admin":            "RHG Work: units, memberships, where requests go, integrations (no access to restricted work)",

    # --- Platform
    "admin.users.manage":    "Create, edit and disable accounts",
    "admin.roles.manage":    "Change what roles are allowed to do",
    "admin.audit.view":      "Read the audit trail",
    "admin.sessions.manage": "See and revoke active sessions",
}

# ---------------------------------------------------------------- screens and actions
# Roles are built from SCREENS (what can be opened: tower → menu item → tab, screens.py) and ACTIONS (what can be
# done). The data rights above ("finance.ap.view", "finance.view" ...) are what the towers' servers check; they
# follow from the screens a role holds (screens.grants) and are no longer ticked by hand.
import screens  # noqa: E402

DATA_RIGHTS = [p for p in PERMISSIONS if p.endswith(".view") and not p.startswith("admin.")]
ACTIONS = {
    "finance.export": "Finance: export (CSV, Excel, PDF)",
    "finance.actions.manage": "Finance: create and update actions",
    "finance.closing.manage": "Finance: tick and sign off closing tasks",
    "finance.settings.manage": "Finance: change thresholds, owners and email settings",
    "purchasing.export": "Purchasing: export (CSV, Excel, PDF)",
    "purchasing.actions.manage": "Purchasing: create and update actions",
    "purchasing.settings.manage": "Purchasing: change thresholds and email settings",
    "purchasing.negotiations.edit": "Purchasing: enter proposed prices and negotiation scenarios (Negotiations)",
    "purchasing.importpo.prepare": "Purchasing: prepare import order forms and send them (Buying → Import orders)",
    "purchasing.importpo.verify": "Purchasing: verify the consumption of import order forms (Cost Controller)",
    "purchasing.importpo.approve": "Purchasing: approve import order forms (Head of purchasing), their thresholds",
    "purchasing.importpo.cfo": "Purchasing: approve import order forms as CFO (exceptions, large orders)",
    "finance.budget.edit": "Finance: build and change the budget (Budget & forecast → Build the budget)",
    "finance.budget.approve": "Finance: approve or reopen the budget; only the approved version is exported for BC",
    "unicorn.use": "Unicorn, the business analyst: the morning brief and the chat",
    "unicorn.decisions.approve": "Unicorn: approve or refuse its proposals, own and close actions and findings",
    "unicorn.rules.manage": "Unicorn: change the rules library (thresholds, policies, approved decisions)",
    "actioncenter.manage": "Executive Action Center: SLA and responsibility matrices, deadlines, the daily email",
    "reports.manage": "Scheduled reports: send screens by email, choose how often and to whom",
    "m365.home.view": "RHG Home: see the SharePoint navigation register (Regjistri Navigimit) in the Control center",
    "work.use": "RHG Work: open it (what each person sees there follows their memberships in RHG Work)",
    "work.admin": "RHG Work: units, memberships, where requests go, integrations (no access to restricted work)",
    "layout.personal": "Rearrange and hide sections for yourself",
    "layout.roles.manage": "Set the sections each role sees, and their order",
    "admin.users.manage": "Administration: create, edit and disable accounts, and their access",
    "admin.roles.manage": "Administration: roles and permissions",
    "admin.audit.view": "Administration: read the audit trail",
    "admin.sessions.manage": "Administration: see and revoke active sessions",
}
for _p, (_label, _kind, _g) in screens.SCREENS.items():
    PERMISSIONS[_p] = _label

# Screens the Administrator role does not hold by itself (contracts are confidential): a role holds them only when
# they are ticked for it in Roles & permissions; the accounts named in M365_DOCS_USERS keep them as before.
CONFIDENTIAL = ("platform.s.documents.",)          # never given by a default role or a migration either
NOT_FOR_ADMIN = {p for p in PERMISSIONS if p.startswith(CONFIDENTIAL)}
# Screens the Administrator holds but no other default role does, except the roles named for them (Geri, 22 Nov 2026:
# Bonus management only for the CEO and the Administrator). Left out of every bundle (_s), of the screens a legacy role
# gets from its data rights, and given once to the stored roles named here (ROLE_SCREENS, store.py); another role
# gets them only when an administrator ticks them in Roles & permissions.
RESTRICTED = ("finance.s.sales.bonus", "finance.s.marketing.data")
ROLE_SCREENS = {"finance.s.sales.bonus": ("CEO",),
                # Marketing → Data & connection (nl360's token, uploads): not for the read-only roles
                "finance.s.marketing.data": ("CEO", "CFO", "Finance director", "Marketing manager")}


def effective(perms):
    """What a role really holds: its screens and actions, and the data rights its screens bring."""
    held = set(perms or [])
    return sorted(held | screens.grants(held))


def screens_for_rights(rights):
    """For a role stored before screens existed: every screen whose data rights it already held."""
    rights = set(rights)
    out = []
    for p, (_l, _k, g) in screens.SCREENS.items():
        app = p.split(".", 1)[0]
        need = set(g) | ({f"{app}.view"} if app in ("finance", "purchasing") else set())
        if p == "platform.s.control":                       # it always showed whichever towers the role had
            if rights & {"finance.view", "purchasing.view"}:
                out.append(p)
            continue
        if app == "platform":
            need = set(g) or {"finance.view"}
        if need and need <= rights and not p.startswith(CONFIDENTIAL) and not p.startswith(RESTRICTED):
            out.append(p)
    return out


def _s(*prefixes, but=()):
    """The screens under the given prefixes (finance.s.kartela, purchasing.s ...), less those listed in but."""
    return [p for p in screens.SCREENS if any(p == x or p.startswith(x + ".") for x in prefixes)
            and not any(p == y or p.startswith(y + ".") for y in but) and not p.startswith(CONFIDENTIAL)
            and not p.startswith(RESTRICTED)]


_FIN_ALL = _s("finance.s")
_PUR_ALL = _s("purchasing.s")
_EXEC = _s("platform.s.executive")
_FIN_ACT = ["finance.export", "finance.actions.manage", "finance.closing.manage", "finance.settings.manage",
            "reports.manage", "finance.budget.edit", "finance.budget.approve"]
_PUR_ACT = ["purchasing.export", "purchasing.actions.manage", "purchasing.settings.manage", "reports.manage"]

# ---------------------------------------------------------------- roles
# The administration of RHG by department (Purchasing, Sales, Finance, HR), plus management. Each can be changed
# in Admin → Roles & permissions; a role missing here is added on start, one already stored is left as it is.
# system=True marks a role the user manager will not let anyone delete.
DEFAULT_ROLES = {
    "Administrator": {"department": "Management", "system": True,
                      "description": "Everything, including accounts, roles and the audit trail.",
                      "permissions": [p for p in PERMISSIONS if p not in NOT_FOR_ADMIN]},
    # --- management
    "CEO": {"department": "Management", "system": False,
            "description": "Every screen of both towers and the executive dashboard; Unicorn; read only.",
            "permissions": _FIN_ALL + _PUR_ALL + _s("platform.s") + ["finance.export", "purchasing.export",
                                                                     "unicorn.use", "unicorn.decisions.approve",
                                                                     "unicorn.rules.manage", "layout.personal"]
                           + [p for p, roles in ROLE_SCREENS.items() if "CEO" in roles]},
    "COO": {"department": "Management", "system": False,
            "description": "Operations: sales, inventory, purchasing, the executive dashboard; Unicorn.",
            "permissions": _s("finance.s.overview", "finance.s.sales", "finance.s.inventory", "finance.s.budget")
                           + _PUR_ALL + _s("platform.s") + ["finance.export", "purchasing.export", "unicorn.use",
                                                             "unicorn.decisions.approve", "layout.personal"]},
    # --- finance
    "CFO": {"department": "Finance", "system": False,
            "description": "Finance in full with closing and thresholds, Purchasing to read, the executive "
                           "dashboard; Unicorn.",
            "permissions": _FIN_ALL + _PUR_ALL + _s("platform.s") + _FIN_ACT + ["purchasing.export",
                                                                                "admin.audit.view", "unicorn.use",
                                                                                "unicorn.decisions.approve",
                                                                                "unicorn.rules.manage", "layout.personal"]},
    "Finance director": {"department": "Finance", "system": False,
                         "description": "Finance in full, including closing and thresholds.",
                         "permissions": _FIN_ALL + _s("purchasing.s.doccontrol") + _EXEC + _FIN_ACT
                                        + ["layout.personal"]},
    "Chief accountant": {"department": "Finance", "system": False,
                         "description": "Statements, working capital, fiscal, fixed assets and closing; no "
                                        "thresholds.",
                         "permissions": _s("finance.s", but=("finance.s.settings", "finance.s.emcpriv"))
                                        + _s("purchasing.s.doccontrol") + ["finance.export", "finance.actions.manage", "finance.closing.manage"]},
    "Accountant": {"department": "Finance", "system": False,
                   "description": "Statements, G/L, Kartela, fiscal and fixed assets; actions; no closing.",
                   "permissions": _s("finance.s.pl", "finance.s.gl", "finance.s.kartela", "finance.s.fiscal",
                                     "finance.s.assets", "finance.s.gaps",
                                     "finance.s.salesrec", "finance.s.register")
                                  + ["finance.export", "finance.actions.manage"]},
    "AP & AR accountant": {"department": "Finance", "system": False,
                           "description": "Payables and receivables: Kartela AP and AR, suppliers & stock, fiscal "
                                          "purchases and sales, invoices without PO, sales.",
                           "permissions": ["finance.s.kartela.ap", "finance.s.kartela.ar", "finance.s.kartela.sup",
                                           "finance.s.kartela.loc", "finance.s.overview.today",
                                           "finance.s.fiscal.fiscal", "finance.s.fiscal.fsales",
                                           "finance.s.sales.main", "finance.s.sales.loc",
                                           "finance.s.salesrec", "finance.s.register",
                                           "purchasing.s.doccontrol.nopo", "purchasing.s.reqs.invoices",
                                           "finance.export", "finance.actions.manage"]},
    "Treasury": {"department": "Finance", "system": False,
                 "description": "Cash & bank, cash flow and treasury, payables and receivables to read.",
                 "permissions": _s("finance.s.cash") + ["finance.s.pl.treasury", "finance.s.kartela.ap",
                                                        "finance.s.kartela.ar", "finance.export"]},
    # --- purchasing
    "Purchasing director": {"department": "Purchasing", "system": False,
                            "description": "Purchasing in full, including thresholds; inventory to read.",
                            "permissions": _PUR_ALL + _s("finance.s.inventory") + _PUR_ACT
                                           + ["layout.personal"]},
    "Purchasing manager": {"department": "Purchasing", "system": False,
                           "description": "Purchasing screens and actions, savings and contracts; no thresholds.",
                           "permissions": _s("purchasing.s", but=("purchasing.s.settings",))
                                          + _s("finance.s.inventory.sku", "finance.s.inventory.loc")
                                          + ["finance.s.register", "purchasing.export", "purchasing.actions.manage"]},
    "Purchasing coordinator": {"department": "Purchasing", "system": False,
                               "description": "Requisitions, orders, invoices without PO, exceptions.",
                               "permissions": _s("purchasing.s.overview", "purchasing.s.reqs",
                                                 "purchasing.s.register", "purchasing.s.doccontrol",
                                                 "purchasing.s.feed")
                                              + ["purchasing.export", "purchasing.actions.manage"]},
    "Buyer": {"department": "Purchasing", "system": False,
              "description": "Buying, prices and contracts, supplier performance; actions.",
              "permissions": _s("purchasing.s.overview", "purchasing.s.reqs", "purchasing.s.compare",
                                "purchasing.s.suppliers", "purchasing.s.register")
                             + ["purchasing.export", "purchasing.actions.manage"]},
    "Cost controller": {"department": "Purchasing", "system": False,
                        "description": "Prices, savings, inventory, recipes, movement and SKU planning.",
                        "permissions": _s("purchasing.s.compare", "purchasing.s.overview", "purchasing.s.register",
                                          "purchasing.s.doccontrol.transit")
                                       + _s("finance.s.inventory") + ["finance.s.budget.budget", "finance.s.register",
                                                                       "platform.s.executive.food"]
                                       + ["finance.export", "purchasing.export"]},
    "Stock manager": {"department": "Purchasing", "system": False,
                      "description": "Inventory, movement, SKU planning, requisitions and orders at the locations.",
                      "permissions": _s("finance.s.inventory", but=("finance.s.inventory.stockwc",))
                                     + _s("purchasing.s.reqs.reqs", "purchasing.s.reqs.po", "purchasing.s.doccontrol.transit")
                                     + ["finance.s.register", "finance.export"]},
    "Inputer": {"department": "Purchasing", "system": False,
                "description": "Invoice entry in BC: invoices, invoices without PO, posting follow-up, fiscal "
                               "purchases.",
                "permissions": ["purchasing.s.reqs.invoices", "purchasing.s.doccontrol.nopo", "purchasing.s.feed",
                                "finance.s.fiscal.fiscal"]},
    # --- sales
    "Sales & operations director": {"department": "Sales", "system": False,
                                    "description": "Sales of every restaurant, location intelligence, budget, "
                                                   "the executive dashboard.",
                                    "permissions": _s("finance.s.sales", "finance.s.overview.loc",
                                                      "finance.s.overview.today", "finance.s.budget")
                                                   + _EXEC + ["finance.export", "layout.personal"]},
    "Unit manager": {"department": "Sales", "system": False,
                     "description": "One restaurant: its sales, today, stock and SKU planning (give the account "
                                    "its locations).",
                     "permissions": ["finance.s.sales.loc", "finance.s.sales.pricing", "finance.s.sales.livetarget",
                                     "finance.s.overview.today",
                                     "finance.s.inventory.loc", "finance.s.inventory.sku", "purchasing.s.overview.overview",
                                     "purchasing.s.reqs.reqs", "purchasing.s.reqs.po"]},
    "Sales analyst": {"department": "Sales", "system": False,
                      "description": "Sales, location intelligence (every restaurant, the company's sales and the "
                                     "sales posted in BC; no P&L, purchasing or stock) and the sales tabs of the "
                                     "executive dashboard.",
                      "permissions": _s("finance.s.sales", "finance.s.overview.loc")
                                     + ["platform.s.executive.sales", "platform.s.executive.locations",
                                        "platform.s.executive.locations.company_sales",
                                        "platform.s.executive.locations.bc_sales", "finance.export"]},
    "Marketing manager": {"department": "Marketing", "system": False,
                          "description": "Marketing: ads, Google Business Profile and social media of every brand (nl360's "
                                         "dashboard), and its connection.",
                          "permissions": _s("finance.s.marketing") + ["finance.export", "layout.personal"]},
    # --- HR
    "Food safety manager": {"department": "Sales", "system": False,
                            "description": "Food safety, waste and yield, checklists and forms of every restaurant "
                                           "(Crunchtime Ops Execution in Operations & Food Safety).",
                            "permissions": ["finance.view", "finance.s.opsexec.overview", "finance.s.opsexec.checklists",
                                            "finance.s.opsexec.foodsafety", "finance.s.opsexec.waste",
                                            "finance.s.opsexec.forms", "finance.export"]},
    "HR manager": {"department": "HR", "system": False,
                   "description": "Labour cost of every restaurant (executive dashboard); payroll is not in pulse.",
                   "permissions": ["platform.s.executive.labor", "platform.s.executive.locations",
                                   "platform.s.executive.locations.pl", "finance.view", "finance.pl.view",
                                   "finance.s.people.workforce", "finance.s.people.productivity",
                                   "finance.s.people.scheduling", "finance.s.people.personnel",
                                   "finance.s.people.quality"]},
    "Payroll specialist": {"department": "HR", "system": False,
                           "description": "Labour cost (executive dashboard).",
                           "permissions": ["platform.s.executive.labor"]},
    # --- read only
    "Viewer": {"department": "Management", "system": False,
               "description": "Read only, both towers, including exports.",
               "permissions": _FIN_ALL + _PUR_ALL + ["finance.export", "purchasing.export"]},
}
for _name, _spec in DEFAULT_ROLES.items():               # the restricted screens of the roles named for them
    for _p, _roles in ROLE_SCREENS.items():
        if _name in _roles and _p not in _spec["permissions"]:
            _spec["permissions"].append(_p)
# Screens added after the roles were stored: {new screen: the screen (or screens) whose holders get it once}.
ADDED_SCREENS = {"platform.s.executive.audit": "platform.s.executive.budget",
                 # Sales → Price simulator: whoever reads Menu engineering, and the unit managers (their restaurants)
                 "finance.s.sales.pricing": ("finance.s.sales.menu", "finance.s.sales.loc"),
                 # Sales → Price plan (13 Dec 2026): whoever held the Price simulator, where the plan was
                 "finance.s.sales.priceplan": "finance.s.sales.pricing",
                 # Live operations became two tabs: whoever held the screen gets both
                 "purchasing.s.live.carried": "purchasing.s.live", "purchasing.s.live.poreco": "purchasing.s.live",
                 "purchasing.s.purchasers": "purchasing.s.users", "finance.s.sales.prices": "finance.s.sales.main",
                 "finance.s.inventory.discharge": "finance.s.inventory.recipes",
                 # Inventory → Transfer suggestions (14 Dec 2026): whoever reads SKU planning
                 "finance.s.inventory.transfers": "finance.s.inventory.sku",
                 "finance.s.sales.menu": "finance.s.sales.prices",
                 "finance.s.sales.chanprofit": "finance.s.sales.main",
                 # Control → Simphony ↔ Billy: whoever reads Simphony ↔ BC
                 "finance.s.billyrec": "finance.s.salesrec",
                 # Control → Document control moved from Finance to Purchasing (22 Nov 2026): whoever held a tab in
                 # Finance holds it in Purchasing; Invoices without PO (Purchasing's screen of its own) is its first tab
                 "purchasing.s.doccontrol.nopo": ("purchasing.s.compliance", "finance.s.doccontrol.nopo"),
                 "purchasing.s.doccontrol.transit": ("finance.s.doccontrol.transit",),
                 # Control → EMC privileges (who can do what in Simphony): whoever holds Settings
                 "finance.s.emcpriv": "finance.s.settings",
                 # Sales → SevenRooms ↔ Simphony: whoever reads Sales
                 "finance.s.sales.sevenrooms": "finance.s.sales.main",
                 # Sales → Live target: whoever reads Sales, a restaurant's Location intelligence or Today
                 "finance.s.sales.livetarget": ("finance.s.sales.main", "finance.s.sales.loc", "finance.s.overview.today"),
                 # Sales → Menu & food cost: whoever reads Menu engineering
                 "finance.s.sales.menucost": "finance.s.sales.menu",
                 # the owners of exceptions: action center, recipe integrity (cost control, stock) and purchasing
                 "finance.s.register": ("finance.s.actions", "finance.s.exceptions", "finance.s.inventory.recipes",
                                        "purchasing.s.compare"),
                 # Exceptions + Action center → the Exceptions register (both towers); "#…" gives a screen given
                 # before once more, to the holders of other screens
                 "finance.s.register#merge": ("finance.s.actions", "finance.s.exceptions"),
                 "purchasing.s.register": ("purchasing.s.actions", "purchasing.s.exceptions", "purchasing.s.exceptions.list",
                                           "purchasing.s.exceptions.loc"),
                 # the sales reconciliation: whoever reads receivables or fiscal sales
                 "finance.s.salesrec": ("finance.s.kartela.ar", "finance.s.fiscal.fsales"),
                 # Liquidity & capital: whoever reads the balance sheet
                 "finance.s.pl.liquidity": "finance.s.pl.bs",
                 # Inventory → Inventory charts: whoever reads Movement & dead stock
                 "finance.s.inventory.invcharts": "finance.s.inventory.movement",
                 # Buying → Purchasing charts: whoever reads Purchase types
                 "purchasing.s.reqs.buycharts": "purchasing.s.reqs.streams",
                 # Executive dashboard → Balance & capital: whoever holds its Executive KPIs
                 "platform.s.executive.balance": "platform.s.executive.overview",
                 # takings POS ↔ BC: whoever reads the sales reconciliation or cash & bank
                 "finance.s.receipts": ("finance.s.salesrec", "finance.s.cash.main"),
                 # Inventory → Stock count analysis: whoever reads Movement & dead stock
                 "finance.s.inventory.stockcount": "finance.s.inventory.movement",
                 # Inventory → Shrinkage KPIs: whoever reads Stock count analysis
                 "finance.s.inventory.shrinkage": "finance.s.inventory.stockcount",
                 # Sales → Blocked by stock: for Sales and for Cost control (whoever reads Stock count analysis)
                 "finance.s.sales.stockstop": ("finance.s.sales.main", "finance.s.inventory.stockcount"),
                 # Supplier performance became three tabs: whoever held the screen gets all three
                 "purchasing.s.suppliers.suppliers": "purchasing.s.suppliers",
                 "purchasing.s.suppliers.suploc": "purchasing.s.suppliers",
                 "purchasing.s.suppliers.supco": "purchasing.s.suppliers",
                 # Prices & contracts → Negotiations: whoever reads Price savings; proposed prices: whoever manages
                 # purchasing actions (the Purchasing roles), Finance and management stay read-only
                 "purchasing.s.compare.negotiations": "purchasing.s.compare.savings",
                 # Prices & contracts → Item history: whoever reads the price changes or the location prices
                 "purchasing.s.compare.items": ("purchasing.s.compare.prices", "purchasing.s.compare.locations"),
                 # People & Productivity: whoever reads Sales or the P&L; the personnel cost: whoever reads the P&L or
                 # the Executive dashboard's labour cost (HR)
                 "finance.s.people.workforce": ("finance.s.sales.main", "finance.s.pl.pl", "platform.s.executive.labor"),
                 "finance.s.people.productivity": ("finance.s.sales.main", "finance.s.pl.pl", "platform.s.executive.labor"),
                 "finance.s.people.scheduling": ("finance.s.sales.main", "platform.s.executive.labor"),
                 "finance.s.people.quality": ("finance.s.sales.main", "platform.s.executive.labor"),
                 "finance.s.people.personnel": ("finance.s.pl.pl", "platform.s.executive.labor"),
                 # Operations & Food Safety: whoever reads Sales; food safety and waste also whoever reads shrinkage
                 "finance.s.opsexec.overview": ("finance.s.sales.main", "finance.s.pl.pl"),
                 "finance.s.opsexec.checklists": ("finance.s.sales.main",),
                 "finance.s.opsexec.foodsafety": ("finance.s.sales.main", "finance.s.inventory.shrinkage"),
                 "finance.s.opsexec.waste": ("finance.s.sales.main", "finance.s.inventory.shrinkage"),
                 "finance.s.opsexec.forms": ("finance.s.sales.main",),
                 "purchasing.negotiations.edit": "purchasing.actions.manage",
                 # Unicorn 2.0: whoever talks to Unicorn (management) approves its proposals and keeps its rules
                 "unicorn.decisions.approve": "unicorn.use",
                 "unicorn.rules.manage": "unicorn.use",
                 # Executive Action Center: management sees all of it and keeps its matrices; whoever works the
                 # registers (actions of a tower) sees the departments; everyone with a tower sees their own items
                 "platform.s.actions.executive": ("unicorn.use", "platform.s.control"),
                 "platform.s.actions.unicorn": "unicorn.use",
                 "platform.s.actions.matrix": ("unicorn.use", "finance.settings.manage", "purchasing.settings.manage"),
                 "actioncenter.manage": "unicorn.use",
                 "platform.s.actions.departments": ("unicorn.use", "finance.actions.manage", "purchasing.actions.manage"),
                 # anyone who opens a screen of pulse may own an item: their own items, once
                 "platform.s.actions.mine": tuple(k for k in screens.SCREENS if not k.startswith("platform.s.actions"))
                                            + ("unicorn.use",),
                 # Inventory → Item cards (was Item master control): with its stock by location it is also for the
                 # people of the warehouses, so whoever reads an inventory screen by location gets it once
                 "finance.s.inventory.itemmaster": ("finance.s.inventory.movement", "finance.s.inventory.sku",
                                                    "finance.s.inventory.loc", "finance.s.inventory.stockcount"),
                 # scheduled reports: whoever sets the towers' email settings
                 "reports.manage": ("finance.settings.manage", "purchasing.settings.manage"),
                 # the dashboard audit of 2026-11: "Today" stays only on the Executive overview (Finance) and the
                 # Overview (Purchasing); whoever held it on another screen gets the one that stays. P&L charts went
                 # into the P&L ("From revenue to EBITDA"); its holders get the P&L.
                 "finance.s.overview.today": ("finance.s.sales.today", "finance.s.cash.today", "finance.s.kartela.today",
                                              "finance.s.inventory.today", "finance.s.budget.today",
                                              "finance.s.assets.today"),
                 "purchasing.s.overview.today": ("purchasing.s.exceptions.today",),
                 # Location intelligence of the Executive dashboard in parts (14 Nov 2026): each part once to the roles
                 # whose other screens already show that kind of figure; the tab alone is the restaurants
                 "platform.s.executive.locations.company_sales": ("platform.s.executive.overview",
                                                                 "platform.s.executive.sales"),
                 "platform.s.executive.locations.company_pl": ("platform.s.executive.overview",),
                 "platform.s.executive.locations.pl": ("platform.s.executive.overview", "platform.s.executive.labor",
                                                       "platform.s.executive.food"),
                 "platform.s.executive.locations.bc_sales": ("platform.s.executive.overview", "platform.s.executive.sales",
                                                             "finance.s.salesrec", "finance.s.kartela.ar"),
                 "platform.s.executive.locations.purch_inv": ("platform.s.executive.overview",
                                                              "platform.s.executive.purchasing",
                                                              "finance.s.inventory.overview"),
                 "finance.s.pl.pl": ("finance.s.pl.charts",),
                 # Marketing (23 Nov 2026): management and whoever reads the sales or the Executive dashboard's sales; its
                 # connection (nl360's token, uploads): the roles of ROLE_SCREENS
                 "finance.s.marketing.overview": ("platform.s.executive.overview", "platform.s.executive.sales", "finance.s.sales.main"),
                 "finance.s.marketing.ads": ("platform.s.executive.overview", "platform.s.executive.sales", "finance.s.sales.main"),
                 "finance.s.marketing.gbp": ("platform.s.executive.overview", "platform.s.executive.sales", "finance.s.sales.main"),
                 "finance.s.marketing.social": ("platform.s.executive.overview", "platform.s.executive.sales", "finance.s.sales.main"),
                 # Marketing → Campaigns (25 Nov 2026): whoever reads the Marketing overview
                 "finance.s.marketing.campaigns": ("finance.s.marketing.overview", "platform.s.executive.overview",
                                                   "platform.s.executive.sales", "finance.s.sales.main"),
                 # Budget & forecast → Build the budget (26 Nov 2026): whoever reads the budget; Finance with the
                 # thresholds (CFO, Finance director) builds and approves it
                 "finance.s.budget.build": "finance.s.budget.budget",
                 "finance.budget.edit": "finance.settings.manage",
                 "finance.budget.approve": "finance.settings.manage",
                 # Buying → Import orders (9 Dec 2026): whoever reads the purchase orders and the cost controllers
                 # (Recipe integrity); prepare: who manages purchasing actions; verify: the cost controllers; approve:
                 # who sets the purchasing thresholds (Head of purchasing); CFO: who sets the finance thresholds
                 "purchasing.s.reqs.importpo": ("purchasing.s.reqs.po", "finance.s.inventory.recipes"),
                 "purchasing.importpo.prepare": "purchasing.actions.manage",
                 "purchasing.importpo.verify": "finance.s.inventory.recipes",
                 "purchasing.importpo.approve": "purchasing.settings.manage",
                 "purchasing.importpo.cfo": "finance.settings.manage",
                 # Prices & contracts → Supplier comparison (10 Dec 2026): whoever reads Negotiations or Price savings
                 "purchasing.s.compare.supcmp": ("purchasing.s.compare.negotiations", "purchasing.s.compare.savings")}
# Screens taken out of the catalogue: removed from every role once ADDED_SCREENS has passed them on.
REMOVED_SCREENS = ("purchasing.s.live", "finance.s.sales.today", "finance.s.cash.today", "finance.s.kartela.today", "finance.s.inventory.today",
                   "finance.s.budget.today", "finance.s.assets.today", "purchasing.s.exceptions.today",
                   "finance.s.pl.charts", "finance.s.actions", "finance.s.exceptions", "purchasing.s.actions",
                   "purchasing.s.exceptions", "purchasing.s.exceptions.list", "purchasing.s.exceptions.loc",
                   "finance.s.doccontrol.nopo", "finance.s.doccontrol.transit", "purchasing.s.compliance")

DEPARTMENTS = ["Management", "Finance", "Purchasing", "Sales", "Marketing", "HR", "IT", "Other"]

# Old per-app role names -> the merged role they become on import.
LEGACY_ROLE_MAP = {
    "Administrator": "Administrator",
    "CFO": "CFO",
    "Finance director": "Finance director",
    "Chief accountant": "Chief accountant",
    "Accountant": "Accountant",
    "Purchasing director": "Purchasing director",
    "Buyer": "Buyer",
    "Viewer": "Viewer",
}


def app_of(permission):
    return permission.split(".", 1)[0]


def valid(permission):
    return permission in PERMISSIONS
