"""One long read at a time (audit R05, 17 Dec 2026): a second year-to-date build waits for the first; a short
period never waits; too many waiting are told to ask again."""
import threading
import time
import unittest
from datetime import date
from unittest import mock

import server

LONG = (date(2026, 1, 1), date(2026, 12, 17), date(2025, 1, 1), date(2025, 12, 17), True, "ytd")
SHORT = (date(2026, 12, 14), date(2026, 12, 17), date(2026, 12, 7), date(2026, 12, 10), True, "week")


class HeavyRead(unittest.TestCase):
    def setUp(self):
        p = mock.patch.object(server, "_period", lambda w, m="week": LONG if m == "ytd" else SHORT)
        p.start()
        self.addCleanup(p.stop)

    def test_long_reads_take_turns_short_ones_never_wait(self):
        long_inside, most, beside = [0], [0], []

        def build(mode):
            with server.heavy_read(None, mode):
                if mode == "ytd":
                    long_inside[0] += 1
                    most[0] = max(most[0], long_inside[0])
                    time.sleep(0.1)
                    long_inside[0] -= 1
                else:
                    beside.append(long_inside[0])
        ts = [threading.Thread(target=build, args=("ytd",)) for _ in range(3)]
        [t.start() for t in ts]
        time.sleep(0.03)
        build("week")                              # runs at once, while a long one is being built
        [t.join() for t in ts]
        self.assertEqual(most[0], 1)
        self.assertEqual(beside, [1])

    def test_same_thread_may_enter_again(self):
        with server.heavy_read(None, "ytd"):
            with server.heavy_read(None, "ytd"):
                pass

    def test_too_many_waiting(self):
        with mock.patch.object(server, "_heavy_waiting", [server.MAX_HEAVY_WAITING]):
            with self.assertRaises(server.BCError):
                with server.heavy_read(None, "ytd"):
                    pass
            with server.heavy_read(None, "week"):     # a short period is never refused
                pass

if __name__ == "__main__":
    unittest.main()
