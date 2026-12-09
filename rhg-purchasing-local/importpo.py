"""Buying → Import orders: the import purchase approval form (Formular Miratimi për Blerje Importi), filled from
Business Central and carried through its approvals in pulse.

Why (the form, 2 Dec 2026): in August 2026 3 kg of caviar were ordered on Assembly Consumption alone, about seven
months of use of a short-life product. Rule: no import quantity comes from one source. Every proposal compares the
purchases, the consumption BC recorded and the stock; when they do not agree the order stops until the Cost
Controller explains the difference. Required for every purchase order to a vendor in the import posting groups
(Vendor Posting Group HUAJ, Settings), as Geri decided (9 Dec 2026).

A form starts from an open purchase order in BC (its vendor, lines, currency and prices are read) or from a vendor and
items before the order exists (pulse proposes the quantities; the order number is linked later).

Section B, per item, all locations of the company (Item Ledger Entries), over the last N whole months (Settings, 6):
  purchases = Entry Type Purchase (returns net); recorded consumption = Assembly Consumption + Sale; adjustments
  (Negative / Positive Adjmt.) shown apart; transfers out of the receiving location (MAGAZINE) to the others;
  the same months a year earlier, and the months the order will cover a year earlier (seasonality);
  real consumption = opening stock + purchases − closing stock (the stock at a month end = today's stock less every
  movement after it); theoretical = the sales × today's recipes (Finance, theoretical.py).
  Since the stock comes from the same ledger, real − recorded = negative adjustments − positive ones − output: a
  large gap means stock leaves without a recipe (waste, counts) or counts correct the recipes, the caviar case.
  Match: difference = |recorded − real| ÷ real. Up to 10%: real is the basis; 10–20%: the lower of the two, with the
  reason; above 20%, or theoretical off by more than 20%, or no real consumption: stop, the Cost Controller verifies
  and sets the verified monthly consumption. Purchases come first when sources disagree (they rest on invoices).
Section C: quantity = a × b + c − d − e. a = verified monthly consumption (× seasonality when chosen); b = months
  covered = (lead time + days to the next order) ÷ 30.44; c = safety stock (Settings: days of use); d = stock now
  (every location); e = open purchase orders still to receive (other orders). h = (d + e + g) ÷ a months held after
  arrival; j: h ≤ 70% of the shelf life; at most 3 months for fresh and chilled, 6 for frozen and dry. An exception
  (promotion, shortage, MOQ) needs a written reason and the CFO.
Section D: price in the order's currency at BC's exchange rate (Currency Exchange Rates, in force today), against the
  last direct cost of the item card and the vendor's price list; landed cost = value + transport, customs, excise and
  other costs (estimates, allocated by value).
Section E: the risks, pulse proposes what the figures show (expiry from h against the shelf life, the currency).
Section F: prepared (Purchasing coordinator / manager) → verified (Cost controller, when a line stops) → approved
  (Head of purchasing) → CFO (exception, or above the CFO amount of Settings) → approved, approved with changed
  quantities, rejected or returned. Who prepared a form does not approve it. Every step is kept with its time.
Nothing is written to Business Central: the order is released there by hand after approval, and the signed PDF is
filed in SharePoint (RHG-Blerje → 06_Importe_dhe_Dogana) with the order's name.
"""
import base64
import io
import json
import math
import re
import sqlite3
import threading
import time
import traceback
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta

import auth
import config
import fx

DB_PATH = config.BASE_DIR / "data" / "importpo.db"
FILES_DIR = config.BASE_DIR / "data" / "importpo_files"
MONTH = 30.4375
DEFAULTS = {"window_months": 6, "diff_ok": 10.0, "diff_stop": 20.0, "max_cover_chilled": 3.0, "max_cover_frozen": 6.0,
            "shelf_pct": 70.0, "safety_days": 14.0, "reason_pct": 10.0, "cfo_amount": 0.0, "alt_offer_amount": 0.0,
            "next_order_days": 60.0, "posting_groups": "HUAJ"}
LIMITS = {"window_months": (3, 12), "diff_ok": (0, 100), "diff_stop": (0, 200), "max_cover_chilled": (0.25, 12),
          "max_cover_frozen": (0.25, 24), "shelf_pct": (10, 100), "safety_days": (0, 120), "reason_pct": (0, 100),
          "cfo_amount": (0, 1e12), "alt_offer_amount": (0, 1e12), "next_order_days": (0, 365)}
STATUSES = {"draft": "Draft", "verification": "Cost controller verifies", "approval": "Head of purchasing approves",
            "cfo": "CFO approves", "approved": "Approved", "rejected": "Rejected"}
RISKS = [("expiry", "Expiry and loss of the product"), ("storage", "Storage capacity and temperature at the warehouse"),
         ("menu", "Change of menu or recipe"), ("fx", "Exchange rate"), ("customs", "Delay at customs or in transport")]
LEVELS = ("Low", "Medium", "High")
STORAGE = {"chilled": "Fresh / chilled", "frozen": "Frozen / dry"}
FILE_TYPES = {"application/pdf": ".pdf", "image/png": ".png", "image/jpeg": ".jpg",
              "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": ".xlsx",
              "application/vnd.openxmlformats-officedocument.wordprocessingml.document": ".docx",
              "application/vnd.ms-outlook": ".msg", "message/rfc822": ".eml"}
MAX_FILE = 10 * 1024 * 1024
FROZEN_WORDS = ("FROZEN", "NGRIR", "KRIOGJEN", "SURGEL", "CONGEL")

_lock = threading.RLock()
_conn = None
_jobs, _stage = {}, {}
_vendors = {}


# ---------------------------------------------------------------- storage
def _db():
    global _conn
    if _conn is None:
        DB_PATH.parent.mkdir(exist_ok=True)
        _conn = sqlite3.connect(DB_PATH, check_same_thread=False)
        _conn.execute("PRAGMA journal_mode=WAL")
        _conn.executescript("""
            CREATE TABLE IF NOT EXISTS forms (
                id INTEGER PRIMARY KEY AUTOINCREMENT, company TEXT, po_no TEXT, vendor_no TEXT, vendor_name TEXT,
                status TEXT, created_by TEXT, created_user TEXT, created_email TEXT, created_at TEXT, updated_at TEXT,
                inputs TEXT, snapshot TEXT, decision TEXT);
            CREATE INDEX IF NOT EXISTS forms_po ON forms (company, po_no);
            CREATE TABLE IF NOT EXISTS events (
                id INTEGER PRIMARY KEY AUTOINCREMENT, form_id INTEGER, at TEXT, who TEXT, user TEXT, step TEXT,
                action TEXT, comment TEXT, data TEXT);
            CREATE TABLE IF NOT EXISTS files (
                id INTEGER PRIMARY KEY AUTOINCREMENT, form_id INTEGER, name TEXT, mime TEXT, size INTEGER,
                stored TEXT, who TEXT, at TEXT);
            CREATE TABLE IF NOT EXISTS memory (company TEXT, item TEXT, shelf_days REAL, storage TEXT, pack REAL,
                                               moq REAL, at TEXT, PRIMARY KEY (company, item));
            CREATE TABLE IF NOT EXISTS settings (k TEXT PRIMARY KEY, v TEXT);
        """)
    return _conn


def _now():
    return datetime.now().isoformat(timespec="seconds")


def _f(v, default=0.0):
    try:
        x = float(v)
        return x if math.isfinite(x) else default
    except (TypeError, ValueError):
        return default


def _opt(v):
    """A number typed by a person, or None when the field is empty."""
    if v is None or (isinstance(v, str) and not v.strip()):
        return None
    try:
        x = float(str(v).replace(",", "."))
        return x if math.isfinite(x) else None
    except (TypeError, ValueError):
        return None


def params():
    with _lock:
        row = _db().execute("SELECT v FROM settings WHERE k='params'").fetchone()
    held = json.loads(row[0]) if row else {}
    P = dict(DEFAULTS)
    for k, v in held.items():
        if k in DEFAULTS:
            P[k] = v
    return P


