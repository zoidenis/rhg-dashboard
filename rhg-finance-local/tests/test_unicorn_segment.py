"""Unicorn's sales_by_segment: one restaurant by revenue centre, order type, day part, hour or menu group."""
import unittest
from unittest.mock import patch

import locintel
import simphony
import unicorn_tools

REG = [{"ref": "3001", "name": "Vesper", "company": "SALT", "dept": "VESPER", "bc": "VESPER"}]


def run_now(jobs, workers=6):
    out = {}
    for k, fn in jobs.items():
        try:
            out[k] = (fn(), None)
        except Exception as exc:                                   # noqa: BLE001
            out[k] = (None, exc)
    return out


def q(ref, day, latest=None):
    if day.startswith("2025"):                                      # last year: lunch weaker
        return {"1|1|Tapas Lunch|13": [60_000.0, 0.0, 10, 20], "2|1|La Ora|19": [240_000.0, 5_000.0, 30, 60]}
    return {"1|1|Tapas Lunch|13": [120_000.0, 0.0, 20, 40], "1|2|Tapas Lunch|14": [30_000.0, 0.0, 5, 5],
            "2|1|La Ora|19": [240_000.0, 10_000.0, 30, 60]}


def totals(ref, day, latest=None):                                  # 20% VAT on the price: ex = net / 1.2
    return {"rvcs": [{"rvcNum": 1, "netSlsTtl": 1200.0, "taxCollTtl": 200.0},
                     {"rvcNum": 2, "netSlsTtl": 1200.0, "taxCollTtl": 200.0}]}


def cats(ref, day, latest=None):
    return {"FOOD|Tapas": [50_000.0, 40], "BEVERAGE|Cocktails": [80_000.0, 60]}


class Segments(unittest.TestCase):
    def setUp(self):
        for obj, name, val in ((locintel, "registry", lambda settings=None: REG), (simphony, "order_type_hours", q),
                               (simphony, "daily_totals", totals), (simphony, "category_totals", cats),
                               (simphony, "flush_days", lambda: None),
                               (simphony, "rvc_dims", lambda ref: {1: "Restaurant", 2: "Bar"}),
                               (simphony, "order_type_dims", lambda ref: {1: "Dine in", 2: "Take away"})):
            p = patch.object(obj, name, val)
            p.start()
            self.addCleanup(p.stop)
        self.ctx = {"latest_fn": lambda ref: "2026-12-22", "parallel_fn": run_now, "currency_of": lambda c: "ALL"}

    def call(self, **args):
        return unicorn_tools.t_sales_by_segment(self.ctx, dict(restaurant="Vesper", date_from="2026-12-22",
                                                               date_to="2026-12-22", **args), lambda s: None)

    def test_day_part_against_last_year(self):
        r = self.call(by=["day_part"])
        seg = {x["segment"]["day_part"]: x for x in r["segments"]}
        self.assertEqual(seg["Tapas Lunch"]["net_sales_with_vat"], 150_000)
        self.assertEqual(seg["Tapas Lunch"]["net_sales_ex_vat"], 125_000)       # VAT out by the revenue centre's share
        self.assertEqual(seg["Tapas Lunch"]["comparison"]["net_sales_ex_vat"], 50_000)
        self.assertEqual(seg["Tapas Lunch"]["vs_comparison_pct"], 150.0)
        self.assertEqual(seg["La Ora"]["vs_comparison_pct"], 0.0)
        self.assertEqual(r["comparison"]["from"], "2025-12-23")
        self.assertAlmostEqual(sum(x["share_of_restaurant_pct"] for x in r["segments"]), 100.0, places=0)

    def test_names_and_two_dimensions(self):
        r = self.call(by=["revenue_center", "order_type"], compare="none")
        keys = {(x["segment"]["revenue_center"], x["segment"]["order_type"]) for x in r["segments"]}
        self.assertEqual(keys, {("Restaurant", "Dine in"), ("Restaurant", "Take away"), ("Bar", "Dine in")})
        self.assertIsNone(r["comparison"])
        r = self.call(by=["hour"], compare="none")
        self.assertIn("13:00", {x["segment"]["hour"] for x in r["segments"]})

    def test_menu_groups_and_refusals(self):
        r = self.call(by="major_group")
        self.assertEqual(r["segments"][0]["segment"]["major_group"], "BEVERAGE")
        self.assertEqual(r["segments"][0]["sales_ex_vat_before_discounts"], 80_000)
        with self.assertRaises(ValueError):
            self.call(by=["major_group", "hour"])
        with self.assertRaises(ValueError):
            self.call(by=["menu"])
        out = unicorn_tools.call(self.ctx, "sales_by_segment", {"restaurant": "Nowhere", "date_from": "2026-12-01"})
        self.assertFalse(out["available"])


if __name__ == "__main__":
    unittest.main()
