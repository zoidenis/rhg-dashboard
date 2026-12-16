"""Sales → Location intelligence → revenue centres in detail (Geri, 16 Dec 2026): the menu items each revenue centre of a
restaurant sold (Veranda, Restaurant, Reception…), against the period before, one item across the revenue centres, and
what the recipes of the items sold should have taken out of stock there: the theoretical use of every ingredient by
revenue centre, to follow the stock of the restaurant's sectors later.

Source: Simphony getMenuItemDailyTotals, the call Menu engineering already makes (one per restaurant and business day),
which gives the items by revenue centre; menueng.read_day keeps them by revenue centre too (table mir) since 16 Dec 2026.
The days read before then are read again once: those of the period asked first, then every day back to 1 January 2026
in the background (backfill), the newest first.

Sales: VAT included, after item discounts (Simphony's sales total less the item discounts), as the revenue centre table
shows them; check discounts, service charges and rounding are not on the items, so the items add up to a little less
than the revenue centre's net sales.

Theoretical use: the menu item → its BC item as the POS import posts it (menueng.bc_map), that item's Assembly BOM
(recipes.master), each line × its unit's conversion to the component's base unit × the quantity sold; a component made
when sold (Assemble-to-Order) is opened into its own lines (five levels). An item with no BOM that is not made when sold
is sold as it is: it is its own ingredient. Business Central and Simphony are only read.
"""
import threading
import time
import traceback
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date, timedelta

import menueng
import simphony

SINCE = "2026-01-01"
_jobs, _lock = {}, threading.Lock()
_back = {"state": "idle", "done": 0, "total": 0, "errors": 0, "started": None}


def _dates(a, b):
    a, b = date.fromisoformat(str(a)[:10]), date.fromisoformat(str(b)[:10])
    out = []
    while a <= b:
        out.append(a.isoformat())
        a += timedelta(days=1)
    return out


def held(ref, days):
    if not days:
        return set()
    with menueng._db_lock:
        rows = menueng._db().execute("SELECT day FROM dayr WHERE ref=? AND day>=? AND day<=?",
                                     (ref, min(days), max(days))).fetchall()
    return {d for (d,) in rows}


def ensure(ref, days, latest):
    """None when every day (up to the last closed one) is held by revenue centre; else the progress of the read."""
    want = [d for d in days if not latest or d <= latest]
    missing = sorted(set(want) - held(ref, want), reverse=True)
    if not missing:
        return None
    key = (ref, missing[-1], missing[0])
    with _lock:
        j = _jobs.get(key)
        if j and j["state"] == "running":
            return {"done": j["done"], "total": j["total"]}
        j = _jobs[key] = {"state": "running", "done": 0, "total": len(missing), "errors": []}

    def go():
        try:
            with ThreadPoolExecutor(max_workers=3) as pool:
                futs = [pool.submit(menueng.read_day, ref, d, latest, False, False, True) for d in missing]
                for f in as_completed(futs):
                    try:
                        f.result()
                    except Exception as exc:                              # noqa: BLE001
                        if len(j["errors"]) < 5:
                            j["errors"].append(str(exc)[:160])
                    j["done"] += 1
        finally:
            j["state"] = "done"
    threading.Thread(target=go, daemon=True, name="rvcitems").start()
    return {"done": 0, "total": len(missing)}


