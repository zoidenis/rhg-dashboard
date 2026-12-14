"""Inventory → Transfer suggestions: stock one location of the company holds beyond its need, moved to another location
of the same company that uses the item and is short of it. For the stock managers (Geri, 14 Dec 2026).

Min and max of each location and item: the SKU card of Business Central (Reorder Point, Maximum Inventory) when it
carries them, otherwise the recommendation of SKU planning (skuplan.py, from the use of the last weeks), marked
"Pulse". On hand: the stock of Movement & dead stock (movement.py, at its stock date), with its class.

What can be given (the source):
  * above the maximum: a location that uses the item and holds more than its maximum gives what is above it;
  * not moving: a location that has not used the item in the SKU window and whose stock is Non-moving or Dead stock
    gives all of it.
Who receives (the destination): a location that uses the item in the window (sales or recipes):
  * below its minimum: it receives up to its maximum (first, the shortest cover first);
  * stock that is not moving also goes to a location below its maximum (after those below their minimum).
Left out: the distribution locations (MAGAZINE, CENTRAL: their transfers are the daily supply, not a suggestion), the
locations Movement leaves out, the fresh families (Settings → typology, fresh families), lines under the minimum value
(Settings → Inventory, default 1,000) and quantities that round to nothing (whole units, one decimal for weights and
volumes). Stock that is not moving, used at other locations that hold enough of it, is listed apart: hold it, use it in
a recipe or sell it.
Business Central is only read: a transfer order is made in BC by the stock manager.
"""
import math
from datetime import date

import store

FRACTIONAL = {"KG", "KGM", "L", "LT", "LTR", "LITER", "LITRE", "M", "M2", "M3", "GR", "G", "ML", "CL"}
STUCK = ("NON-MOVING", "DEAD STOCK")
TOL = 1e-6


def _f(v):
    try:
        return float(v or 0)
    except (TypeError, ValueError):
        return 0.0


def _down(q, uom):
    """Down to a quantity that can be moved: whole units, or one decimal for weights and volumes."""
    if q <= 0:
        return 0
    return math.floor(q * 10 + 1e-9) / 10 if (uom or "").upper() in FRACTIONAL else math.floor(q + 1e-9)


def min_max(row):
    """(min, max, source) of one SKU planning row: the card when it carries them, else Pulse's recommendation."""
    c, R = row[10] or {}, row[11] or {}
    if c and (_f(c.get("rop")) or _f(c.get("max"))):
        mn = _f(c.get("rop"))
        mx = _f(c.get("max")) or (mn + _f(c.get("rq"))) or _f(R.get("max"))
        return mn, max(mx, mn), "card"
    return _f(R.get("rop")), max(_f(R.get("max")), _f(R.get("rop"))), "Pulse"


def settings_of(settings=None):
    inv = (settings or store.get_settings()).get("inventory") or {}
    try:
        mv = float(inv.get("transfer_min_value") if inv.get("transfer_min_value") not in (None, "") else 1000)
    except (TypeError, ValueError):
        mv = 1000.0
    return {"min_value": max(0.0, mv)}


