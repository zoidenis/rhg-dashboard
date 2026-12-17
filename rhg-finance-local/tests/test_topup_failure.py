"""A period held on disk whose top-up from BC fails is served but not marked as read now (audit R06, 17 Dec 2026)."""
import unittest
from unittest import mock

import bc_client


class TopUpFailure(unittest.TestCase):
    def test_failed_top_up_is_not_marked_and_is_asked_again(self):
        c = bc_client.BCClient.__new__(bc_client.BCClient)
        c._cache, c._lock = {}, __import__("threading").Lock()
        calls = []

        def producer(after):
            calls.append(after)
            raise bc_client.BCError("timeout")
        with mock.patch.object(bc_client.localdb, "rows", return_value=[{"Entry_No": 5}]), \
                mock.patch.object(bc_client.localdb, "period_loaded", return_value={"loaded_at": 1}), \
                mock.patch.object(bc_client.localdb, "mark_period") as mark, \
                mock.patch.object(bc_client.localdb, "store"):
            got = c._cached_immutable("bank", "SALT", "2026-01-01", "2026-01-31", producer)
            self.assertEqual(got, [{"Entry_No": 5}])
            mark.assert_not_called()
            with mock.patch.object(bc_client.time, "time", return_value=bc_client.time.time() + 70):
                c._cached_immutable("bank", "SALT", "2026-01-01", "2026-01-31", producer)
        self.assertEqual(calls, [5, 5])


if __name__ == "__main__":
    unittest.main()
