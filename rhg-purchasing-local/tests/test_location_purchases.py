"""The Purchasing section of the shared location dialog (design standard v1.3, 18 Dec 2026): one location's purchases
for the dates in view, from what the tower already holds. Its spend is the same figure as the location's square in
Location intelligence; an invoice shared with another location adds only its own lines; orders count only when every
line is at the location; nothing is read from Business Central unless asked; the server refuses another role, another
company or another location, whichever tower the dialog was opened from."""
import json
import unittest
from datetime import date
from unittest import mock

import analytics
import auth
import locpur
import server

D = "2026-12-10"


def ve(no, doc, loc, cost, item="A1", day=D):
    return {"Entry_No": no, "Item_No": item, "Item_Description": "Salmon " + item, "Posting_Date": day, "Location_Code": loc,
            "Document_No": doc, "Item_Ledger_Entry_Quantity": 1, "Cost_Amount_Actual": cost, "Cost_Amount_Expected": 0,
            "Cost_per_Unit": cost, "Gen_Prod_Posting_Group": "FOOD", "Document_Type": "Purchase Invoice",
            "Document_Date": day}


# PI-S is one invoice shared between SALT (50) and LIFT (950): SALT's spend holds its 50 only
CUR = [ve(1, "PI-A", "SALT", 100), ve(2, "PI-B", "LIFT", 7000), ve(3, "PI-S", "SALT", 50), ve(4, "PI-S", "LIFT", 950, "B2")]
PREV = [ve(5, "PI-P", "SALT", 120, day="2026-11-10"), ve(6, "PI-Q", "LIFT", 5000, day="2026-11-10")]
A, B, VA, VB = date(2026, 12, 1), date(2026, 12, 17), date(2026, 11, 1), date(2026, 11, 17)


def held(covered=True, prev_covered=True):
    """localdb holding the two periods (or not)."""
    def cov(kind, company, a, b):
        if a.startswith("2026-12"):
            return 1766000000.0 if covered else None
        return 1766000000.0 if prev_covered else None

    def rows(kind, company, a, b, keep=None):
        src = CUR if a.startswith("2026-12") else PREV
        return [r for r in src if keep is None or keep(r)]
    return [mock.patch.object(locpur.localdb, "covered", cov), mock.patch.object(locpur.localdb, "rows", rows)]


def order(no, loc, lines, amount=100.0, rni=0.0, currency=""):
    return {"no": no, "location": loc, "lines": [{"type": "Item", "no": "A1", "location": l} for l in lines],
            "amount": amount, "received_not_invoiced": rni, "currency": currency}


ORDERS = [order("PO-1", "SALT", ["SALT", "SALT"], 300, 40),
          order("PO-2", "SALT", ["SALT", "LIFT"], 900, 500),        # lines at another location: left out
          order("PO-3", "LIFT", ["LIFT"], 7000, 700),               # another location: never counted
          order("PO-4", "SALT", ["SALT"], 200, 0, "EUR"),           # another currency: apart
          order("PO-5", "SALT", [""], 50)]                          # a line with no location: left out


def client(cards=ORDERS, cached=True, fail=False):
    c = mock.MagicMock()
    c._po_cards_cache = {"SALT": (1766000000.0, cards)} if cached else {}
    if fail:
        c.purchase_order_cards.side_effect = locpur.BCError("timeout")
    else:
        c.purchase_order_cards.return_value = cards
    return c


def build(c=None, read=False, code="SALT"):
    return locpur.build("SALT", code, A, B, VA, VB, "ALL", c or client(), mock.MagicMock(), mock.MagicMock(), read)


class LocationPurchases(unittest.TestCase):
    def setUp(self):
        for p in held():
            p.start()
            self.addCleanup(p.stop)

    def test_spend_is_the_square_of_location_intelligence(self):
        r = build()
        square = analytics.by_location(CUR, PREV)["SALT"]
        self.assertEqual(r["spend"]["cur"], round(square["cur"], 2))
        self.assertEqual(r["spend"]["cur"], 150.0)                   # 100 + its 50 of the shared invoice
        self.assertEqual(r["spend"]["compare"], {"state": "ok", "prev": 120.0, "pct": square["pct"]})
        self.assertEqual(r["spend"]["documents"], 2)

    def test_nothing_of_another_location(self):
        text = json.dumps(build())
        for secret in ("7000", "950", "5000", "PO-3", "LIFT", "B2"):
            self.assertNotIn(secret, text)

    def test_orders_only_when_every_line_is_here(self):
        o = build()["orders"]
        self.assertEqual((o["state"], o["open"], o["value"], o["awaiting"], o["awaiting_orders"], o["left_out"]),
                         ("ok", 2, 300.0, 40.0, 1, 2))
        self.assertEqual(o["other_currencies"], {"EUR": 200.0})
        self.assertTrue(o["as_of"])

    def test_orders_not_read_are_said_so(self):
        o = build(client(cached=False, fail=True), read=False)["orders"]
        self.assertEqual(o["state"], "not_held")                     # not read on opening
        with mock.patch.object(locpur, "_start_read"):
            o = build(client(fail=True), read=False)["orders"]
        self.assertEqual(o["state"], "failed")

    def test_nothing_read_unless_asked(self):
        for p in held(covered=False, prev_covered=False):
            p.start()
            self.addCleanup(p.stop)
        c, rows, hr = client(cached=False), mock.MagicMock(), mock.MagicMock()
        with mock.patch.object(locpur, "_start_read") as start:
            r = locpur.build("SALT", "SALT", A, B, VA, VB, "ALL", c, rows, hr, False)
            self.assertEqual((r["spend"]["state"], r["orders"]["state"]), ("not_held", "not_held"))
            start.assert_not_called()
            c.purchase_order_cards.assert_not_called()
            rows.assert_not_called()
            r = locpur.build("SALT", "SALT", A, B, VA, VB, "ALL", c, rows, hr, True)
            start.assert_called_once()
            self.assertTrue(r["pending"])

    def test_comparison_not_held_is_not_zero(self):
        for p in held(covered=True, prev_covered=False):
            p.start()
            self.addCleanup(p.stop)
        s = build()["spend"]
        self.assertEqual(s["compare"]["state"], "not_held")
        self.assertIsNone(s["price_up"])

    def test_dates(self):
        a, b, va, vb = locpur.dates({"from": "2026-12-01", "to": "2026-12-17"}, today=date(2026, 12, 18))
        self.assertEqual((va, vb), (date(2026, 11, 14), date(2026, 11, 30)))
        self.assertEqual(locpur.dates({"from": "2026-12-01", "to": "2026-12-17", "vs_from": "2026-11-01", "vs_to": "2026-11-17"},
                                      today=date(2026, 12, 18))[2:], (VA, VB))
        with self.assertRaises(ValueError):
            locpur.dates({"from": "2020-01-01", "to": "2026-12-17"}, today=date(2026, 12, 18))
        with self.assertRaises(ValueError):
            locpur.dates({"from": "x", "to": "2026-12-17"})