def save_params(patch, who):
    P = params()
    for k, v in (patch or {}).items():
        if k not in DEFAULTS:
            continue
        if k == "posting_groups":
            groups = [g.strip().upper() for g in str(v).split(",") if g.strip()]
            if not groups:
                raise ValueError("Name at least one vendor posting group (HUAJ).")
            P[k] = ", ".join(groups)[:200]
            continue
        x = _opt(v)
        lo, hi = LIMITS[k]
        if x is None or not lo <= x <= hi:
            raise ValueError(f"{k.replace('_', ' ')}: a number from {lo:g} to {hi:g}.")
        P[k] = int(x) if k == "window_months" else x
    if P["diff_ok"] > P["diff_stop"]:
        raise ValueError("The difference that stops an order must be at least the one that lets it go on.")
    with _lock:
        _db().execute("INSERT OR REPLACE INTO settings VALUES ('params', ?)", (json.dumps(P),))
        _db().execute("INSERT INTO events (form_id, at, who, user, step, action, comment, data) VALUES (0,?,?,?,?,?,?,?)",
                      (_now(), who, who, "settings", "settings", "", json.dumps(P)))
        _db().commit()
    return P


def groups_of(P):
    return {g.strip().upper() for g in str(P.get("posting_groups") or "").split(",") if g.strip()}


# ---------------------------------------------------------------- dates
def _ym(d):
    return f"{d.year}-{d.month:02d}"


def _shift(ym, k):
    y, m = int(ym[:4]), int(ym[5:7]) - 1 + k
    return f"{y + m // 12}-{m % 12 + 1:02d}"


def _first(ym):
    return date(int(ym[:4]), int(ym[5:7]), 1)


def _last(ym):
    return _first(_shift(ym, 1)) - timedelta(days=1)


def windows(today, n, arrival, cover_months):
    """The months of each window: base (the last n whole months), base a year earlier, and the months the order
    covers a year earlier (from the arrival month, as many whole months as it covers, at least 1, at most 12)."""
    cur = _ym(today)
    base = [_shift(cur, -n + i) for i in range(n)]
    ly = [_shift(m, -12) for m in base]
    k = max(1, min(12, int(math.ceil(cover_months or 1))))
    s0 = _shift(_ym(arrival), -12)
    season = [_shift(s0, i) for i in range(k) if _shift(s0, i) < cur]
    return {"base": base, "ly": ly, "season": season}


def lead_days(formula):
    """A BC date formula (Lead Time Calculation: 30D, 4W, 1M, 1Y) in days, or None."""
    m = re.fullmatch(r"\s*(\d+)\s*([DWMYdwmy])\s*", str(formula or ""))
    if not m:
        return None
    n, u = int(m.group(1)), m.group(2).upper()
    return float(n * {"D": 1, "W": 7, "M": 30, "Y": 365}[u])


# ---------------------------------------------------------------- reading Business Central
def _q(v):
    return str(v).replace("'", "''")


def _or(field, values):
    return " or ".join(f"{field} eq '{_q(v)}'" for v in values)


def vendors(client, company, P, max_age=1800):
    """The import vendors: Vendor Posting Group in the groups of Settings (HUAJ)."""
    key = (company, P["posting_groups"])
    hit = _vendors.get(key)
    if hit and time.time() - hit[0] < max_age:
        return hit[1]
    groups = sorted(groups_of(P))
    flt = " or ".join(f"Vendor_Posting_Group eq '{_q(g)}'" for g in groups)
    sel = ("No,Name,Country_Region_Code,Currency_Code,Lead_Time_Calculation,Shipment_Method_Code,"
           "Payment_Terms_Code,Purchaser_Code,Vendor_Posting_Group,Blocked")
    try:
        rows = client._get_all(client._url(company, config.BC_VENDOR_CARD_ENTITY), {"$filter": flt, "$select": sel})
    except Exception:                                                  # noqa: BLE001
        rows = client._get_all(client._url(company, config.BC_VENDOR_CARD_ENTITY), {"$filter": flt})
    out = {str(r.get("No")): {"no": str(r.get("No")), "name": r.get("Name") or "", "country": r.get("Country_Region_Code") or "",
                              "currency": r.get("Currency_Code") or "", "lead": r.get("Lead_Time_Calculation") or "",
                              "incoterms": r.get("Shipment_Method_Code") or "", "terms": r.get("Payment_Terms_Code") or "",
                              "purchaser": r.get("Purchaser_Code") or "", "group": r.get("Vendor_Posting_Group") or "",
                              "blocked": str(r.get("Blocked") or "").strip()}
           for r in rows if r.get("No")}
    _vendors[key] = (time.time(), out)
    return out


def read_po(client, company, po_no):
    """(header, lines) of one purchase order of page 50; (None, []) when BC has no such order."""
    rows = client._get_all(client._url(company, config.BC_PO_CARD_ENTITY),
                           {"$filter": f"Document_Type eq 'Order' and No eq '{_q(po_no)}'",
                            "$expand": config.BC_PO_LINES_PART})
    if not rows:
        return None, []
    r = rows[0]
    day = lambda v: (str(v or "")[:10] if v and not str(v).startswith("0001") else "")   # noqa: E731
    head = {"no": r.get("No") or "", "vendor_no": r.get("Buy_from_Vendor_No") or "",
            "vendor": r.get("Buy_from_Vendor_Name") or "", "country": r.get("Buy_from_Country_Region_Code") or "",
            "status": r.get("Status") or "", "purchaser": r.get("Purchaser_Code") or "",
            "location": r.get("Location_Code") or "", "order_date": day(r.get("Order_Date")),
            "document_date": day(r.get("Document_Date")), "requested": day(r.get("Requested_Receipt_Date")),
            "expected": day(r.get("Expected_Receipt_Date")), "promised": day(r.get("Promised_Receipt_Date")),
            "currency": r.get("Currency_Code") or "", "terms": r.get("Payment_Terms_Code") or "",
            "incoterms": r.get("Shipment_Method_Code") or "", "group": r.get("Vendor_Posting_Group") or "",
            "lead": r.get("Lead_Time_Calculation") or "", "prices_incl_vat": bool(r.get("Prices_Including_VAT"))}
    lines = []
    for ln in r.get(config.BC_PO_LINES_PART) or []:
        if str(ln.get("Type") or "").lower() != "item" or not ln.get("No"):
            continue
        qty, per = _f(ln.get("Quantity")), _f(ln.get("Qty_per_Unit_of_Measure")) or 1.0
        price = _f(ln.get("Direct_Unit_Cost"))
        amount = _f(ln.get("Line_Amount")) or qty * price
        lines.append({"item": str(ln.get("No")), "description": ln.get("Description") or "",
                      "uom": ln.get("Unit_of_Measure_Code") or "", "qty": qty, "per": per, "qty_base": qty * per,
                      "price": price, "price_base": (amount / (qty * per)) if qty else price / per,
                      "amount": amount, "location": ln.get("Location_Code") or head["location"],
                      "received": _f(ln.get("Quantity_Received")) * per, "expected": day(ln.get("Expected_Receipt_Date"))})
    return head, lines


def read_items(client, company, items):
    out = {}
    items = sorted(items)
    for i in range(0, len(items), 20):
        for r in client._get_all(client._url(company, config.BC_ITEMS_ENTITY), {
                "$filter": _or("No", items[i:i + 20]),
                "$select": "No,Description,Base_Unit_of_Measure,InventoryField,Unit_Cost,Last_Direct_Cost,"
                           "Item_Category_Group_3,Item_Category_Group_4,Item_Category_Group_5,Blocked"}):
            out[str(r.get("No"))] = {"description": (r.get("Description") or "").strip(),
                                     "uom": r.get("Base_Unit_of_Measure") or "", "stock": _f(r.get("InventoryField")),
                                     "unit_cost": _f(r.get("Unit_Cost")), "last_direct": _f(r.get("Last_Direct_Cost")),
                                     "group": " · ".join(x for x in (r.get("Item_Category_Group_4"),
                                                                    r.get("Item_Category_Group_5")) if x),
                                     "blocked": bool(r.get("Blocked"))}
    return out


