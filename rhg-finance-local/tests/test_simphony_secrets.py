"""Settings → Simphony: the password is read from the server's .env and the tokens are held in memory; neither is
written to the data folder (audit R04, 17 Dec 2026)."""
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import simphony


class Secrets(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp())
        for p in (patch.object(simphony, "CONFIG_FILE", self.d / "s.json"), patch.object(simphony.store, "DATA_DIR", self.d),
                  patch.object(simphony.store, "audit", lambda *a, **k: None),
                  patch.dict(simphony._mem, {"id_token": "", "refresh_token": "", "token_at": 0, "expires_in": 0})):
            p.start()
            self.addCleanup(p.stop)

    def test_typed_password_refused_env_used(self):
        with patch.dict(os.environ, {"SIMPHONY_PASSWORD": "pw-env", "SIMPHONY_PASSWORD_DATE": "2026-12-17"}):
            with self.assertRaises(ValueError):
                simphony.save({"password": "typed"}, "geri")
            i = simphony.save({"auth_server": "https://idm.example", "app_server": "https://app.example", "org": "RHG",
                               "client_id": "abcdefghijkl", "username": "api"}, "geri")
            self.assertTrue(i["configured"])
            self.assertEqual((i["password_source"], i["password_age_days"] is not None), ("env", True))
            with simphony._lock:
                cfg = simphony._read()
                cfg.update(id_token="idtok", refresh_token="reftok", token_at=1.0, expires_in=9.0)
                simphony._write(cfg)
        on_disk = (self.d / "s.json").read_text()
        for secret in ("pw-env", "idtok", "reftok"):
            self.assertNotIn(secret, on_disk)
        self.assertEqual(simphony._read()["refresh_token"], "reftok")

    def test_old_saved_password_kept_until_env_then_removed(self):
        (self.d / "s.json").write_text(json.dumps({"username": "api", "password": "old", "id_token": "x"}))
        os.environ.pop("SIMPHONY_PASSWORD", None)
        self.assertEqual(simphony._read()["password_source"], "data")
        simphony._clean_stored()                                  # tokens leave the file, the old password stays
        d = json.loads((self.d / "s.json").read_text())
        self.assertEqual((d.get("password"), "id_token" in d), ("old", False))
        with patch.dict(os.environ, {"SIMPHONY_PASSWORD": "new"}):
            simphony._clean_stored()
            self.assertNotIn("password", json.loads((self.d / "s.json").read_text()))


if __name__ == "__main__":
    unittest.main()