def build(company, sk, mv, settings=None):
    """sk: skuplan's held result (with rows); mv: Movement & dead stock's result (with _rows)."""
    S = settings_of(settings)
    P = sk.get("params") or {}
    dist = {str(x).upper() for x in P.get("distribution") or []}
    fresh_fams = {str(x).upper() for x in P.get("fresh") or []}
    as_of = mv.get("as_of") or ""
    names = {code: L.get("name") or code for code, L in (sk.get("locations") or {}).items()}
    item_names = mv.get("_names") or {}
    # the stock, at the stock date of Movement & dead stock
    stock = {}
    for r in mv.get("_rows") or []:
        loc, it, qty, value = r[0], r[1], _f(r[2]), _f(r[3])
        stock[(loc, it)] = {"qty": qty, "cost": value / qty if qty > 0 else 0.0, "class": r[13], "days_without": r[12],
                            "fam": (r[17] if len(r) > 17 else "") or "", "cat": r[15] or ""}
    # the planning of each location and item
    plan = {}
    for loc, L in (sk.get("locations") or {}).items():
        for row in L.get("rows") or []:
            mn, mx, src = min_max(row)
            plan[(loc, row[0])] = {"desc": row[1], "fam": str(row[2] or "").upper(), "uom": str(row[3] or "").upper(),
                                   "use": _f(row[4]), "status": row[12], "fresh": bool(row[16]), "min": mn, "max": mx,
                                   "src": src}
    by_item = {}
    for (loc, it) in set(stock) | set(plan):
        by_item.setdefault(it, set()).add(loc)

    lines, stuck_left = [], []
    for it, locs in by_item.items():
        info = {loc: (plan.get((loc, it)), stock.get((loc, it)) or {}) for loc in locs if loc.upper() not in dist}
        if len(info) < 2:
            continue
        fam = next((p["fam"] for p, _s in info.values() if p and p["fam"]), "") or \
            next((s.get("fam", "").upper() for _p, s in info.values() if s.get("fam")), "")
        if fam in fresh_fams or any(p and p["fresh"] for p, _s in info.values()):
            continue
        uom = next((p["uom"] for p, _s in info.values() if p and p["uom"]), "")
        desc = next((p["desc"] for p, _s in info.values() if p and p["desc"]), "") or item_names.get(it, "")
        cost = max((s.get("cost") or 0 for _p, s in info.values()), default=0)
        # who can give
        sources = []
        for loc, (p, s) in info.items():
            q = _f(s.get("qty"))
            if q <= TOL:
                continue
            uses = bool(p and p["use"] > 0)
            if uses and p["max"] > 0 and q > p["max"] + TOL:
                sources.append({"loc": loc, "avail": q - p["max"], "kind": "surplus", "q": q, "p": p, "s": s})
            elif not uses and s.get("class") in STUCK:
                sources.append({"loc": loc, "avail": q, "kind": "dead" if s["class"] == "DEAD STOCK" else "non_moving",
                                "q": q, "p": p, "s": s})
        if not sources:
            continue
        # who needs it
        dests = []
        for loc, (p, s) in info.items():
            if not p or p["use"] <= 0 or p["status"] == "unused" or p["max"] <= 0:
                continue
            q = max(_f(s.get("qty")), 0.0)
            if q >= p["max"] - TOL:
                continue
            dests.append({"loc": loc, "q": q, "below": p["min"] > 0 and q < p["min"] - TOL, "p": p,
                          "room": p["max"] - q, "cover": q / p["use"] if p["use"] else None})
        dests.sort(key=lambda d: (not d["below"], d["cover"] if d["cover"] is not None else 1e9))
        sources.sort(key=lambda x: (x["kind"] == "surplus", -x["avail"] * (x["s"].get("cost") or cost)))
        for src in sources:
            for d in dests:
                if d["loc"] == src["loc"] or d["room"] <= TOL or src["avail"] <= TOL:
                    continue
                if src["kind"] == "surplus" and not d["below"]:
                    continue                      # above the maximum: only to a location below its minimum
                qty = _down(min(src["avail"], d["room"]), uom)
                c = src["s"].get("cost") or cost
                if qty <= 0 or qty * c < S["min_value"]:
                    continue
                before = d["q"] + (d["p"]["max"] - d["q"] - d["room"])     # with what it already got in this run
                lines.append({
                    "from": src["loc"], "from_name": names.get(src["loc"], src["loc"]), "to": d["loc"],
                    "to_name": names.get(d["loc"], d["loc"]), "item": it, "desc": desc, "family": fam, "uom": uom,
                    "qty": qty, "value": round(qty * c), "unit_cost": round(c, 2), "kind": src["kind"],
                    "need": "below_min" if d["below"] else "room",
                    "from_holds": round(src["q"], 3), "from_min": _r(src["p"], "min"), "from_max": _r(src["p"], "max"),
                    "from_src": (src["p"] or {}).get("src") or "", "from_use": round((src["p"] or {}).get("use") or 0, 4),
                    "from_class": src["s"].get("class") or "", "from_days_without": src["s"].get("days_without"),
                    "to_holds": round(before, 3), "to_min": round(d["p"]["min"], 3), "to_max": round(d["p"]["max"], 3),
                    "to_src": d["p"]["src"], "to_use": round(d["p"]["use"], 4),
                    "to_cover_before": round(before / d["p"]["use"], 1) if d["p"]["use"] else None,
                    "to_cover_after": round((before + qty) / d["p"]["use"], 1) if d["p"]["use"] else None})
                src["avail"] -= qty
                d["room"] -= qty
        # stock that is not moving and that no location needs
        for src in sources:
            if src["kind"] == "surplus" or src["avail"] <= TOL:
                continue
            c = src["s"].get("cost") or cost
            if src["avail"] * c < S["min_value"]:
                continue
            after = {d["loc"]: d["p"]["max"] - d["room"] for d in dests}      # with what this run sends them
            users = [{"loc": loc, "use": round(p["use"], 4), "holds": round(after.get(loc, max(_f(s.get("qty")), 0)), 3),
                      "max": round(p["max"], 3)} for loc, (p, s) in info.items() if p and p["use"] > 0 and loc != src["loc"]]
            if not users:
                continue                          # used nowhere else: Movement & dead stock's question, not a transfer
            stuck_left.append({"loc": src["loc"], "name": names.get(src["loc"], src["loc"]), "item": it, "desc": desc,
                               "family": fam, "uom": uom, "qty": round(src["avail"], 3), "value": round(src["avail"] * c),
                               "class": src["s"].get("class") or "", "days_without": src["s"].get("days_without"),
                               "users": sorted(users, key=lambda u: -u["use"])[:4]})
    lines.sort(key=lambda x: (x["need"] != "below_min", x["from"], x["to"], -x["value"]))
    stuck_left.sort(key=lambda x: -x["value"])
    routes = {}
    for x in lines:
        k = (x["from"], x["to"])
        r = routes.setdefault(k, {"from": x["from"], "to": x["to"], "from_name": x["from_name"], "to_name": x["to_name"],
                                  "lines": 0, "value": 0, "below_min": 0})
        r["lines"] += 1
        r["value"] += x["value"]
        r["below_min"] += x["need"] == "below_min"
    return {"company": company, "as_of": as_of, "window": sk.get("window"), "settings": S,
            "lines": lines, "stuck": stuck_left[:300], "stuck_total": [len(stuck_left), sum(x["value"] for x in stuck_left)],
            "routes": sorted(routes.values(), key=lambda r: -r["value"]),
            "totals": {"lines": len(lines), "value": sum(x["value"] for x in lines),
                       "below_min": sum(1 for x in lines if x["need"] == "below_min"),
                       "from_stuck": sum(x["value"] for x in lines if x["kind"] != "surplus"),
                       "items": len({x["item"] for x in lines})},
            "locations": sorted({x["from"] for x in lines} | {x["to"] for x in lines}),
            "names": names, "distribution": sorted(dist), "fresh": sorted(fresh_fams), "definitions": DEFINITIONS,
            "read_at": date.today().isoformat()}


