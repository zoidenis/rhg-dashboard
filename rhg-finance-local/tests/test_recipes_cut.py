"""Recipe integrity for a person limited to some locations: their locations and the items sold there (14 Dec 2026)."""
import recipes


def _r():
    item = lambda it, st, q, locs, pol="Assemble-to-Order": {"item": it, "desc": it, "status": st, "qty_sold": q, "sale_entries": 9,
                                                         "last_sale": "2026-12-01", "locations": locs, "policy": pol}
    return {"kpis": {"items": 900, "ato": 300, "coverage": 50.0, "sold_items": 4},
            "coverage": [{"location": "SALT", "rows": [["M1", "MISSING", 10, 4, "2026-12-10"], ["V1", "VALID", 5, 2, "2026-12-09"]]},
                         {"location": "LIFT", "rows": [["M1", "MISSING", 30, 6, "2026-12-12"], ["M2", "MISSING", 7, 1, "2026-12-11"],
                                                       ["I1", "INCOMPLETE", 3, 1, "2026-12-01"]]}],
            "missing": [item("M1", "MISSING", 40, ["LIFT", "SALT"]), item("M2", "MISSING", 7, ["LIFT"]), item("M9", "MISSING", 0, [])],
            "incomplete": [item("I1", "INCOMPLETE", 3, ["LIFT"])], "review": [],
            "names": {"M1": "a", "M2": "b", "V1": "c", "I1": "d"}, "checks": {"no_category": [["X", "x", ""]]}, "check_counts": {"no_category": 1}}


def test_a_salt_manager_sees_salt_only():
    c = recipes.cut(_r(), {"SALT"})
    assert [x["location"] for x in c["coverage"]] == ["SALT"]
    assert [(i["item"], i["qty_sold"], i["locations"]) for i in c["missing"]] == [("M1", 10, ["SALT"])]
    assert c["incomplete"] == [] and set(c["names"]) == {"M1", "V1"}
    k = c["kpis"]
    assert (k["sold_items"], k["required"], k["valid"], k["missing"], k["coverage"]) == (2, 2, 1, 1, 50.0)
    assert k["items"] == 900 and c["check_counts"] == {"no_category": 1} and c["cut"] is True


def test_everyone_else_sees_the_company():
    r = _r()
    assert recipes.cut(r, None) is r
