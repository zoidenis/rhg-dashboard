"""Purchasing summary for a location: every source is cut to it before anything is summed (audit R01, 17 Dec 2026).
Two locations, A (SALT) and B (LIFT), one invoice each, and one invoice split between them; nothing of B may reach
a read for A: not its invoice count or amount, its exceptions, its open orders or its supplier."""
import unittest
from datetime import date
from unittest import mock

import exreg
import rowstream
import server

D = "2026-12-10"


def ve(no, doc, loc, cost):
    return {"Entry_No": no, "Item_No": "A1", "Item_Description": "Salmon", "Posting_Date": D, "Location_Code": loc,
            "Document_No": doc, "Item_Ledger_Entry_Quantity": 1, "Cost_Amount_Actual": cost, "Cost_Amount_Expected": 0,
            "Cost_per_Unit": cost, "Gen_Prod_Posting_Group": "FOOD", "Document_Type": "Purchase Invoice",
            "Document_Date": D}


def vle(no, doc, vendor, amount):
    return {"Entry_No": no, "Vendor_No": vendor, "Vendor_Name": vendor + " name", "Posting_Date": D,
            "Document_Date": D, "Document_Type": "Invoice", "Document_No": doc, "Amount_LCY": -amount}


VE = [ve(1, "PI-A", "SALT", 100), ve(2, "PI-B", "LIFT", 7000), ve(3, "PI-S", "SALT", 50), ve(4, "PI-S", "LIFT", 950)]
VLE = [vle(11, "PI-A", "VA", 100), vle(12, "PI-B", "VSECRETB", 7000), vle(13, "PI-S", "VS", 1000),
       vle(14, "PI-SERV", "VSERVICE", 3000)]
REG = {"items": [
    {"id": 1, "subject": "only-A", "status": "Open", "owner": "", "due": "", "source": "auto", "overdue": False,
     "location": "SALT", "closed_at": "", "title": "only-A", "severity": "info"},
    {"id": 2, "subject": "SECRET-B", "status": "Open", "owner": "", "due": "", "source": "auto", "overdue": False,
     "location": "LIFT", "closed_at": "", "title": "SECRET-B", "severity": "info"}]}


def rows(company, a, b, max_age, kind="value"):
    return {"rows": list(VLE if kind == "vendor" else VE), "checked_at": 1.0, "new_since_last": 0}


def fed(fn):
    """The ledger reads answered by fn: period_rows as lists, period_stream (the summary, R05) as the same rows with
    the stream's where() and entry_range()."""
    def stream(company, a, b, max_age, kind="value", locations=None):
        d = fn(company, a, b, max_age, kind)
        rows = rowstream.ListRows(d["rows"])
        return dict(d, rows=rows if locations is None else rows.where(locations=locations))
    return mock.patch.multiple(server, period_rows=fn, period_stream=stream)


class DashboardScope(unittest.TestCase):
    def setUp(self):
        c = mock.MagicMock()
        c.purchase_order_list.return_value = [
            {"No": "PO-A", "Location_Code": "SALT", "Buy_from_Vendor_Name": "VA name", "Amount": 10, "Status": "Released"},
            {"No": "PO-B", "Location_Code": "LIFT", "Buy_from_Vendor_Name": "VSECRETB name", "Amount": 9999,
             "Status": "Released"}]
        c.price_list.side_effect = server.BCError("not published")
        c.requisition_lines.side_effect = server.BCError("not published")
        c.purchase_lines.return_value = []
        c.registers_for.return_value = ([], {})
        c.item_catalog.return_value = {}
        c.vendor_cards.return_value = {}
        for p in (mock.patch.object(server, "client", c), fed(rows),
                  mock.patch.object(exreg, "query", lambda *a, **k: REG),
                  mock.patch.object(server, "_period", lambda w, m="week": (date(2026, 12, 7), date(2026, 12, 13),
                                                                           date(2026, 11, 30), date(2026, 12, 6),
                                                                           True, "week"))):
            p.start()
            self.addCleanup(p.stop)

    def check_no_b(self, d):
        text = repr(d)
        for secret in ("VSECRETB", "SECRET-B", "PO-B", "7000", "VSERVICE"):
            self.assertNotIn(secret, text, secret)

    def test_one_location(self):
        d = server._dashboard_build("SALT", D, "SALT", "week", remember=False)
        k = d["invoices"]["kpis"]
        self.assertEqual((k["invoices"], k["value"], k["split_left_out"]), (1, 100.0, 1))
        self.assertIn("shared with other locations", d["invoices"]["scope_note"])
        self.assertEqual([x for x in d["register"]], ["only-A"])
        self.check_no_b(d)

    def test_a_set_of_locations(self):
        d = server._dashboard_build("SALT", D, frozenset({"SALT"}), "week", remember=False)
        self.assertEqual(d["invoices"]["kpis"]["invoices"], 1)
        self.check_no_b(d)

    def test_whole_company_keeps_everything(self):
        d = server._dashboard_build("SALT", D, "", "week", remember=False)
        k = d["invoices"]["kpis"]
        self.assertEqual((k["invoices"], k["value"]), (4, 11100.0))
        self.assertNotIn("split_left_out", k)
        self.assertEqual(sorted(d["register"]), ["SECRET-B", "only-A"])


