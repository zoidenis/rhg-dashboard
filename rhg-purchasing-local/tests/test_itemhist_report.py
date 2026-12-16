"""Item history (itemhist.report): summed item by item from the savings file, kept for the next filter."""
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch

import itemhist
import savings


class _Client:
    def item_catalog(self, company):
        return {"A1": {"desc": "Salmon", "uom": "KG"}, "A2": {"desc": "Butter", "uom": "KG"}}


ROWS = [  # company, day, location, dept, vendor, item, cost, qty, lines
    ("SALT", "2026-02-03", "SALT", "SALT", "V1", "A1", 1000.0, 1.0, 1),
    ("SALT", "2026-03-03", "LIFT", "LIFT", "V2", "A1", 2400.0, 2.0, 1),
    ("SALT", "2026-03-04", "SALT", "CENTRAL", "V1", "A2", 500.0, 1.0, 1),
    ("SALT", "2025-02-03", "SALT", "", "V1", "A1", 900.0, 1.0, 1),
    ("TBM", "2026-02-03", "SALT", "", "V1", "A1", 99.0, 1.0, 1),
]


class ItemHistoryReport(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        p = patch.object(savings, "DB_PATH", Path(self.tmp.name) / "s.db")
        p.start()
        self.addCleanup(p.stop)
        savings._conn = None
        self.addCleanup(lambda: (savings._conn and savings._conn.close(), setattr(savings, "_conn", None)))
        db = savings._db()
        db.executemany("INSERT INTO buys VALUES (?,?,?,?,?,?,?,?,?)", ROWS)
        db.execute("INSERT INTO loaded VALUES ('SALT','2026-03','2026-03-31',1)")
        db.commit()
        itemhist._held.clear()
        for name, val in (("item_attributes", lambda c, co, subs=None: {"A1": ("FISH", "Food"), "A2": ("DAIRY", "Food")}),
                          ("names", lambda co, kind: {"A1": "Salmon"} if kind == "item" else {"V1": "Fish Co"})):
            q = patch.object(savings, name, val)
            q.start()
            self.addCleanup(q.stop)

    def run_report(self, **kw):
        filters = kw.pop("filters", {})
        return itemhist.report(_Client(), "SALT", date(2026, 1, 1), date(2026, 12, 16), date(2025, 1, 1),
                               date(2025, 12, 16), filters=filters, **kw)

    def test_items_their_prices_and_comparison(self):
        r = self.run_report()
        a1 = next(x for x in r["rows"] if x["item"] == "A1")
        self.assertEqual((a1["cost"], a1["qty"], a1["avg"], a1["min"], a1["max"]), (3400.0, 3.0, 1133.3333, 1000.0, 1200.0))
        self.assertEqual((a1["suppliers"], a1["locations"], a1["prev_avg"]), (2, 2, 900.0))
        self.assertEqual(r["kpis"]["items"], 2)
        self.assertEqual(r["kpis"]["suppliers"], 2)
        self.assertEqual(r["kpis"]["spend"], 3900.0)          # TBM's rows stay out

    def test_location_vendor_and_search_filters(self):
        self.assertEqual([x["cost"] for x in self.run_report(location="LIFT")["rows"]], [2400.0])
        self.assertEqual([x["item"] for x in self.run_report(only={"SALT"})["rows"]], ["A1", "A2"])
        self.assertEqual(self.run_report(location="LIFT", only={"SALT"})["rows"], [])
        self.assertEqual([x["cost"] for x in self.run_report(filters={"vendor": "V1"})["rows"]], [1000.0, 500.0])
        self.assertEqual([x["item"] for x in self.run_report(filters={"q": "salm"})["rows"]], ["A1"])
        self.assertEqual([x["item"] for x in self.run_report(filters={"category": "DAIRY"})["rows"]], ["A2"])

    def test_department_filter_and_its_options(self):
        r = self.run_report(filters={"dept": "CENTRAL"})
        self.assertEqual([x["item"] for x in r["rows"]], ["A2"])
        self.assertEqual(r["options"]["depts"], ["CENTRAL", "LIFT", "SALT"])
        self.assertEqual(self.run_report(only={"SALT"})["options"]["depts"], ["CENTRAL", "SALT"])
        d = self.run_report(filters={"dept": "LIFT", "item": "A1"})["detail"]
        self.assertEqual(d["purchases_count"], 1)

    def test_filters_use_what_is_kept_until_a_month_is_read_again(self):
        self.run_report()
        with patch.object(savings, "daily_by_item", side_effect=AssertionError("read again")):
            self.assertEqual(self.run_report(filters={"q": "salm"})["count"], 1)
        db = savings._db()
        db.execute("INSERT OR REPLACE INTO loaded VALUES ('SALT','2026-03','2026-03-31',2)")
        db.commit()
        with patch.object(savings, "daily_by_item", return_value=iter([])) as again:
            self.assertEqual(self.run_report()["count"], 0)
            self.assertTrue(again.called)

    def test_one_item_detail(self):
        d = self.run_report(filters={"item": "A1"})["detail"]
        self.assertEqual(d["purchases_count"], 2)
        self.assertEqual(d["prev"]["avg"], 900.0)
        self.assertEqual(d["row"]["item"], "A1")


if __name__ == "__main__":
    unittest.main()
