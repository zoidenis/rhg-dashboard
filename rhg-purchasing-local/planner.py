"""Buying → Import orders → Order planner: how much to order from one vendor, item by item (Geri, 9 Dec 2026).

"For ribeye we use three suppliers, Meat 2000, Quabas and TradeRoute. If I order ribeye from Meat 2000, pulse should
suggest the quantity from the parameters I give: lead time, purchases of x months, days from arrival to the next
order." Decisions the same day: the planner opens Import orders and a recommendation becomes the approval form in
one click; each item code is counted on its own, whichever supplier it came from, and similar codes can be joined
into one product (remembered); the consumption basis can be chosen (automatic by default, the form's rule); a
supplier comparison, a stock projection, every item of the vendor at once, and the parameters kept per vendor.

For each item (or product of joined codes), every location of the company:
  a = monthly consumption over the last N whole months: automatic (real, or the lower of real and recorded when they
      are 10–20% apart, as the import form), real (opening + purchases − closing), recorded (Assembly Consumption +
      Sale), theoretical (sales × today's recipes, Finance) or purchases; × seasonality when chosen (the months the
      order covers, a year earlier, against the same N months a year earlier, between 0.5 and 2);
  recommended = a × (lead time + days from arrival to the next order) ÷ 30.44 + safety stock (days of use)
                − stock now − open purchase orders of every vendor still to receive; rounded up to the pack and the
                minimum order remembered for the item;
  the stock day by day: today's stock less the daily use, plus the open orders on their expected date, with and
  without this order arriving after the lead time.
Suppliers of each item: the posted purchase invoice lines of the last 12 months, per vendor: quantity, share, last
price (in the invoice's currency and in the company's at the cost BC posted), deliveries and the days between them.
BC has no order date on a posted invoice and deletes an order once invoiced, so the lead time a vendor really took
cannot be read: it is entered, and kept with the vendor's plan. Business Central is only read.
"""
import json
import math
import statistics
import threading
import time
import traceback
from datetime import date, timedelta

import config
import importpo
import savings

MONTH = importpo.MONTH
KEEP = 1800
DEFAULTS = {"months": 6, "lead": None, "next": 60.0, "safety": 14.0, "basis": "auto", "scope": "all", "season": False,
            "receiving": "MAGAZINE", "customer": True}
BASES = {"auto": "Automatic (the form's rule)", "real": "Real consumption", "recorded": "Recorded (assembly + sales)",
         "theoretical": "Theoretical (sales × recipes)", "purchases": "Purchases"}
_jobs, _data, _stage, _lock = {}, {}, {}, threading.Lock()


def _db():
    db = importpo._db()
    db.executescript("""
        CREATE TABLE IF NOT EXISTS plans (company TEXT, vendor TEXT, params TEXT, items TEXT, by TEXT, at TEXT,
                                          PRIMARY KEY (company, vendor));
        CREATE TABLE IF NOT EXISTS groups (company TEXT, name TEXT, items TEXT, by TEXT, at TEXT,
                                           PRIMARY KEY (company, name));
    """)
    return db


def _f(v, d=0.0):
    return importpo._f(v, d)


# ---------------------------------------------------------------- plans and products (joined codes)
def plan_of(company, vendor):
    with importpo._lock:
        r = _db().execute("SELECT params, items, by, at FROM plans WHERE company=? AND vendor=?", (company, vendor)).fetchone()
    return {"params": json.loads(r[0]), "items": json.loads(r[1]), "by": r[2], "at": r[3]} if r else None


def save_plan(company, vendor, params, items, who):
    if not vendor:
        raise ValueError("Choose the vendor.")
    p = clean_params(params)
    with importpo._lock:
        _db().execute("INSERT OR REPLACE INTO plans VALUES (?,?,?,?,?,?)",
                      (company, vendor, json.dumps(p), json.dumps([str(i)[:30] for i in (items or [])][:200]), who, importpo._now()))
        _db().commit()
    return plan_of(company, vendor)


def groups(company):
    with importpo._lock:
        rows = _db().execute("SELECT name, items, by, at FROM groups WHERE company=? ORDER BY name", (company,)).fetchall()
    return [{"name": r[0], "items": json.loads(r[1]), "by": r[2], "at": r[3]} for r in rows]


