"""Unicorn's brief names the base of every comparison (Geri, 20 Dec 2026: "MTD −22%" - less than which period?)."""
import unittest
from datetime import date

import unicorn


class ComparisonBases(unittest.TestCase):
    def test_the_dates_of_the_facts(self):
        # the Finance tower's facts: the same weekday 7 and 364 days earlier; the month to date a year earlier
        c = unicorn.comparison_dates(date(2026, 12, 19))
        self.assertEqual(c, {"day_txt": "e shtunë, 19.12.2026", "lw_txt": "e shtunë, 12.12.2026",
                             "ly_txt": "e shtunë, 20.12.2025", "mtd_txt": "01.12–19.12.2026",
                             "mtd_ly_txt": "01.12–19.12.2025"})
        # 29 February: a year earlier is 365 days earlier, as the facts compute it
        self.assertEqual(unicorn.comparison_dates(date(2028, 2, 29))["mtd_ly_txt"], "01.02–01.03.2027")

    def test_the_brief_and_the_house_style_ask_for_them(self):
        ask = unicorn.BRIEF_ASK.format(day="2026-12-19", weekday="Saturday", language="Albanian", prev_day="none",
                                       previous="-", **unicorn.comparison_dates(date(2026, 12, 19)))
        self.assertIn("e shtunë, 20.12.2025", ask)
        self.assertIn("01.12–19.12.2025", ask)
        note = unicorn.deployment_note()
        self.assertIn("Never write a bare percentage", note)
        self.assertIn("professional financial Albanian", note)


if __name__ == "__main__":
    unittest.main()
