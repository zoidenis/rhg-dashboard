"""Normalizes Business Central responses into application objects:
documents, operational events, PO backlog, supplier links and SLA exceptions.

Only fields that the MCP/OData layer actually returns are used. Anything a KPI
needs but BC does not expose is reported in DATA_GAPS instead of being estimated.
"""
from collections import defaultdict
from datetime import date, datetime, timedelta
import currency

INV, CM, RCPT = "Purchase Invoice", "Purchase Credit Memo", "Purchase Receipt"

# Capabilities the memo asks for that the published BC web services do not carry.
REQUISITION_GAP = {
    "kpi": "Purchase requisitions created / requisition-to-PO time",
    "missing": "The requisition worksheet is not published as a web service, so open requisitions cannot be read.",
    "requirement": "In BC: Web Services > New > Object Type Page > pick 'Req. Worksheet' > Service Name RequisitionLines > Published. "
                   "BC deletes a worksheet line once it is carried out into an order, so the app timestamps every line it sees "
                   "and measures how long it stayed open from its own history.",
}

CONTRACT_PRICE_GAP = {
    "kpi": "Expected or contracted supplier price",
    "missing": "No purchase price lines could be read, so paid prices cannot be checked against an agreed price.",
    "requirement": "RHG keeps its negotiated prices in the purchase price lists (P00001 and the rest), and those live "
                   "in the Price List Line table, not in the old Purchase Price table. Publishing the 'Purchase Prices' "
                   "page therefore answers with zero rows. In BC: Web Services > New > Object Type Page > Object ID "
                   "lookup > choose the page named 'Price List Lines' > Service Name PriceListLines > Published. The app "
                   "then reads the purchase lines that are active today and flags anything paid above the agreed price "
                   "by more than the tolerance in Settings.",
}

DATA_GAPS = [
    REQUISITION_GAP,
    CONTRACT_PRICE_GAP,
    {"kpi": "Approval status, approver, time waiting for approval",
     "missing": "Approval Entries (page 658) is not published, and PurchaseOrderList shows no 'Pending Approval' status.",
     "requirement": "Publish 'Approval Entries' with Document No., Approver ID, Status, Date-Time Sent for Approval."},
    {"kpi": "Buyer / responsible user on a purchase order",
     "missing": "Purchaser_Code and Assigned_User_ID are empty on every PurchaseOrderList row.",
     "requirement": "Populate Purchaser Code or Assigned User ID on purchase documents in BC."},
    {"kpi": "Document created / modified timestamps, reopened or corrected documents",
     "missing": "Purchase headers expose Document_Date only; no SystemCreatedAt / SystemModifiedAt in the published service.",
     "requirement": "Add SystemCreatedAt, SystemCreatedBy, SystemModifiedAt to the PurchaseOrderList web service."},
    {"kpi": "Unit of measure and item category on purchase value entries",
     "missing": "ValueEntries carries no UOM or item category field, so unit normalization cannot be verified.",
     "requirement": "Add Unit of Measure Code and Item Category Code to the ValueEntries query (or publish Purch. Inv. Line)."},
    {"kpi": "Contracted / approved price list and approved supplier list",
     "missing": "No purchase price or vendor agreement web service is published.",
     "requirement": "Publish 'Purchase Prices' (page 7012) and the approved vendor list."},
    {"kpi": "Delivery performance (promised vs actual receipt)",
     "missing": "Requested_Receipt_Date is blank (0001-01-01) on the purchase orders returned.",
     "requirement": "Fill Requested/Promised Receipt Date on purchase orders, or publish Purch. Rcpt. Header with expected dates."},
    {"kpi": "Line-level purchase price with supplier on open orders",
     "missing": "PurchaseLineBI exposes no unit price and no vendor; supplier is only linked after posting.",
     "requirement": "Extend the PurchaseLineBI query with Buy-from Vendor No., Direct Unit Cost and Line Amount."},
]


def _d(s):
    try:
        v = date.fromisoformat((s or "")[:10])
        return None if v.year < 1900 else v
    except ValueError:
        return None


def _f(v):
    try:
        return float(v or 0)
    except (TypeError, ValueError):
        return 0.0


def working_days_between(start, end, exclude_weekends=True):
    if not start or not end:
        return None
    if not exclude_weekends:
        return (end - start).days
    days, cur = 0, start
    step = 1 if end >= start else -1
    while cur != end:
        cur += timedelta(days=step)
        if cur.weekday() < 5:
            days += step
    return days


