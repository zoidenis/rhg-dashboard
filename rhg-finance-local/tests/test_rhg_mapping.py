"""RHG's KPI mapping proposal (18 Dec 2026): every account RHG posts to or holds a balance on is in a line, so the
balance sheet balances and the P&L lines add up to the net profit (the accounts of the "mapping incomplete" note)."""
import unittest

import kpilib

M = {"rules": kpilib.RHG_MODEL}
WHERE = {
    "60126": "cogs", "61502": "opex", "6808": "da", "6811": "da", "6812": "da", "68131": "da", "68135": "da",
    "6815": "da", "68181": "da", "68182": "da", "6813": "da", "767": "finance",
    "401001": "payables", "401002": "payables", "401": "payables", "40102": "ic_liabilities", "40201": "ic_liabilities",
    "438": "ic_liabilities", "427": "related_assets", "45102": "related_assets", "4681": "loans", "4682": "loans",
    "469": "other_assets", "470": "other_assets", "4381": "other_liabilities", "455": "other_liabilities",
    "481": "other_liabilities", "68188": "opex",
}


class RHGMapping(unittest.TestCase):
    def test_each_account_in_its_line(self):
        line_of = kpilib.classifier(M)
        self.assertEqual({no: line_of(no) for no in WHERE}, WHERE)

    def test_a_balanced_trial_balance_balances(self):
        # a trial balance summing to zero over the accounts the note listed: assets = liabilities + equity, and the
        # P&L lines add up to the net profit
        tb = {"512": 100.0, "469": 160.0, "427": 3.0, "45102": 8.0, "401001": -1.0, "455": -183.0, "4681": -17.0,
              "481": -6.0, "438": 1.0, "101": -50.0, "704": -200.0, "6808": 21.0, "68181": 30.0, "60126": 1.0,
              "61502": 5.0, "767": -1.0, "6011": 129.0}
        assert abs(sum(tb.values())) < 1e-9
        rows = [{"No": no, "Name": no, "Account_Type": "Posting", "Net_Change": v, "Balance_at_Date": v,
                 "Income_Balance": "Income Statement" if no[0] in "67" else "Balance Sheet"} for no, v in tb.items()]
        self.assertEqual(kpilib.bs_lines(rows, M)["totals"]["difference"], 0.0)
        P = kpilib.pl_lines(rows, M)
        self.assertEqual(([u for u in P["unmapped"] if u[2]], round(P["check"], 2)), ([], 0.0))


if __name__ == "__main__":
    unittest.main()
