"""Open purchase orders and Awaiting invoice are 0 only when the orders were read and there are none (design standard
v1): an order list or operations read that failed is said as not read (None and the source in meta.partial)."""
import unittest
from datetime import date
from unittest import mock

import exreg
import server
from tests.test_dashboard_scope import D, REG, VE, VLE


def rows(company, a, b, max_age, kind="value"):
    return {"rows": list(VLE if kind == "vendor" else VE), "checked_at": 1.0, "new_since_last": 0}


def no_vendor(company, a, b, max_age, kind="value"):
    if kind == "vendor":
        raise server.BCError("VendorLedgerEntries: timeout")
    return rows(company, a, b, max_age, kind)


class OrdersNotRead(unittest.TestCase):
    def setUp(self):
        self.c = c = mock.MagicMock()
        c.purchase_order_list.return_value = []
        c.price_list.side_effect = server.BCError("not published")
        c.requisition_lines.side_effect = server.BCError("not published")
        c.purchase_lines.return_value = []
        c.registers_for.return_value = ([], {})
        c.item_catalog.return_value = {}
        c.vendor_cards.return_value = {}
        for p in (mock.patch.object(server, "client", c), mock.patch.object(exreg, "query", lambda *a, **k: REG),
                  mock.patch.object(server, "_period", lambda w, m="week": (date(2026, 12, 7), date(2026, 12, 13),
                                                                           date(2026, 11, 30), date(2026, 12, 6),
                                                                           True, "week"))):
            p.start()
            self.addCleanup(p.stop)

    def test_read_and_none_is_zero(self):
        with mock.patch.object(server, "period_rows", rows):
            d = server._dashboard_build("SALT", D, "", "week", remember=False)
        self.assertEqual((d["operations"]["open_orders"], d["operations"]["pending_invoice_value"]), (0, 0))
        self.assertFalse(d["operations"]["po_error"])

    def test_order_list_not_read(self):
        self.c.purchase_order_list.side_effect = server.BCError("PurchaseOrderList: timeout")
        with mock.patch.object(server, "period_rows", rows):
            d = server._dashboard_build("SALT", D, "", "week", remember=False)
        self.assertTrue(d["operations"]["po_error"])
        self.assertIn("the open purchase orders", [x["source"] for x in d["meta"]["partial"]])

    def test_operations_not_read_is_none_not_zero(self):
        with mock.patch.object(server, "period_rows", no_vendor):
            d = server._dashboard_build("SALT", D, "", "week", remember=False)
        ops = d["operations"]
        self.assertIsNone(ops["open_orders"])
        self.assertIsNone(ops["pending_invoice_value"])
        self.assertTrue(ops["po_error"])
        self.assertTrue(any("operations" in x["source"] for x in d["meta"]["partial"]))


if __name__ == "__main__":
    unittest.main()
