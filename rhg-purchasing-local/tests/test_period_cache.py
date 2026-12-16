"""bc_client.PeriodCache: periods read at the same time never see a half-made entry (16 Dec 2026)."""
import threading
import unittest
from unittest.mock import patch

import bc_client


class _Client:
    def __init__(self):
        self.cache = None

    def fetch(self, kind, company, a, b, after=None):
        # another period trims the store while this one is still being read
        self.cache._trim(keep=0)
        return [] if after else [{"Entry_No": 1}]


class PeriodCacheTest(unittest.TestCase):
    def test_trim_skips_nothing_and_never_fails_on_an_entry_being_made(self):
        c = bc_client.PeriodCache(None)
        c.store = {("v", "SALT", "a", "b"): {"rows": []}, ("v", "SALT", "c", "d"): {"rows": [], "checked_at": 5}}
        c._trim(keep=1)
        self.assertEqual(list(c.store), [("v", "SALT", "c", "d")])

    def test_entry_enters_the_store_complete(self):
        cl = _Client()
        c = bc_client.PeriodCache(cl)
        cl.cache = c
        seen = []
        real_max = max

        def spy(*a, **k):                         # while max_entry is worked out, the entry is not in the store yet
            seen.append(len(c.store))
            return real_max(*a, **k)
        with patch.object(bc_client.localdb, "rows", return_value=[{"Entry_No": 3}]), \
                patch.object(bc_client.localdb, "period_loaded", return_value={"loaded_at": 1}), \
                patch.object(bc_client.localdb, "mark_period"), patch.object(bc_client.localdb, "store"), \
                patch("builtins.max", spy):
            item = c.get("SALT", "2026-01-01", "2026-01-31", 60)
        self.assertEqual(seen[0], 0)
        self.assertIn("checked_at", item)

    def test_parallel_periods(self):
        cl = _Client()
        c = bc_client.PeriodCache(cl)
        cl.cache = c
        errors = []

        def run(i):
            try:
                c.get("SALT", f"2026-{i:02d}-01", f"2026-{i:02d}-28", 60)
            except Exception as exc:              # noqa: BLE001
                errors.append(exc)
        with patch.object(bc_client.localdb, "rows", return_value=[]), \
                patch.object(bc_client.localdb, "period_loaded", return_value=None), \
                patch.object(bc_client.localdb, "store"), patch.object(bc_client.localdb, "mark_period"):
            ts = [threading.Thread(target=run, args=(i,)) for i in range(1, 13)]
            [t.start() for t in ts]
            [t.join() for t in ts]
        self.assertEqual(errors, [])


if __name__ == "__main__":
    unittest.main()
