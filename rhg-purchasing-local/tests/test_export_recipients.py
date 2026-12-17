"""Export → Send by email goes to Pulse accounts only, each within its own access (audit R08, 17 Dec 2026)."""
import json
import unittest
from unittest import mock

import access
import auth
import server

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
ALL = {"companies": "*", "locations": {}}
SALT_ONLY = {"companies": ["SALT"], "locations": {"SALT": ["SALT"]}}
SENDER = {"username": "geri", "name": "Geri", "email": "geri@rhg.al", "permissions": ["purchasing.view", "purchasing.export"],
          "scope": ALL}
ACCOUNTS = {"cfo@rhg.al": {"username": "cfo", "email": "cfo@rhg.al", "permissions": ["purchasing.view", "purchasing.export"],
                           "scope": ALL},
            "salt@rhg.al": {"username": "salt", "email": "salt@rhg.al", "permissions": ["purchasing.view", "purchasing.export"],
                            "scope": SALT_ONLY},
            "chef@rhg.al": {"username": "chef", "email": "chef@rhg.al", "permissions": ["purchasing.view"], "scope": SALT_ONLY}}


class Mail(unittest.TestCase):
    def setUp(self):
        self.h = server.Handler.__new__(server.Handler)
        self.h._as_user = None
        self.out, self.sent = [], []
        self.h._send = lambda status, body, *a: self.out.append((status, body))
        for p in (mock.patch.object(auth, "recipients", lambda emails: {e: ACCOUNTS.get(e) for e in emails}),
                  mock.patch.object(server.store, "audit", lambda *a, **k: None),
                  mock.patch.dict(auth.RIGHT_MAP, {"view": "purchasing.view", "export": "purchasing.export"})):
            p.start()
            self.addCleanup(p.stop)

        def capture(path, as_user=None):
            if "purchasing.export" not in as_user["permissions"]:
                return 403, [("Content-Type", "application/json")], b'{"error": "Your role cannot export."}'
            body = b"file-of-" + json.dumps(as_user["scope"], sort_keys=True).encode()
            return 200, [("Content-Type", XLSX), ("Content-Disposition", 'attachment; filename="Report.xlsx"')], body
        self.h._capture_get = capture

    def send(self, body):
        self.h._export_email(body, SENDER, "Purchasing", lambda to, cc, *rest: self.sent.append((list(to), rest[-2])))
        return self.out[-1]

    def test_outside_address_is_refused(self):
        status, body = self.send({"to": "someone@gmail.com", "url": "/purchasing/api/savings/xlsx"})
        self.assertEqual(status, 400)
        self.assertIn("active Pulse accounts", body["error"])
        self.assertEqual(self.sent, [])

    def test_each_recipient_gets_the_file_of_their_own_access(self):
        status, body = self.send({"to": "cfo@rhg.al, salt@rhg.al", "url": "/purchasing/api/savings/xlsx", "copy_me": True})
        self.assertEqual(status, 200)
        files = {tuple(sorted(to)): data for to, data in self.sent}
        self.assertIn(b"SALT", files[("salt@rhg.al",)])
        self.assertNotIn(b"SALT", files[("cfo@rhg.al", "geri@rhg.al")])      # same access as the sender: one email
        self.assertEqual(body["sent"]["cc"], ["geri@rhg.al"])

    def test_a_recipient_who_may_not_open_the_export_is_refused(self):
        status, body = self.send({"to": "chef@rhg.al", "url": "/purchasing/api/savings/xlsx"})
        self.assertEqual(status, 400)
        self.assertIn("chef@rhg.al", body["error"])
        self.assertEqual(self.sent, [])

    def test_a_table_goes_only_to_access_that_includes_the_sender_s(self):
        table = {"name": "T", "sheets": [{"title": "S", "header": ["a"], "rows": [["1"]]}]}
        status, body = self.send({"to": "salt@rhg.al", "table": table})
        self.assertEqual(status, 400)
        self.assertIn("may not see everything", body["error"])
        status, _ = self.send({"to": "cfo@rhg.al", "table": table})
        self.assertEqual(status, 200)


class Covers(unittest.TestCase):
    def test_covers(self):
        self.assertTrue(access.covers(ALL, SALT_ONLY))
        self.assertFalse(access.covers(SALT_ONLY, ALL))
        self.assertTrue(access.covers({"companies": ["salt"], "locations": {"Salt": ["salt", "lift"]}}, SALT_ONLY))
        self.assertFalse(access.covers(SALT_ONLY, {"companies": ["TBM"], "locations": {}}))


class AsUser(unittest.TestCase):
    def test_capture_reads_as_the_account_given(self):
        h = server.Handler.__new__(server.Handler)
        h._as_user = {"username": "x"}
        self.assertEqual(h._user(), {"username": "x"})


if __name__ == "__main__":
    unittest.main()
