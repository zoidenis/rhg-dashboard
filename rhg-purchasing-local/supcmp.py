"""Prices & contracts → Supplier comparison: two suppliers' prices for the same items (Geri, 10 Dec 2026).

Decisions the same day: a tab of Prices & contracts; for each supplier the average paid in the period, the last price
paid, the contract price, all in the company's currency at BC's exchange rate beside the invoice currency; only the
items both supplied, with what the period's quantities would have cost bought from the cheaper one; each item's
price month by month and an Excel export.

The purchases are Negotiations' store (negotiations.py, data/negotiations.db): posted purchase invoices (cancelled
and corrective left out) minus posted credit memos, their item lines, quantity in the item's base unit (Item Units of
Measure; a line whose unit has no conversion is left out and counted), amount excluding VAT after discounts, in the
document's currency. Per item + variant and supplier:
  average paid = net amount ÷ net quantity (invoices − credit memos), in the invoice currency when there is one, and
                 in the company's currency at the average of BC's Currency Exchange Rates over the period (each
                 month's lines at that month's average for the month by month figures);
  last price   = the last invoice line of the period: amount ÷ base quantity, at the rate in force that day;
  contract     = the purchase price list lines valid today of that supplier (bc_client.price_lines, excluding VAT,
                 per base unit after the line discount), at today's rate.
Difference = (B − A) ÷ A on the averages in the company's currency. What-if: the quantity of both bought at the
cheaper average, against what was paid. Freight, item charges and rebates are not in the price. Nothing is written
to Business Central.
"""
from datetime import date, timedelta

import fx
import negotiations
import savings


def _f(v):
    try:
        return float(v or 0)
    except (TypeError, ValueError):
        return 0.0


def _months(a, b):
    out, y, m = [], a.year, a.month
    while (y, m) <= (b.year, b.month):
        s = date(y, m, 1)
        e = (date(y + (m == 12), m % 12 + 1, 1) - timedelta(days=1))
        out.append((f"{y}-{m:02d}", max(s, a), min(e, b)))
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return out


def lines_of(company, a, b, vendors=None):
    with negotiations._lock:
        db = negotiations._db()
        q = ("SELECT kind, doc, day, vendor, currency, item, variant, base_qty, amount, unit_ok FROM lines "
             "WHERE company=? AND day>=? AND day<=?")
        args = [company, a.isoformat(), b.isoformat()]
        if vendors:
            q += f" AND vendor IN ({','.join('?' * len(vendors))})"
            args += list(vendors)
        rows = db.execute(q, args).fetchall()
        names = dict(db.execute("SELECT kind || '|' || code, name FROM names WHERE company=?", (company,)).fetchall())
    return rows, names


def vendor_list(company, a, b, local):
    """The suppliers invoiced in the period, the largest first: [{no, name, lines, items}]."""
    rows, names = lines_of(company, a, b)
    agg = {}
    for kind, _doc, _day, vendor, _cur, item, _var, _bq, amt, _ok in rows:
        x = agg.setdefault(vendor, {"no": vendor, "name": names.get("vendor|" + vendor, vendor), "lines": 0, "items": set()})
        x["lines"] += 1
        x["items"].add(item)
    out = [dict(v, items=len(v["items"])) for v in agg.values()]
    out.sort(key=lambda v: (-v["items"], v["name"].lower()))
    return out


def item_list(company, a, b, catalog=None):
    """Every item bought in the period, from any supplier, for the search's options (Geri, 11 Dec 2026: typing "dom"
    offers Dom Perignon): [{item, desc, vendors: [[no, name, lines]] the most lines first}], by description."""
    catalog = catalog or {}
    rows, names = lines_of(company, a, b)
    per = {}
    for kind, _doc, _day, vendor, _cur, item, _var, _bq, _amt, _ok in rows:
        if kind != "inv":
            continue
        v = per.setdefault(item, {})
        v[vendor] = v.get(vendor, 0) + 1
    out = []
    for item, vs in per.items():
        desc = names.get("item|" + item) or (catalog.get(item) or {}).get("desc") or item
        out.append({"item": item, "desc": desc, "vendors": [[no, names.get("vendor|" + no, no), n]
                                                            for no, n in sorted(vs.items(), key=lambda x: (-x[1], x[0]))]})
    out.sort(key=lambda x: (x["desc"].lower(), x["item"]))
    return out


