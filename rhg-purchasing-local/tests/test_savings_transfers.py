"""Price savings: a location counts what it receives by transfer, and substitute items compare as one item.

The case Geri raised (22 Dec 2026): OPA TIA gets its coffee from MAGAZINE. In 2025 it received Kimbo (A6731),
852 kg for 1,769,178.84; in 2026 Pellini (A142), 663 kg by transfer for 1,491,680.87 and 78 kg bought itself for
175,500. Before, the report for OPA TIA showed only the 78 kg of Pellini, as a new item.
"""
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch

import config
import savings
import store

CARDS = {"A6731": {"desc": "KIMBO", "uom": "KG", "code": "LP"}, "A142": {"desc": "PELLINI", "uom": "KG", "code": "LP"},
         "B1": {"desc": "WATER", "uom": "PCS", "code": "PIJE"},
         "C1": {"desc": "SUGAR", "uom": "KG", "code": "LP"}}


class _Client:
    def __init__(self, ile=None):
        self.ile = ile or []

    def item_catalog(self, company):
        return CARDS

    def _url(self, company, entity):
        return entity

    def pages(self, url, params=None):
        assert url == config.BC_ILE_ENTITY
        assert "Entry_Type eq 'Transfer'" in params["$filter"] and "Quantity gt 0" in params["$filter"]
        yield self.ile


BUYS = [  # company, day, location, dept, vendor, item, cost, qty, lines
    ("SALT", "2025-05-10", "MAGAZINE", "", "V9", "A6731", 1712500.0, 822.0, 3),
    ("SALT", "2026-06-02", "OPA TIA", "", "V7", "A142", 175500.0, 78.0, 1),
    ("SALT", "2026-06-02", "MAGAZINE", "", "V8", "A142", 1500000.0, 700.0, 2),
]
XFERS = [  # company, day, location, item, cost, qty, lines
    ("SALT", "2025-04-03", "OPA TIA", "A6731", 1769178.84, 852.0, 70),
    ("SALT", "2026-04-03", "OPA TIA", "A142", 1491680.87, 663.0, 55),
    ("SALT", "2026-04-03", "LIFT", "A142", 9000.0, 4.0, 1),
]
SETTINGS = {"savings": {"substitutes": "Espresso coffee: A6731, A142\nMixed: C1, B1"}, "classification": {}}


