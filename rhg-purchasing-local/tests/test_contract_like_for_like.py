"""Agreed prices are held against what was paid only like for like (audit R09, 17 Dec 2026)."""
import unittest

import currency
import operations

SET = {"thresholds": {"price_above_contract_pct": 2}, "owners": {}}
ITEMS = {"A1": {"avg": 130.0, "qty": 10.0, "cost": 1300.0, "desc": "Salmon", "locations": ["SALT"]}}


def line(**k):
    base = {"item": "A1", "price": 100.0, "vendor": "V1", "uom": "KG", "currency": "", "variant": "", "min_qty": 0,
            "starting": "2026-01-01", "line_disc": 0.0}
    return dict(base, **k)


class LikeForLike(unittest.TestCase):
    def setUp(self):
        currency.set_current("ALL")

    def run_cmp(self, lines, vavg=None, uom="KG"):
        return operations.contract_exceptions(ITEMS, {"A1": lines[0]}, SET, {"A1": lines}, vavg or {},
                                              {"A1": {"uom": uom}}, "2026-12-17")

    def test_matched_supplier_invoices_raise_an_exception(self):
        rows, exc = self.run_cmp([line()], {("A1", "V1"): (125.0, 8.0)})
        self.assertEqual((rows[0]["basis"], round(rows[0]["pct"]), len(exc)), ("matched", 25, 1))
        self.assertEqual(rows[0]["qty"], 8.0)                        # that supplier's own quantity

    def test_unlike_prices_are_indicative_and_raise_nothing(self):
        cases = {
            "unit": ([line(uom="CASE")], "agreed per CASE, bought in KG"),
            "tier": ([line(min_qty=12)], "12 or more"),
            "two": ([line(), line(vendor="V2", price=90)], "2 agreed prices"),
            "currency": ([line(currency="EUR")], "agreed in EUR"),
            "no invoice": ([line()], "not invoiced by V1"),
        }
        for name, (lines, why) in cases.items():
            with self.subTest(name=name):
                vavg = {} if name == "no invoice" else {("A1", "V1"): (125.0, 8.0), ("A1", "V2"): (125.0, 2.0)}
                rows, exc = self.run_cmp(lines, vavg)
                self.assertEqual(rows[0]["basis"], "indicative")
                self.assertIn(why, rows[0]["why"])
                self.assertEqual(exc, [])

    def test_line_discount_counts(self):
        rows, _ = self.run_cmp([line(line_disc=10)], {("A1", "V1"): (90.0, 8.0)})
        self.assertAlmostEqual(rows[0]["contract"], 90.0)
        self.assertAlmostEqual(rows[0]["pct"], 0.0)

    def test_supplier_averages_from_invoices_only(self):
        ve = [{"Document_Type": "Purchase Invoice", "Document_No": "PI1", "Item_No": "A1", "Cost_Amount_Actual": 250,
               "Item_Ledger_Entry_Quantity": 2},
              {"Document_Type": "Purchase Receipt", "Document_No": "PR1", "Item_No": "A1", "Cost_Amount_Actual": 0,
               "Cost_Amount_Expected": 999, "Item_Ledger_Entry_Quantity": 5}]
        got = operations.vendor_averages(ve, {"PI1": {"vendor_no": "V1"}})
        self.assertEqual(got, {("A1", "V1"): (125.0, 2.0)})


if __name__ == "__main__":
    unittest.main()
