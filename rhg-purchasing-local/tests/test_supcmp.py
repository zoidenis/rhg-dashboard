"""Prices & contracts → Supplier comparison (10 Dec 2026): two suppliers' prices for the same items."""
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import negotiations
import supcmp


class SupplierComparison(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        negotiations.DB_PATH = Path(self.tmp.name) / "n.db"
        negotiations._conn = None
        db = negotiations._db()
        L = lambda kind, doc, day, v, cur, item, bq, amt, ok=1: ("SALT", kind, doc, day, v, cur, "MAGAZINE", "", item, "", "KG", bq, bq, amt, ok)  # noqa: E731
        rows = [L("inv", "I1", "2026-10-05", "F0345", "EUR", "KR4113E", 100, 3100),      # Quabas 31 EUR
                L("inv", "I2", "2026-11-10", "F0345", "EUR", "KR4113E", 100, 3200),      # 32 EUR, last
                L("cr", "C1", "2026-11-12", "F0345", "EUR", "KR4113E", 10, 320),         # credit memo: 10 kg back
                L("inv", "I3", "2026-11-02", "F1643", "EUR", "KR4113E", 50, 1490),       # TradeRoute 29.80 EUR
                L("inv", "I4", "2026-11-03", "F1643", "EUR", "KR6823E", 40, 760),        # only TradeRoute
                L("inv", "I5", "2026-11-04", "F0345", "", "X9", 5, 1000, 0)]             # a unit without conversion
        db.executemany("INSERT INTO lines VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", rows)
        db.executemany("INSERT INTO names VALUES (?,?,?,?)", [("SALT", "vendor", "F0345", "QUABAS"), ("SALT", "vendor", "F1643", "TradeRoute"),
                                                              ("SALT", "item", "KR4113E", "RIBEYE Roll")])
        db.commit()

    def tearDown(self):
        negotiations._conn.close()
        negotiations._conn = None
        self.tmp.cleanup()

    def test_compare(self):
        series = {"EUR": [(date(2026, 1, 1), 97.0)]}
        contracts = {("KR4113E", ""): {"F1643": [{"price": 29.5, "currency": "EUR", "list": "TR26", "min_qty": 0}]}}
        r = supcmp.build("SALT", date(2026, 10, 1), date(2026, 11, 30), "F0345", "F1643", "ALL", series, contracts)
        self.assertEqual(len(r["rows"]), 1)
        x = r["rows"][0]
        a, b = x["a"], x["b"]
        # Quabas: 190 kg for 5,980 EUR (3,100 + 3,200 − 320) = 31.47 EUR
        self.assertEqual(a["qty"], 190.0)
        self.assertAlmostEqual(a["avg_cur"], 5980 / 190, places=3)
        self.assertAlmostEqual(a["avg"], 5980 / 190 * 97, places=2)
        self.assertEqual(a["last"]["doc"], "I2")
        self.assertAlmostEqual(a["last"]["local"], 32 * 97, places=2)
        self.assertEqual(b["contract"][0]["local"], round(29.5 * 97, 4))
        self.assertEqual(x["cheaper"], "F1643")
        self.assertAlmostEqual(x["diff"], (29.8 - 5980 / 190) / (5980 / 190) * 100, places=1)
        # what-if: 240 kg at 29.80 EUR against what was paid
        self.assertAlmostEqual(x["saving"], (5980 + 1490) * 97 - 240 * 29.8 * 97, places=0)
        self.assertEqual(r["kpis"]["only_b"], 1)
        self.assertEqual(r["skipped"], 1)
        self.assertEqual(sorted(a["months"]), ["2026-10", "2026-11"])
        self.assertTrue(supcmp.render_xlsx(r, {"a": "F0345", "b": "F1643", "local": "ALL", "company": "SALT",
                                               "from": "2026-10-01", "to": "2026-11-30"}).startswith(b"PK"))
        v = supcmp.vendor_list("SALT", date(2026, 10, 1), date(2026, 11, 30), "ALL")
        self.assertEqual(sorted(x["no"] for x in v), ["F0345", "F1643"])

    def test_the_search_options_and_one_item(self):
        # every item bought in the period from any supplier, its suppliers the most lines first (typing "dom" offers
        # Dom Perignon whoever sold it)
        items = supcmp.item_list("SALT", date(2026, 10, 1), date(2026, 11, 30), {"KR6823E": {"desc": "STRIPLOIN"}})
        by = {x["item"]: x for x in items}
        self.assertEqual(by["KR4113E"]["desc"], "RIBEYE Roll")
        self.assertEqual(by["KR4113E"]["vendors"], [["F0345", "QUABAS", 2], ["F1643", "TradeRoute", 1]])   # credit memo not a line
        self.assertEqual(by["KR6823E"]["vendors"], [["F1643", "TradeRoute", 1]])
        self.assertEqual(by["KR6823E"]["desc"], "STRIPLOIN")
        series = {"EUR": [(date(2026, 1, 1), 97.0)]}
        one = supcmp.build("SALT", date(2026, 10, 1), date(2026, 11, 30), "F0345", "F1643", "ALL", series, {}, item="KR4113E")
        self.assertEqual([x["item"] for x in one["rows"]], ["KR4113E"])
        none = supcmp.build("SALT", date(2026, 10, 1), date(2026, 11, 30), "F0345", "F1643", "ALL", series, {}, item="KR6823E")
        self.assertEqual(none["rows"], [])
        # no item chosen: every item both sold, whatever the last line read
        self.assertEqual(len(supcmp.build("SALT", date(2026, 10, 1), date(2026, 11, 30), "F0345", "F1643", "ALL", series, {})["rows"]), 1)


if __name__ == "__main__":
    unittest.main()
