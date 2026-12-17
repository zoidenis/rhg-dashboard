"""Sales from Simphony: each restaurant is compared on its own days (audit R10, 17 Dec 2026)."""
import unittest
from datetime import date
from unittest import mock

import locintel
import server
import simphony

# A closes Tuesday 15, B Monday 14; the week is Mon 14 – Wed 16 against Mon 7 – Wed 9
CUR = ("2026-12-14", "2026-12-15", "2026-12-16")
LATEST = {"A": "2026-12-15", "B": "2026-12-14", "C": "2026-12-15"}


def day(net):
    return {"rvcs": [{"netSlsTtl": net, "chkCnt": 1, "gstCnt": 1}]}


class SalesDays(unittest.TestCase):
    def run_screen(self, fail=()):
        def totals(ref, d, last):
            if (ref, d) in fail or ref == "C":
                raise simphony.SimphonyError("timeout")
            return day(100 if d in CUR else 10)
        patches = [
            mock.patch.object(simphony, "info", lambda: {"configured": True}),
            mock.patch.object(simphony, "locations", lambda: [{"locRef": r, "name": r, "currency": "ALL"} for r in "ABC"]),
            mock.patch.object(locintel, "in_use", lambda l: True),
            mock.patch.object(locintel, "registry", lambda: []),
            mock.patch.object(locintel, "thresholds", lambda: {}),
            mock.patch.object(simphony, "loc_map", lambda: {}),
            mock.patch.object(simphony, "daily_totals", totals),
            mock.patch.object(simphony, "flush_days", lambda: None),
            mock.patch.object(server, "_latest", lambda r: LATEST[r]),
            mock.patch.object(server, "periods", lambda a, m: (date(2026, 12, 14), date(2026, 12, 16), date(2026, 12, 7),
                                                                date(2026, 12, 9), None, None, True, "week", "")),
        ]
        for p in patches:
            p.start()
        try:
            return {r["locRef"]: r for r in server.sales_screen("2026-12-14", "week")["locations"]}
        finally:
            for p in patches:
                p.stop()

    def test_each_restaurant_on_its_own_closed_days(self):
        rows = self.run_screen()
        self.assertEqual((rows["A"]["cur"]["net"], rows["A"]["prev"]["net"], rows["A"]["days_compared"]), (200, 20, 2))
        self.assertEqual((rows["B"]["cur"]["net"], rows["B"]["prev"]["net"], rows["B"]["days_compared"]), (100, 10, 1))
        self.assertEqual(rows["B"]["change_pct"], rows["A"]["change_pct"])

    def test_a_day_not_read_drops_its_pair_and_is_never_zero(self):
        rows = self.run_screen(fail={("A", "2026-12-08")})
        self.assertEqual((rows["A"]["cur"]["net"], rows["A"]["prev"]["net"], rows["A"]["days_compared"]), (100, 10, 1))
        self.assertEqual(rows["A"]["days_missing"], 1)

    def test_a_restaurant_not_read_at_all_stays_listed(self):
        rows = self.run_screen()
        self.assertTrue(rows["C"]["unavailable"])
        self.assertEqual(rows["C"]["days_compared"], 0)


if __name__ == "__main__":
    unittest.main()