def backfill(refs, latest_fn):
    """Once per start: every restaurant's days back to 1 January 2026 by revenue centre, the newest first, two at a
    time (the read of a period asked goes first, by ensure)."""
    with _lock:
        if _back["state"] != "idle":
            return dict(_back)
        _back.update(state="running", started=time.time())

    def go():
        try:
            todo = []
            for ref in refs:
                try:
                    last = latest_fn(ref)
                except Exception:                                         # noqa: BLE001
                    last = None
                if not last:
                    continue
                days = _dates(SINCE, last)
                todo += [(ref, d, last) for d in sorted(set(days) - held(ref, days), reverse=True)]
            todo.sort(key=lambda x: x[1], reverse=True)
            _back["total"] = len(todo)
            with ThreadPoolExecutor(max_workers=2) as pool:
                futs = [pool.submit(menueng.read_day, r, d, last, False, False, True) for r, d, last in todo]
                for f in as_completed(futs):
                    try:
                        f.result()
                    except Exception:                                     # noqa: BLE001
                        _back["errors"] += 1
                    _back["done"] += 1
        except Exception:                                                 # noqa: BLE001
            traceback.print_exc()
        finally:
            _back["state"] = "done"
    threading.Thread(target=go, daemon=True, name="rvcitems-backfill").start()
    return dict(_back)


def back_status():
    return {k: _back[k] for k in ("state", "done", "total", "errors")}


def _sold(ref, a, b, rvcs=None):
    """{(rvc, mi): [sales VAT incl. before discounts, count, discounts, VAT]} of one restaurant, from a to b."""
    q = "SELECT rvc, mi, SUM(sls), SUM(cnt), SUM(dsc), SUM(tax) FROM mir WHERE ref=? AND day>=? AND day<=?"
    args = [ref, a, b]
    if rvcs:
        q += f" AND rvc IN ({','.join('?' * len(rvcs))})"
        args += list(rvcs)
    with menueng._db_lock:
        rows = menueng._db().execute(q + " GROUP BY rvc, mi", args).fetchall()
    return {(r, mi): [s or 0.0, c or 0.0, d or 0.0, t or 0.0] for r, mi, s, c, d, t in rows}


def explode(master):
    """item → {component: quantity in its base unit per one base unit of the item} (the lines of its Assembly BOM, a
    component made when sold opened into its own lines), and the lines whose unit has no conversion."""
    items = master.get("items") or {}
    uom = {(it, code): per for it, code, per in master.get("uom") or []}
    lines = {}
    for parent, _ln, typ, no, _desc, _nested, qty, unit in master.get("bom") or []:
        if typ == "Item" and no:
            lines.setdefault(parent, []).append((no, qty or 0.0, (unit or "").upper()))
    memo, bad = {}, set()

    def conv(no, unit):
        base = str((items.get(no) or {}).get("Base_Unit_of_Measure") or "").upper()
        return 1.0 if not unit or unit == base else uom.get((no, unit))

    def of(it, depth=0, stack=()):
        if it in memo:
            return memo[it]
        out = {}
        for no, qty, unit in lines.get(it) or []:
            c = conv(no, unit)
            if c is None:
                bad.add((it, no, unit))
                continue
            per = qty * c
            card = items.get(no) or {}
            if card.get("Assembly_Policy") == "Assemble-to-Order" and lines.get(no) and depth < 5 and no not in stack:
                for k, v in of(no, depth + 1, stack + (no,)).items():
                    out[k] = out.get(k, 0.0) + per * v
            else:
                out[no] = out.get(no, 0.0) + per
        memo[it] = out
        return out
    return of, bad