def read_ledger(client, company, items, start):
    """Every item ledger entry of these items since start, oldest first."""
    rows, items = [], sorted(items)
    for i in range(0, len(items), 15):
        rows += client._get_all(client._url(company, config.BC_ILE_ENTITY), {
            "$filter": f"Posting_Date ge {start.isoformat()} and ({_or('Item_No', items[i:i + 15])})",
            "$select": "Entry_No,Entry_Type,Item_No,Posting_Date,Location_Code,Quantity,Cost_Amount_Actual,Document_No"})
    rows.sort(key=lambda r: (str(r.get("Posting_Date") or "")[:10], int(r.get("Entry_No") or 0)))
    return rows


def read_open_stock(client, company, items):
    """{item: {location: quantity}} from the open entries (Remaining Quantity not zero: a location below zero shows
    too, so the locations add up to the item card's inventory)."""
    out, items = {}, sorted(items)
    for i in range(0, len(items), 15):
        for r in client._get_all(client._url(company, config.BC_ILE_ENTITY), {
                "$filter": f"Remaining_Quantity ne 0 and ({_or('Item_No', items[i:i + 15])})",
                "$select": "Item_No,Location_Code,Remaining_Quantity"}):
            loc = out.setdefault(str(r.get("Item_No")), {})
            k = r.get("Location_Code") or "(no location)"
            loc[k] = loc.get(k, 0.0) + _f(r.get("Remaining_Quantity"))
    return out


WAREHOUSES = ("MAGAZINE", "CENTRAL")


def is_warehouse(location, receiving=""):
    """A warehouse of the company: the receiving location, MAGAZINE / CENTRAL, or a code naming a "MAGAZ…". A Sale
    there is a sale to a customer (the restaurants' POS sales are posted at the restaurants' own locations)."""
    loc = str(location or "").strip().upper()
    return bool(loc) and (loc == str(receiving or "").upper() or loc in WAREHOUSES or loc.startswith("MAGAZ"))


def monthly(rows, receiving):
    """{item: {month: {purchase, asm, sale, neg, pos, output, net, tout, wsale}}} and the last purchase of each item.
    tout = what the receiving location (MAGAZINE) sent to the other locations (transfers out, positive); wsale = the
    part of sale sold from a warehouse to a customer (is_warehouse)."""
    agg, last = {}, {}
    kinds = {"Purchase": "purchase", "Assembly Consumption": "asm", "Sale": "sale", "Negative Adjmt.": "neg",
             "Positive Adjmt.": "pos", "Assembly Output": "output", "Consumption": "asm", "Output": "output"}
    for r in rows:
        it, d, q = str(r.get("Item_No")), str(r.get("Posting_Date") or "")[:10], _f(r.get("Quantity"))
        et = str(r.get("Entry_Type") or "")
        m = agg.setdefault(it, {}).setdefault(d[:7], {"purchase": 0.0, "asm": 0.0, "sale": 0.0, "neg": 0.0, "pos": 0.0,
                                                       "output": 0.0, "net": 0.0, "tout": 0.0, "transfer": 0.0,
                                                       "wsale": 0.0})
        m["net"] += q
        k = kinds.get(et)
        if k in ("purchase", "pos", "output"):
            m[k] += q
        elif k in ("asm", "sale", "neg"):
            m[k] += -q
            if k == "sale" and is_warehouse(r.get("Location_Code"), receiving):
                m["wsale"] += -q
        elif et == "Transfer":
            m["transfer"] += q
            if q < 0 and receiving and str(r.get("Location_Code") or "").upper() == receiving.upper():
                m["tout"] += -q
        if et == "Purchase" and q > 0:
            last[it] = {"date": d, "qty": q, "cost": _f(r.get("Cost_Amount_Actual")),
                        "unit": _f(r.get("Cost_Amount_Actual")) / q, "document": r.get("Document_No") or ""}
    return agg, last


def open_orders(client, company, items, skip_po):
    """{item: [{order, vendor, qty (base, still to receive), expected, status}]} of every other open order."""
    out = {}
    for o in client.purchase_order_cards(company):
        if o.get("no") == skip_po:
            continue
        for ln in o.get("lines") or []:
            it = str(ln.get("no") or "")
            if it not in items or str(ln.get("type") or "").lower() != "item":
                continue
            left = (_f(ln.get("qty")) - _f(ln.get("received"))) * (_f(ln.get("qty_per_uom")) or 1.0)
            if left > 0:
                out.setdefault(it, []).append({"order": o.get("no") or "", "vendor": o.get("vendor") or "",
                                               "qty": round(left, 3), "expected": ln.get("expected") or o.get("expected") or "",
                                               "status": o.get("status") or "", "date": o.get("order_date") or ""})
    return out


def contract_prices(client, company, items, vendor_no):
    """{item: [price lines of this vendor valid today]} from the purchase price lists."""
    try:
        lines, _zero, _st = client.price_lines(company)
    except Exception:                                                  # noqa: BLE001
        return {}
    out = {}
    for x in lines or []:
        if str(x.get("item")) in items and (not vendor_no or str(x.get("vendor") or "") == vendor_no):
            out.setdefault(str(x["item"]), []).append({k: x.get(k) for k in ("price", "currency", "uom", "min_qty",
                                                                             "list", "starting", "ending", "line_disc")})
    return out


def rate_of(client, company, currency, local):
    """(rate in local currency for 1 unit, starting date, error) in force today, from BC's Currency Exchange Rates."""
    cur = (currency or "").upper()
    if not cur or cur == (local or "").upper():
        return 1.0, "", ""
    try:
        series, _skipped, errs = fx.parse(client.exchange_rates(company))
    except Exception as exc:                                           # noqa: BLE001
        return None, "", f"The exchange rates could not be read: {str(exc)[:160]}"
    r, d = fx.closing(series.get(cur) or [], date.today())
    if r is None:
        return None, "", (errs[0] if errs else f"BC has no exchange rate for {cur}.")
    return r, d.isoformat() if hasattr(d, "isoformat") else str(d), ""


def theoretical(company, items, a, b):
    """Finance's theoretical use (sales × recipes): the answer, or {"pending": true} / {"error"}."""
    url = config.FINANCE_URL.rstrip("/") + "/internal/theoretical?" + urllib.parse.urlencode(
        {"company": company, "items": ",".join(sorted(items)), "from": a.isoformat(), "to": b.isoformat()})
    req = urllib.request.Request(url, headers={"X-Service-Token": auth.SERVICE_TOKEN})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return json.loads(r.read() or b"{}")
    except (urllib.error.URLError, OSError, ValueError) as exc:
        return {"error": f"Finance could not be asked for the theoretical use: {str(exc)[:160]}"}