def supplier_index(vle_rows):
    """Document_No -> supplier, taken from the vendor ledger (the only place vendor is exposed)."""
    idx = {}
    for r in vle_rows:
        if r.get("Document_Type") in ("Invoice", "Credit Memo"):
            idx[str(r.get("Document_No"))] = {
                "vendor_no": r.get("Vendor_No"), "vendor": r.get("Vendor_Name") or r.get("Vendor_No"),
                "amount": -_f(r.get("Amount_LCY")), "posting_date": r.get("Posting_Date"),
                "document_date": r.get("Document_Date"), "type": r.get("Document_Type"),
            }
    return idx


def documents(ve_rows, suppliers, registers_by_entry=None):
    """Groups value entries into posted documents and attaches supplier + posting user."""
    docs = {}
    for r in ve_rows:
        key = (r.get("Document_Type"), str(r.get("Document_No")))
        d = docs.get(key)
        if d is None:
            sup = suppliers.get(key[1], {})
            d = docs[key] = {"type": key[0], "no": key[1], "lines": 0, "value": 0.0, "qty": 0.0,
                             "neg_lines": 0, "zero_lines": 0, "no_location": 0, "locations": [],
                             "posting": r.get("Posting_Date"), "document_date": r.get("Document_Date"),
                             "supplier": sup.get("vendor", ""), "vendor_no": sup.get("vendor_no", ""),
                             "entries": [], "items": [], "user": ""}
        d["lines"] += 1
        actual = _f(r.get("Cost_Amount_Actual"))
        d["value"] += actual + (_f(r.get("Cost_Amount_Expected")) if d["type"] == RCPT else 0)
        d["qty"] += _f(r.get("Item_Ledger_Entry_Quantity"))
        if d["type"] == INV and actual < 0:
            d["neg_lines"] += 1
        if d["type"] == INV and actual == 0:
            d["zero_lines"] += 1
        if r.get("Location_Code"):
            if r["Location_Code"] not in d["locations"]:     # small lists, not sets: a set per document of a
                d["locations"].append(r["Location_Code"])     # year was most of the build's memory (R05)
        else:
            d["no_location"] += 1
        if r.get("Item_No"):
            if r["Item_No"] not in d["items"]:
                d["items"].append(r["Item_No"])
        # only the highest entry is ever read (the posting user, the order): one number, not every entry (R05)
        e = r.get("Entry_No") or 0
        if not d["entries"]:
            d["entries"].append(e)
        elif e > d["entries"][0]:
            d["entries"][0] = e
    if registers_by_entry:
        for d in docs.values():
            d["user"] = registers_by_entry(max(d["entries"])) or ""
    return docs


def requisitions(lines, hist, settings):
    """Open requisition worksheet lines with the time each has been waiting."""
    th = settings["thresholds"]
    out = []
    for l in lines:
        h = hist.get(l["key"], {})
        hours = h.get("hours_open")
        severity = ("critical" if hours is not None and hours >= th["requisition_critical_hours"]
                    else "warning" if hours is not None and hours >= th["requisition_warning_hours"] else "")
        out.append({**l, "first_seen": h.get("first_seen"), "hours_open": hours, "severity": severity,
                    "value": _f(l.get("quantity")) * _f(l.get("unit_cost"))})
    out.sort(key=lambda r: (r["hours_open"] is None, -(r["hours_open"] or 0)))
    return out


def requisition_exceptions(reqs, settings):
    th = settings["thresholds"]
    out = []
    for r in reqs:
        if not r["severity"]:
            continue
        out.append({
            "code": f"req-{r['key']}", "rule": "Requisition not converted into an order",
            "severity": r["severity"],
            "title": f"Requisition {r['description'] or r['item']}: open {r['hours_open']:.0f}h",
            "detail": f"{_f(r['quantity']):,.2f} {r['uom'] or 'units'} for {r['location'] or 'no location'}"
                      f"{', supplier ' + r['vendor'] if r['vendor'] else ''}, waiting since {r['first_seen']} "
                      f"(warning {th['requisition_warning_hours']:.0f}h, critical {th['requisition_critical_hours']:.0f}h).",
            "impact": r["value"], "owner": settings["owners"].get("requisitions", ""),
            "document": r["item"], "document_type": "Requisition", "supplier": r["vendor"],
            "location": r["location"], "drill": {"kind": "requisitions", "key": ""},
            "next_action": "Convert it into a purchase order or clear the line.",
        })
    return out


