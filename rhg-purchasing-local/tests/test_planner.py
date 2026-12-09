"""Import orders → Order planner (9 Dec 2026): the quantity to order from one vendor, item by item."""
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import importpo
import planner


def month(purchase=0.0, asm=0.0, sale=0.0, neg=0.0, pos=0.0):
    return {"purchase": purchase, "asm": asm, "sale": sale, "neg": neg, "pos": pos, "output": 0.0,
            "net": purchase - asm - sale - neg + pos, "tout": 0.0, "transfer": 0.0}


BASE = ("2026-06", "2026-07", "2026-08", "2026-09", "2026-10", "2026-11")


def data():
    """Ribeye KR4113E: 300 kg used a month, 400 kg in stock, 200 kg on order from Quabas for 20 Dec;
    008079 (frozen cube roll Devesa) 30 kg a month; vendor Meat 2000 (F1597)."""
    m1 = {k: month(purchase=300, asm=300) for k in BASE}
    m2 = {k: month(purchase=30, asm=30) for k in BASE}
    return {"today": "2026-12-09", "receiving": "MAGAZINE", "errors": [],
            "vendor": {"no": "F1597", "name": "Meat 2000", "currency": "EUR", "lead_days": None},
            "items": ["KR4113E"], "all_items": ["KR4113E", "008079"], "bought_last": {},
            "cards": {"KR4113E": {"description": "RIBEYE Roll Black Angus", "uom": "KG", "stock": 400.0, "last_direct": 3800.0},
                      "008079": {"description": "CubeRolls frozen AR Devesa", "uom": "KG", "stock": 50.0}},
            "months": {"KR4113E": m1, "008079": m2}, "last_purchase": {},
            "by_location": {"KR4113E": {"MAGAZINE": 300.0, "LIFT": 100.0}},
            "open_orders": {"KR4113E": [{"order": "300290", "vendor": "Quabas", "qty": 200.0, "expected": "2026-12-20", "status": "Released"}]},
            "suppliers": {"KR4113E": {"F0345": {"name": "QUABAS", "deliveries": [("2026-08-05", 600.0, 31.0, "EUR", 3013.0), ("2026-09-14", 500.0, 31.5, "EUR", 3062.0)]},
                                      "F1643": {"name": "TradeRoute", "deliveries": [("2026-10-01", 100.0, 30.0, "EUR", 2916.0)]}}}}


class Planner(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        importpo.DB_PATH = Path(self.tmp.name) / "importpo.db"
        importpo._conn = None

    def tearDown(self):
        if importpo._conn:
            importpo._conn.close()
        importpo._conn = None
        self.tmp.cleanup()

    def test_recommendation(self):
        P = planner.clean_params({"months": "6", "lead": "30", "next": "60", "safety": "14"})
        r = planner.compute(data(), P, [])
        x = r["lines"][0]
        self.assertEqual(x["a"], 300.0)
        # 300 × 90 / 30.44 + 300 × 14 / 30.44 − 400 − 200
        self.assertAlmostEqual(x["recommended"], 300 * 104 / 30.4375 - 600, places=2)
        self.assertEqual(x["stock"], 400.0)
        self.assertEqual(x["open"], 200.0)
        # 400 kg at 9.86 kg a day: 40 days; at the arrival in 30 days: 400 + 200 (the 20 Dec order) − 296
        self.assertAlmostEqual(x["days_left"], 400 / (300 / 30.4375), places=1)
        self.assertAlmostEqual(x["at_arrival"], 600 - 300 / 30.4375 * 30, places=2)
        sup = {s["vendor"]: s for s in x["suppliers"]}
        self.assertEqual(sup["F0345"]["share"], 91.7)
        self.assertEqual(sup["F0345"]["gap_days"], 40)
        self.assertEqual(sup["F0345"]["last_price"], 31.5)
        # Meat 2000 never sold it: the value at the last price paid to anyone
        self.assertIsNone(x["this_vendor"])
        self.assertEqual(x["unit_local"], 3062.0)
        self.assertTrue(r["lead_set"])

    def test_scope_basis_pack_and_group(self):
        d = data()
        P = planner.clean_params({"lead": "30", "next": "60", "scope": "receiving", "basis": "purchases"})
        x = planner.compute(d, P, [], {"KR4113E": {"pack": 25}})["lines"][0]
        self.assertEqual(x["stock"], 300.0)
        self.assertEqual(x["basis"], "purchases")
        self.assertEqual(x["recommended"] % 25, 0)
        planner.save_group("SALT", "Ribeye", ["KR4113E", "008079"], "erjon")
        g = planner.groups("SALT")
        x = planner.compute(d, planner.clean_params({"lead": "30"}), g)["lines"][0]
        self.assertEqual(x["key"], "Ribeye")
        self.assertEqual(x["a"], 330.0)
        self.assertEqual(x["stock"], 450.0)
        # where: MAGAZINE 300 and LIFT 100 of KR4113E; the 50 kg of 008079 not split by location in the test data
        self.assertEqual([(w["location"], w["qty"]) for w in x["where"]], [("MAGAZINE", 300.0), ("LIFT", 100.0), ("(not split by location)", 50.0)])
        with self.assertRaises(ValueError):
            planner.save_group("SALT", "Other", ["008079", "X1"], "erjon")
        # theoretical not available: back to automatic, said
        x = planner.compute(d, planner.clean_params({"lead": "30", "basis": "theoretical"}), [])["lines"][0]
        self.assertEqual(x["basis"], "auto")
        self.assertTrue(x["why"].startswith("No theoretical use"))

    def test_customer_sales_left_out(self):
        d = data()
        # 60 kg a month sold from MAGAZINE to a customer, within the 300 used
        for k in BASE:
            d["months"]["KR4113E"][k].update(asm=240.0, sale=60.0, wsale=60.0)
        x = planner.compute(d, planner.clean_params({"lead": "30", "next": "60"}), [])["lines"][0]
        self.assertEqual(x["a"], 300.0)
        self.assertEqual(x["sources"]["customer"], 60.0)
        self.assertAlmostEqual(x["use_cover"], 300 * 90 / 30.4375, places=2)
        y = planner.compute(d, planner.clean_params({"lead": "30", "next": "60", "customer": "0"}), [])["lines"][0]
        self.assertEqual(y["a"], 240.0)
        self.assertTrue(y["customer_out"])
        self.assertLess(y["recommended"], x["recommended"])

    def test_plan_kept_per_vendor(self):
        planner.save_plan("SALT", "F1597", {"lead": "35", "next": "45", "months": "9"}, ["KR4113E"], "erjon")
        p = planner.plan_of("SALT", "F1597")
        self.assertEqual((p["params"]["lead"], p["params"]["next"], p["params"]["months"]), (35.0, 45.0, 9))
        self.assertEqual(p["items"], ["KR4113E"])


if __name__ == "__main__":
    unittest.main()