def read_snapshot(client, company, form, P, local, say=lambda s: None, today=None):
    """Everything the form needs from BC, for its order (or its vendor and items)."""
    today = today or date.today()
    inputs = json.loads(form["inputs"] or "{}")
    snap = {"read_at": _now(), "errors": [], "po": None, "lines": [], "today": today.isoformat(), "local": local}
    vend = {}
    try:
        vend = vendors(client, company, P)
    except Exception as exc:                                           # noqa: BLE001
        snap["errors"].append(f"Vendor cards: {str(exc)[:200]}")
    if form["po_no"]:
        say(f"Reading purchase order {form['po_no']}…")
        head, lines = read_po(client, company, form["po_no"])
        if head is None:
            snap["errors"].append(f"Business Central has no open purchase order {form['po_no']}.")
        snap["po"], snap["lines"] = head, lines
        vendor_no = (head or {}).get("vendor_no") or form["vendor_no"]
    else:
        vendor_no = form["vendor_no"]
    v = vend.get(vendor_no) or {}
    snap["vendor"] = v or {"no": vendor_no, "name": form["vendor_name"] or vendor_no}
    snap["import_vendor"] = bool(v) or str((snap["po"] or {}).get("group") or "").upper() in groups_of(P)
    items = {ln["item"] for ln in snap["lines"]} | set((inputs.get("lines") or {}).keys())
    items = sorted(i for i in items if i)
    snap["items_read"] = items
    receiving = (snap["po"] or {}).get("location") or (inputs.get("header") or {}).get("location") or "MAGAZINE"
    snap["receiving"] = receiving
    if not items:
        return snap
    say("Reading the item cards…")
    snap["cards"] = read_items(client, company, items)
    start = _first(_shift(_ym(today), -int(P["window_months"]) - 12))
    say(f"Reading the item ledger entries since {start.isoformat()}…")
    rows = read_ledger(client, company, items, start)
    agg, last = monthly(rows, receiving)
    snap["months"], snap["last_purchase"], snap["ledger_from"], snap["ledger_rows"] = agg, last, start.isoformat(), len(rows)
    snap["ledger"] = [[r.get("Entry_No"), str(r.get("Posting_Date") or "")[:10], r.get("Entry_Type") or "",
                       str(r.get("Item_No")), r.get("Location_Code") or "", _f(r.get("Quantity")),
                       _f(r.get("Cost_Amount_Actual")), r.get("Document_No") or ""] for r in rows[-20000:]]
    say("Reading the stock by location and the open purchase orders…")
    try:
        snap["by_location"] = read_open_stock(client, company, items)
    except Exception as exc:                                           # noqa: BLE001
        snap["by_location"], _ = {}, snap["errors"].append(f"Stock by location: {str(exc)[:200]}")
    try:
        snap["open_orders"] = open_orders(client, company, set(items), form["po_no"])
    except Exception as exc:                                           # noqa: BLE001
        snap["open_orders"], _ = {}, snap["errors"].append(f"Open purchase orders: {str(exc)[:200]}")
    snap["contracts"] = contract_prices(client, company, set(items), vendor_no)
    cur = (snap["po"] or {}).get("currency") or (inputs.get("header") or {}).get("currency") or v.get("currency") or ""
    rate, rate_day, err = rate_of(client, company, cur, local)
    snap["fx"] = {"currency": cur or local, "rate": rate, "date": rate_day, "error": err}
    base = windows(today, int(P["window_months"]), today, 1)["base"]
    snap["theory_period"] = [_first(base[0]).isoformat(), _last(base[-1]).isoformat()]
    snap["theory"] = {"pending": True}
    return snap


# ---------------------------------------------------------------- the form, worked out (pure: the tests feed it)
def _stock_end(months, now_stock, ym, cur):
    """The stock at the end of a month: today's stock less every movement after that month."""
    after = sum(v["net"] for m, v in months.items() if m > ym and m <= cur)
    return now_stock - after


def _window(months, now_stock, ms, cur):
    if not ms:
        return None
    pick = [months.get(m) or {} for m in ms]
    s = {k: sum(_f(p.get(k)) for p in pick) for k in ("purchase", "asm", "sale", "neg", "pos", "output", "tout", "wsale")}
    opening = _stock_end(months, now_stock, _shift(ms[0], -1), cur)
    closing = _stock_end(months, now_stock, ms[-1], cur)
    real = opening + s["purchase"] - closing
    n = len(ms)
    return {"from": _first(ms[0]).isoformat(), "to": _last(ms[-1]).isoformat(), "months": n,
            "purchases": round(s["purchase"], 3), "recorded": round(s["asm"] + s["sale"], 3), "asm": round(s["asm"], 3),
            "sale": round(s["sale"], 3), "neg": round(s["neg"], 3), "pos": round(s["pos"], 3),
            "output": round(s["output"], 3), "tout": round(s["tout"], 3), "wsale": round(s["wsale"], 3),
            "opening": round(opening, 3),
            "closing": round(closing, 3), "real": round(real, 3),
            "m": {k: round(v / n, 3) for k, v in (("purchases", s["purchase"]), ("recorded", s["asm"] + s["sale"]),
                                                  ("real", real), ("tout", s["tout"]), ("neg", s["neg"]))}}


def _pct(a, b):
    return None if not b or b <= 0 else round(abs(a - b) / b * 100, 1)


def suggest_storage(desc):
    return "frozen" if any(w in str(desc or "").upper() for w in FROZEN_WORDS) else ""


