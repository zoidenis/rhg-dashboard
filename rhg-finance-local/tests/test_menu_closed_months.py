"""menueng.bc_map by month: a closed month of the POS import is read from BC once and kept in menu_items.db, the open days
are read again, and the map is the one a single read of the whole period gives."""
import random
import re
import sys
import tempfile
import threading
import time
import unittest
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import menueng

TODAY = date(2026, 12, 23)


class Day(date):
    @classmethod
    def today(cls):
        return cls(TODAY.year, TODAY.month, TODAY.day)


class Client:
    def __init__(self):
        rnd = random.Random(3)
        self.asked, self.fail, self.slow = [], None, 0
        self.rows = []
        d = date(2026, 2, 20)                              # nothing in January, as SALT
        while d <= TODAY:
            for _ in range(30):
                self.rows.append({"Menu_Item_Number": str(rnd.randint(1, 80)), "ItemNo": f"A{rnd.randint(1, 9)}",
                                  "TransactionDateArch": d.isoformat()})
            d += timedelta(days=1)

    def _url(self, company, page):
        return company

    def _get_all(self, url, params=None, page_size=None, on_page=None, **_k):
        a, b = re.findall(r"\d{4}-\d\d-\d\d", params["$filter"])
        self.asked.append((a, b))
        time.sleep(self.slow)
        if self.fail and a.startswith(self.fail):
            raise RuntimeError("BC did not answer")
        rows = [r for r in self.rows if a <= r["TransactionDateArch"] <= b] if url == "SALT" else []
        for i in range(0, len(rows), 500):
            on_page(rows[i:i + 500])
        return []

    def whole(self, a, b):
        """The map of one read of the whole period, as it was before the months."""
        m, last = {}, {}
        for r in self.rows:
            d = r["TransactionDateArch"]
            if a <= d <= b and d >= last.get(r["Menu_Item_Number"], ""):
                last[r["Menu_Item_Number"]], m[r["Menu_Item_Number"]] = d, r["ItemNo"]
        return m


class ClosedMonths(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.saved = {k: getattr(menueng, k) for k in ("MAP_FILE", "DB_PATH", "_conn", "_bcmap", "_parts", "_partlocks", "date")}
        menueng.MAP_FILE, menueng.DB_PATH = Path(self.dir.name) / "map.json", Path(self.dir.name) / "menu_items.db"
        menueng._conn, menueng.date = None, Day
        self.restart()
        self.c = Client()

    def restart(self):
        menueng._bcmap, menueng._parts, menueng._partlocks = {}, {}, {}

    def tearDown(self):
        if menueng._conn is not None:
            menueng._conn.close()
        for k, v in self.saved.items():
            setattr(menueng, k, v)
        self.dir.cleanup()

    def get(self, a, b, company="SALT"):
        menueng._bcmap = {}
        menueng.MAP_FILE.unlink(missing_ok=True)           # only what this read gives
        return menueng.bc_map(self.c, company, a, b)

    def test_same_map_as_one_read(self):
        for a, b in (("2026-01-01", "2026-12-22"), ("2026-03-01", "2026-03-31"), ("2026-03-10", "2026-06-05"),
                     ("2026-12-01", "2026-12-22"), ("2026-05-04", "2026-05-04"), ("2025-12-15", "2026-03-02")):
            for _ in range(2):                             # read from BC, then from the file
                self.assertEqual(self.get(a, b), self.c.whole(a, b), (a, b))

    def test_closed_months_once_in_their_life(self):
        self.get("2026-01-01", "2026-12-22")
        self.assertEqual(len(self.c.asked), 12)
        self.c.asked.clear()
        self.restart()                                     # a deploy: the memory is gone, the file stays
        self.get("2026-01-01", "2026-12-22")
        self.assertEqual(self.c.asked, [("2026-12-01", "2026-12-22")])
        self.c.asked.clear()
        self.get("2026-01-01", "2026-09-30")               # another period of the same months
        self.assertEqual(self.c.asked, [])
        self.get("2026-01-01", "2026-12-22", "TBM")        # another company has its own
        self.assertEqual(len(self.c.asked), 12)

    def test_a_month_closes_15_days_after_its_end(self):
        for today, kept in ((date(2026, 12, 15), 0), (date(2026, 12, 16), 1)):
            menueng._part(self.c, "SALT", "2026-11-01", "2026-11-30", True, today=today)
            n = menueng._db().execute("SELECT COUNT(*) FROM bcmonths").fetchone()[0]
            self.assertEqual(n, kept, today)

    def test_part_of_a_month_is_never_kept_as_the_month(self):
        self.get("2026-03-01", "2026-03-10")
        self.assertEqual(menueng._db().execute("SELECT COUNT(*) FROM bcmonths").fetchone()[0], 0)
        self.assertEqual(self.get("2026-03-01", "2026-03-31"), self.c.whole("2026-03-01", "2026-03-31"))

    def test_an_empty_month_is_asked_again_after_a_day(self):
        self.get("2026-01-01", "2026-01-31")
        self.get("2026-01-01", "2026-01-31")
        self.assertEqual(len(self.c.asked), 1)
        menueng._db().execute("UPDATE bcmonths SET at=at-90000")
        self.get("2026-01-01", "2026-01-31")
        self.assertEqual(len(self.c.asked), 2)

    def test_a_failed_month_keeps_the_ones_before_it(self):
        self.c.fail = "2026-06"
        with self.assertRaises(RuntimeError):
            self.get("2026-01-01", "2026-12-22")
        self.assertIsNone(menueng._held_month("SALT", "2026-06"))
        self.c.fail = None
        self.c.asked.clear()
        self.assertEqual(self.get("2026-01-01", "2026-12-22"), self.c.whole("2026-01-01", "2026-12-22"))
        self.assertEqual(self.c.asked[0][0], "2026-06-01")

    def test_two_screens_at_once_read_each_month_once(self):
        self.c.slow = 0.02
        out = []
        ts = [threading.Thread(target=lambda: out.append(menueng.bc_map(self.c, "SALT", "2026-01-01", "2026-12-22"))) for _ in range(3)]
        for t in ts:
            t.start()
        for t in ts:
            t.join()
        self.assertEqual(len(self.c.asked), 12)
        self.assertTrue(len(out) == 3 and all(m == self.c.whole("2026-01-01", "2026-12-22") for m in out))

    def test_what_was_added_during_the_read_stays(self):
        real = self.c._get_all

        def during(*a, **k):
            menueng.remember_map("SALT", {"999": "NEW"})
            return real(*a, **k)
        self.c._get_all = during
        self.assertEqual(menueng.bc_map(self.c, "SALT", "2026-12-01", "2026-12-22")["999"], "NEW")


if __name__ == "__main__":
    unittest.main()