def report(ref, rvc_name, cur, prev, master=None, mapping=None, item=None):
    """One revenue centre of one restaurant: its items in the period and before, the theoretical use of the
    ingredients, and (item) one menu item across the restaurant's revenue centres."""
    dims = simphony.rvc_dims(ref)
    nums = [n for n, nm in dims.items() if nm == rvc_name] or ([int(rvc_name)] if str(rvc_name).lstrip("-").isdigit() else [])
    names = simphony.menu_items(ref)
    c_all, p_all = _sold(ref, cur[0], cur[1]), _sold(ref, prev[0], prev[1])

    def by_item(src, only):
        out = {}
        for (r, mi), v in src.items():
            if only is not None and r not in only:
                continue
            x = out.setdefault(mi, [0.0, 0.0, 0.0, 0.0])
            for i in range(4):
                x[i] += v[i]
        return out
    cur_i, prev_i = by_item(c_all, set(nums)), by_item(p_all, set(nums))
    rows = []
    for mi in set(cur_i) | set(prev_i):
        c, p = cur_i.get(mi, [0, 0, 0, 0]), prev_i.get(mi, [0, 0, 0, 0])
        if not (c[1] or c[0] or p[1] or p[0]):
            continue
        n = names.get(mi) or {}
        rows.append({"mi": mi, "name": n.get("name") or f"Menu item {mi}", "family": n.get("family") or "",
                     "major": n.get("major") or "", "qty": round(c[1], 2), "sales": round(c[0] - c[2], 2),
                     "disc": round(c[2], 2), "vat": round(c[3], 2), "prev_qty": round(p[1], 2),
                     "prev_sales": round(p[0] - p[2], 2)})
    rows.sort(key=lambda r: -r["sales"])
    tot = sum(r["sales"] for r in rows)
    for r in rows:
        r["share"] = round(r["sales"] / tot * 100, 1) if tot else None
    # the theoretical use of the ingredients, from the quantities sold in the period
    ingredients, unmapped, no_recipe = {}, [], []
    if master and mapping is not None:
        items = master.get("items") or {}
        of, bad = explode(master)
        for r in rows:
            if not r["qty"]:
                continue
            bc = mapping.get(str(r["mi"]))
            if not bc or bc not in items:
                unmapped.append({"mi": r["mi"], "name": r["name"], "qty": r["qty"], "sales": r["sales"]})
                continue
            parts = of(bc)
            if not parts:
                card = items.get(bc) or {}
                if card.get("Assembly_Policy") == "Assemble-to-Order":
                    no_recipe.append({"mi": r["mi"], "name": r["name"], "bc": bc, "qty": r["qty"]})
                    continue
                parts = {bc: 1.0}                                    # sold as it is: its own ingredient
            for comp, per in parts.items():
                x = ingredients.setdefault(comp, {"qty": 0.0, "menu_items": set()})
                x["qty"] += per * r["qty"]
                x["menu_items"].add(r["mi"])
        ing = []
        for comp, x in ingredients.items():
            card = items.get(comp) or {}
            cost = float(card.get("Unit_Cost") or 0)
            ing.append({"item": comp, "desc": card.get("Description") or "", "unit": str(card.get("Base_Unit_of_Measure") or ""),
                        "qty": round(x["qty"], 4), "cost": round(x["qty"] * cost, 2), "unit_cost": round(cost, 4),
                        "menu_items": len(x["menu_items"]), "category": card.get("Item_Category_Code") or "",
                        "group4": card.get("Item_Category_Group_4") or ""})
        ing.sort(key=lambda r: -r["cost"])
        ingredients = ing
        bad_lines = len(bad)
    else:
        ingredients, bad_lines = None, 0
    split = None
    if item:
        mi = int(item)
        split = []
        for num, nm in sorted(dims.items()):
            c = c_all.get((num, mi)) or [0, 0, 0, 0]
            p = p_all.get((num, mi)) or [0, 0, 0, 0]
            if c[1] or c[0] or p[1] or p[0]:
                split.append({"rvc": nm, "num": num, "qty": round(c[1], 2), "sales": round(c[0] - c[2], 2),
                              "prev_qty": round(p[1], 2), "prev_sales": round(p[0] - p[2], 2)})
        split.sort(key=lambda r: -r["sales"])
    return {"ref": ref, "rvc": rvc_name, "rvc_nums": nums, "period": list(cur), "prev": list(prev),
            "items": rows, "total": round(tot, 2), "prev_total": round(sum(r["prev_sales"] for r in rows), 2),
            "qty": round(sum(r["qty"] for r in rows), 2), "ingredients": ingredients, "unmapped": unmapped,
            "no_recipe": no_recipe, "bad_lines": bad_lines, "split": split, "item_name": ((names.get(int(item)) or {}).get("name") if item else None),
            "rvcs": [nm for _n, nm in sorted(dims.items())]}