def evaluate(snap, inputs, P, memory=None, decision=None, verified=None):
    """The form worked out from what BC gave (snap) and what people entered (inputs): every section, the checks,
    what is missing before it can be sent, and whether the Cost Controller and the CFO must sign."""
    memory = memory or {}
    H = dict(inputs.get("header") or {})
    L = inputs.get("lines") or {}
    verified = verified if verified is not None else (inputs.get("verified") or {})
    today = date.fromisoformat(snap.get("today") or date.today().isoformat())
    cur_m = _ym(today)
    po = snap.get("po") or {}
    vend = snap.get("vendor") or {}
    local = snap.get("local") or "ALL"
    lead = _opt(H.get("lead_days"))
    if lead is None:
        lead = lead_days(po.get("lead") or vend.get("lead"))
    nxt = _opt(H.get("next_order_days"))
    if nxt is None:
        nxt = float(P["next_order_days"])
    cover = ((lead or 0) + (nxt or 0)) / MONTH
    arrival = today + timedelta(days=int(lead or 0))
    W = windows(today, int(P["window_months"]), arrival, cover)
    fxs = snap.get("fx") or {}
    rate = _opt(fxs.get("rate"))
    currency = fxs.get("currency") or local
    season_on = bool(H.get("season"))
    theory = snap.get("theory") or {}
    t_items = theory.get("items") or {}
    po_lines = {}
    for ln in snap.get("lines") or []:
        x = po_lines.setdefault(ln["item"], dict(ln, qty_base=0.0, amount=0.0, qty=0.0))
        x["qty_base"] += ln["qty_base"]
        x["amount"] += ln["amount"]
        x["qty"] += ln["qty"]
        x["price_base"] = x["amount"] / x["qty_base"] if x["qty_base"] else ln["price_base"]
    order = [ln["item"] for ln in snap.get("lines") or []]
    order = list(dict.fromkeys(order + sorted(k for k in L if k not in order)))
    lines, missing, approved = [], [], (decision or {}).get("qty") or {}
    for it in order:
        card = (snap.get("cards") or {}).get(it) or {}
        months = (snap.get("months") or {}).get(it) or {}
        now_stock = _f(card.get("stock"))
        li, mem, pl = L.get(it) or {}, memory.get(it) or {}, po_lines.get(it)
        w = _window(months, now_stock, W["base"], cur_m)
        ly = _window(months, now_stock, W["ly"], cur_m)
        se = _window(months, now_stock, W["season"], cur_m)
        t = t_items.get(it)
        theo = None
        if t is not None and (t.get("recipes") or t.get("direct")):
            theo = {"qty": t["qty"], "m": round(t["qty"] / w["months"], 3), "direct": t.get("direct"),
                    "via": t.get("via_recipes"), "recipes": t.get("recipes"), "top": t.get("top") or [],
                    "diff": _pct(t["qty"], w["real"])}
        diff = _pct(w["recorded"], w["real"])
        if w["real"] <= 0:
            status, basis, base_total = "no_basis", "none", 0.0
            why = "No real consumption in the months read (opening + purchases − closing is not above zero)."
        elif diff is not None and diff <= P["diff_ok"]:
            status, basis, base_total = "ok", "real", w["real"]
            why = f"Recorded consumption within {P['diff_ok']:g}% of the real one: the real consumption is the basis."
        elif diff is not None and diff <= P["diff_stop"]:
            status, basis, base_total = "lower", "lower", min(w["real"], w["recorded"])
            why = (f"Recorded and real consumption differ by {diff:g}% ({P['diff_ok']:g}–{P['diff_stop']:g}%): "
                   f"the lower of the two is the basis.")
        else:
            status, basis, base_total = "stop", "real", w["real"]
            why = (f"Recorded and real consumption differ by {diff:g}%, above {P['diff_stop']:g}%: the order stops until "
                   f"the Cost Controller verifies the recipes and the postings.")
        if status in ("ok", "lower") and theo and theo["diff"] is not None and theo["diff"] > P["diff_stop"]:
            status = "stop"
            why = (f"The theoretical use (sales × recipes) is {theo['diff']:g}% away from the real consumption, above "
                   f"{P['diff_stop']:g}%: the Cost Controller verifies the recipes before the order goes on.")
        base_m = base_total / w["months"] if w["months"] else 0.0
        factor = None
        if se and ly and se["m"]["real"] > 0 and ly["m"]["real"] > 0:
            factor = round(max(0.5, min(2.0, se["m"]["real"] / ly["m"]["real"])), 3)
        v = verified.get(it) or {}
        vm = _opt(v.get("monthly"))
        a = vm if vm is not None else base_m * (factor if season_on and factor else 1.0)
        if vm is not None:
            basis = "verified"
        safety = _opt(li.get("safety"))
        c = safety if safety is not None else a * float(P["safety_days"]) / MONTH
        d = now_stock
        e = sum(o["qty"] for o in (snap.get("open_orders") or {}).get(it) or [])
        f = max(0.0, a * cover + c - d - e)
        pack, moq = _opt(li.get("pack")) or _opt(mem.get("pack")), _opt(li.get("moq")) or _opt(mem.get("moq"))
        suggested = f
        if pack and pack > 0:
            suggested = math.ceil(f / pack - 1e-9) * pack
        if moq and 0 < suggested < moq:
            suggested = moq
        g_in = _opt(li.get("qty"))
        g = g_in if g_in is not None else (pl["qty_base"] if pl else round(suggested, 3))
        if it in approved and _opt(approved[it]) is not None:
            g = _opt(approved[it])
        h = (d + e + g) / a if a > 0 else None
        shelf = _opt(li.get("shelf_days"))
        if shelf is None:
            shelf = _opt(mem.get("shelf_days"))
        i = shelf / MONTH if shelf else None
        j = None if (h is None or i is None) else h <= P["shelf_pct"] / 100 * i
        storage = li.get("storage") or mem.get("storage") or ""
        max_cov = P["max_cover_frozen"] if storage == "frozen" else P["max_cover_chilled"] if storage == "chilled" else None
        cover_ok = None if (h is None or max_cov is None) else h <= max_cov
        k = None if f <= 0 else round((g - f) / f * 100, 1)
        exception = (j is False) or (cover_ok is False)
        need_reason = exception or (k is not None and abs(k) > P["reason_pct"]) or (f <= 0 < g)
        reason = str(li.get("reason") or "").strip()
        # D: price and full cost
        price_in = _opt(li.get("price"))
        price = price_in if price_in is not None else (pl["price_base"] if pl else None)
        price_all = price * rate if (price is not None and rate) else None
        last_direct = _f(card.get("last_direct")) or None
        change = round((price_all / last_direct - 1) * 100, 1) if (price_all and last_direct) else None
        lastp = (snap.get("last_purchase") or {}).get(it)
        contr = (snap.get("contracts") or {}).get(it) or []
        value = (price or 0) * g
        line = {"item": it, "description": card.get("description") or (pl or {}).get("description") or li.get("description") or it,
                "uom": card.get("uom") or (pl or {}).get("uom") or "", "group": card.get("group") or "",
                "on_po": bool(pl), "po_qty": round(pl["qty_base"], 3) if pl else None,
                "po_uom": (pl or {}).get("uom") or "", "po_per": (pl or {}).get("per") or 1.0,
                "B": {"base": w, "ly": ly, "season": se, "theory": theo, "diff": diff, "status": status, "basis": basis,
                      "why": why, "base_m": round(base_m, 3), "factor": factor,
                      "verified": ({"monthly": vm, "comment": v.get("comment") or "", "by": v.get("by") or "",
                                    "at": v.get("at") or ""} if vm is not None else None)},
                "C": {"a": round(a, 3), "b": round(cover, 2), "c": round(c, 3), "d": round(d, 3), "e": round(e, 3),
                      "f": round(f, 3), "suggested": round(suggested, 3), "g": round(g, 3),
                      "h": None if h is None else round(h, 2), "i": None if i is None else round(i, 2), "j": j,
                      "shelf_days": shelf, "storage": storage, "storage_hint": suggest_storage(card.get("description")),
                      "max_cover": max_cov, "cover_ok": cover_ok, "k": k, "need_reason": need_reason, "reason": reason,
                      "exception": exception, "pack": pack, "moq": moq, "safety_set": safety is not None},
                "D": {"price": price, "currency": currency, "rate": rate, "price_local": None if price_all is None else round(price_all, 2),
                      "last_direct": last_direct, "unit_cost": _f(card.get("unit_cost")) or None,
                      "last_purchase": lastp, "change": change, "contracts": contr,
                      "value": round(value, 2), "value_local": round(value * rate, 2) if rate else None},
                "stock_by_location": (snap.get("by_location") or {}).get(it) or {},
                "open_orders": (snap.get("open_orders") or {}).get(it) or []}
        lines.append(line)
        need = []
        if g <= 0:
            need.append("the quantity to order")
        if price is None or price <= 0:
            need.append("the unit price")
        if not shelf:
            need.append("the shelf life in days")
        if not storage:
            need.append("fresh / chilled or frozen / dry")
        if need_reason and not reason:
            need.append("the reason for the quantity (line k)")
        if need:
            missing.append(f"{line['description']}: {', '.join(need)}.")
    # landed cost: the extra costs, allocated by value
    ex = H.get("extra") or {}
    extras = sum(_opt(ex.get(k)) or 0 for k in ("transport", "customs", "excise", "other"))
    total_local = sum(x["D"]["value_local"] or 0 for x in lines)
    capital = 0.0
    for x in lines:
        share = (x["D"]["value_local"] or 0) / total_local if total_local else 0.0
        x["D"]["extras_local"] = round(extras * share, 2)
        landed_total = (x["D"]["value_local"] or 0) + extras * share
        x["D"]["landed_total"] = round(landed_total, 2)
        x["D"]["landed_unit"] = round(landed_total / x["C"]["g"], 2) if x["C"]["g"] > 0 else None
        unit_now = x["D"]["unit_cost"] or x["D"]["last_direct"] or 0
        capital += (x["C"]["d"] + x["C"]["e"]) * unit_now + landed_total
    total_landed = total_local + extras
    needs_cc = any(x["B"]["status"] in ("stop", "no_basis") and not x["B"]["verified"] for x in lines)
    exceptions = [x["description"] for x in lines if x["C"]["exception"]]
    cfo_amount = float(P["cfo_amount"] or 0)
    needs_cfo = bool(exceptions) or (cfo_amount > 0 and total_landed >= cfo_amount)
    alt_needed = float(P["alt_offer_amount"] or 0) > 0 and total_landed >= float(P["alt_offer_amount"])
    # E: risks, pulse's proposal where the figures show it
    risks_in = inputs.get("risks") or {}
    hs = [(x["C"]["h"], x["C"]["i"], x["C"]["j"]) for x in lines]
    exp_hint = None
    if hs and all(i for _h, i, _j in hs):
        exp_hint = "High" if any(j is False for _h, _i, j in hs) else \
            "Medium" if any(h is not None and h > 0.5 * i for h, i, _j in hs) else "Low"
    hints = {"expiry": exp_hint, "fx": "Low" if (currency or local).upper() == local.upper() else "Medium"}
    risks = []
    for key, label in RISKS:
        r = risks_in.get(key) or {}
        level = r.get("level") if r.get("level") in LEVELS else (hints.get(key) or "")
        risks.append({"key": key, "label": label, "level": level, "hint": hints.get(key), "measure": r.get("measure") or ""})
        if not level:
            missing.append(f"Risk: {label} (Low / Medium / High).")
    # header
    if not lead:
        missing.append("The vendor's lead time in days.")
    if lines and not rate:
        missing.append(f"The exchange rate of {currency}: {fxs.get('error') or 'not in Business Central'}.")
    if not (snap.get("items_read") or []):
        missing.append("At least one item.")
    if po and not po.get("purchaser"):
        missing.append(f"Purchaser Code on order {po.get('no')} in Business Central.")
    if po and not po.get("requested"):
        missing.append(f"Requested Receipt Date on order {po.get('no')} in Business Central.")
    if not H.get("menu_ok"):
        missing.append("The head chef / operations confirm the items stay on the menu and the recipes do not change.")
    if alt_needed and not (str(H.get("alt_vendor") or "").strip() and _opt(H.get("alt_price")) is not None):
        missing.append("An alternative offer (vendor and price): the order is above the amount that requires one.")
    if (theory.get("pending")):
        missing.append("The theoretical use is still being read from Finance.")
    checks = [
        ("Historical purchases compared with the consumption recorded in BC", True),
        ("Difference within the threshold, or explained in writing by the Cost Controller", not needs_cc),
        ("Stock checked at every location, and the open purchase orders", True),
        ("Head chef / operations confirmed the item stays on the menu and the recipe does not change", bool(H.get("menu_ok"))),
        ("Coverage within the shelf life limit (Section C, line j)", all(x["C"]["j"] is not False for x in lines) and all(x["C"]["j"] is not None for x in lines)),
        ("Price compared with the last purchase and the price list", all(x["D"]["last_direct"] or x["D"]["contracts"] for x in lines)),
        ("Purchaser Code and Requested Receipt Date filled in on the order", bool(po and po.get("purchaser") and po.get("requested")) if po else None),
        ("Attached: the supplier's offer and the export of the Item Ledger Entries", None)]
    totals = {"value": round(sum(x["D"]["value"] for x in lines), 2), "value_local": round(total_local, 2),
              "extras": round(extras, 2), "landed": round(total_landed, 2), "capital": round(capital, 2),
              "currency": currency, "local": local, "lines": len(lines)}
    return {"lines": lines, "totals": totals, "risks": risks, "checks": checks, "missing": missing,
            "needs_cc": needs_cc, "needs_cfo": needs_cfo, "exceptions": exceptions, "alt_needed": alt_needed,
            "header": {"lead_days": lead, "next_order_days": nxt, "cover_months": round(cover, 2),
                       "arrival": arrival.isoformat(), "season": season_on, "windows": W,
                       "location": snap.get("receiving") or "MAGAZINE"}}