def save_group(company, name, items, who, old=""):
    name = str(name or "").strip()[:60]
    items = list(dict.fromkeys(str(i).strip()[:30] for i in (items or []) if str(i).strip()))
    if old and old != name:
        delete_group(company, old)
    if not name:
        raise ValueError("Name the product (e.g. Ribeye).")
    if len(items) < 2:
        raise ValueError("A product joins at least two item codes.")
    for g in groups(company):
        if g["name"] != name and set(g["items"]) & set(items):
            raise ValueError(f"{', '.join(sorted(set(g['items']) & set(items)))} already in the product {g['name']}.")
    with importpo._lock:
        _db().execute("INSERT OR REPLACE INTO groups VALUES (?,?,?,?,?)", (company, name, json.dumps(items), who, importpo._now()))
        _db().commit()
    return groups(company)


def delete_group(company, name):
    with importpo._lock:
        _db().execute("DELETE FROM groups WHERE company=? AND name=?", (company, name))
        _db().commit()
    return groups(company)


def clean_params(q):
    q = q or {}
    P = dict(DEFAULTS)

    def num(k, lo, hi):
        x = importpo._opt(q.get(k))
        return None if x is None else max(lo, min(hi, x))
    m = num("months", 1, 12)
    P["months"] = int(m) if m else DEFAULTS["months"]
    P["lead"] = num("lead", 0, 365)
    for k, hi in (("next", 365), ("safety", 120)):
        x = num(k, 0, hi)
        if x is not None:
            P[k] = x
    P["basis"] = q.get("basis") if q.get("basis") in BASES else "auto"
    P["scope"] = "receiving" if q.get("scope") == "receiving" else "all"
    P["season"] = str(q.get("season")).lower() in ("1", "true", "yes", "on")
    # sales to customers from the warehouses (Sale entries at MAGAZINE / CENTRAL): counted unless switched off
    P["customer"] = str(q.get("customer", "1")).lower() not in ("0", "false", "no", "off")
    P["receiving"] = str(q.get("receiving") or "MAGAZINE").strip().upper()[:20] or "MAGAZINE"
    return P


# ---------------------------------------------------------------- reading Business Central
def vendor_info(client, company, vendor):
    sel = "No,Name,Country_Region_Code,Currency_Code,Lead_Time_Calculation,Vendor_Posting_Group,Purchaser_Code,Blocked"
    flt = f"No eq '{importpo._q(vendor)}'"
    try:
        rows = client._get_all(client._url(company, config.BC_VENDOR_CARD_ENTITY), {"$filter": flt, "$select": sel})
    except Exception:                                                  # noqa: BLE001
        rows = client._get_all(client._url(company, config.BC_VENDOR_CARD_ENTITY), {"$filter": flt})
    if not rows:
        raise ValueError(f"Business Central has no vendor {vendor}.")
    r = rows[0]
    return {"no": vendor, "name": r.get("Name") or vendor, "country": r.get("Country_Region_Code") or "",
            "currency": r.get("Currency_Code") or "", "lead": r.get("Lead_Time_Calculation") or "",
            "lead_days": importpo.lead_days(r.get("Lead_Time_Calculation")), "group": r.get("Vendor_Posting_Group") or "",
            "purchaser": r.get("Purchaser_Code") or ""}


def invoice_lines(client, company, flt):
    return client._get_all(client._url(company, config.BC_PINV_LINE_ENTITY), {
        "$filter": flt, "$select": "Document_No,Buy_from_Vendor_No,Buy_from_Vendor_Name,No,Description,Quantity,"
                                   "Unit_of_Measure_Code,Direct_Unit_Cost,Unit_Cost_LCY,Amount"})


