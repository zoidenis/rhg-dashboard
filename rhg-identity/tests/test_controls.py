"""Controls: the tabs of the towers' controls, given by the role or to one account, and their overview."""
import os
import sys
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
os.environ.setdefault("SERVICE_TOKEN", "test")
import config  # noqa: E402

_tmp = Path(tempfile.mkdtemp())
config.DB_PATH = _tmp / "identity.db"
import store  # noqa: E402
import auth  # noqa: E402
import controls  # noqa: E402
import permissions  # noqa: E402

store.connect()


def d(n):
    return (date.today() + timedelta(days=n)).isoformat()


def line(i, source, company="SALT", location="LIFT", sev="high", due=-1, owner="Ana"):
    return {"uid": f"finance:{i}", "origin": "finance", "tower": "Finance", "ref": str(i), "source": source,
            "source_label": "Finance · x", "department": "Finance", "kind": "", "company": company, "location": location,
            "title": f"t{i}", "detail": "", "severity": sev, "value": 1, "role": "r", "role_label": "R", "owners": ["a@rhg.al"],
            "owner_set_by_hand": False, "status": "Open", "first_seen": d(-5), "due": d(due), "sla_due": d(due),
            "closed_at": None, "closed_by": None, "note": "", "age": 1, "reopened": 0, "history": [], "link": "", "manual": False,
            "active": True, "overdue": due < 0, "days_overdue": max(0, -due), "due_soon": False, "escalation": 0, "on_time": None,
            "owner_accounts": [{"name": owner}], "owners_without_account": []}


class Tabs(unittest.TestCase):
    def test_a_tab_shows_to_whoever_holds_its_screen(self):
        keys = [t["key"] for t in controls.tabs_for(["finance.s.billyrec", "purchasing.s.doccontrol.transit", "finance.view"])]
        self.assertEqual(keys, ["billyrec", "doccontrol"])

    def test_an_account_given_or_refused_a_tab(self):
        if not store.one("SELECT 1 FROM roles WHERE name='Test analyst'"):
            store.run("INSERT INTO roles(name,description,permissions,system) VALUES(?,?,?,0)",
                      ("Test analyst", "", '["finance.s.salesrec", "finance.s.receipts"]'))
        u, err = auth.create_user("loida", "Loida", "l@rhg.al", "Test analyst", "A-strong-pass-123!", "geri")
        self.assertIsNone(err)
        u, err = auth.update_user("loida", {"screens": {"add": ["billyrec", "nope"], "remove": ["receipts"]}}, "geri")
        self.assertIsNone(err)
        self.assertEqual(u["screens"], {"add": ["billyrec"], "remove": ["receipts"]})
        self.assertIn("finance.s.billyrec", u["permissions"])
        self.assertIn("finance.view", u["permissions"])                     # the data rights follow the screens
        self.assertNotIn("finance.s.receipts", u["permissions"])
        self.assertIn("finance.s.salesrec", u["permissions"])
        self.assertNotIn("finance.cash.view", u["permissions"])              # Takings brought it; taken away with it
        u, _ = auth.update_user("loida", {"screens": {}}, "geri")
        self.assertIn("finance.s.receipts", u["permissions"])
        self.assertIsNone(auth.find("loida")["screens"])


class Overview(unittest.TestCase):
    def test_findings_and_state_of_each_control(self):
        items = [line(1, "finance:billy_rec", sev="critical"), line(2, "finance:billy_rec", due=3),
                 line(3, "finance:billy_rec", location="OPA1", due=3), line(4, "finance:sales_rec", due=3),
                 line(5, "finance:ap_ar", company="TBM", due=3)]
        runs = [{"tower": "Finance", "source": "billy_rec", "company": "SALT", "at": "2026-12-13T05:10:00"},
                {"tower": "Finance", "source": "billy_rec", "company": "TBM", "at": "2026-12-13T06:00:00"}]
        tabs = controls.tabs_for(["finance.s.billyrec", "finance.s.salesrec", "finance.s.register", "finance.s.closing"])
        O = {o["key"]: o for o in controls.overview(items, runs, tabs, "SALT")}
        b = O["billyrec"]
        self.assertEqual((b["lines"], b["cases"], b["late"], b["critical"], b["state"]), (3, 2, 1, 1, "problem"))
        self.assertEqual(b["last_run"], "2026-12-13T05:10:00")              # SALT's run, not TBM's
        self.assertEqual(b["sources"], ["finance:billy_rec"])
        self.assertEqual((O["salesrec"]["lines"], O["salesrec"]["state"]), (1, "watch"))
        self.assertEqual(O["register"]["lines"], 4)                         # every Finance line of SALT
        self.assertEqual(O["closing"]["state"], "none")
        self.assertEqual(controls.overview(items, runs, tabs, "SALT", "OPA1")[0]["key"], "closing")
        O2 = {o["key"]: o for o in controls.overview(items, runs, tabs, "SALT", "opa1")}
        self.assertEqual(O2["billyrec"]["lines"], 1)
        self.assertEqual(controls.places(items), {"SALT": ["LIFT", "OPA1"], "TBM": ["LIFT"]})


if __name__ == "__main__":
    unittest.main()