# ---------------------------------------------------------------- forms
def _row(form_id):
    with _lock:
        cur = _db().execute("SELECT * FROM forms WHERE id=?", (int(form_id),))
        cols = [c[0] for c in cur.description]
        r = cur.fetchone()
    if not r:
        raise ValueError("No such form.")
    return dict(zip(cols, r))


def _event(form_id, who, user, step, action, comment="", data=None):
    _db().execute("INSERT INTO events (form_id, at, who, user, step, action, comment, data) VALUES (?,?,?,?,?,?,?,?)",
                  (int(form_id), _now(), who, user, step, action, comment or "", json.dumps(data or {})))


def memory_of(company, items):
    with _lock:
        rows = _db().execute(f"SELECT item, shelf_days, storage, pack, moq FROM memory WHERE company=? AND item IN "
                             f"({','.join('?' * len(items))})", (company, *items)).fetchall() if items else []
    return {r[0]: {"shelf_days": r[1], "storage": r[2], "pack": r[3], "moq": r[4]} for r in rows}


def create(company, po_no, vendor_no, vendor_name, items, user):
    po_no = str(po_no or "").strip()[:30]
    vendor_no = str(vendor_no or "").strip()[:30]
    if not po_no and not vendor_no:
        raise ValueError("Give the purchase order number, or choose the vendor.")
    if po_no:
        with _lock:
            held = _db().execute("SELECT id, status FROM forms WHERE company=? AND po_no=? AND status!='rejected' "
                                 "ORDER BY id DESC", (company, po_no)).fetchone()
        if held:
            raise ValueError(f"Order {po_no} already has form no. {held[0]} ({STATUSES.get(held[1], held[1])}).")
    lines = {str(i).strip()[:30]: {} for i in (items or []) if str(i).strip()}
    inputs = {"header": {}, "lines": lines, "risks": {}, "verified": {}}
    who = user.get("name") or user.get("username") or ""
    with _lock:
        cur = _db().execute(
            "INSERT INTO forms (company, po_no, vendor_no, vendor_name, status, created_by, created_user, created_email, "
            "created_at, updated_at, inputs, snapshot, decision) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (company, po_no, vendor_no, str(vendor_name or "")[:120], "draft", who, user.get("username") or "",
             user.get("email") or "", _now(), _now(), json.dumps(inputs), "", "{}"))
        fid = cur.lastrowid
        _event(fid, who, user.get("username") or "", "draft", "created",
               f"From order {po_no}" if po_no else f"From vendor {vendor_no}, {len(lines)} item(s)")
        _db().commit()
    return fid


def start_read(client, form_id, P, local):
    """Reads the form's figures from BC in the background (then the theoretical use from Finance)."""
    with _lock:
        job = _jobs.get(form_id)
        if job and job.is_alive():
            return

        def say(text):
            _stage[form_id] = text

        def run():
            try:
                form = _row(form_id)
                snap = read_snapshot(client, form["company"], form, P, local, say)
                _store_snapshot(form_id, snap)
                if snap.get("items_read"):
                    a, b = (date.fromisoformat(x) for x in snap["theory_period"])
                    deadline = time.time() + 900
                    while True:
                        say("Reading the theoretical use (sales × recipes) from Finance…")
                        t = theoretical(form["company"], snap["items_read"], a, b)
                        if not t.get("pending") or time.time() > deadline:
                            if t.get("pending"):
                                t = {"error": "Finance took more than 15 minutes; read again later."}
                            snap["theory"] = t
                            _store_snapshot(form_id, snap)
                            break
                        say(t.get("stage") or "Finance is reading the recipes and the sales…")
                        time.sleep(5)
                else:
                    snap["theory"] = {}
                    _store_snapshot(form_id, snap)
            except Exception as exc:                                   # noqa: BLE001
                traceback.print_exc()
                try:
                    form = _row(form_id)
                    snap = json.loads(form["snapshot"] or "{}") or {}
                    snap.setdefault("errors", []).append(f"Could not read Business Central: {str(exc)[:300]}")
                    snap["failed"] = True
                    snap["theory"] = snap.get("theory") or {}
                    if snap["theory"].get("pending"):
                        snap["theory"] = {}
                    _store_snapshot(form_id, snap)
                except Exception:                                      # noqa: BLE001
                    traceback.print_exc()
            finally:
                _stage.pop(form_id, None)
        t = threading.Thread(target=run, daemon=True)
        _jobs[form_id] = t
        _stage[form_id] = "Reading Business Central…"
        t.start()


def _store_snapshot(form_id, snap):
    with _lock:
        form = _row(form_id)
        if form["status"] != "draft":
            return                                   # sent: the figures it was signed on stay as they were
        po = snap.get("po") or {}
        _db().execute("UPDATE forms SET snapshot=?, vendor_no=?, vendor_name=?, updated_at=? WHERE id=?",
                      (json.dumps(snap), po.get("vendor_no") or form["vendor_no"],
                       po.get("vendor") or (snap.get("vendor") or {}).get("name") or form["vendor_name"], _now(), form_id))
        _db().commit()


def reading(form_id):
    job = _jobs.get(form_id)
    return _stage.get(form_id) if job and job.is_alive() else None


