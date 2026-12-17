"""Inventory: a past date's stock is never today's, and a recent receipt is not dead stock (audit R13, 17 Dec 2026)."""
import unittest
from datetime import date

import inventory

TH = {"thresholds": {"stock_monitor_days": 30, "stock_slow_days": 60, "stock_dead_days": 90, "stock_value_floor": 0}}


def card(no, qty, by_date=True):
    r = {"No": no, "Description": no, "InventoryField": 99, "Unit_Cost": 10}
    if by_date:
        r["InventorybyDate"] = qty
    return r


class History(unittest.TestCase):
    def test_a_past_snapshot_without_the_date_field_is_unknown(self):
        self.assertIsNone(inventory.snapshot([card("A", 5, by_date=False)], historical=True))
        self.assertEqual(inventory.snapshot([card("A", 5)], historical=True)["A"]["quantity"], 5)
        self.assertEqual(inventory.snapshot([card("A", 5, by_date=False)])["A"]["quantity"], 99)   # today: fine

    def test_unknown_windows_say_nothing(self):
        cur = inventory.snapshot([card("A", 5)])
        out = inventory.overview(cur, {30: None, 60: None, 90: None}, TH, as_of=date(2026, 12, 17))
        self.assertEqual({c["class"]: c["items"] for c in out["classes"] if c["items"]}, {"Active": 1})
        self.assertEqual(out["risk"], [])            # no age is inferred from a date not known

    def test_new_receipt_is_as_old_as_its_first_receipt(self):
        cur = inventory.snapshot([card("NEW", 5), card("OLD", 5)])
        moves = inventory.movement_summary([
            {"Item_No": "NEW", "Entry_Type": "Purchase", "Quantity": 5, "Posting_Date": "2026-12-16"},
            {"Item_No": "OLD", "Entry_Type": "Purchase", "Quantity": 1, "Posting_Date": "2026-12-16"}])
        out = inventory.overview(cur, {}, TH, movements=moves, as_of=date(2026, 12, 17))
        cls = {c["class"]: c["items"] for c in out["classes"]}
        risk = {r["item"]: r for r in out["risk"]}
        self.assertNotIn("NEW", risk)                # 1 day old: Active, not non-moving
        self.assertEqual(risk["OLD"]["class"], "Non-moving")   # most of its stock is older than the window
        self.assertEqual(cls.get("Non-moving"), 1)


if __name__ == "__main__":
    unittest.main()
