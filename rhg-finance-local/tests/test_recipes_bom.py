"""Recipe integrity: one item's Assembly BOM line by line (A799 Hendrick's G&T as SALT holds it, 14 Dec 2026)."""
import recipes

S = {"inventory": {"pn_categories": "PRODUKT I NDERMJETEM"}}


def _m():
    card = lambda d, u, c, **k: dict({"Description": d, "Base_Unit_of_Measure": u, "Unit_Cost": c, "Blocked": False,
                                      "Assembly_Policy": "Assemble-to-Stock", "Item_Category_Code": "BAR"}, **k)
    items = {"A799": card("Hendrick s G&T", "LITER", 168.126, Assembly_Policy="Assemble-to-Order", Replenishment_System="Assembly"),
             "A119": card("Hendricks", "LITER", 2738.09518), "A1311": card("Schweppes Tonik Water 0.33L", "LITER", 137.60214),
             "A6279": card("Akull (qese)", "KG", 26.07424), "B1": card("Burger", "PCS", 0, Assembly_Policy="Assemble-to-Order"),
             "S1": card("Salce", "KG", 0, Item_Category_Code="PRODUKT I NDERMJETEM"), "M1": card("Mish", "KG", 900),
             "X9": card("Old bun", "PCS", 20, Blocked=True)}
    bom = [["A799", 1000, "Item", "A119", "Hendricks", False, 0.05, "LITER"],
           ["A799", 11000, "Item", "A1311", "Schweppes", False, 0.17, "LITER"],
           ["A799", 21000, "Item", "A6279", "Akull", False, 0.3, "KG"],
           ["B1", 1000, "Item", "M1", "Mish", False, 150, "GR"], ["B1", 2000, "Item", "S1", "Salce", True, 0.02, "KG"],
           ["B1", 3000, "Item", "X9", "Old bun", False, 1, "PCS"], ["B1", 4000, "Item", "Z0", "?", False, 0, "PCS"],
           ["B1", 5000, "", "", "Note: serve hot", False, 0, ""],
           ["S1", 1000, "Item", "M1", "Mish", False, 0, "KG"]]
    return {"items": items, "bom": bom, "uom": [["M1", "KG", 1]], "read_at": "2026-12-14T08:00:00"}


def test_a_valid_recipe_shows_every_line_with_its_cost():
    b = recipes.bom(_m(), "A799", S)
    assert b["status"] == "VALID" and b["issues"] == [] and [x["no"] for x in b["lines"]] == ["A119", "A1311", "A6279"]
    assert b["cost"] == 168.12                                          # the item card: 168.126
    assert b["lines"][0]["cost"] == 136.9 and b["lines"][0]["share"] == 81.4
    assert b["card"]["policy"] == "Assemble-to-Order" and b["used_in_total"] == 0


def test_a_broken_recipe_says_which_line_is_wrong():
    b = recipes.bom(_m(), "B1", S)
    by = {x["no"]: x for x in b["lines"]}
    assert b["status"] == "INCOMPLETE"
    assert by["M1"]["flags"] == ["unit GR has no conversion to KG"] and by["M1"]["cost"] is None
    assert by["S1"]["flags"] == ["no unit cost", "sub-recipe incomplete"] and by["S1"]["sub"]["lines"][0]["flags"] == ["quantity is zero"]
    assert by["X9"]["flags"] == ["component is blocked"]
    assert by["Z0"]["flags"] == ["not in the item list", "quantity is zero"]
    assert by[""]["note"].startswith("not an item line")
    assert "M1: unit GR has no conversion to KG" in b["issues"] and b["cost"] is None


def test_an_item_with_no_recipe_and_where_it_is_used():
    b = recipes.bom(_m(), "M1", S)
    assert b["status"] == "MISSING" and b["has_bom"] is False and b["issues"] == ["no Assembly BOM"]
    assert {u["parent"] for u in b["used_in"]} == {"B1", "S1"} and b["used_in_total"] == 2
