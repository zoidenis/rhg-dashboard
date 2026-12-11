"""Where each item is bought, and how long an import order takes to arrive (Geri, 11 Dec 2026), for Finance's
Inventory → SKU planning.

The goods imported take 30 to 45 days from the purchase order to the warehouse; the local vendors deliver to the
warehouse two or three times a week (the warehouse also supplies Le District TIA). Decisions of the day:
  * an item is "import" when most of its quantity bought in the last 6 months came from import vendors (Vendor Posting
    Group of Import orders' Settings, HUAJ), else "local";
  * an import vendor's lead time is measured: the days from the purchase order's Order Date to its first receipt, from
    the orders this tower has followed (history.py), the median of the last six, kept between 30 and 45 days; a vendor
    with none measured takes 45;
  * an import item takes the lead time of its main import vendor, and its usual days between deliveries.
Purchases: Negotiations' store of posted invoices less credit memos (negotiations.py). Nothing is written to BC.
"""
import threading
import time
from datetime import date, timedelta
from statistics import median

import history
import importpo
import negotiations
import supcmp

WINDOW_DAYS = 182
LEAD_MIN, LEAD_MAX, LAST = 30, 45, 6
KEEP = 6 * 3600
_cache, _lock = {}, threading.Lock()


def vendor_leads(receipts, lo=LEAD_MIN, hi=LEAD_MAX):
    """{vendor: {"days": the median of its last orders kept between lo and hi, "measured": the raw median, "orders"}}"""
    by = {}
    for r in receipts:
        try:
            d = (date.fromisoformat(r["received"]) - date.fromisoformat(r["order_date"])).days
        except (TypeError, ValueError):
            continue
        if d >= 0:
            by.setdefault(r["vendor_no"], []).append((r["received"], d))
    out = {}
    for v, xs in by.items():
        last = [d for _, d in sorted(xs)[-LAST:]]
        m = median(last)
        out[v] = {"days": max(lo, min(hi, m)), "measured": m, "orders": len(last)}
    return out


def classify(rows, imports, leads, window_days=WINDOW_DAYS, hi=LEAD_MAX):
    """{item: {kind, vendor, import_share, lead, deliveries, cycle}} from the purchase lines
    (kind, doc, day, vendor, currency, item, variant, base qty, amount, unit ok)."""
    per = {}
    for kind, _doc, day, vendor, _cur, item, _var, bq, _amt, ok in rows:
        if not ok or not bq:
            continue
        x = per.setdefault(item, {"qty": {}, "days": {}})
        x["qty"][vendor] = x["qty"].get(vendor, 0.0) + (bq if kind == "inv" else -bq)
        if kind == "inv" and bq > 0:
            x["days"].setdefault(vendor, set()).add(day)
    out = {}
    for item, x in per.items():
        q = {v: n for v, n in x["qty"].items() if n > 0}
        total = sum(q.values())
        if total <= 0:
            continue
        imp = sum(n for v, n in q.items() if v in imports)
        share = imp / total
        kind = "import" if share > 0.5 else "local"
        pool = {v: n for v, n in q.items() if (v in imports) == (kind == "import")}
        main = max(pool, key=pool.get)
        days = set().union(*[x["days"].get(v, set()) for v in pool])
        n = len(days)
        out[item] = {"kind": kind, "vendor": main, "import_share": round(share, 3), "deliveries": n,
                     "cycle": round(window_days / n, 1) if n else None,
                     "lead": (leads.get(main) or {}).get("days", hi) if kind == "import" else None,
                     "lead_measured": main in leads if kind == "import" else None}
    return out


def supply(client, company, today=None):
    """What Finance asks: {"items", "vendors", "window", "lead_min", "lead_max"}, or {"pending": progress} while the
    months of invoices are still being read (the first time)."""
    today = today or date.today()
    with _lock:
        hit = _cache.get(company)
    if hit and time.time() - hit[0] < KEEP:
        return hit[1]
    b = today - timedelta(days=1)
    a = b - timedelta(days=WINDOW_DAYS - 1)
    progress = negotiations.ensure(client, company, a, b)
    if progress:
        return {"pending": progress}
    imports = set(importpo.vendors(client, company, importpo.params()))
    leads = vendor_leads(history.receipts(company))
    rows, names = supcmp.lines_of(company, a, b)
    items = classify(rows, imports, leads)
    out = {"items": items, "window": {"from": a.isoformat(), "to": b.isoformat()}, "lead_min": LEAD_MIN, "lead_max": LEAD_MAX,
           "vendors": {v: dict(x, name=names.get("vendor|" + v, v)) for v, x in leads.items()},
           "imports": len(imports)}
    with _lock:
        _cache[company] = (time.time(), out)
    return out
