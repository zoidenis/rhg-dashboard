"""localdb.iter_rows: the same entries, in the same order, as one read of the period, whatever the batch, without walking
the ledger outside the period."""
import random
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import localdb


class IterRows(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.saved = (localdb.DB_PATH, localdb._conn)
        localdb.DB_PATH, localdb._conn = Path(self.dir.name) / "data" / "cache.db", None
        rnd = random.Random(7)
        rows = []
        for n in range(1, 3001):                       # months one after the other, some entries posted back in time
            month = min(12, 1 + (n - 1) // 250)
            if rnd.random() < 0.02:
                month = rnd.randint(1, month)
            rows.append({"Entry_No": n * 3, "Posting_Date": f"2026-{month:02d}-{rnd.randint(1, 28):02d}", "Quantity": n})
        localdb.store("ile", "SALT", rows)
        localdb.store("ile", "TBM", [{"Entry_No": 5000, "Posting_Date": "2026-06-10", "Quantity": 1}])

    def tearDown(self):
        localdb._conn.close()
        localdb.DB_PATH, localdb._conn = self.saved
        self.dir.cleanup()

    def test_same_as_one_read(self):
        for a, b in (("2026-06-01", "2026-06-30"), ("2026-01-01", "2026-01-31"), ("2026-12-01", "2026-12-31"),
                     ("2026-03-15", "2026-09-02"), ("0000-00-00", "9999-99-99")):
            whole = localdb.rows("ile", "SALT", a, b)
            self.assertTrue(whole)
            for batch in (1, 7, len(whole), len(whole) + 1, 20000):
                self.assertEqual(list(localdb.iter_rows("ile", "SALT", a, b, batch=batch)), whole, (a, b, batch))

    def test_nothing_held(self):
        self.assertEqual(list(localdb.iter_rows("ile", "SALT", "2020-01-01", "2020-12-31")), [])
        self.assertEqual(list(localdb.iter_rows("bank", "SALT", "2026-01-01", "2026-12-31")), [])

    def test_entry_number_zero_or_below(self):
        localdb.store("gl", "SALT", [{"Entry_No": n, "Posting_Date": "2026-01-01"} for n in (-5, 0, 4)])
        self.assertEqual([r["Entry_No"] for r in localdb.iter_rows("gl", "SALT", "2026-01-01", "2026-01-01", batch=2)], [-5, 0, 4])


if __name__ == "__main__":
    unittest.main()
