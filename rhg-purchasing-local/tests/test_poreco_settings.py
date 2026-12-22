"""Settings → Orders vs recommendation: the three values were saved but never read back (always 10 / 25 / 4)."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import poreco
import store


class PorecoSettings(unittest.TestCase):
    def test_saved_values_are_read_and_used(self):
        with tempfile.TemporaryDirectory() as d, patch.object(store, "SETTINGS_FILE", Path(d) / "s.json"), \
                patch.object(store, "AUDIT_FILE", Path(d) / "a.json"):
            store.save_settings({"poreco": {"tolerance_pct": "15", "carry_pct": "30", "fresh_days": "3"}})
            s = store.get_settings()
            self.assertEqual(s["poreco"], {"tolerance_pct": "15", "carry_pct": "30", "fresh_days": "3"})
            p = poreco.params(s)
            self.assertEqual((p["tolerance_pct"], p["carry_pct"], p["fresh_days"]), (15.0, 30.0, 3.0))

    def test_defaults_without_saved_values(self):
        with tempfile.TemporaryDirectory() as d, patch.object(store, "SETTINGS_FILE", Path(d) / "s.json"):
            self.assertEqual(store.get_settings()["poreco"], {"tolerance_pct": "10", "carry_pct": "25", "fresh_days": "4"})


if __name__ == "__main__":
    unittest.main()