def suppliers_of(lines, heads, uoms):
    """{item: {vendor: {name, qty, deliveries [(date, qty, unit price, currency, unit cost local)]}}}: the invoice
    lines of the period (heads: {invoice no: header}), quantities in the item's base unit."""
    out = {}
    for ln in lines:
        h = heads.get(str(ln.get("Document_No")))
        if not h:
            continue
        it, q = str(ln.get("No") or ""), _f(ln.get("Quantity"))
        per = uoms.get((it, str(ln.get("Unit_of_Measure_Code") or "").upper()), 1.0) or 1.0
        if not it or q <= 0:
            continue
        v = out.setdefault(it, {}).setdefault(str(ln.get("Buy_from_Vendor_No") or ""), {
            "name": ln.get("Buy_from_Vendor_Name") or "", "deliveries": []})
        v["deliveries"].append((str(h.get("Posting_Date") or "")[:10], q * per, _f(ln.get("Direct_Unit_Cost")) / per,
                                h.get("Currency_Code") or "", _f(ln.get("Unit_Cost_LCY")) / per))
    return out


def read(client, company, vendor, items, receiving, say=lambda s: None, today=None):
    """What the planner needs from BC for this vendor (and its items, or the items given)."""
    today = today or date.today()
    d = {"read_at": importpo._now(), "today": today.isoformat(), "errors": [], "receiving": receiving}
    say("Reading the vendor card…")
    d["vendor"] = vendor_info(client, company, vendor)
    say("Reading what was bought from this vendor…")
    since = (today - timedelta(days=730)).isoformat()
    heads = {str(h.get("No")): h for h in client.posted_invoice_headers(company, since, today.isoformat())
             if not (h.get("Cancelled") or h.get("Corrective"))}
    own = [ln for ln in invoice_lines(client, company, f"Buy_from_Vendor_No eq '{importpo._q(vendor)}' and Type eq 'Item'")
           if str(ln.get("Document_No")) in heads]
    bought = {}
    for ln in own:
        it = str(ln.get("No") or "")
        if it:
            day = str(heads[str(ln["Document_No"])].get("Posting_Date") or "")[:10]
            bought[it] = max(bought.get(it, ""), day)
    vend_open = set()
    try:
        for o in client.purchase_order_cards(company):
            if o.get("vendor_no") == vendor:
                vend_open |= {str(ln.get("no")) for ln in o.get("lines") or [] if str(ln.get("type") or "").lower() == "item" and ln.get("no")}
    except Exception as exc:                                           # noqa: BLE001
        d["errors"].append(f"Open purchase orders: {str(exc)[:200]}")
    d["vendor_items"] = sorted(set(bought) | vend_open)
    d["bought_last"] = bought
    want = list(items or d["vendor_items"])
    members = {m for g in groups(company) if set(g["items"]) & set(want) for m in g["items"]}
    allit = sorted(set(want) | members)
    d["items"], d["all_items"] = want, allit
    if not allit:
        return d
    say(f"Reading the item cards of {len(allit)} item(s)…")
    d["cards"] = importpo.read_items(client, company, allit)
    start = date(today.year - 2, today.month, 1)
    say(f"Reading the item ledger entries since {start.isoformat()} ({len(allit)} item(s))…")
    rows = importpo.read_ledger(client, company, allit, start)
    d["months"], d["last_purchase"] = importpo.monthly(rows, receiving)
    d["ledger_rows"] = len(rows)
    say("Reading the stock by location and the open purchase orders…")
    try:
        d["by_location"] = importpo.read_open_stock(client, company, allit)
    except Exception as exc:                                           # noqa: BLE001
        d["by_location"] = {}
        d["errors"].append(f"Stock by location: {str(exc)[:200]}")
    try:
        d["open_orders"] = importpo.open_orders(client, company, set(allit), None)
    except Exception as exc:                                           # noqa: BLE001
        d["open_orders"] = {}
        d["errors"].append(f"Open purchase orders: {str(exc)[:200]}")
    say("Reading every supplier of these items (purchase invoices of the last 12 months)…")
    year = (today - timedelta(days=365)).isoformat()
    heads12 = {k: h for k, h in heads.items() if str(h.get("Posting_Date") or "")[:10] >= year}
    lines = []
    for i in range(0, len(allit), 15):
        lines += invoice_lines(client, company, f"Type eq 'Item' and ({importpo._or('No', allit[i:i + 15])})")
    try:
        uoms = savings._uoms(client, company)
    except Exception:                                                  # noqa: BLE001
        uoms = {}
    d["suppliers"] = suppliers_of(lines, heads12, uoms)
    return d


