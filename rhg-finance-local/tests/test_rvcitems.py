"""Sales → revenue centres in detail: items by revenue centre and the theoretical use of the ingredients."""
import menueng
import rvcitems
import simphony


def _setup(monkeypatch, tmp_path, rows):
    monkeypatch.setattr(menueng, "DB_PATH", tmp_path / "me.db")
    monkeypatch.setattr(menueng, "_conn", None)
    db = menueng._db()
    db.executemany("INSERT INTO mir VALUES (?,?,?,?,?,?,?,?)", rows)
    db.executemany("INSERT INTO dayr VALUES (?,?)", sorted({(r[0], r[1]) for r in rows}))
    db.commit()
    monkeypatch.setattr(simphony, "rvc_dims", lambda ref: {1: "Restaurant", 2: "Veranda", 3: "Reception"})
    monkeypatch.setattr(simphony, "menu_items", lambda ref: {100: {"name": "G&T", "family": "COCKTAILS"},
                                                            200: {"name": "Burger", "family": "MAINS"},
                                                            300: {"name": "Water", "family": "SOFT"},
                                                            400: {"name": "Special", "family": "MAINS"}})


MASTER = {"items": {"A799": {"Assembly_Policy": "Assemble-to-Order", "Base_Unit_of_Measure": "LITER"},
                    "A119": {"Description": "Hendricks", "Base_Unit_of_Measure": "LITER", "Unit_Cost": 2738},
                    "A1311": {"Description": "Tonic", "Base_Unit_of_Measure": "LITER", "Unit_Cost": 137.6},
                    "B1": {"Assembly_Policy": "Assemble-to-Order", "Base_Unit_of_Measure": "PCS"},
                    "S1": {"Assembly_Policy": "Assemble-to-Order", "Base_Unit_of_Measure": "KG"},
                    "M1": {"Description": "Mish", "Base_Unit_of_Measure": "KG", "Unit_Cost": 900},
                    "K1": {"Description": "Ketchup", "Base_Unit_of_Measure": "KG", "Unit_Cost": 300},
                    "W1": {"Description": "Water 0.5", "Base_Unit_of_Measure": "PCS", "Unit_Cost": 40},
                    "X9": {"Assembly_Policy": "Assemble-to-Order", "Base_Unit_of_Measure": "PCS"}},
          "uom": [["M1", "GR", 0.001]],
          "bom": [["A799", 1, "Item", "A119", "", False, 0.05, "LITER"], ["A799", 2, "Item", "A1311", "", False, 0.17, "LITER"],
                  ["B1", 1, "Item", "M1", "", False, 150, "GR"], ["B1", 2, "Item", "S1", "", False, 0.02, "KG"],
                  ["S1", 1, "Item", "K1", "", False, 0.5, "KG"]]}
MAP = {"100": "A799", "200": "B1", "300": "W1", "400": "X9"}


def test_a_revenue_centre_its_items_and_their_ingredients(monkeypatch, tmp_path):
    _setup(monkeypatch, tmp_path, [
        ("SALT", "2026-12-02", 2, 100, 12000, 10, 1000, 1900),     # Veranda: 10 G&T, 11,000 after discounts
        ("SALT", "2026-12-03", 2, 200, 9000, 6, 0, 1500),          # Veranda: 6 burgers
        ("SALT", "2026-12-03", 2, 300, 2000, 20, 0, 300),          # Veranda: 20 waters, sold as they are
        ("SALT", "2026-12-03", 2, 400, 500, 1, 0, 80),             # an ATO item with no recipe
        ("SALT", "2026-12-03", 1, 100, 6000, 5, 0, 900),           # Restaurant: 5 G&T
        ("SALT", "2026-11-05", 2, 100, 6000, 5, 0, 900)])          # Veranda, the period before
    r = rvcitems.report("SALT", "Veranda", ("2026-12-01", "2026-12-15"), ("2026-11-01", "2026-11-15"), MASTER, MAP, item="100")
    it = {x["mi"]: x for x in r["items"]}
    assert r["rvc_nums"] == [2] and list(it) == [100, 200, 300, 400]                  # by sales, most first
    assert it[100]["qty"] == 10 and it[100]["sales"] == 11000 and it[100]["prev_qty"] == 5
    assert r["total"] == 22500 and it[100]["share"] == 48.9
    ing = {x["item"]: x for x in r["ingredients"]}
    assert round(ing["A119"]["qty"], 4) == 0.5 and round(ing["A1311"]["qty"], 4) == 1.7       # 10 G&T
    assert round(ing["M1"]["qty"], 4) == 0.9                                         # 6 × 150 g
    assert round(ing["K1"]["qty"], 4) == 0.06                                        # 6 × 0.02 kg sauce × 0.5 ketchup
    assert ing["W1"]["qty"] == 20 and ing["W1"]["cost"] == 800                       # sold as it is
    assert [x["mi"] for x in r["no_recipe"]] == [400] and r["unmapped"] == []
    assert [(x["rvc"], x["qty"]) for x in r["split"]] == [("Veranda", 10), ("Restaurant", 5)]


def test_the_days_not_held_are_read_once(monkeypatch, tmp_path):
    _setup(monkeypatch, tmp_path, [("SALT", "2026-12-02", 2, 100, 1, 1, 0, 0)])
    calls = []
    monkeypatch.setattr(menueng, "read_day", lambda ref, d, latest, vat, force, rvc: calls.append((ref, d, rvc)))
    assert rvcitems.ensure("SALT", ["2026-12-02"], "2026-12-15") is None
    p = rvcitems.ensure("SALT", ["2026-12-01", "2026-12-02", "2026-12-03", "2026-12-20"], "2026-12-15")
    assert p["total"] == 2                                                          # 12-02 held, 12-20 not closed
    import time
    time.sleep(0.2)
    assert sorted(calls) == [("SALT", "2026-12-01", True), ("SALT", "2026-12-03", True)]
