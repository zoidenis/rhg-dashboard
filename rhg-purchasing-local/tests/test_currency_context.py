"""The currency label is held per request: an Albanian and a Kosovo read at the same moment keep their own label
(audit R07, 17 Dec 2026)."""
import threading
import unittest

import currency
import server


class CurrencyPerRequest(unittest.TestCase):
    def test_two_threads_keep_their_label(self):
        seen, gate = {}, threading.Barrier(2)

        def run(code):
            currency.set_current(code)
            gate.wait()                       # both have set theirs before either reads
            seen[code] = currency.money(5)
        ts = [threading.Thread(target=run, args=(c,)) for c in ("ALL", "EUR")]
        [t.start() for t in ts]
        [t.join() for t in ts]
        self.assertEqual(seen, {"ALL": "5 ALL", "EUR": "5 EUR"})

    def test_parallel_jobs_keep_the_request_label(self):
        currency.set_current("EUR")
        out = server.in_parallel({"a": currency.code, "b": currency.code})
        self.assertEqual({k: v[0] for k, v in out.items()}, {"a": "EUR", "b": "EUR"})
        currency.set_current("ALL")


class Periods(unittest.TestCase):
    def test_unreadable_date_is_refused(self):
        for bad in ("2026-13-45", "16/12/2026", "2026-12-01..nope"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                server._period(bad, "week")

    def test_no_date_still_means_today(self):
        self.assertEqual(len(server._period(None, "week")), 6)
        self.assertEqual(len(server._period("2026-12-01..2026-12-16", "range")), 6)


class OrdersInTheirCurrency(unittest.TestCase):
    def test_blank_currency_is_the_company_s(self):
        import operations
        currency.set_current("EUR")
        try:
            pos = operations.purchase_orders([{"Document_Type": "Order", "No": "1", "Amount": 5},
                                              {"Document_Type": "Order", "No": "2", "Amount": 7, "Currency_Code": "usd"}],
                                             {"thresholds": {"receipt_to_invoice_hours": 48, "po_open_days": 30}})
        finally:
            currency.set_current("ALL")
        self.assertEqual(sorted(p["currency"] for p in pos), ["EUR", "USD"])


if __name__ == "__main__":
    unittest.main()