def save_inputs(form_id, patch, user):
    """Merges what the person changed (header, lines, risks) into a draft; remembers shelf life, storage, pack and
    MOQ per item for the next form."""
    form = _row(form_id)
    if form["status"] != "draft":
        raise ValueError("Only a draft (or a form sent back) can be changed.")
    inputs = json.loads(form["inputs"] or "{}")
    for part in ("header", "risks"):
        for k, v in ((patch or {}).get(part) or {}).items():
            inputs.setdefault(part, {})[str(k)[:40]] = v if isinstance(v, (dict, bool)) or v is None else str(v)[:600]
    remember = {}
    for it, vals in ((patch or {}).get("lines") or {}).items():
        it = str(it).strip()[:30]
        if not it:
            continue
        if vals is None:
            inputs.setdefault("lines", {}).pop(it, None)
            continue
        cur = inputs.setdefault("lines", {}).setdefault(it, {})
        for k in ("qty", "price", "shelf_days", "storage", "safety", "pack", "moq", "reason", "description"):
            if k in vals:
                cur[k] = str(vals[k])[:600] if vals[k] is not None else ""
        if any(k in vals for k in ("shelf_days", "storage", "pack", "moq")):
            remember[it] = cur
    who = user.get("name") or user.get("username") or ""
    with _lock:
        _db().execute("UPDATE forms SET inputs=?, updated_at=? WHERE id=?", (json.dumps(inputs), _now(), form_id))
        for it, cur in remember.items():
            st = cur.get("storage") if cur.get("storage") in STORAGE else None
            _db().execute("INSERT INTO memory (company, item, shelf_days, storage, pack, moq, at) VALUES (?,?,?,?,?,?,?) "
                          "ON CONFLICT(company, item) DO UPDATE SET shelf_days=COALESCE(excluded.shelf_days, shelf_days), "
                          "storage=COALESCE(excluded.storage, storage), pack=COALESCE(excluded.pack, pack), "
                          "moq=COALESCE(excluded.moq, moq), at=excluded.at",
                          (form["company"], it, _opt(cur.get("shelf_days")), st, _opt(cur.get("pack")),
                           _opt(cur.get("moq")), _now()))
        last = _db().execute("SELECT id, user, at FROM events WHERE form_id=? ORDER BY id DESC LIMIT 1", (form_id,)).fetchone()
        keys = sorted({f"{p}" for p in (patch or {}) if p in ("header", "lines", "risks")})
        if last and last[1] == (user.get("username") or "") and _row_action(last[0]) == "edited" and \
                (datetime.now() - datetime.fromisoformat(last[2])).total_seconds() < 600:
            _db().execute("UPDATE events SET at=? WHERE id=?", (_now(), last[0]))
        else:
            _event(form_id, who, user.get("username") or "", "draft", "edited", ", ".join(keys))
        _db().commit()


def _row_action(event_id):
    r = _db().execute("SELECT action FROM events WHERE id=?", (event_id,)).fetchone()
    return r[0] if r else ""


def link_po(form_id, po_no, user):
    form = _row(form_id)
    if form["status"] not in ("draft", "approved"):
        raise ValueError("An order is linked to a draft or to an approved form.")
    po_no = str(po_no or "").strip()[:30]
    with _lock:
        _db().execute("UPDATE forms SET po_no=?, updated_at=? WHERE id=?", (po_no, _now(), form_id))
        _event(form_id, user.get("name") or user.get("username") or "", user.get("username") or "", form["status"],
               "linked", f"Purchase order {po_no}" if po_no else "Order unlinked")
        _db().commit()


def view(form_id, P=None):
    """The form as the page shows it: the figures worked out, the steps, the files."""
    P = P or params()
    form = _row(form_id)
    snap = json.loads(form["snapshot"] or "{}") or {}
    inputs = json.loads(form["inputs"] or "{}")
    decision = json.loads(form["decision"] or "{}")
    items = snap.get("items_read") or sorted((inputs.get("lines") or {}).keys())
    ev = evaluate(snap, inputs, P, memory_of(form["company"], items), decision) if snap.get("read_at") else None
    with _lock:
        events = [dict(zip(("id", "at", "who", "user", "step", "action", "comment"), r)) for r in _db().execute(
            "SELECT id, at, who, user, step, action, comment FROM events WHERE form_id=? ORDER BY id", (form_id,))]
        files = [dict(zip(("id", "name", "mime", "size", "who", "at"), r)) for r in _db().execute(
            "SELECT id, name, mime, size, who, at FROM files WHERE form_id=? ORDER BY id", (form_id,))]
    if ev:
        ev["checks"][-1] = (ev["checks"][-1][0], bool(files))
        if not files:
            ev["missing"].append("The supplier's offer, attached to the form.")
    return {"id": form["id"], "company": form["company"], "po_no": form["po_no"], "vendor_no": form["vendor_no"],
            "vendor_name": form["vendor_name"], "status": form["status"], "status_label": STATUSES.get(form["status"]),
            "created_by": form["created_by"], "created_user": form["created_user"], "created_at": form["created_at"],
            "updated_at": form["updated_at"], "inputs": inputs, "decision": decision, "events": events, "files": files,
            "snapshot": {k: snap.get(k) for k in ("read_at", "errors", "po", "vendor", "fx", "today", "local", "receiving",
                                                    "import_vendor", "ledger_from", "ledger_rows", "theory_period", "failed")}
            | {"theory": {k: (snap.get("theory") or {}).get(k) for k in ("pending", "error", "read_at", "method",
                                                                        "units_unknown", "recipes_read_at")}},
            "reading": reading(form_id), "eval": ev, "params": P}


def _who(user):
    return user.get("name") or user.get("username") or "", user.get("username") or ""


def submit(form_id, user, comment=""):
    v = view(form_id)
    if v["status"] != "draft":
        raise ValueError("The form has already been sent.")
    if v["reading"]:
        raise ValueError("Business Central is still being read; wait a moment.")
    if not v["eval"]:
        raise ValueError("The figures have not been read from Business Central yet.")
    if v["eval"]["missing"]:
        raise ValueError("Complete the form first: " + " ".join(v["eval"]["missing"][:6]))
    nxt = "verification" if v["eval"]["needs_cc"] else "approval"
    who, uname = _who(user)
    with _lock:
        _db().execute("UPDATE forms SET status=?, updated_at=? WHERE id=?", (nxt, _now(), form_id))
        _event(form_id, who, uname, "draft", "submitted", comment,
               {"needs_cc": v["eval"]["needs_cc"], "needs_cfo": v["eval"]["needs_cfo"], "totals": v["eval"]["totals"]})
        _db().commit()
    return nxt


def verify(form_id, user, verified, comment):
    """The Cost Controller: the verified monthly consumption of each line that stopped, with the explanation."""
    form = _row(form_id)
    if form["status"] != "verification":
        raise ValueError("The form is not waiting for the Cost Controller.")
    if (user.get("username") or "") == form["created_user"]:
        raise ValueError("Who prepared the form does not verify it: the Cost Controller does.")
    if not str(comment or "").strip():
        raise ValueError("Write what was verified (recipes, postings, counts).")
    v = view(form_id)
    stop = [x for x in v["eval"]["lines"] if x["B"]["status"] in ("stop", "no_basis")]
    inputs = json.loads(form["inputs"] or "{}")
    who, uname = _who(user)
    for x in stop:
        got = _opt((verified or {}).get(x["item"]))
        if got is None or got < 0:
            raise ValueError(f"{x['description']}: the verified monthly consumption ({x['uom']}).")
        inputs.setdefault("verified", {})[x["item"]] = {"monthly": got, "comment": str(comment)[:600], "by": who, "at": _now()}
    with _lock:
        _db().execute("UPDATE forms SET inputs=?, status='approval', updated_at=? WHERE id=?",
                      (json.dumps(inputs), _now(), form_id))
        _event(form_id, who, uname, "verification", "verified", comment,
               {"verified": {x["item"]: (inputs["verified"][x["item"]]["monthly"]) for x in stop}})
        _db().commit()


