"""Control → EMC privileges: roles only (audit R03): two roles, or sets of roles, compared right by right."""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import emcpriv

ROLES = [{"objectNum": 1, "name": "Manager",
          "emcModules": [{"moduleNum": 20, "moduleName": "Menu Items", "privilegesExt": {"view": True, "edit": True}}],
          "operations": [{"privilegeNum": 102, "name": "Reopen closed checks", "enable": True}],
          "fields": [{"moduleNum": 20, "moduleName": "Menu Items", "controls": [{"controlNum": 1, "controlName": "Price", "privilegesExt": {"editable": True}}]}]},
         {"objectNum": 2, "name": "Cashier",
          "emcModules": [{"moduleNum": 20, "moduleName": "Menu Items", "privilegesExt": {"view": True}}],
          "operations": [{"privilegeNum": 101, "name": "Void", "enable": False}, {"privilegeNum": 104, "name": "Discounts", "enable": True}],
          "fields": [{"moduleNum": 20, "moduleName": "Menu Items", "controls": [{"controlNum": 1, "controlName": "Price", "privilegesExt": {"viewOnly": True}}]}]},
         {"objectNum": 3, "name": "Supervisor", "operations": [{"privilegeNum": 102, "name": "Reopen closed checks", "enable": True}],
          "emcModules": [{"moduleNum": 20, "moduleName": "Menu Items", "privilegesExt": {"add": True}}]}]
class EmcPriv(unittest.TestCase):
    def test_no_employee_is_read_or_kept(self):
        calls = []

        def fake_all(paths, body, progress, what, clean=None):
            calls.append(what)
            return ROLES
        with patch.object(emcpriv, "_all", fake_all):
            m = emcpriv.build()
        self.assertEqual(calls, ["roles"])
        self.assertNotIn("employees", m)
        self.assertEqual(m["counts"], {"roles": 3})
        self.assertEqual(m["roles"]["1"]["count"], 3)

    def test_roles_together_and_compared(self):
        m = emcpriv.model(ROLES)
        b = emcpriv.effective(m, [2, 3])
        self.assertEqual(b["emc:20"], ["view", "add"])                         # Cashier view + Supervisor add
        self.assertEqual(b["fld:20:1"], "view only")
        self.assertNotIn("op:101", b)                                           # a privilege switched off
        rows = {r["key"]: r["st"] for r in emcpriv.compare(m, [1], [2, 3])}
        self.assertEqual(rows, {"emc:20": "diff", "fld:20:1": "diff", "op:102": "same", "op:104": "b"})

    def test_the_password_stays_on_the_server(self):
        d = Path(tempfile.mkdtemp())
        with patch.object(emcpriv, "CONFIG_FILE", d / "cc.json"), patch.object(emcpriv.store, "DATA_DIR", d), \
             patch.object(emcpriv.store, "audit", lambda *a, **k: None), \
             patch.object(emcpriv.simphony, "info", lambda: {"auth_server": "https://idm.example", "org": "RHG"}):
            i = emcpriv.save({"cc_server": "https://cc.example/", "client_id": "abcdefghijkl", "username": "api_cc",
                              "password": "s3cret"}, "geri")
            self.assertTrue(i["configured"])                                  # auth server and org from Settings → Simphony
            self.assertNotIn("s3cret", json.dumps(i))
            self.assertEqual(i["cc_server"], "https://cc.example")
            with self.assertRaises(ValueError):
                emcpriv.save({"cc_server": "http://plain.example"}, "geri")
            i = emcpriv.save({"username": "other"}, "geri")                   # another account: the password is dropped
            self.assertFalse(i["has_password"])


if __name__ == "__main__":
    unittest.main()
