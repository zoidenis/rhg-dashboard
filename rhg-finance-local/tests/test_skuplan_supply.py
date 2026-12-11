"""SKU planning at the warehouse: import or local by the vendor (Geri, 11 Dec 2026). KR4113E, family MISH&SHPENDE,
imported: planned on 2 days as fresh with "Transfer" (ROP 43, max 67) against a card of ROP 290, max 870."""
from datetime import date, timedelta

import locintel
import movement
import recipes
import skuplan
import store

FIELDS = [f for f in skuplan.CARD_SELECT.split(",") if f not in ("Location_Code", "Item_No")]


def _card(loc, item, **kv):
    return [loc, item] + [kv.get(f) for f in FIELDS]


def _run(tmp_path, monkeypatch, sup, note=""):
    monkeypatch.setattr(movement, "DB_PATH", tmp_path / "m.db")
    monkeypatch.setattr(movement, "_conn", None)
    monkeypatch.setattr(movement, "load_month", lambda *a, **k: None)
    monkeypatch.setattr(store, "get_settings", lambda: {"inventory": {}, "thresholds": {}})
    monkeypatch.setattr(locintel, "registry", lambda settings=None: [])
    monkeypatch.setattr(skuplan, "cards", lambda c, co, force=False: {"read_at": "", "fields": FIELDS, "cards": [
        _card("MAGAZINE", "KR4113E", Reordering_Policy="Maximum Qty.", Reorder_Point=290, Maximum_Inventory=870, Safety_Stock_Quantity=290,
              Replenishment_System="Purchase"),
        _card("MAGAZINE", "A6041L", Reordering_Policy="Maximum Qty.", Reorder_Point=10, Maximum_Inventory=20)]})
    items = {"KR4113E": {"Description": "RIBEYE", "Item_Category_Group_4": "MISH&SHPENDE", "Base_Unit_of_Measure": "KG", "Type": "Inventory", "Unit_Cost": 3000},
             "A6041L": {"Description": "Domate", "Item_Category_Group_4": "PERIME&FRUTE", "Base_Unit_of_Measure": "KG", "Type": "Inventory", "Unit_Cost": 100}}
    monkeypatch.setattr(recipes, "master", lambda c, co: {"items": items})
    monkeypatch.setattr(skuplan, "supply", lambda co: (sup, note))
    end = date.today() - timedelta(days=1)
    rows = []
    for i in range(60):
        d = (end - timedelta(days=i)).isoformat()
        rows.append(("SALT", d, "MAGAZINE", "KR4113E", "transfer_out", -6.0, 0, 1))
        rows.append(("SALT", d, "MAGAZINE", "A6041L", "transfer_out", -20.0, 0, 1))
    rows.append(("SALT", (end - timedelta(days=5)).isoformat(), "MAGAZINE", "KR4113E", "transfer_in", 8.0, 0, 1))
    with movement._lock:
        movement._db().executemany("INSERT INTO mv VALUES (?,?,?,?,?,?,?,?)", rows)
    r = skuplan.build(None, "SALT", lambda *_: None)
    return {x[0]: x for x in r["locations"]["MAGAZINE"]["rows"]}, r


def test_an_import_item_takes_its_vendor_lead_time_and_no_fresh_limit(tmp_path, monkeypatch):
    sup = {"lead_max": 45, "items": {"KR4113E": {"kind": "import", "vendor": "F1643", "lead": 38, "cycle": 18.2, "lead_measured": True},
                                     "A6041L": {"kind": "local", "vendor": "F0081", "lead": None, "cycle": 2.0}}}
    rows, _ = _run(tmp_path, monkeypatch, sup)
    R = rows["KR4113E"][11]
    assert R["repl"] == "Purchase" and R["lead"] == "38D" and R["kind"] == "import" and R["vendor"] == "F1643"
    assert R["rop"] >= 6 * 38 and R["max"] >= R["rop"] + 6 * 18 - 1                 # 38 days of use, then 18 days more
    assert rows["KR4113E"][16] is False                                              # not held to the fresh limit
    L = rows["A6041L"][11]
    assert L["kind"] == "local" and L["lead"] == "1D" and L["repl"] == "Purchase"
    assert L["max"] <= L["rop"] + 20 * 3 + 0.5                                       # 2–3 deliveries a week


def test_without_purchasing_the_old_plan_and_a_note(tmp_path, monkeypatch):
    rows, r = _run(tmp_path, monkeypatch, {}, "Purchasing could not say which items are imported: refused")
    assert rows["KR4113E"][11]["lead"] == "2D" and rows["KR4113E"][11]["kind"] == ""
    assert any("Purchasing" in e for e in r["errors"])