def item_averages(ve_rows):
    """Average paid unit cost per item in the period, from posted value entries."""
    agg = defaultdict(lambda: {"cost": 0.0, "qty": 0.0, "desc": "", "locations": set()})
    for r in ve_rows:
        a = agg[r.get("Item_No")]
        a["cost"] += _f(r.get("Cost_Amount_Actual")) + _f(r.get("Cost_Amount_Expected"))
        a["qty"] += _f(r.get("Item_Ledger_Entry_Quantity"))
        if r.get("Item_Description"):
            a["desc"] = r["Item_Description"].strip()
        if r.get("Location_Code"):
            a["locations"].add(r["Location_Code"])
    return {k: {"avg": v["cost"] / v["qty"], "qty": v["qty"], "cost": v["cost"], "desc": v["desc"],
                "locations": sorted(v["locations"])}
            for k, v in agg.items() if v["qty"] > 0 and v["cost"] > 0}


def vendor_averages(ve_rows, suppliers):
    """{(item, vendor no): (paid unit cost, quantity)} from the invoice lines of the period: what each supplier
    actually invoiced, to set against that supplier's agreed price (audit R09)."""
    agg = defaultdict(lambda: [0.0, 0.0])
    for r in ve_rows:
        if r.get("Document_Type") != INV:
            continue
        v = (suppliers.get(str(r.get("Document_No"))) or {}).get("vendor_no")
        if not v:
            continue
        c = _f(r.get("Cost_Amount_Actual"))
        q = invoiced_qty(r)
        if not q:
            continue                          # a line with no quantity at all says nothing of the unit price
        a = agg[(str(r.get("Item_No")), str(v))]
        a[0] += c
        a[1] += q
    return {k: (c / q, q) for k, (c, q) in agg.items() if q > 0 and c > 0}


def invoiced_qty(r):
    """The quantity an invoice or credit-memo line invoices. A line that invoices a receipt posted before carries no
    quantity of its own (Item_Ledger_Entry_Quantity 0: the quantity is on the receipt), so it is its value at its
    cost per unit (18 Dec 2026: Tona-Alb's chicken gyros, 326.9 kg at 333.33, read as 0 kg; the few lines invoiced
    directly made the average 15,775 a kg)."""
    q = _f(r.get("Item_Ledger_Entry_Quantity"))
    if q:
        return q
    cpu = _f(r.get("Cost_per_Unit"))
    return _f(r.get("Cost_Amount_Actual")) / cpu if cpu else 0.0


def contract_match(lines, base_uom, period_end=""):
    """The agreed price line an item's purchases can be held against, and why not when it cannot: (line, reasons).
    A paid average is compared with an agreed price only like for like (audit R09, 17 Dec 2026): one agreed line,
    in the company's currency, per the unit the item is bought in, for any quantity, for the item itself (no
    variant), in force in the period. Otherwise the comparison is indicative and raises no exception."""
    if not lines:
        return None, ["no agreed price"]
    lines = sorted(lines, key=lambda x: (x.get("currency") != "", x.get("min_qty") or 0, x.get("starting") or ""))
    c, why = lines[0], []
    if len(lines) > 1:
        why.append(f"{len(lines)} agreed prices (suppliers, quantity tiers or variants)")
    if c.get("currency") and c["currency"].upper() != currency.code():
        why.append(f"agreed in {c['currency']}")
    if c.get("uom") and base_uom and c["uom"].upper() != base_uom.upper():
        why.append(f"agreed per {c['uom']}, bought in {base_uom}")
    if (c.get("min_qty") or 0) > 1:
        why.append(f"agreed for {c['min_qty']:g} or more")
    if c.get("variant"):
        why.append(f"agreed for variant {c['variant']}")
    if period_end and c.get("starting") and c["starting"][:4] > "0001" and c["starting"] > period_end:
        why.append(f"agreed from {c['starting']}, after the period")
    return c, why


def agreed_net(c):
    """The agreed unit price after its line discount, excluding VAT (bc_client takes VAT out)."""
    return _f(c.get("price")) * (1 - _f(c.get("line_disc")) / 100)