def _r(p, k):
    return round(p[k], 3) if p else None


def cut(r, allowed):
    """A person limited to some locations: the moves from or to theirs."""
    if allowed is None or not isinstance(r, dict) or "lines" not in r:
        return r
    A = {str(a).upper() for a in allowed}
    lines = [x for x in r["lines"] if x["from"].upper() in A or x["to"].upper() in A]
    stuck = [x for x in r["stuck"] if x["loc"].upper() in A]
    routes = [x for x in r["routes"] if x["from"].upper() in A or x["to"].upper() in A]
    return dict(r, lines=lines, stuck=stuck, routes=routes, stuck_total=[len(stuck), sum(x["value"] for x in stuck)],
                totals={"lines": len(lines), "value": sum(x["value"] for x in lines),
                        "below_min": sum(1 for x in lines if x["need"] == "below_min"),
                        "from_stuck": sum(x["value"] for x in lines if x["kind"] != "surplus"),
                        "items": len({x["item"] for x in lines})},
                locations=sorted({x["from"] for x in lines} | {x["to"] for x in lines}))


def item_min_max(sk, mv, item):
    """Every location's min, max and stock of one item (the item card of Movement & dead stock)."""
    out = []
    stock = {r[0]: r for r in (mv or {}).get("_rows") or [] if r[1] == item}
    for loc, L in (sk.get("locations") or {}).items():
        for row in L.get("rows") or []:
            if row[0] != item:
                continue
            mn, mx, src = min_max(row)
            c, R = row[10] or {}, row[11] or {}
            s = stock.get(loc)
            q = _f(s[2]) if s else (row[13] if row[13] is not None else None)
            out.append({"location": loc, "name": L.get("name") or loc, "min": round(mn, 3), "max": round(mx, 3), "src": src,
                        "card_min": c.get("rop") if c else None, "card_max": c.get("max") if c else None,
                        "pulse_min": R.get("rop"), "pulse_max": R.get("max"), "use": round(_f(row[4]), 4),
                        "status": row[12], "status_label": (sk.get("statuses") or {}).get(row[12], row[12]),
                        "holds": q, "repl": R.get("repl") or "", "from": R.get("from") or "",
                        "band": None if q is None else "below" if mn > 0 and q < mn else "above" if mx > 0 and q > mx else "in"})
    seen = {x["location"] for x in out}
    for loc, r in stock.items():                     # held where it is not planned: no use in the window, no SKU card
        if loc not in seen and abs(_f(r[2])) > TOL:
            out.append({"location": loc, "name": ((sk.get("locations") or {}).get(loc) or {}).get("name") or loc,
                        "min": None, "max": None, "src": "", "card_min": None, "card_max": None, "pulse_min": None,
                        "pulse_max": None, "use": 0.0, "status": "", "status_label": "", "holds": round(_f(r[2]), 3),
                        "repl": "", "from": "", "band": "nouse", "class": r[13], "days_without": r[12]})
    return sorted(out, key=lambda x: (x["band"] == "nouse", -(x["use"] or 0), x["location"]))