def request(client, company, vendor, items, receiving, refresh=False):
    """The vendor's data, read in the background: (data, stage). data is None while it is read."""
    key = (company, vendor, tuple(sorted(items or [])), receiving)
    with _lock:
        hit = _data.get(key)
        if hit and not refresh and time.time() - hit[0] < KEEP:
            return hit[1], None
        job = _jobs.get(key)
        if job and job.is_alive():
            return None, _stage.get(key) or "Reading Business Central…"

        def say(text):
            _stage[key] = text

        def run():
            try:
                r = read(client, company, vendor, items, receiving, say)
            except ValueError as exc:
                r = {"error": str(exc)}
            except Exception as exc:                                   # noqa: BLE001
                traceback.print_exc()
                r = {"error": f"Business Central could not be read: {str(exc)[:300]}"}
            with _lock:
                _data[key] = (time.time(), r)
                _stage.pop(key, None)
        t = threading.Thread(target=run, daemon=True)
        _jobs[key] = t
        _stage[key] = "Reading Business Central…"
        t.start()
    return None, "Reading Business Central…"


# ---------------------------------------------------------------- the recommendation (pure: the tests feed it)
def _sum_months(dicts):
    out = {}
    for m in dicts:
        for ym, v in m.items():
            x = out.setdefault(ym, {k: 0.0 for k in v})
            for k, val in v.items():
                x[k] = x.get(k, 0.0) + _f(val)
    return out


def _supplier_rows(sup, vendor, codes):
    per = {}
    for c in codes:
        for vno, v in (sup.get(c) or {}).items():
            x = per.setdefault(vno, {"vendor": vno, "name": v["name"], "deliveries": []})
            x["deliveries"] += v["deliveries"]
    total = sum(q for x in per.values() for _d, q, *_ in x["deliveries"]) or 0.0
    rows = []
    for x in per.values():
        dl = sorted(x["deliveries"])
        qty = sum(q for _d, q, *_ in dl)
        days = sorted({d for d, *_ in dl})
        gaps = [(date.fromisoformat(b) - date.fromisoformat(a)).days for a, b in zip(days, days[1:])]
        last = dl[-1]
        rows.append({"vendor": x["vendor"], "name": x["name"], "qty": round(qty, 3),
                     "share": round(qty / total * 100, 1) if total else None, "deliveries": len(days),
                     "last_date": last[0], "last_price": round(last[2], 4), "currency": last[3],
                     "last_local": round(last[4], 2), "gap_days": statistics.median(gaps) if gaps else None,
                     "avg_local": round(sum(q * c for _d, q, _p, _cur, c in dl) / qty, 2) if qty else None,
                     "this": x["vendor"] == vendor})
    rows.sort(key=lambda r: -r["qty"])
    return rows


def _less_customer(z):
    """A window without the warehouses' sales to customers: real, recorded and purchases less them."""
    if not z:
        return z
    out = dict(z, m=dict(z["m"]))
    w = z.get("wsale") or 0.0
    for k in ("real", "recorded", "purchases"):
        out[k] = round(z[k] - w, 3)
        out["m"][k] = round(out[k] / z["months"], 3)
    out["sale"] = round(z["sale"] - w, 3)
    return out


def where(d, codes):
    """Where the stock is: [{location, qty, codes: {code: qty}}], the largest first, from the open item ledger
    entries; a last row "(not split by location)" when they do not add up to the item cards' inventory."""
    locs = {}
    for c in codes:
        for loc, q in ((d.get("by_location") or {}).get(c) or {}).items():
            x = locs.setdefault(loc, {"location": loc, "qty": 0.0, "codes": {}})
            x["qty"] += q
            x["codes"][c] = round(x["codes"].get(c, 0.0) + q, 3)
    rows = sorted(locs.values(), key=lambda x: -x["qty"])
    for x in rows:
        x["qty"] = round(x["qty"], 3)
    gap = sum(_f(((d.get("cards") or {}).get(c) or {}).get("stock")) for c in codes) - sum(x["qty"] for x in rows)
    if abs(gap) > 0.005 and d.get("by_location"):
        rows.append({"location": "(not split by location)", "qty": round(gap, 3), "codes": {}})
    return rows