def contract_exceptions(items, prices, settings, lines_by_item=None, vendor_avgs=None, catalog=None, period_end=""):
    """Items paid above the agreed purchase price beyond the tolerance. Each row says its basis: "matched" (like for
    like: the same supplier's invoices against its one agreed line, same currency, unit and quantity basis) or
    "indicative" (with the reason); only matched rows raise an exception (audit R09)."""
    if not prices:
        return [], []
    tol = settings["thresholds"].get("price_above_contract_pct", 2)
    lines_by_item, vendor_avgs, catalog = lines_by_item or {}, vendor_avgs or {}, catalog or {}
    rows, out = [], []
    for item_no, a in items.items():
        if not prices.get(str(item_no)) or not prices[str(item_no)].get("price"):
            continue
        c, why = contract_match(lines_by_item.get(str(item_no)) or [prices[str(item_no)]],
                                ((catalog.get(str(item_no)) or {}).get("uom") or ""), period_end)
        agreed = agreed_net(c)
        if not agreed:
            continue
        paid, qty = a["avg"], a["qty"]
        if c.get("vendor"):
            got = vendor_avgs.get((str(item_no), str(c["vendor"])))
            if got:
                paid, qty = got
            else:
                why.append(f"not invoiced by {c['vendor']} in the period")
        pct = (paid - agreed) / agreed * 100
        over = (paid - agreed) * qty
        basis = "indicative" if why else "matched"
        rows.append({"item_no": item_no, "desc": a["desc"], "paid": paid, "contract": agreed,
                     "pct": pct, "overpaid": over, "qty": qty, "vendor": c.get("vendor", ""),
                     "locations": a["locations"], "basis": basis, "why": "; ".join(why)})
        if pct > tol and basis == "matched":
            out.append({
                "code": f"contract-{item_no}", "rule": "Paid above the contracted price",
                "severity": "critical" if pct > tol * 3 else "warning",
                "title": f"{a['desc'] or item_no}: paid {pct:+.1f}% above the agreed price",
                "detail": f"Agreed {agreed:,.2f}, paid {paid:,.2f} {currency.code()} on {qty:,.2f} units "
                          f"({over:+,.0f} {currency.code()}), on {c.get('vendor')}'s invoices. Tolerance {tol:.0f}%.",
                "impact": over, "owner": settings["owners"].get("price", ""),
                "document": item_no, "document_type": "Item", "supplier": c.get("vendor", ""),
                "location": ", ".join(a["locations"]), "drill": {"kind": "item", "key": item_no},
                "next_action": "Charge back the difference or update the price list if the agreement changed.",
            })
    rows.sort(key=lambda r: (r["basis"] != "matched", -r["overpaid"]))
    return rows, out


def purchase_orders(po_rows, settings, today=None):
    """Open purchase orders, their age and the value received but not yet invoiced."""
    today = today or date.today()
    th = settings["thresholds"]
    out = []
    for r in po_rows:
        if r.get("Document_Type") != "Order":
            continue
        doc_date = _d(r.get("Document_Date")) or _d(r.get("Posting_Date"))
        age = working_days_between(doc_date, today, settings.get("exclude_weekends", True)) if doc_date else None
        pending = _f(r.get("Amount_Received_Not_Invoiced_excl_VAT_LCY"))
        out.append({
            "no": r.get("No"), "supplier": r.get("Buy_from_Vendor_Name") or r.get("Buy_from_Vendor_No"),
            "vendor_no": r.get("Buy_from_Vendor_No"), "location": r.get("Location_Code") or "",
            "status": r.get("Status"), "document_date": r.get("Document_Date"),
            "order_date": str(r.get("Order_Date") or r.get("Document_Date") or "")[:10],
            "posting_date": r.get("Posting_Date"), "amount": _f(r.get("Amount")),
            "received_not_invoiced": pending, "age_days": age,
            # the order's own currency: blank is the company's (EUR for the Kosovo company, not ALL), audit R07
            "currency": (r.get("Currency_Code") or currency.code()).upper(),
            "assigned_user": r.get("Assigned_User_ID") or "",
            "flag": ("invoice_due" if pending > 0 and (age or 0) * 24 > th["receipt_to_invoice_hours"]
                     else "stale" if (age or 0) > th["po_open_days"] else ""),
        })
    out.sort(key=lambda p: (p["received_not_invoiced"], p["amount"]), reverse=True)
    return out