def render_xlsx(r):
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill
    wb = Workbook()
    fill, bold = PatternFill("solid", fgColor="E4F3F9"), Font(bold=True)

    def sheet(ws, header, rows, widths):
        ws.append(header)
        for c in ws[1]:
            c.fill, c.font = fill, bold
        for row in rows:
            ws.append(row)
        for i, w in enumerate(widths):
            ws.column_dimensions[chr(65 + i) if i < 26 else "A" + chr(65 + i - 26)].width = w
        ws.freeze_panes = "A2"
    ws = wb.active
    ws.title = "Transfers"
    sheet(ws, ["From", "To", "Item", "Description", "Family", "Unit", "Quantity", "Value", "Why it can go", "Why it is needed",
               "From holds", "From min", "From max", "From min/max", "From use / day", "From class", "Days without use",
               "To holds", "To min", "To max", "To min/max", "To use / day", "To cover before (days)", "To cover after (days)"],
          [[x["from"], x["to"], x["item"], x["desc"], x["family"], x["uom"], x["qty"], x["value"],
            {"surplus": "Above its maximum", "non_moving": "Non-moving", "dead": "Dead stock"}[x["kind"]],
            "Below its minimum" if x["need"] == "below_min" else "Room below its maximum",
            x["from_holds"], x["from_min"], x["from_max"], x["from_src"], x["from_use"], x["from_class"], x["from_days_without"],
            x["to_holds"], x["to_min"], x["to_max"], x["to_src"], x["to_use"], x["to_cover_before"], x["to_cover_after"]]
           for x in r["lines"]],
          [12, 12, 10, 34, 16, 8, 10, 12, 18, 20, 10, 9, 9, 11, 11, 13, 10, 10, 9, 9, 11, 11, 12, 12])
    ws2 = wb.create_sheet("Not moving, not needed")
    sheet(ws2, ["Location", "Item", "Description", "Family", "Unit", "Quantity", "Value", "Class", "Days without use", "Used at"],
          [[x["loc"], x["item"], x["desc"], x["family"], x["uom"], x["qty"], x["value"], x["class"], x["days_without"],
            "; ".join(f"{u['loc']} {u['use']}/day, holds {u['holds']} (max {u['max']})" for u in x["users"])]
           for x in r["stuck"]], [12, 10, 34, 16, 8, 10, 12, 13, 10, 60])
    ws3 = wb.create_sheet("Read me")
    for t in [f"Transfer suggestions · {r['company']} · stock as of {r['as_of']}",
              "Min and max: the SKU card of Business Central when it carries them, otherwise SKU planning's recommendation (Pulse).",
              f"Lines under {r['settings']['min_value']:,.0f} are left out; so are the distribution locations "
              f"({', '.join(r['distribution'])}) and the fresh families.",
              "Business Central is only read: make the transfer order in Business Central."]:
        ws3.append([t])
    ws3.column_dimensions["A"].width = 120
    import io
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


DEFINITIONS = {
    "minmax": "Min and max of a location: the SKU card of Business Central (Reorder Point, Maximum Inventory) when it "
              "carries them, otherwise the recommendation of SKU planning from the use of the window, marked Pulse.",
    "source": "Can go: what a location that uses the item holds above its maximum; or all of the stock of a location that "
              "has not used it in the window and whose stock is Non-moving or Dead stock (Movement & dead stock).",
    "dest": "Is needed: a location that uses the item (sales or recipes in the window) and holds less than its minimum "
            "receives up to its maximum, the shortest cover first. Stock that is not moving also goes to a location below "
            "its maximum.",
    "out": "Left out: the distribution locations (their transfers are the daily supply), the locations Movement leaves out, "
           "the fresh families, lines under the minimum value (Settings → Inventory) and quantities that round to nothing "
           "(whole units; one decimal for weights and volumes). Stock is that of Movement & dead stock at its date; "
           "transfers already in transit are not counted.",
    "bc": "Business Central is only read: the stock manager makes the transfer order in Business Central.",
}


_held = {}


def remember(company, r):
    _held[company or ""] = r


def held(company):
    return _held.get(company or "")