def build(company, a, b, va, vb, local, series, contracts, catalog=None, q="", item=""):
    """The comparison (pure: the tests feed it). series: {currency: [(starting date, rate)]} (fx.parse);
    contracts: {(item, variant): {vendor: [{price, currency, list, min_qty}]}} per base unit. item: that item only (an
    option of the search)."""
    catalog = catalog or {}
    only_item = (item or "").strip()                   # before the loops below, which use the name item
    rows, names = lines_of(company, a, b, [va, vb])
    fallback = {}

    def average(cur, s, e):
        """The period's average rate; when BC has no rate for part of it, the rate in force at its end (or the first
        rate BC holds), said on the screen."""
        r = fx.average(series.get(cur), s, e)
        if r is not None:
            return r
        rr, d = fx.closing(series.get(cur) or [], e)
        if rr is None and series.get(cur):
            d, rr = series[cur][0]
        if rr is not None:
            fallback[cur] = d.isoformat() if hasattr(d, "isoformat") else str(d)
        return rr
    avg = {c: average(c, a, b) for c in series}
    mavg = {}

    def month_rate(cur, ym, s, e):
        if not cur or cur == local:
            return 1.0
        k = (cur, ym)
        if k not in mavg:
            mavg[k] = average(cur, s, e)
        return mavg[k]
    months = _months(a, b)
    mon = {m[0]: m for m in months}
    data, skipped, no_rate = {}, 0, set()
    for kind, doc, day, vendor, cur, item, variant, bq, amt, ok in rows:
        if not ok or not bq:
            skipped += 1
            continue
        cur = cur or local
        sign = 1 if kind == "inv" else -1
        r = avg.get(cur) if cur != local else 1.0
        ym = day[:7]
        mr = month_rate(cur, ym, mon[ym][1], mon[ym][2]) if ym in mon else r
        if r is None or mr is None:
            no_rate.add(cur)
            continue
        x = data.setdefault((item, variant), {}).setdefault(vendor, {
            "qty": 0.0, "amount": {}, "local": 0.0, "lines": 0, "last": None, "months": {}})
        x["qty"] += sign * bq
        x["amount"][cur] = x["amount"].get(cur, 0.0) + sign * amt
        x["local"] += sign * amt * r
        x["lines"] += 1
        m = x["months"].setdefault(ym, [0.0, 0.0])
        m[0] += sign * bq
        m[1] += sign * amt * mr
        if kind == "inv" and bq > 0 and (x["last"] is None or (day, doc) >= (x["last"]["day"], x["last"]["doc"])):
            rd, _ = fx.closing(series.get(cur) or [], date.fromisoformat(day)) if cur != local else (1.0, None)
            rd = rd if rd is not None else r
            x["last"] = {"day": day, "doc": doc, "price": amt / bq, "currency": cur,
                         "local": None if rd is None else amt / bq * rd}
    today_rate = {c: fx.closing(s, date.today())[0] or avg.get(c) for c, s in series.items()}

    def side(x, item, variant, vendor):
        if not x or x["qty"] <= 0 or x["local"] <= 0:
            return None
        curs = [c for c, v in x["amount"].items() if abs(v) > 0.005]
        one = curs[0] if len(curs) == 1 else None
        con = []
        for c in (contracts.get((item, variant)) or {}).get(vendor) or []:
            cc = c.get("currency") or local
            rt = 1.0 if cc == local else today_rate.get(cc)
            con.append(dict(c, currency=cc, local=None if rt is None or c.get("price") is None else round(c["price"] * rt, 4)))
        return {"qty": round(x["qty"], 3), "spend": round(x["local"], 2), "avg": round(x["local"] / x["qty"], 4),
                "avg_cur": round(x["amount"][one] / x["qty"], 4) if one else None, "currency": one or "mixed",
                "lines": x["lines"], "last": x["last"], "contract": con,
                "months": {k: round(v[1] / v[0], 4) for k, v in x["months"].items() if v[0] > 0 and v[1] > 0},
                "month_qty": {k: round(v[0], 3) for k, v in x["months"].items()}}
    out, only = [], {va: 0, vb: 0}
    text = (q or "").strip().upper()
    if only_item:
        text = ""                                       # the option chosen: its code decides, not the words
    for (item, variant), per in data.items():
        if only_item and item != only_item:
            continue
        A, B = side(per.get(va), item, variant, va), side(per.get(vb), item, variant, vb)
        desc = names.get("item|" + item) or (catalog.get(item) or {}).get("desc") or item
        if text and not all(w in f"{item} {desc}".upper() for w in text.split()):
            continue
        if not (A and B):
            if A:
                only[va] += 1
            if B:
                only[vb] += 1
            continue
        diff = (B["avg"] - A["avg"]) / A["avg"] * 100
        cheaper = va if A["avg"] < B["avg"] else vb if B["avg"] < A["avg"] else ""
        best = min(A["avg"], B["avg"])
        paid = A["spend"] + B["spend"]
        whatif = (A["qty"] + B["qty"]) * best
        c = catalog.get(item) or {}
        out.append({"item": item, "variant": variant, "description": desc, "uom": c.get("uom") or "",
                    "group": c.get("g4") or c.get("g3") or "", "a": A, "b": B, "diff": round(diff, 2), "cheaper": cheaper,
                    "paid": round(paid, 2), "whatif": round(whatif, 2), "saving": round(paid - whatif, 2)})
    out.sort(key=lambda r: -r["saving"])
    k = {"items": len(out), "a_cheaper": sum(1 for r in out if r["cheaper"] == va),
         "b_cheaper": sum(1 for r in out if r["cheaper"] == vb),
         "a_spend": round(sum(r["a"]["spend"] for r in out), 2), "b_spend": round(sum(r["b"]["spend"] for r in out), 2),
         "paid": round(sum(r["paid"] for r in out), 2), "saving": round(sum(r["saving"] for r in out), 2),
         "only_a": only[va], "only_b": only[vb]}
    k["saving_pct"] = round(k["saving"] / k["paid"] * 100, 1) if k["paid"] else None
    # what the two suppliers would cost on the same basket: every item's quantity of both at each one's average
    k["basket_a"] = round(sum((r["a"]["qty"] + r["b"]["qty"]) * r["a"]["avg"] for r in out), 2)
    k["basket_b"] = round(sum((r["a"]["qty"] + r["b"]["qty"]) * r["b"]["avg"] for r in out), 2)
    return {"rows": out, "kpis": k, "months": [m[0] for m in months], "skipped": skipped, "no_rate": sorted(no_rate),
            "rates": {c: round(r, 4) for c, r in avg.items() if r and c != local}, "rate_fallback": fallback,
            "names": {va: names.get("vendor|" + va, va), vb: names.get("vendor|" + vb, vb)}}