def events(docs, pos, limit=600, reqs=None, closed_reqs=None, order_hist=None):
    """Live operations feed from the events BC actually records, plus what the app has tracked itself."""
    ev = []
    for r in (reqs or []):
        ev.append({
            "kind": "Requisition open", "date": (r.get("first_seen") or "")[:10], "user": r.get("user", ""),
            "document": r.get("item") or r.get("key"), "document_type": "Requisition", "supplier": r.get("vendor", ""),
            "location": r.get("location", ""), "amount": r.get("value") or 0, "lines": None,
            "status": "Awaiting order", "sort": (r.get("first_seen") or "", 0),
            "age_days": round((r.get("hours_open") or 0) / 24, 1) if r.get("hours_open") is not None else None,
            "next_action": "Convert into a purchase order.",
        })
    for c in (closed_reqs or [])[:500]:            # every requisition carried out, for Live operations by location
        ev.append({
            "kind": "Requisition carried out", "date": (c.get("closed_at") or "")[:10], "user": c.get("user", ""),
            "document": c.get("item") or c.get("key"), "document_type": "Requisition", "supplier": c.get("vendor", ""),
            "location": c.get("location", ""), "amount": 0, "lines": None,
            "status": f"Closed after {c['hours_open']:.0f}h" if c.get("hours_open") is not None else "Closed",
            "sort": (c.get("closed_at") or "", 0), "next_action": "None",
        })
    label = {INV: "Purchase invoice posted", CM: "Credit note posted", RCPT: "Goods receipt posted"}
    for d in docs.values():
        ev.append({
            "kind": label.get(d["type"], d["type"]), "date": d["posting"], "user": d["user"],
            "document": d["no"], "document_type": d["type"], "supplier": d["supplier"],
            "location": ", ".join(sorted(d["locations"])), "amount": d["value"], "lines": d["lines"],
            "status": "Posted", "sort": (d["posting"] or "", max(d["entries"])),
            "next_action": ("Check negative lines: should this be a credit note?" if d["neg_lines"]
                            else "Add the missing price" if d["zero_lines"] else "None"),
        })
    for p in pos:
        h = (order_hist or {}).get(p["no"], {})
        ev.append({
            "kind": "Purchase order open" if p["status"] == "Open" else "Purchase order released",
            "date": p["document_date"], "user": p["assigned_user"], "document": p["no"],
            "document_type": "Purchase Order", "supplier": p["supplier"], "location": p["location"],
            "amount": p["amount"] or p["received_not_invoiced"], "lines": None, "status": p["status"],
            "sort": (p["document_date"] or "", 0),
            "next_action": ("Post the vendor invoice: goods already received" if p["received_not_invoiced"] > 0
                            else "Release or close the order" if p["status"] == "Open" else "Await receipt"),
            "age_days": p["age_days"],
            "hours_in_status": h.get("hours_in_status"), "released_after_hours": h.get("released_after_hours"),
        })
    ev.sort(key=lambda e: e["sort"], reverse=True)
    for e in ev:
        e.pop("sort", None)
    return ev[:limit]