def decide(form_id, user, action, comment="", qty=None):
    """Head of purchasing (step approval) or CFO (step cfo): approve, approve with changed quantities, reject, return."""
    form = _row(form_id)
    step = form["status"]
    if step not in ("approval", "cfo"):
        raise ValueError("The form is not waiting for an approval.")
    if (user.get("username") or "") == form["created_user"]:
        raise ValueError("Who prepared the form does not approve it.")
    if action not in ("approve", "approve_changed", "reject", "return"):
        raise ValueError("Unknown decision.")
    if action in ("reject", "return", "approve_changed") and not str(comment or "").strip():
        raise ValueError("Write the reason.")
    decision = json.loads(form["decision"] or "{}")
    if action == "approve_changed":
        q = {str(k): _opt(v) for k, v in (qty or {}).items() if _opt(v) is not None and _opt(v) >= 0}
        if not q:
            raise ValueError("Give the approved quantity of at least one line.")
        decision.setdefault("qty", {}).update(q)
    v = view(form_id)
    who, uname = _who(user)
    if action == "reject":
        nxt = "rejected"
    elif action == "return":
        nxt = "draft"
    elif step == "approval":
        # an approval with changed quantities is worked out again: the CFO when the new quantities break a limit
        if action == "approve_changed":
            snap = json.loads(form["snapshot"] or "{}")
            P = params()
            ev = evaluate(snap, json.loads(form["inputs"] or "{}"), P, memory_of(form["company"], snap.get("items_read") or []), decision)
            needs_cfo = ev["needs_cfo"]
        else:
            needs_cfo = v["eval"]["needs_cfo"]
        nxt = "cfo" if needs_cfo else "approved"
    else:
        nxt = "approved"
    if nxt == "approved":
        decision["outcome"] = "approved_changed" if decision.get("qty") else "approved"
        decision["at"], decision["by"] = _now(), who
    elif nxt == "rejected":
        decision.update(outcome="rejected", at=_now(), by=who)
    elif nxt == "draft":
        decision = {}
    with _lock:
        _db().execute("UPDATE forms SET status=?, decision=?, updated_at=? WHERE id=?",
                      (nxt, json.dumps(decision), _now(), form_id))
        _event(form_id, who, uname, step, action, comment, {"qty": decision.get("qty") or {}})
        _db().commit()
    return nxt


def copy(form_id, user):
    form = _row(form_id)
    inputs = json.loads(form["inputs"] or "{}")
    inputs["verified"] = {}
    who, uname = _who(user)
    with _lock:
        cur = _db().execute(
            "INSERT INTO forms (company, po_no, vendor_no, vendor_name, status, created_by, created_user, created_email, "
            "created_at, updated_at, inputs, snapshot, decision) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (form["company"], "" if form["status"] != "rejected" else form["po_no"], form["vendor_no"], form["vendor_name"],
             "draft", who, uname, user.get("email") or "", _now(), _now(), json.dumps(inputs), "", "{}"))
        fid = cur.lastrowid
        _event(fid, who, uname, "draft", "created", f"Copy of form no. {form_id}")
        _db().commit()
    return fid


def attach(form_id, user, name, mime, data_b64):
    form = _row(form_id)
    if form["status"] not in ("draft", "verification", "approval", "cfo"):
        raise ValueError("A closed form takes no more files.")
    ext = FILE_TYPES.get(mime)
    if not ext:
        raise ValueError("Attach a PDF, a picture, an Excel or Word file, or an email.")
    try:
        data = base64.b64decode(data_b64 or "", validate=True)
    except (ValueError, TypeError):
        raise ValueError("The file could not be read.") from None
    if not data or len(data) > MAX_FILE:
        raise ValueError("A file of up to 10 MB.")
    FILES_DIR.mkdir(parents=True, exist_ok=True)
    stored = f"{form_id}-{int(time.time() * 1000)}{ext}"
    (FILES_DIR / stored).write_bytes(data)
    clean = re.sub(r"[^\w.\- ()À-ž]", "_", str(name or "file"))[:120] or "file"
    who, uname = _who(user)
    with _lock:
        _db().execute("INSERT INTO files (form_id, name, mime, size, stored, who, at) VALUES (?,?,?,?,?,?,?)",
                      (form_id, clean, mime, len(data), stored, who, _now()))
        _event(form_id, who, uname, form["status"], "attached", clean)
        _db().commit()


def detach(form_id, file_id, user):
    form = _row(form_id)
    if form["status"] != "draft":
        raise ValueError("Files are removed only from a draft.")
    with _lock:
        r = _db().execute("SELECT name FROM files WHERE id=? AND form_id=?", (int(file_id), form_id)).fetchone()
        if not r:
            raise ValueError("No such file.")
        _db().execute("DELETE FROM files WHERE id=?", (int(file_id),))
        who, uname = _who(user)
        _event(form_id, who, uname, "draft", "removed file", r[0])
        _db().commit()


def file_of(form_id, file_id):
    with _lock:
        r = _db().execute("SELECT name, mime, stored FROM files WHERE id=? AND form_id=?", (int(file_id), int(form_id))).fetchone()
    if not r:
        raise ValueError("No such file.")
    return r[0], r[1], (FILES_DIR / r[2]).read_bytes()


def ledger_rows(form_id):
    snap = json.loads(_row(form_id)["snapshot"] or "{}") or {}
    return snap.get("ledger") or []


# ---------------------------------------------------------------- the list: forms and the import orders in BC
def listing(client, company, P, today=None):
    with _lock:
        cur = _db().execute("SELECT id, po_no, vendor_no, vendor_name, status, created_by, created_at, updated_at, "
                            "decision, snapshot FROM forms WHERE company=? ORDER BY id DESC LIMIT 500", (company,))
        rows = cur.fetchall()
    forms, by_po = [], {}
    for fid, po, vno, vname, st, by, at, upd, dec, snap in rows:
        s = json.loads(snap or "{}") or {}
        tot = None
        try:
            tot = sum(ln["amount"] for ln in s.get("lines") or [])
        except (KeyError, TypeError):
            pass
        f = {"id": fid, "po_no": po, "vendor_no": vno, "vendor_name": vname, "status": st,
             "status_label": STATUSES.get(st, st), "created_by": by, "created_at": at, "updated_at": upd,
             "currency": (s.get("fx") or {}).get("currency") or "", "amount": tot,
             "decision": (json.loads(dec or "{}") or {}).get("outcome") or ""}
        forms.append(f)
        if po and po not in by_po:
            by_po[po] = (f, s, json.loads(dec or "{}") or {})
    pos, err = [], ""
    try:
        vend = vendors(client, company, P)
        for o in client.purchase_order_cards(company):
            if o.get("vendor_no") not in vend:
                continue
            f = by_po.get(o.get("no"))
            flags = []
            released = str(o.get("status") or "").lower() == "released"
            if released and (not f or f[0]["status"] != "approved"):
                flags.append("Released without an approved form")
            if f and f[0]["status"] == "approved":
                approved = dict((ln["item"], ln["qty_base"]) for ln in f[1].get("lines") or [])
                approved.update({k: _f(v) for k, v in (f[2].get("qty") or {}).items()})
                live = {}
                for ln in o.get("lines") or []:
                    if str(ln.get("type") or "").lower() == "item":
                        live[str(ln.get("no"))] = live.get(str(ln.get("no")), 0.0) + _f(ln.get("qty")) * (_f(ln.get("qty_per_uom")) or 1.0)
                if any(abs(live.get(k, 0.0) - v) > 1e-6 for k, v in approved.items()) or set(live) - set(approved):
                    flags.append("Quantities changed after approval")
            if not f and not released:
                flags.append("No form yet")
            pos.append({"no": o.get("no"), "vendor_no": o.get("vendor_no"), "vendor": o.get("vendor"),
                        "status": o.get("status"), "order_date": o.get("order_date"), "currency": o.get("currency"),
                        "amount": o.get("amount"), "purchaser": o.get("purchaser"), "expected": o.get("expected"),
                        "outstanding": o.get("outstanding"), "form": f[0]["id"] if f else None,
                        "form_status": f[0]["status"] if f else "", "flags": flags})
    except Exception as exc:                                           # noqa: BLE001
        traceback.print_exc()
        err = f"The import orders could not be read from Business Central: {str(exc)[:240]}"
    rank = {"Released without an approved form": 0, "Quantities changed after approval": 1, "No form yet": 2}
    pos.sort(key=lambda p: str(p.get("order_date") or ""), reverse=True)
    pos.sort(key=lambda p: min([rank.get(f, 3) for f in p["flags"]] or [3]))
    return {"forms": forms, "orders": pos, "error": err, "statuses": STATUSES}


def waiting_for(forms, can):
    """The forms waiting for this person's step."""
    steps = {"verification": can.get("verify"), "approval": can.get("approve"), "cfo": can.get("cfo")}
    return [f for f in forms if steps.get(f["status"])]
