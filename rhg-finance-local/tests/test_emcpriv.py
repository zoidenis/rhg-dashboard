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

    def test_the_password_lives_in_the_env_and_tokens_in_memory(self):
        """Audit R04: no password typed on the screen, none and no token in the data folder (nor its backups)."""
        import os
        d = Path(tempfile.mkdtemp())
        with patch.object(emcpriv, "CONFIG_FILE", d / "cc.json"), patch.object(emcpriv.store, "DATA_DIR", d), \
             patch.object(emcpriv.store, "audit", lambda *a, **k: None), \
             patch.object(emcpriv.simphony, "info", lambda: {"auth_server": "https://idm.example", "org": "RHG"}), \
             patch.dict(os.environ, {"SIMPHONY_CC_PASSWORD": "s3cret"}), patch.dict(emcpriv._mem, {"id_token": ""}):
            with self.assertRaises(ValueError):
                emcpriv.save({"password": "typed"}, "geri")
            i = emcpriv.save({"cc_server": "https://cc.example/", "client_id": "abcdefghijkl", "username": "api_cc"}, "geri")
            self.assertTrue(i["configured"])                                  # the password of the .env
            self.assertEqual(i["password_source"], "env")
            self.assertNotIn("s3cret", json.dumps(i))
            with emcpriv._lock:
                cfg = emcpriv._read()
                cfg.update(id_token="tok", refresh_token="ref", token_at=1.0, expires_in=5.0)
                emcpriv._write(cfg)
            on_disk = (d / "cc.json").read_text()
            self.assertNotIn("s3cret", on_disk)
            self.assertNotIn("tok", on_disk)
            self.assertEqual(emcpriv._read()["id_token"], "tok")             # held in memory

    def test_a_password_saved_before_is_removed_once_the_env_has_one(self):
        import os
        d = Path(tempfile.mkdtemp())
        (d / "cc.json").write_text(json.dumps({"username": "api_cc", "password": "old", "refresh_token": "r"}))
        with patch.object(emcpriv, "CONFIG_FILE", d / "cc.json"), patch.object(emcpriv.store, "DATA_DIR", d):
            with patch.dict(os.environ, {}, clear=False):
                os.environ.pop("SIMPHONY_CC_PASSWORD", None)
                self.assertEqual(emcpriv._read()["password"], "old")            # still usable until the .env has one
                self.assertEqual(emcpriv._read()["password_source"], "data")
            with patch.dict(os.environ, {"SIMPHONY_CC_PASSWORD": "new"}):
                emcpriv._clean_stored()
                on_disk = json.loads((d / "cc.json").read_text())
                self.assertNotIn("password", on_disk)
                self.assertNotIn("refresh_token", on_disk)
                self.assertEqual(on_disk["username"], "api_cc")
                self.assertEqual(emcpriv._read()["password"], "new")

if __name__ == "__main__":
    unittest.main()