def sla_exceptions(docs, pos, movers, settings, meta):
    """Applies the configurable service-level rules to the normalized objects."""
    th = settings["thresholds"]
    out = []

    def add(code, rule, severity, title, detail, impact, owner_key="default", **extra):
        out.append({"code": code, "rule": rule, "severity": severity, "title": title, "detail": detail,
                    "impact": impact, "owner": settings["owners"].get(owner_key, ""), **extra})

    for p in pos:
        if p["received_not_invoiced"] > 0 and (p["age_days"] or 0) * 24 > th["receipt_to_invoice_hours"]:
            sev = "critical" if p["received_not_invoiced"] >= th["exception_spend"] else "warning"
            add(f"po-invoice-{p['no']}", "Goods received, invoice not posted", sev,
                f"PO {p['no']} · {p['supplier']}: goods received, no invoice",
                f"{p['received_not_invoiced']:,.0f} {currency.code()} received but not invoiced, order open {p['age_days']} working days "
                f"(threshold {th['receipt_to_invoice_hours']:.0f}h).",
                p["received_not_invoiced"], "invoices", document=p["no"], document_type="Purchase Order",
                supplier=p["supplier"], location=p["location"],
                next_action="Chase the vendor invoice or post it; the cost is accrued but unconfirmed.")
        elif p["status"] == "Open" and (p["age_days"] or 0) > th["po_open_days"]:
            add(f"po-stale-{p['no']}", "Purchase order open too long", "warning",
                f"PO {p['no']} · {p['supplier']}: open {p['age_days']} working days",
                f"Order value {p['amount']:,.0f} {currency.code()}, still Open (threshold {th['po_open_days']:.0f} days).",
                p["amount"], "default", document=p["no"], document_type="Purchase Order",
                supplier=p["supplier"], location=p["location"],
                next_action="Release, amend or close the order.")

    for m in movers:
        if abs(m["pct"]) < th["price_review_pct"] or m["pct"] < 0:
            continue
        critical = m["pct"] >= th["price_critical_pct"] or m["impact"] >= th["price_critical_impact"]
        add(f"price-{m['item_no']}-{meta['current'][0]}", "Price increase above threshold",
            "critical" if critical else "warning",
            f"{m['desc'] or m['item_no']}: price up {m['pct']:+.1f}%",
            f"Average unit cost {m['prev_avg']:,.2f} → {m['cur_avg']:,.2f} {currency.code()} on {m['cur_qty']:,.2f} units, "
            f"cost impact {m['impact']:+,.0f} {currency.code()}.",
            m["impact"], "price", document=m["item_no"], document_type="Item",
            location=", ".join(m["locations"]), drill={"kind": "item", "key": m["item_no"]},
            next_action="Confirm the new price with the supplier or revert to the agreed price.")

    for d in docs.values():
        if d["type"] != INV:
            continue
        if d["neg_lines"]:
            add(f"neg-{d['no']}", "Negative lines on a purchase invoice", "warning",
                f"Invoice {d['no']} · {d['supplier'] or 'unknown supplier'}: {d['neg_lines']} negative line(s)",
                "A return posted as an invoice line instead of a credit note distorts cost and vendor balance.",
                abs(d["value"]), "invoices", document=d["no"], document_type=INV, supplier=d["supplier"],
                location=", ".join(sorted(d["locations"])), drill={"kind": "document", "key": d["no"]},
                next_action="Reverse and repost as a purchase credit memo.")
        if d["zero_lines"]:
            add(f"zero-{d['no']}", "Invoice line with no cost", "warning",
                f"Invoice {d['no']}: {d['zero_lines']} line(s) posted at zero cost",
                "Zero-cost lines understate food cost until the price is corrected.",
                0, "data_quality", document=d["no"], document_type=INV, supplier=d["supplier"],
                location=", ".join(sorted(d["locations"])), drill={"kind": "document", "key": d["no"]},
                next_action="Add the missing unit price and repost.")
        if d["no_location"]:
            add(f"noloc-{d['no']}", "Missing location on posted lines", "warning",
                f"Invoice {d['no']}: {d['no_location']} line(s) without a location",
                "Lines without a location cannot be allocated to a venue's food cost.",
                0, "data_quality", document=d["no"], document_type=INV, supplier=d["supplier"],
                drill={"kind": "document", "key": d["no"]},
                next_action="Correct the location dimension on the document.")
        lag = None
        pd, dd = _d(d["posting"]), _d(d["document_date"])
        if pd and dd:
            lag = (pd - dd).days
        if lag is not None and lag > th["invoice_posting_late_days"]:
            add(f"late-{d['no']}", "Invoice posted late", "warning",
                f"Invoice {d['no']} posted {lag} days after the vendor's invoice date",
                f"Vendor invoice dated {d['document_date']}, posted {d['posting']} "
                f"(threshold {th['invoice_posting_late_days']:.0f} days).",
                d["value"], "invoices", document=d["no"], document_type=INV, supplier=d["supplier"],
                location=", ".join(sorted(d["locations"])), drill={"kind": "document", "key": d["no"]},
                next_action="Check where the document was held before posting.")
        if not d["supplier"]:
            add(f"nosup-{d['no']}", "Posted invoice without a vendor match", "info",
                f"Invoice {d['no']}: no vendor ledger entry matched",
                "The vendor could not be resolved from the vendor ledger for this document number.",
                d["value"], "data_quality", document=d["no"], document_type=INV,
                drill={"kind": "document", "key": d["no"]},
                next_action="Check the document number and vendor posting group.")

    rank = {"critical": 0, "warning": 1, "info": 2}
    out.sort(key=lambda e: (rank.get(e["severity"], 3), -abs(e.get("impact") or 0)))
    return out


