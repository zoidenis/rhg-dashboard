"""Theoretical use of an ingredient: what the sales of a period should have taken of it, by the recipes.

For Purchasing → Import orders (Section B, the third check of the import approval form): an item bought abroad is
compared three ways, the purchases (stock movement), the consumption Business Central recorded, and this one.

  theoretical(X) = the sales of X itself + Σ over every item S sold: sales of S × the quantity of X in one unit of S
The quantity of X in S runs down the Assembly BOMs (recipes.master: one BOM per item, the same at every location),
through the intermediate products (PN) to X, each line taken to X's base unit with its Item Unit of Measure. The
sales are the Sale entries of the item ledger (the POS import posts every menu item sold), held month by month in
data/recipes.db (recipes.load_sales_month, the store Recipe integrity reads). Today's recipes are applied to the
whole period: a recipe changed during the period is applied as it is now, said on the screen. Nothing is written.
"""
import threading
import time
import traceback
from datetime import date

import recipes

KEEP = 3600
_jobs, _results, _stage, _lock = {}, {}, {}, threading.Lock()


def _children(m):
    """{parent: [(component, quantity of the component's base unit per unit of the parent)]} from a recipes.master.
    A line whose unit has no conversion is left out and counted."""
    items = m.get("items") or {}
    uom = {(it, code): per for it, code, per in m.get("uom") or []}
    out, unknown = {}, 0
    for parent, _ln, typ, no, _d, _nested, qty, unit in m.get("bom") or []:
        if typ != "Item" or not no or qty <= 0:
            continue
        base = str((items.get(no) or {}).get("Base_Unit_of_Measure") or "").upper()
        unit = (unit or "").upper()
        per = 1.0 if not unit or unit == base else uom.get((no, unit))
        if not per or per <= 0:
            unknown += 1
            continue
        out.setdefault(parent, []).append((no, qty * per))
    return out, unknown


def per_unit(children, target):
    """{item: quantity of target in one unit of the item}, for every item whose recipe reaches target."""
    memo, busy = {}, set()

    def walk(item):
        if item in memo:
            return memo[item]
        if item in busy:                       # a recipe that contains itself: stop there
            return 0.0
        busy.add(item)
        total = 0.0
        for comp, q in children.get(item) or []:
            total += q if comp == target else q * walk(comp)
        busy.discard(item)
        memo[item] = total
        return total
    for parent in list(children):
        walk(parent)
    return {k: v for k, v in memo.items() if v > 0}


def compute(m, sold, targets):
    """{item: {"qty", "direct", "via_recipes", "recipes", "top": [[sold item, description, qty]]}}.
    sold: {(location, item): [qty, entries, last day]} (recipes.sales). Pure: the tests feed it."""
    children, unknown = _children(m)
    by_item = {}
    for (_loc, it), v in sold.items():
        by_item[it] = by_item.get(it, 0.0) + float(v[0] or 0)
    items = m.get("items") or {}
    out = {}
    for x in targets:
        per = per_unit(children, x)
        direct = by_item.get(x, 0.0)
        contrib = sorted(((s, by_item.get(s, 0.0) * q) for s, q in per.items() if by_item.get(s, 0.0) > 0),
                         key=lambda t: -t[1])
        via = sum(c for _s, c in contrib)
        out[x] = {"qty": round(direct + via, 4), "direct": round(direct, 4), "via_recipes": round(via, 4),
                  "recipes": len(per), "sold_recipes": len(contrib),
                  "top": [[s, str((items.get(s) or {}).get("Description") or ""), round(c, 3)] for s, c in contrib[:6]]}
    return out, unknown


def build(client, company, items, a, b, say=lambda s: None):
    say("Reading the recipes (Assembly BOMs) and the item cards…")
    m = recipes.master(client, company)
    months = recipes.months_between(a, b)
    for n, month in enumerate(months, 1):
        say(f"Reading the sales of {month} ({n} of {len(months)})…")
        recipes.load_sales_month(client, company, month)
    sold = recipes.sales(company, a, b)
    out, unknown = compute(m, sold, items)
    return {"items": out, "period": {"from": a.isoformat(), "to": b.isoformat()}, "units_unknown": unknown,
            "recipes_read_at": m.get("read_at") or "", "read_at": time.strftime("%Y-%m-%d %H:%M"),
            "method": "Sales of the period (Sale entries of the item ledger, as the POS import posts them) × the "
                      "quantity of the item in today's recipes (Assembly BOMs, through the intermediate products)."}


def request(client, company, items, a, b, refresh=False):
    """The theoretical use, read in the background: {"pending": true, "stage"} until it is ready."""
    items = tuple(sorted({str(x).strip() for x in items if str(x).strip()}))[:200]
    key = (company, items, a.isoformat(), b.isoformat())
    with _lock:
        hit = _results.get(key)
        if hit and not refresh and time.time() - hit[0] < KEEP:
            return hit[1]
        job = _jobs.get(key)
        if job and job.is_alive():
            return {"pending": True, "stage": _stage.get(key) or "Reading the recipes and the sales…"}

        def say(text):
            _stage[key] = text

        def run():
            try:
                r = build(client, company, items, a, b, say)
            except Exception as exc:                                   # noqa: BLE001
                traceback.print_exc()
                r = {"error": f"The theoretical use could not be read: {str(exc)[:300]}"}
            with _lock:
                _results[key] = (time.time(), r)
                _stage.pop(key, None)
        t = threading.Thread(target=run, daemon=True)
        _jobs[key] = t
        t.start()
    return {"pending": True, "stage": "Reading the recipes and the sales…"}


def parse_period(q):
    a, b = date.fromisoformat(str(q.get("from") or "")[:10]), date.fromisoformat(str(q.get("to") or "")[:10])
    if a > b or (b - a).days > 800:
        raise ValueError("The period is up to 800 days, the first day before the last.")
    return a, b
