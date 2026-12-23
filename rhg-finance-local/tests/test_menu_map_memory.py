"""menueng.bc_map: the BC item of each menu item is the one last posted, and the import passes by a page at a time instead
of being held whole (22 Dec 2026: two year-to-date reads took the tower past its memory)."""
import sys
import tempfile
import tracemalloc
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import menueng

PAGES, SIZE = 40, 5000


class Client:
    """As bc_client._get_all: the pages handed to on_page, or all of them returned."""

    def _url(self, company, page):
        return f"{company}/{page}"

    def _get_all(self, url, params=None, page_size=None, on_page=None, **_k):
        rows = []
        for p in range(PAGES):
            page = [{"@odata.etag": f'W/"{p:06d}{i:06d}{"x" * 60}"', "Menu_Item_Number": str(1000 + i % 700),
                     "ItemNo": f"SH{i % 700:05d}-{(p * 7) % 28}", "TransactionDateArch": f"2026-03-{1 + (p * 7) % 28:02d}"}
                    for i in range(SIZE)]
            (on_page or rows.extend)(page)
        return rows


class BcMap(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.saved = (menueng.MAP_FILE, dict(menueng._bcmap), menueng.DB_PATH, menueng._conn)
        menueng.MAP_FILE = Path(self.dir.name) / "map.json"
        menueng.DB_PATH, menueng._conn = Path(self.dir.name) / "menu_items.db", None
        menueng._bcmap.clear()

    def tearDown(self):
        if menueng._conn is not None:
            menueng._conn.close()
        menueng.MAP_FILE, menueng.DB_PATH, menueng._conn = self.saved[0], self.saved[2], self.saved[3]
        menueng._bcmap.clear()
        menueng._bcmap.update(self.saved[1])
        self.dir.cleanup()

    def test_last_posted_item_and_what_was_held(self):
        menueng.MAP_FILE.write_text('{"SALT": {"1000": "OLD", "9": "KEPT"}}')
        m = menueng.bc_map(Client(), "SALT", "2026-03-01", "2026-03-31")
        want, last = {"1000": "OLD", "9": "KEPT"}, {}
        for r in Client()._get_all(""):                     # the rows held whole, as it was before
            if r["TransactionDateArch"] >= last.get(r["Menu_Item_Number"], ""):
                last[r["Menu_Item_Number"]] = r["TransactionDateArch"]
                want[r["Menu_Item_Number"]] = r["ItemNo"]
        self.assertEqual(m, want)
        self.assertEqual(len(m), 701)

    def test_never_held_whole(self):
        tracemalloc.start()
        try:
            menueng.bc_map(Client(), "SALT", "2026-03-01", "2026-03-31")
            peak = tracemalloc.get_traced_memory()[1]
        finally:
            tracemalloc.stop()
        self.assertLess(peak, 12e6)                         # two pages; the 200,000 rows held whole take some 90 MB


if __name__ == "__main__":
    unittest.main()