def supplier_summary(docs, settings, limit=20):
    """Supplier spend (item lines of invoices less credit memos, at BC cost) and concentration from posted documents
    (vendor comes from the ledger join). Supplier performance itself reads every line of the documents (suppliers.py)."""
    agg = defaultdict(lambda: {"spend": 0.0, "invoices": 0, "credit_notes": 0, "lines": 0,
                               "items": set(), "locations": set(), "issues": 0})
    for d in docs.values():
        if d["type"] not in (INV, CM) or not d["supplier"]:
            continue
        a = agg[d["supplier"]]
        a["spend"] += d["value"]          # a credit memo's value is negative: it is taken off the invoices
        if d["type"] == INV:
            a["invoices"] += 1
        else:
            a["credit_notes"] += 1
        a["lines"] += d["lines"]
        a["items"].update(d["items"])
        a["locations"].update(d["locations"])
        a["issues"] += (1 if d["neg_lines"] or d["zero_lines"] else 0)
    total = sum(max(0.0, a["spend"]) for a in agg.values()) or 1
    rows = [{"supplier": k, "spend": v["spend"], "share": v["spend"] / total * 100, "invoices": v["invoices"],
             "credit_notes": v["credit_notes"], "lines": v["lines"], "items": len(v["items"]),
             "locations": sorted(v["locations"]), "issues": v["issues"],
             "avg_invoice": v["spend"] / v["invoices"] if v["invoices"] else 0}
            for k, v in agg.items()]
    rows.sort(key=lambda r: r["spend"], reverse=True)
    return rows[:limit], total


def supplier_matrix(rows, suppliers, prev_rows, prev_suppliers, catalog):
    """Supplier performance → Location intelligence and Whole company: invoiced purchases (purchase invoices less
    credit memos, actual cost) by location, supplier and item, and each location's suppliers in the comparison
    period. Only invoice and credit-memo lines name a supplier (the vendor ledger joined on the document number),
    so goods received and not yet invoiced are not here. Quantity: the line's quantity, else value / cost per unit
    (a line invoicing an earlier receipt carries no quantity of its own)."""
    agg, docs, vendors = defaultdict(lambda: [0.0, 0.0]), defaultdict(lambda: [set(), set()]), {}
    for r in rows:
        t = r.get("Document_Type")
        if t not in (INV, CM):
            continue
        s = suppliers.get(str(r.get("Document_No"))) or {}
        sup = s.get("vendor")
        if not sup:
            continue
        vendors.setdefault(sup, s.get("vendor_no") or "")
        loc, item = r.get("Location_Code") or "", str(r.get("Item_No") or "")
        v = _f(r.get("Cost_Amount_Actual"))
        q = _f(r.get("Item_Ledger_Entry_Quantity"))
        if not q and _f(r.get("Cost_per_Unit")):
            q = v / _f(r.get("Cost_per_Unit"))
        a = agg[(loc, sup, item)]
        a[0] += q
        a[1] += v
        docs[(loc, sup)][0 if t == INV else 1].add(str(r.get("Document_No")))
    prev = defaultdict(float)
    for r in prev_rows:
        if r.get("Document_Type") not in (INV, CM):
            continue
        sup = (prev_suppliers.get(str(r.get("Document_No"))) or {}).get("vendor")
        if sup:
            prev[(r.get("Location_Code") or "", sup)] += _f(r.get("Cost_Amount_Actual"))
    items = {}
    for _loc, _sup, item in agg:
        if item and item not in items:
            c = (catalog or {}).get(item) or {}
            items[item] = [c.get("desc") or "", c.get("code") or c.get("posting_group") or "", c.get("uom") or ""]
    return {"vendors": vendors, "items": items,
            "rows": [[k[0], k[1], k[2], round(a[0], 3), round(a[1], 2)] for k, a in agg.items() if a[0] or a[1]],
            "docs": [[k[0], k[1], len(d[0]), len(d[1])] for k, d in docs.items()],
            "prev": [[k[0], k[1], round(v, 2)] for k, v in prev.items() if v]}



