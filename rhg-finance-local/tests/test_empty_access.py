"""An access with no location of a company left (a report narrowed by a later change) is refused, never read as
the whole company (audit R02, 17 Dec 2026)."""
import unittest

import server


class EmptyAccess(unittest.TestCase):
    def test_refused(self):
        h = server.Handler.__new__(server.Handler)
        for a in ("_scope_set", "_scope_filter", "_allowed", "_depts"):
            setattr(h, a, None)
        r = h._access("/api/inventory/items", {"company": "SALT"},
                      {"scope": {"companies": ["SALT"], "locations": {"SALT": []}}})
        self.assertEqual(r.get("access"), "company")


if __name__ == "__main__":
    unittest.main()
