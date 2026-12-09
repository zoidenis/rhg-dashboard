"""Purchasing → Import orders: theoretical use of an ingredient by the recipes (theoretical.py)."""
import theoretical


def master():
    items = {"KR6823E": {"Base_Unit_of_Measure": "KG", "Description": "Striploin"},
             "PN1": {"Base_Unit_of_Measure": "PCS", "Description": "Striploin portion 300 g"},
             "M1": {"Base_Unit_of_Measure": "PCS", "Description": "Steak menu"},
             "M2": {"Base_Unit_of_Measure": "PCS", "Description": "Burger"},
             "L1": {"Base_Unit_of_Measure": "PCS", "Description": "Loop"}}
    bom = [["PN1", 10000, "Item", "KR6823E", "", False, 300, "GR"],       # 300 g of striploin in a portion
           ["M1", 10000, "Item", "PN1", "", True, 1, ""],                   # a steak = one portion
           ["M2", 10000, "Item", "KR6823E", "", False, 0.1, ""],            # a burger: 0.1 kg straight
           ["M2", 20000, "Item", "XX", "", False, 2, "BOX"],                # a unit without a conversion
           ["L1", 10000, "Item", "L1", "", False, 1, ""]]                   # a recipe of itself
    uom = [["KR6823E", "GR", 0.001]]
    return {"items": items, "bom": bom, "uom": uom}


def test_runs_down_the_recipes_to_the_ingredient():
    sold = {("LIFT", "M1"): [100, 100, "2026-11-30"], ("SALT", "M1"): [50, 50, "2026-11-30"],
            ("OPA1", "M2"): [200, 200, "2026-11-30"], ("LIFT", "KR6823E"): [4, 1, "2026-11-02"],
            ("LIFT", "L1"): [3, 3, "2026-11-02"]}
    out, unknown = theoretical.compute(master(), sold, ["KR6823E", "NONE"])
    x = out["KR6823E"]
    assert unknown == 1
    assert x["direct"] == 4 and abs(x["via_recipes"] - (150 * 0.3 + 200 * 0.1)) < 1e-9
    assert x["qty"] == 69.0 and x["recipes"] == 3 and x["sold_recipes"] == 2
    assert x["top"][0][0] == "M1" and abs(x["top"][0][2] - 45) < 1e-9
    assert out["NONE"] == {"qty": 0.0, "direct": 0.0, "via_recipes": 0.0, "recipes": 0, "sold_recipes": 0, "top": []}
