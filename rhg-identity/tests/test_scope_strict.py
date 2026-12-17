"""A stored access that cannot be read gives nothing, not everything; a report session stays within the person's
access of now (audit R02, 17 Dec 2026)."""
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
os.environ.setdefault("SERVICE_TOKEN", "test")
import config  # noqa: E402

config.DB_PATH = Path(tempfile.mkdtemp()) / "identity.db"
import store  # noqa: E402
import auth  # noqa: E402

store.connect()


class StrictScope(unittest.TestCase):
    def test_never_set_means_everything(self):
        self.assertEqual(auth.scope_of({"scope": None, "username": "a"}), auth.ALL_SCOPE)

    def test_unreadable_account_access_gives_nothing(self):
        for raw in ("{not json", '"text"', '{"companies": []}', '{"companies": ["SALT"], "locations": {"SALT": []}}'):
            with self.subTest(raw=raw):
                self.assertEqual(auth.scope_of({"scope": raw, "username": "a"}), auth.NO_SCOPE)

    def test_unreadable_role_access_gives_nothing(self):
        with mock.patch.object(store, "role_scope", return_value="[1,2"):
            self.assertEqual(auth.role_scope("Chef"), auth.NO_SCOPE)

    def test_nothing_wins_over_an_account_access(self):
        row = {"scope": '{"companies": ["SALT"], "locations": {"SALT": ["SALT"]}}', "username": "a", "role": "Chef"}
        with mock.patch.object(store, "role_scope", return_value="{broken"):
            self.assertEqual(auth.effective_scope(row)["companies"], [])

    def test_report_cut_stays_within_access_of_now(self):
        now = {"companies": ["SALT"], "locations": {"SALT": ["VESPER"]}}
        saved = '{"companies": ["SALT"], "locations": {"SALT": ["SALT", "VESPER"]}}'
        got = auth.intersect(now, auth._stored_scope(saved, "t"))
        self.assertEqual(got["locations"]["SALT"], ["VESPER"])
        gone = auth.intersect({"companies": ["SALT"], "locations": {"SALT": ["LIFT"]}}, auth._stored_scope(
            '{"companies": ["SALT"], "locations": {"SALT": ["SALT"]}}', "t"))
        self.assertEqual(gone["locations"]["SALT"], [])


if __name__ == "__main__":
    unittest.main()