class SavingsTransfersSubstitutes(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        p = patch.object(savings, "DB_PATH", Path(self.tmp.name) / "s.db")
        p.start()
        self.addCleanup(p.stop)
        savings._conn = None
        self.addCleanup(lambda: (savings._conn and savings._conn.close(), setattr(savings, "_conn", None)))
        db = savings._db()
        db.executemany("INSERT INTO buys VALUES (?,?,?,?,?,?,?,?,?)", BUYS)
        db.executemany("INSERT INTO xfers VALUES (?,?,?,?,?,?,?)", XFERS)
        db.commit()
        attrs = lambda c, co, s=None, subs=None: {k: (v["code"], "Food & Beverage") for k, v in CARDS.items()}  # noqa: E731
        p2 = patch.object(savings, "item_attributes", attrs)
        p2.start()
        self.addCleanup(p2.stop)

    def report(self, **kw):
        return savings.report(_Client(), "SALT", date(2026, 1, 1), date(2026, 12, 15), today=date(2026, 12, 15),
                              settings=SETTINGS, **kw)

    def test_location_counts_transfers_and_substitutes_compare(self):
        r = self.report(location="OPA TIA")
        coffee = next(i for i in r["items"] if i.get("substitutes"))
        self.assertEqual(coffee["item"], "A6731 + A142")
        self.assertEqual(coffee["status"], "both")
        self.assertAlmostEqual(coffee["ly_qty"], 852.0)
        self.assertAlmostEqual(coffee["cur_qty"], 741.0)
        self.assertAlmostEqual(coffee["ly_avg"], 2076.50, places=2)
        self.assertAlmostEqual(coffee["cur_avg"], 2249.91, places=2)
        self.assertAlmostEqual(coffee["pct"], 8.35, places=2)
        self.assertAlmostEqual(coffee["effect"], (1667180.87 / 741 - 1769178.84 / 852) * 741, places=0)
        self.assertIn("KIMBO", coffee["substitutes"]["ly"])
        self.assertIn("PELLINI", coffee["substitutes"]["now"])
        self.assertEqual(r["transfers"], {"included": True, "cur": 1491681, "ly": 1769179})
        self.assertIn("Received by transfer", coffee["vendors"])
        self.assertIn({"no": savings.TRANSFER, "name": "Received by transfer"}, r["options"]["vendors"])
        # a unit of measure that differs stays out of the group, with a warning
        self.assertTrue(any("B1" in w for w in r["substitutes"]["warnings"]))
        self.assertEqual([g["name"] for g in r["substitutes"]["groups"]], ["Espresso coffee"])

    def test_whole_company_leaves_transfers_out(self):
        r = self.report()
        self.assertFalse(r["transfers"]["included"])
        coffee = next(i for i in r["items"] if i.get("substitutes"))
        self.assertAlmostEqual(coffee["ly_qty"], 822.0)            # bought at MAGAZINE only, never counted twice
        self.assertAlmostEqual(coffee["cur_qty"], 778.0)

    def test_transfer_supplier_filter_and_search(self):
        r = self.report(location="OPA TIA", vendor=savings.TRANSFER)
        coffee = next(i for i in r["items"] if i.get("substitutes"))
        self.assertAlmostEqual(coffee["cur_qty"], 663.0)
        r = self.report(location="OPA TIA", q="kimbo")                # finds the whole group by a member's name
        self.assertTrue(any(i.get("substitutes") for i in r["items"]))

    def test_without_groups_items_stay_apart(self):
        r = savings.report(_Client(), "SALT", date(2026, 1, 1), date(2026, 12, 15), location="OPA TIA",
                           today=date(2026, 12, 15), settings={"savings": {"substitutes": ""}})
        st = {i["item"]: i["status"] for i in r["items"]}
        self.assertEqual(st, {"A142": "new", "A6731": "dropped"})

    def test_load_transfers_keeps_receipts_only(self):
        ile = [{"Item_No": "A142", "Posting_Date": "2026-04-03", "Document_Type": "Transfer Receipt",
                "Location_Code": "OPA TIA", "Quantity": 6, "Cost_Amount_Actual": 13500},
               {"Item_No": "A142", "Posting_Date": "2026-04-03", "Document_Type": "Transfer Shipment",
                "Location_Code": "IN-TRANSIT", "Quantity": 6, "Cost_Amount_Actual": 13500},
               {"Item_No": "A142", "Posting_Date": "2026-04-04", "Document_Type": "Direct Transfer",
                "Location_Code": "LIFT", "Quantity": 2, "Cost_Amount_Actual": 0, "Cost_Amount_Expected": 4500}]
        savings._load_transfers(_Client(ile), "SALT", "2026-04", date(2026, 4, 1), date(2026, 4, 30))
        got = savings._db().execute("SELECT location, item, cost, qty FROM xfers WHERE day LIKE '2026-04%' "
                                    "ORDER BY location").fetchall()
        self.assertEqual(got, [("LIFT", "A142", 4500.0, 2.0), ("OPA TIA", "A142", 13500.0, 6.0)])
        self.assertEqual(savings.missing_months("SALT", ["2026-04"], date(2026, 12, 15)), ["2026-04"])  # invoices not read

    def test_settings_keep_substitutes(self):
        with tempfile.TemporaryDirectory() as d, patch.object(store, "SETTINGS_FILE", Path(d) / "settings.json"), \
                patch.object(store, "AUDIT_FILE", Path(d) / "audit.json"):
            s = store.save_settings({"savings": {"substitutes": "Espresso coffee: A6731, A142"}})
            self.assertEqual(s["savings"]["substitutes"], "Espresso coffee: A6731, A142")
            self.assertEqual(savings.parse_substitutes(s["savings"]["substitutes"]),
                             [("Espresso coffee", ["A6731", "A142"])])


if __name__ == "__main__":
    unittest.main()
