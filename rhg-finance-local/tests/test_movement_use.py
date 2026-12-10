"""Movement & dead stock: an item's use at every location, those holding none now included (A1396 Dom Perignon, Geri
11 Dec 2026: 3 bottles at MAGAZINE and 3 at LIFT unused, 3 sold at SALT in November; the popup said "Last use none")."""
from datetime import date

import movement


def test_use_at_a_location_with_no_stock(tmp_path, monkeypatch):
    monkeypatch.setattr(movement, "DB_PATH", tmp_path / "m.db")
    monkeypatch.setattr(movement, "_conn", None)
    rows = [("SALT", "2026-11-20", "SALT", "A1396", "sale", -1, -29640, 1), ("SALT", "2026-11-21", "SALT", "A1396", "sale", -1, -29640, 1),
            ("SALT", "2026-11-28", "SALT", "A1396", "sale", -1, -29640, 1),
            ("SALT", "2026-09-10", "SALT", "A1396", "transfer_in", 3, 88922, 1),
            ("SALT", "2026-11-01", "MAGAZINE", "Z", "transfer_in", 1, 10, 1)]
    with movement._lock:
        movement._db().executemany("INSERT INTO mv VALUES (?,?,?,?,?,?,?,?)", rows)
    settings = {"thresholds": {}, "inventory": {}}
    items = {"A1396": {"Description": "Dom Perignon", "Unit_Cost": 29640.67, "Item_Category_Code": "BAR"},
             "Z": {"Description": "z", "Unit_Cost": 1, "Item_Category_Code": "BAR"}}
    r = movement.analyse("SALT", date(2026, 12, 10), 90, {"MAGAZINE": {"A1396": 3.0}, "LIFT": {"A1396": 3.0}},
                         {"items": items}, settings, None)
    assert {x[0] for x in r["_rows"] if x[1] == "A1396"} == {"MAGAZINE", "LIFT"}          # the rows: where it is held
    assert r["_use"]["A1396"] == [["SALT", 0.0, 3.0, 3.0, 3.0, "2026-11-28"]]
    out = movement.select_rows(r, q="A1396")
    assert out["use"] == {"A1396": [["SALT", 0.0, 3.0, 3.0, 3.0, "2026-11-28"]]}
    assert movement.cut(r, {"LIFT"})["_use"] == {"A1396": []}                         # a person limited to LIFT
