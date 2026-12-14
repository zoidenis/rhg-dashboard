"""Inventory → Transfer suggestions: from where it is above its maximum or not moving, to where it is used and short."""
import transfers

S = {"inventory": {"transfer_min_value": 100}}


def row(item, use, card=None, R=None, status="ok", fresh=False, uom="PCS", fam="PIJE", desc="Item"):
    # skuplan row: item, desc, fam, uom, d, sd, active, deliveries, cycle, lead, card, R, status, inv, cover, value30, fresh
    return [item, desc, fam, uom, use, 0, 10, 2, 3, 2, card, R or {"rop": 0, "max": 0}, status, None, None, 0, fresh]


def mvrow(loc, item, qty, cost, cls="ACTIVE", days=None, fam="PIJE"):
    return [loc, item, qty, qty * cost, 0, 0, 0, 0, 0, 0, "", "", days, cls, "", "LP", "", fam]


def sk(locs):
    return {"window": {"days": 60}, "params": {"distribution": ["MAGAZINE", "CENTRAL"], "fresh": ["PERIME&FRUTE"]},
            "statuses": {"ok": "In line"}, "locations": {k: {"name": k.title(), "rows": v} for k, v in locs.items()}}


def test_non_moving_stock_goes_to_the_location_below_its_minimum():
    s = sk({"SALT": [row("A196", 0.2, R={"rop": 4, "max": 8})], "LIFT": [row("A196", 0.1, card={"rop": 2, "max": 5, "policy": "Maximum Qty."})]})
    mv = {"as_of": "2026-12-13", "_rows": [mvrow("VESPER", "A196", 11, 5000, "NON-MOVING", 120), mvrow("SALT", "A196", 1, 5000),
                                           mvrow("LIFT", "A196", 4, 5000)]}
    r = transfers.build("SALT", s, mv, S)
    got = [(x["from"], x["to"], x["qty"], x["need"], x["kind"]) for x in r["lines"]]
    # SALT below its minimum (1 < 4) first, up to its max 8 (7); then LIFT has room below its card max (4 < 5): 1
    assert got == [("VESPER", "SALT", 7, "below_min", "non_moving"), ("VESPER", "LIFT", 1, "room", "non_moving")]
    assert r["lines"][0]["to_src"] == "Pulse" and r["lines"][1]["to_src"] == "card"
    assert r["lines"][0]["value"] == 35000 and r["totals"]["below_min"] == 1
    assert r["stuck"][0]["qty"] == 3 and r["stuck"][0]["loc"] == "VESPER"        # 3 left, nobody needs them


def test_above_the_maximum_goes_only_to_a_location_below_its_minimum():
    s = sk({"SALT": [row("A1", 1, R={"rop": 5, "max": 10})], "LIFT": [row("A1", 1, R={"rop": 3, "max": 6})],
            "OPA1": [row("A1", 1, R={"rop": 2, "max": 4})]})
    mv = {"as_of": "2026-12-13", "_rows": [mvrow("SALT", "A1", 25, 100), mvrow("LIFT", "A1", 1, 100), mvrow("OPA1", "A1", 3, 100)]}
    r = transfers.build("SALT", s, mv, S)
    assert [(x["from"], x["to"], x["qty"]) for x in r["lines"]] == [("SALT", "LIFT", 5)]   # OPA1 is not below its min
    assert r["lines"][0]["to_cover_before"] == 1 and r["lines"][0]["to_cover_after"] == 6


def test_fresh_distribution_small_and_unrounded_lines_are_left_out():
    s = sk({"SALT": [row("F1", 1, R={"rop": 5, "max": 9}, fam="PERIME&FRUTE"), row("B1", 1, R={"rop": 5, "max": 9}),
                     row("K1", 1, R={"rop": 5, "max": 9}, uom="KG")],
            "MAGAZINE": [row("B1", 3, R={"rop": 50, "max": 90})]})
    mv = {"as_of": "2026-12-13", "_rows": [mvrow("VESPER", "F1", 10, 500, "DEAD STOCK", 400, fam="PERIME&FRUTE"),
                                           mvrow("MAGAZINE", "B1", 500, 500), mvrow("VESPER", "B1", 0.5, 10, "DEAD STOCK", 400),
                                           mvrow("VESPER", "K1", 2.37, 1000, "DEAD STOCK", 400)]}
    r = transfers.build("SALT", s, mv, S)
    assert [(x["item"], x["qty"]) for x in r["lines"]] == [("K1", 2.3)]       # one decimal for KG, rounded down


def test_a_limited_person_sees_the_moves_from_or_to_their_locations():
    s = sk({"SALT": [row("A1", 1, R={"rop": 5, "max": 10})], "LIFT": [row("A1", 1, R={"rop": 5, "max": 10})]})
    mv = {"as_of": "2026-12-13", "_rows": [mvrow("VESPER", "A1", 30, 100, "DEAD STOCK", 300)]}
    r = transfers.build("SALT", s, mv, S)
    assert {x["to"] for x in r["lines"]} == {"SALT", "LIFT"}
    c = transfers.cut(r, {"LIFT"})
    assert [x["to"] for x in c["lines"]] == ["LIFT"] and c["totals"]["lines"] == 1 and c["stuck"] == []


def test_the_item_card_gets_each_locations_min_and_max():
    s = sk({"SALT": [row("A196", 0.2, R={"rop": 4, "max": 8, "repl": "Transfer", "from": "MAGAZINE"})],
            "LIFT": [row("A196", 0.1, card={"rop": 2, "max": 5}, R={"rop": 1, "max": 3})]})
    mv = {"_rows": [mvrow("SALT", "A196", 6, 5000), mvrow("LIFT", "A196", 6, 5000), mvrow("VESPER", "A196", 11, 5000, "NON-MOVING", 95)]}
    out = transfers.item_min_max(s, mv, "A196")
    assert [(x["location"], x["min"], x["max"], x["src"], x["band"]) for x in out] == [
        ("SALT", 4, 8, "Pulse", "in"), ("LIFT", 2, 5, "card", "above"), ("VESPER", None, None, "", "nouse")]
    assert out[2]["class"] == "NON-MOVING" and out[2]["holds"] == 11
    assert out[1]["pulse_max"] == 3 and out[0]["from"] == "MAGAZINE"