def compute(d, P, groups_list, memory=None, theory=None):
    """Every line of the plan with its recommendation. d: what read() gave; P: clean_params; theory: Finance's
    answer for the items over the history window ({"items": {...}} or pending / error)."""
    memory = memory or {}
    today = date.fromisoformat(d["today"])
    cur = importpo._ym(today)
    lead = P["lead"] if P["lead"] is not None else d["vendor"].get("lead_days")
    lead_set = lead is not None
    lead = lead or 0.0
    cover = (lead + P["next"]) / MONTH
    arrival = today + timedelta(days=int(lead))
    W = importpo.windows(today, P["months"], arrival, cover)
    t_items = (theory or {}).get("items") or {}
    gmap = {}
    for g in groups_list:
        for it in g["items"]:
            gmap[it] = g
    lines, seen = [], set()
    for it in d.get("items") or []:
        g = gmap.get(it)
        key = g["name"] if g else it
        if key in seen:
            continue
        seen.add(key)
        codes = [c for c in (g["items"] if g else [it]) if c in (d.get("cards") or {})] or [it]
        cards = [(d.get("cards") or {}).get(c) or {} for c in codes]
        uoms = {c.get("uom") for c in cards if c.get("uom")}
        months = _sum_months([(d.get("months") or {}).get(c) or {} for c in codes])
        stock_all = sum(_f(c.get("stock")) for c in cards)
        w = importpo._window(months, stock_all, W["base"], cur)
        ly = importpo._window(months, stock_all, W["ly"], cur)
        se = importpo._window(months, stock_all, W["season"], cur)
        wsale_m = round((w.get("wsale") or 0.0) / w["months"], 3)
        if not P.get("customer", True):
            w, ly, se = _less_customer(w), _less_customer(ly), _less_customer(se)
        th_q = [t_items[c]["qty"] for c in codes if c in t_items and (t_items[c].get("recipes") or t_items[c].get("direct"))]
        theo_m = round(sum(th_q) / w["months"], 3) if th_q else None
        src = {"real": w["m"]["real"], "recorded": w["m"]["recorded"], "purchases": w["m"]["purchases"], "theoretical": theo_m,
               "customer": wsale_m}
        diff = importpo._pct(w["recorded"], w["real"])
        if w["real"] <= 0:
            auto, why = max(0.0, w["m"]["purchases"]), "No real consumption in the months read: the purchases per month."
        elif diff is not None and diff <= importpo.DEFAULTS["diff_ok"]:
            auto, why = w["m"]["real"], f"Recorded within {importpo.DEFAULTS['diff_ok']:g}% of real: the real consumption."
        elif diff is not None and diff <= importpo.DEFAULTS["diff_stop"]:
            auto, why = min(w["m"]["real"], w["m"]["recorded"]), f"Real and recorded {diff:g}% apart: the lower of the two."
        else:
            auto, why = w["m"]["real"], (f"Real and recorded {diff:g}% apart: the real consumption (it rests on the purchases); "
                                         f"the import form will ask the Cost Controller to verify.")
        basis = P["basis"]
        if basis == "theoretical" and theo_m is None:
            basis_used, base_m = "auto", auto
            why = "No theoretical use (not in a recipe sold, or not read yet): " + why
        elif basis == "auto":
            basis_used, base_m = "auto", auto
        else:
            basis_used, base_m, why = basis, max(0.0, src[basis] or 0.0), f"{BASES[basis]}, as chosen."
        factor = None
        if se and ly and se["m"]["real"] > 0 and ly["m"]["real"] > 0:
            factor = round(max(0.5, min(2.0, se["m"]["real"] / ly["m"]["real"])), 3)
        a = base_m * (factor if P["season"] and factor else 1.0)
        daily = a / MONTH
        if P["scope"] == "receiving":
            stock = sum(_f(((d.get("by_location") or {}).get(c) or {}).get(d.get("receiving") or P["receiving"])) for c in codes)
        else:
            stock = stock_all
        opens = [dict(o, item=c) for c in codes for o in (d.get("open_orders") or {}).get(c) or []]
        e = sum(o["qty"] for o in opens)
        c_safety = a * P["safety"] / MONTH
        f = max(0.0, a * cover + c_safety - stock - e)
        mem = memory.get(it) or {}
        pack, moq = importpo._opt(mem.get("pack")), importpo._opt(mem.get("moq"))
        rec = f
        if pack and pack > 0:
            rec = math.ceil(f / pack - 1e-9) * pack
        if moq and 0 < rec < moq:
            rec = moq
        arrivals = []
        for o in opens:
            day = o.get("expected") or ""
            at = (date.fromisoformat(day) - today).days if day else 0
            arrivals.append([max(0, at), o["qty"], o["order"], o.get("vendor") or "", bool(day)])
        before = sum(q for at, q, *_ in arrivals if at <= lead)
        at_arrival = stock + before - daily * lead
        # days the stock on hand covers by itself: no open order, no new order
        days_left = stock / daily if daily > 0 else None
        sup = _supplier_rows(d.get("suppliers") or {}, d["vendor"]["no"], codes)
        mine = next((s for s in sup if s["this"]), None)
        unit_local = (mine or {}).get("last_local") or (sup[0]["last_local"] if sup else None) \
            or _f(cards[0].get("last_direct")) or None
        lines.append({
            "key": key, "item": it, "codes": codes, "group": g["name"] if g else "", "uom": " / ".join(sorted(uoms)) or "",
            "mixed_units": len(uoms) > 1, "description": cards[0].get("description") or it if not g else g["name"],
            "descriptions": {c: ((d.get("cards") or {}).get(c) or {}).get("description") or c for c in codes},
            "sources": src, "diff": diff, "basis": basis_used, "why": why, "factor": factor, "season_on": P["season"],
            "a": round(a, 3), "daily": round(daily, 4), "cover": round(cover, 2), "safety": round(c_safety, 3),
            "use_cover": round(a * cover, 3), "customer_out": not P.get("customer", True),
            "stock": round(stock, 3), "stock_all": round(stock_all, 3), "open": round(e, 3), "worked": round(f, 3),
            "where": where(d, codes), "receiving": d.get("receiving") or P["receiving"],
            "recommended": round(rec, 3), "pack": pack, "moq": moq,
            "days_left": None if days_left is None else round(days_left, 1),
            "runout": None if days_left is None else (today + timedelta(days=int(days_left))).isoformat(),
            "at_arrival": round(at_arrival, 3), "arrival": arrival.isoformat(),
            "arrivals": arrivals, "open_orders": opens, "windows": {"base": w, "ly": ly, "season": se},
            "suppliers": sup, "this_vendor": mine, "unit_local": unit_local,
            "value_local": round(rec * unit_local, 2) if unit_local else None,
            "value_cur": round(rec * mine["last_price"], 2) if mine and mine.get("last_price") else None,
            "currency": (mine or {}).get("currency") or d["vendor"].get("currency") or "",
            "bought_here": d.get("bought_last", {}).get(it) or "", "status": "order" if rec > 0 else "enough"})
    lines.sort(key=lambda x: (x["status"] != "order", x["days_left"] if x["days_left"] is not None else 1e9))
    order = [x for x in lines if x["status"] == "order"]
    soon = [x for x in lines if x["runout"]]
    kpis = {"lines": len(lines), "to_order": len(order), "value_local": round(sum(x["value_local"] or 0 for x in order), 2),
            "value_cur": round(sum(x["value_cur"] or 0 for x in order), 2),
            "first_runout": min((x["runout"] for x in soon), default=None),
            "short_before_arrival": sum(1 for x in lines if x["at_arrival"] < 0)}
    return {"lines": lines, "kpis": kpis, "lead": lead, "lead_set": lead_set, "cover": round(cover, 2),
            "cover_to": (today + timedelta(days=int(round(lead + P["next"])))).isoformat(),
            "cover_from": today.isoformat(),
            "arrival": arrival.isoformat(), "windows": W, "params": P}
