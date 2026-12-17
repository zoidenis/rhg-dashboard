"""The weekly sales email is sent as final only when its sales were read in full (design standard v1, 18 Dec 2026):
a restaurant-day Simphony did not give holds the email (tried again later); the category split alone does not."""
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import brand_report
import sales_report


def report(errors):
    return {"errors": errors, "period": {"from": "2026-12-07", "to": "2026-12-13"}, "locations": [{}], "totals": {}}


class WeeklyWaits(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        p = mock.patch.object(sales_report, "STATE_FILE", Path(self.tmp.name) / "sales_report.json")
        p.start(); self.addCleanup(p.stop)
        self.r = sales_report.Reporter(None, None, None, None)
        self.sent = []
        for q in (mock.patch.object(self.r, "group_recipients", lambda: (["cfo@rhg.al"], [], [])),
                  mock.patch.object(self.r, "location_recipients", lambda: []),
                  mock.patch.object(self.r, "_send", lambda *a, **k: self.sent.append(a) or {"status": "sent"}),
                  mock.patch.object(sales_report, "render_all", lambda r: ("<p>", "text")),
                  mock.patch.object(sales_report, "subject_all", lambda r, test=False: "Sales week")):
            q.start(); self.addCleanup(q.stop)

    def run_with(self, errors):
        with mock.patch.object(sales_report, "build_all", lambda *a, **k: report(errors)):
            return self.r.run("W2026-12-07")

    def test_a_day_not_read_holds_the_email(self):
        res = self.run_with([brand_report.unread_message([("SALT-BLL", "2026-12-12")])])
        self.assertEqual(self.sent, [])
        self.assertEqual(res, [{"status": "failed"}])
        st = sales_report._read_state()
        self.assertEqual(st["runs"][-1]["status"], "waiting")
        self.assertNotIn("W2026-12-07", st.get("done", {}))         # tried again later
        self.assertEqual(st["tries"]["W2026-12-07"]["count"], 1)

    def test_categories_alone_do_not_hold_it(self):
        self.run_with(["Categories: not published"])
        self.assertEqual(len(self.sent), 1)

    def test_a_full_read_is_sent(self):
        self.run_with([])
        self.assertEqual(len(self.sent), 1)
        self.assertIn("W2026-12-07", sales_report._read_state()["done"])

    def test_unread_days_are_reported(self):
        out, failed = {}, []
        res = {("SALT-BLL", "2026-12-12"): (None, RuntimeError("timeout")), ("LIFT", "2026-12-12"): ({"rvcs": []}, None)}
        with mock.patch.object(brand_report.simphony, "info", lambda: {"configured": True}), \
                mock.patch.object(brand_report.simphony, "daily_totals", lambda *a: None), \
                mock.patch.object(brand_report.simphony, "flush_days", lambda: None), \
                mock.patch.object(brand_report.simphony, "day_figures", lambda rvcs: {"net": 0}):
            from datetime import date
            out = brand_report._simphony_days(["SALT-BLL", "LIFT"], [date(2026, 12, 12)], lambda r: None,
                                              lambda jobs, workers=6: res if len(jobs) == 2 else {r: (None, None) for r in jobs}, failed)
        self.assertEqual(failed, [("SALT-BLL", "2026-12-12")])
        self.assertIn("LIFT", out)
        self.assertIn("1 restaurant-day not read", brand_report.unread_message(failed))


if __name__ == "__main__":
    unittest.main()