class Handler(server.Handler):
    def __init__(self, path, user):                     # noqa: D401 - a request without a socket
        self.path, self._u, self.sent = path, user, None
        self.headers = {}

    def _user(self):
        return self._u

    def _send(self, status, body, ctype=None):
        self.sent = (status, body)


PERMS = ["purchasing.view"]
ONE = {"username": "u", "permissions": PERMS, "scope": {"companies": ["SALT", "LIFT"], "locations": {"SALT": ["SALT"], "LIFT": ["OPA1"]}}}
Q = "from=2026-12-01&to=2026-12-17&vs_from=2026-11-01&vs_to=2026-11-17"


class LocationPurchasesAccess(unittest.TestCase):
    def setUp(self):
        for p in held() + [mock.patch.object(server, "client", client()), mock.patch.dict(auth.RIGHT_MAP, {"view": "purchasing.view"}),
                           mock.patch.object(server, "company_currency", lambda c, s=None: "ALL")]:
            p.start()
            self.addCleanup(p.stop)

    def get(self, q, user):
        h = Handler("/api/location/purchases?" + q, user)
        h.do_GET()
        return h.sent

    def test_own_location(self):
        status, body = self.get(f"company=SALT&location=SALT&{Q}", ONE)
        self.assertEqual(status, 200)
        self.assertEqual(body["spend"]["cur"], 150.0)

    def test_another_location_refused(self):
        status, body = self.get(f"company=SALT&location=LIFT&{Q}", ONE)
        self.assertEqual(status, 403)
        self.assertNotIn("spend", body)

    def test_same_code_in_another_company_refused(self):
        # SALT is theirs in the company SALT only: the same code asked in LIFT is refused
        status, body = self.get(f"company=LIFT&location=SALT&{Q}", ONE)
        self.assertEqual(status, 403)
        self.assertNotIn("spend", body)

    def test_finance_only_account_gets_nothing(self):
        fin = {"username": "f", "permissions": ["finance.view", "finance.export"], "scope": {"companies": "*"}}
        status, body = self.get(f"company=SALT&location=SALT&{Q}", fin)
        self.assertEqual(status, 403)
        self.assertNotIn("spend", json.dumps(body))

    def test_bad_dates_refused(self):
        status, _ = self.get("company=SALT&location=SALT&from=nope&to=2026-12-17", ONE)
        self.assertEqual(status, 400)


if __name__ == "__main__":
    unittest.main()


class Covered(unittest.TestCase):
    """localdb.covered: a period counts as held only when every day of it was read whole."""
    def setUp(self):
        import sqlite3
        import localdb
        self.db = localdb
        conn = sqlite3.connect(":memory:", check_same_thread=False)
        p = mock.patch.object(localdb, "_conn", None)
        p.start()
        self.addCleanup(p.stop)
        with mock.patch.object(localdb.sqlite3, "connect", lambda *a, **k: conn):
            localdb._connect()
        for a, b, at in [("2026-11-01", "2026-11-30", 1.0), ("2026-12-01", "2026-12-18", 2.0)]:
            localdb.mark_period("value", "SALT", a, b, 10)
            conn.execute("UPDATE periods SET loaded_at=? WHERE date_from=?", (at, a))

    def test_covered(self):
        self.assertEqual(self.db.covered("value", "SALT", "2026-12-01", "2026-12-17"), 2.0)
        self.assertEqual(self.db.covered("value", "SALT", "2026-11-14", "2026-12-17"), 2.0)   # two parts, no gap
        self.assertIsNone(self.db.covered("value", "SALT", "2026-10-30", "2026-11-05"))       # a day never read
        self.assertIsNone(self.db.covered("value", "LIFT", "2026-12-01", "2026-12-17"))       # another company
        self.assertIsNone(self.db.covered("value", "SALT", "2026-12-01", "2026-12-19"))
