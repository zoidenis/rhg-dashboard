"""Marketing & Sales → Live target: the month's approved budget over its days by last year's weekdays, the day's sales."""
import unittest
from datetime import date
from unittest.mock import patch

import budgetbuild
import kpilib
import livetarget
import locintel
import simphony

REG = [{"ref": "1001", "name": "OPA Bllok", "brand": "OPA", "company": "SALT", "dept": "OPA BLLOK", "bc": "", "inactive": False,
        "ownership": "RHG"},
       {"ref": "1002", "name": "OPA Bllok delivery", "brand": "OPA", "company": "SALT", "dept": "OPA BLLOK", "bc": "",
        "inactive": False, "ownership": "RHG"},
       {"ref": "2001", "name": "Sogni", "brand": "SOGNI", "company": "SALT", "dept": "SOGNI", "bc": "", "inactive": False,
        "ownership": "RHG"},
       {"ref": "9001", "name": "Franchise", "brand": "X", "company": "SALT", "dept": "FR", "bc": "", "inactive": False,
        "ownership": "Franchise"}]
APPROVED = {"status": "Approved", "name": "BUDGET2027", "approved_by": "geri", "approved_at": "2026-12-20T10:00:00",
            "entries": [{"a": "705", "d": "OPA BLLOK", "m": 1, "v": -2_000_000}, {"a": "707", "d": "OPA BLLOK", "m": 1, "v": -1_100_000},
                        {"a": "601", "d": "OPA BLLOK", "m": 1, "v": 900_000}, {"a": "705", "d": "SOGNI", "m": 1, "v": -310_000},
                        {"a": "705", "d": "OPA BLLOK", "m": 2, "v": -5}]}


def run_now(jobs, workers=6):
    out = {}
    for k, fn in jobs.items():
        try:
            out[k] = (fn(), None)
        except Exception as exc:                                   # noqa: BLE001
            out[k] = (None, exc)
    return out


class LiveTarget(unittest.TestCase):
    def setUp(self):
        livetarget._patterns.clear()
        livetarget._held.clear()
        for obj, name, val in ((budgetbuild, "approved_entries", lambda c, y: APPROVED if y == 2027 else None),
                               (kpilib, "mapping", lambda c: None),
                               (locintel, "registry", lambda settings=None: REG),
                               (simphony, "flush_days", lambda: None),
                               (simphony, "daily_totals", self.totals)):
            p = patch.object(obj, name, val)
            p.start()
            self.addCleanup(p.stop)

    @staticmethod
    def totals(ref, day, latest=None):
        d = date.fromisoformat(day)
        if ref == "2001" and d.year == 2026:
            return {"rvcs": []}                                     # new restaurant: no sales last year
        if d.year == 2026:                                          # Saturdays twice the other days
            net = 200_000 if d.weekday() == 5 else 100_000
        else:
            net = 60_000 if ref == "1001" else 15_000
        return {"rvcs": [{"netSlsTtl": net, "chkCnt": 10}]}

    def test_month_budget_sales_accounts_only(self):
        b, facts = livetarget.month_budget("SALT", 2027, 1)
        self.assertEqual(b, {"OPA BLLOK": 3_100_000.0, "SOGNI": 310_000.0})
        self.assertEqual(facts["name"], "BUDGET2027")
        self.assertEqual(livetarget.month_budget("SALT", 2026, 1), ({}, None))

    def test_days_follow_weekdays_and_sum_to_the_month(self):
        t, how = livetarget.day_targets(3_100_000, 2027, 1, {0: 100, 1: 100, 2: 100, 3: 100, 4: 100, 5: 200, 6: 100})
        self.assertEqual(how, "pattern")
        self.assertAlmostEqual(sum(t), 3_100_000, places=2)
        self.assertAlmostEqual(t[1] / t[0], 2.0)                    # 2 Jan 2027 is a Saturday, 1 Jan a Friday
        t, how = livetarget.day_targets(310_000, 2027, 1, {})
        self.assertEqual((how, round(t[0])), ("even", 10_000))

    def test_build_and_cut(self):
        r = livetarget.build("SALT", date(2027, 1, 2), lambda ref: "2027-01-02", run_now, today=date(2027, 1, 2))
        by = {u["key"]: u for u in r["units"]}
        self.assertEqual(set(by), {"OPA BLLOK", "SOGNI"})           # the franchise is left out
        opa = by["OPA BLLOK"]
        self.assertEqual(opa["sales"], 75_000)                      # both references of the department
        self.assertEqual(opa["split"], "pattern")
        self.assertEqual(opa["state"], "live")
        self.assertEqual(opa["mtd_sales"], 150_000)
        self.assertGreater(opa["target"], opa["mtd_target"] - opa["target"])   # Saturday above Friday
        self.assertEqual(by["SOGNI"]["split"], "even")
        self.assertEqual(by["SOGNI"]["target"], 10_000)
        self.assertEqual(by["SOGNI"]["pct"], 150.0)
        mine = livetarget.cut(r, {"2001"})
        self.assertEqual([u["key"] for u in mine["units"]], ["SOGNI"])
        self.assertTrue(mine["limited"])

    def test_no_budget_and_day_not_started(self):
        r = livetarget.build("SALT", date(2026, 12, 22), lambda ref: "2026-12-21", run_now, today=date(2026, 12, 22))
        self.assertFalse(r["budget"]["available"])
        u = r["units"][0]
        self.assertIsNone(u["target"])
        self.assertEqual(u["state"], "waiting")
        self.assertEqual(u["sales"], 0)


if __name__ == "__main__":
    unittest.main()