class SourcesThatFail(unittest.TestCase):
    """A source that could not be read is said, never shown as zero (audit R06)."""
    def setUp(self):
        DashboardScope.setUp(self)

    def test_order_list_failure_is_an_error_not_zero_orders(self):
        server.client.purchase_order_list.side_effect = server.BCError("PurchaseOrderList unavailable")
        d = server._dashboard_build("SALT", D, "", "week", remember=False)
        self.assertIn("PurchaseOrderList", d["operations"]["po_error"])
        self.assertIn("the open purchase orders", [x["source"] for x in d["meta"]["partial"]])

    def test_comparison_failure_raises_no_new_item_exceptions(self):
        def rows_prev_fails(company, a, b, max_age, kind="value"):
            if a < date(2026, 12, 7):
                raise server.BCError("timeout")
            return rows(company, a, b, max_age, kind)
        with fed(rows_prev_fails), \
                mock.patch.object(server.config, "EXCEPTION_SPEND", 10.0):
            d = server._dashboard_build("SALT", D, "", "week", remember=False)
            with fed(rows):
                ok = server._dashboard_build("SALT", D, "", "week", remember=False)
        self.assertTrue(ok["exceptions"] is not None)
        self.assertEqual([e for e in d["exceptions"] if e["type"] in ("new", "missing", "price")], [])
        self.assertIn("the comparison period", [x["source"] for x in d["meta"]["partial"]])

    def test_all_read(self):
        self.assertEqual(server._dashboard_build("SALT", D, "", "week", remember=False)["meta"]["partial"], [])


class DrillOwnRead(unittest.TestCase):
    """The pop-up reads the company, period and location of its own screen, not the last result built by anyone
    (audit R12)."""
    def test_drill_follows_its_screen(self):
        asked = []

        def dash(company, week, location, mode="week", wait=25):
            asked.append((company, week, location, mode, wait))
            return {"movers": [{"item_no": "A1", "desc": "Salmon", "locations": [location], "prev_avg": 1.0,
                                "cur_avg": 2.0, "pct": 100.0, "cur_qty": 1.0, "impact": 1.0}]}
        with mock.patch.object(server, "dashboard", dash), fed(rows), \
                mock.patch.object(server, "_period", lambda w, m="week": (date(2026, 12, 7), date(2026, 12, 13),
                                                                         date(2026, 11, 30), date(2026, 12, 6),
                                                                         True, "week")):
            lines = server.drill("purchases", "", "SALT", D, "SALT", "month")
            movers = server.drill("movers", "", "TBM", D, "", "ytd")
        self.assertEqual({r["Location"] for r in lines["rows"]}, {"SALT"})
        self.assertEqual(asked[0][:4], ("SALT", D, "SALT", "month"))
        self.assertEqual(asked[1][:4], ("TBM", D, "", "ytd"))
        self.assertEqual(movers["rows"][0]["Locations"], "")


class EmptyAccess(unittest.TestCase):
    def test_no_location_left_is_refused_not_the_whole_company(self):
        h = server.Handler.__new__(server.Handler)
        h._scope_set, h._scope_filter = None, None
        user = {"scope": {"companies": ["SALT"], "locations": {"SALT": []}}}
        q = {"company": "SALT"}
        refusal = h._access("/api/dashboard", q, user)
        self.assertEqual(refusal.get("access"), "company")
        self.assertIsNone(h._scope_set)


if __name__ == "__main__":
    unittest.main()