def transfer_matrix(rows, date_from, date_to, locations_in_transit=("TRANSIT",)):
    """Goods each location received from the other locations of the company in the period (transfer receipts at
    the location, at their cost), by receiving location, sending location and item.

    A transfer goes out with a shipment (−quantity at the sender, + at the in-transit location) and comes in with a
    receipt (− at in-transit, + at the receiver); the receipt does not name the sender. It is found by pairing the
    receipt's in-transit line with a shipment line of the same item, quantity and cost (the sender's line, or one
    in-transit line: BC splits those by cost layer), then the item alone (the latest shipment before it from another
    location); a direct transfer (no in-transit) names both.
    rows: the transfer entries from 45 days before the period to its end, so shipments of the period before count."""
    transit = {x.upper() for x in locations_in_transit}
    is_t = lambda loc: (loc or "").upper() in transit or "TRANSIT" in (loc or "").upper()
    ships = defaultdict(list)         # document -> lines
    rec = defaultdict(list)
    for r in rows:
        t = r.get("Document_Type") or ""
        (ships if "Shipment" in t else rec)[str(r.get("Document_No"))].append(r)
    origin_of_ship = {}
    by_exact, by_item = defaultdict(list), defaultdict(list)
    for doc, lines in ships.items():
        out = [l for l in lines if _f(l.get("Quantity")) < 0 and not is_t(l.get("Location_Code"))]
        if not out:
            continue
        o = max(out, key=lambda l: abs(_f(l.get("Cost_Amount_Actual")))).get("Location_Code") or ""
        origin_of_ship[doc] = o
        for l in out:                  # BC splits the in-transit lines by cost layer; the receipt has the sender's total
            by_exact[(str(l.get("Item_No") or ""), round(-_f(l.get("Quantity")), 4),
                      round(-_f(l.get("Cost_Amount_Actual")), 2))].append(l.get("Location_Code") or "")
        for l in lines:
            if is_t(l.get("Location_Code")) and _f(l.get("Quantity")) > 0:
                item = str(l.get("Item_No") or "")
                by_exact[(item, round(_f(l.get("Quantity")), 4), round(_f(l.get("Cost_Amount_Actual")), 2))].append(o)
                by_item[item].append((str(l.get("Posting_Date") or ""), o))
    for v in by_item.values():
        v.sort()
    agg, docs = defaultdict(lambda: [0.0, 0.0]), defaultdict(set)
    unmatched = 0
    for doc, lines in rec.items():
        ins = [l for l in lines if _f(l.get("Quantity")) > 0 and not is_t(l.get("Location_Code"))
               and date_from <= str(l.get("Posting_Date") or "")[:10] <= date_to]
        if not ins:
            continue
        outs = [l for l in lines if _f(l.get("Quantity")) < 0 and not is_t(l.get("Location_Code"))]
        receivers = {l.get("Location_Code") or "" for l in ins}
        votes = defaultdict(float)
        if outs:                       # a direct transfer names the sender on the same document
            for l in outs:
                votes[l.get("Location_Code") or ""] += abs(_f(l.get("Cost_Amount_Actual")))
        for l in lines:
            if not (is_t(l.get("Location_Code")) and _f(l.get("Quantity")) < 0):
                continue
            item = str(l.get("Item_No") or "")
            k = (item, round(-_f(l.get("Quantity")), 4), round(-_f(l.get("Cost_Amount_Actual")), 2))
            exact = [o for o in by_exact.get(k, []) if o not in receivers]
            if exact:
                votes[exact[0]] += abs(_f(l.get("Cost_Amount_Actual")))
            else:                      # a location does not send to itself: its own shipments are not the source
                before = [o for d, o in by_item.get(item, []) if d <= str(l.get("Posting_Date") or "") and o not in receivers]
                if before:
                    votes[before[-1]] += abs(_f(l.get("Cost_Amount_Actual"))) * 0.5
        votes = {k: v for k, v in votes.items() if k not in receivers}
        sender = max(votes.items(), key=lambda kv: kv[1])[0] if votes else ""
        if not sender:
            unmatched += 1
        for l in ins:
            to = l.get("Location_Code") or ""
            if to == sender:
                continue
            a = agg[(to, sender, str(l.get("Item_No") or ""))]
            a[0] += _f(l.get("Quantity"))
            a[1] += _f(l.get("Cost_Amount_Actual"))
            docs[(to, sender)].add(doc)
    return {"rows": [[k[0], k[1], k[2], round(a[0], 3), round(a[1], 2)] for k, a in agg.items() if a[0] or a[1]],
            "docs": [[k[0], k[1], len(v)] for k, v in docs.items()], "unmatched_documents": unmatched}