def contracts_of(client, company, local):
    """{(item, variant): {vendor: [{price per base unit excluding VAT after the line discount, currency, list,
    min_qty}]}} of the price lists valid today."""
    uom = savings._uoms(client, company)
    lines, _zero, _st = client.price_lines(company)
    out = {}
    for p in lines or []:
        it = str(p.get("item") or "")
        code = str(p.get("uom") or "").upper()
        per = 1.0 if not code else uom.get((it, code))
        if not it or not per:
            continue
        price = _f(p.get("price")) * (1 - _f(p.get("line_disc")) / 100) / per
        out.setdefault((it, p.get("variant") or ""), {}).setdefault(str(p.get("vendor") or ""), []).append(
            {"price": round(price, 4), "currency": p.get("currency") or local, "list": p.get("list") or "",
             "min_qty": _f(p.get("min_qty"))})
    return out


def render_xlsx(r, meta):
    import xlsxtable
    na, nb = r["names"][meta["a"]], r["names"][meta["b"]]
    loc = meta["local"]
    head = ["Item", "Variant", "Description", "Unit", f"{na}: quantity", f"{na}: average ({loc})", f"{na}: average (invoice)",
            f"{na}: currency", f"{na}: last price ({loc})", f"{na}: last date", f"{na}: contract ({loc})",
            f"{nb}: quantity", f"{nb}: average ({loc})", f"{nb}: average (invoice)", f"{nb}: currency",
            f"{nb}: last price ({loc})", f"{nb}: last date", f"{nb}: contract ({loc})",
            "Difference B vs A", "Cheaper", f"Paid ({loc})", f"At the cheaper ({loc})", f"Saving ({loc})"]
    fm = ["text", "text", "text", "text"] + ["qty", "num", "qty", "text", "num", "date", "num"] * 2 + ["pct", "text", "num", "num", "num"]

    def con(s):
        c = [x["local"] for x in s["contract"] if x.get("local") is not None]
        return min(c) if c else None
    rows = []
    for x in r["rows"]:
        line = [x["item"], x["variant"], x["description"], x["uom"]]
        for s in (x["a"], x["b"]):
            line += [s["qty"], s["avg"], s["avg_cur"], s["currency"], (s["last"] or {}).get("local"), (s["last"] or {}).get("day"), con(s)]
        line += [x["diff"] / 100, r["names"].get(x["cheaper"], "same"), x["paid"], x["whatif"], x["saving"]]
        rows.append(line)
    months = r["months"]
    mrows = []
    for x in r["rows"]:
        for key, s in (("a", x["a"]), ("b", x["b"])):
            mrows.append([x["item"], x["description"], r["names"][meta[key]]] + [s["months"].get(m) for m in months])
    sheets = [{"title": "Comparison", "header": head, "rows": rows, "formats": fm},
              {"title": "Month by month", "header": ["Item", "Description", "Supplier"] + months, "rows": mrows,
               "formats": ["text", "text", "text"] + ["num"] * len(months)}]
    notes = [f"Supplier comparison · {meta['company']} · {meta['from']} to {meta['to']}",
             f"A = {na} ({meta['a']}), B = {nb} ({meta['b']}). Items both supplied in the period.",
             "Average paid = posted invoices minus credit memos, amount excluding VAT after discounts ÷ quantity in the "
             "item's base unit; in the company's currency at the period's average of BC's Currency Exchange Rates.",
             "Last price = the last invoice line of the period at the rate of its day. Contract = the price list lines "
             "valid today, at today's rate. Freight, item charges and rebates are not in the price.",
             "Saving = paid − the quantity of both at the cheaper average. Nothing is written to Business Central.",
             "Exchange rates: " + (", ".join(f"1 {c} = {v:g} {loc}" for c, v in r["rates"].items()) or "none needed")]
    return xlsxtable.render(sheets, notes)
