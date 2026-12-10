import bankgl


def _e(no, tx, bank, name, day, lcy, own=None, ccy=""):
    return {"Entry_No": no, "Transaction_No": tx, "Bank_Account_No": bank, "Bank_Account_Name": name,
            "Posting_Date": day, "Currency_Code": ccy, "Amount": lcy if own is None else own, "Amount_LCY": lcy}


ROWS = [
    _e(1, 10, "A001", "ARKA QENDRORE ALL", "2026-11-01", 8000000),
    _e(2, 11, "A005", "Arka Green Coast ALL", "2026-11-02", 101913.99),
    _e(3, 12, "A001", "ARKA QENDRORE ALL", "2026-12-02", 38229.87),
    _e(4, 13, "ARKA-SALT", "Arka shitjesh SALT Tirana", "2026-12-06", -382894),
    _e(5, 14, "POS-RAIF", "POS Raiffeisen - kalimtare", "2026-11-03", 500), _e(6, 15, "POS-RAIF",
                                                                              "POS Raiffeisen - kalimtare",
                                                                              "2026-11-04", -500),
    _e(7, 16, "POS-RAIF", "POS Raiffeisen - kalimtare", "2026-12-01", 3785526),
    _e(8, 17, "A001", "ARKA QENDRORE ALL", "2026-12-20", 999),          # after the date asked
]
# the G/L side: same transaction, same amount; transaction 12 is a transfer A001 ← 512400 (the other side differs)
GL = [{"Transaction_No": 10, "G_L_Account_No": "513400", "Amount": 8000000},
      {"Transaction_No": 10, "G_L_Account_No": "411", "Amount": -8000000},
      {"Transaction_No": 11, "G_L_Account_No": "513400", "Amount": 101913.99},
      {"Transaction_No": 12, "G_L_Account_No": "513400", "Amount": 38229.87},
      {"Transaction_No": 12, "G_L_Account_No": "512400", "Amount": -38229.87},
      {"Transaction_No": 13, "G_L_Account_No": "53102", "Amount": -382894},
      {"Transaction_No": 16, "G_L_Account_No": "5821", "Amount": 3785526},
      {"Transaction_No": 17, "G_L_Account_No": "513400", "Amount": 999}]


def _cash():
    return {"accounts": [{"account": "513400", "name": "ARKA ALL", "balance": 8140143.86 + 5, "movement": 0},
                         {"account": "53102", "name": "Arka SALT Tirana", "balance": -382894, "movement": 0},
                         {"account": "5821", "name": "POS Raiffeisen - kalimtare", "balance": 3785526, "movement": 0},
                         {"account": "581", "name": "Xhirime të brendëshme", "balance": -7962444.7, "movement": 0}]}


def test_links_each_bank_account_to_its_gl_account_and_splits_the_shared_one():
    banks = bankgl.summarise(ROWS)
    links = bankgl.link(banks, GL)
    assert links == {"A001": "513400", "A005": "513400", "ARKA-SALT": "53102", "POS-RAIF": "5821"}
    cash = bankgl.split(_cash(), {"banks": banks, "links": links}, "2026-12-10",
                        [{"Bank_Account_No": "A001", "Amount_LCY": 38229.87}], 50000)
    a = cash["accounts"][0]
    assert [(b["no"], b["balance"]) for b in a["banks"]] == [("A001", 8038229.87), ("A005", 101913.99)]
    assert a["banks"][0]["movement"] == 38229.87 and a["direct"] == 5.0
    codes = {c["code"]: c for c in cash["checks"]}
    assert set(codes) == {"cash-shared-513400", "cash-direct-513400", "cash-negative-ARKA-SALT",
                          "cash-transit-POS-RAIF", "cash-transit-581"}
    assert codes["cash-negative-ARKA-SALT"]["severity"] == "critical"
    assert "since 2026-12-01" in codes["cash-transit-POS-RAIF"]["title"]
    assert cash["checks"][0]["severity"] == "critical" and cash["by_bank"]["ready"]


def test_before_the_first_read_the_screen_says_so_and_checks_nothing():
    cash = bankgl.split(_cash(), None, "2026-12-10", [], 50000)
    assert cash["checks"] == [] and cash["by_bank"]["ready"] is False and "banks" not in cash["accounts"][0]


def test_a_foreign_currency_box_at_cents_below_zero_is_not_flagged():
    rows = [_e(1, 1, "A007", "Arka Green Coast EUR", "2026-11-01", -1.81, own=-0.02, ccy="EUR")]
    banks = bankgl.summarise(rows)
    cash = {"accounts": [{"account": "531401", "name": "ARKA EURO", "balance": -1.81, "movement": 0}]}
    bankgl.split(cash, {"banks": banks, "links": {"A007": "531401"}}, "2026-12-10", [], 50000)
    assert cash["checks"] == [] and cash["accounts"][0]["banks"][0]["balance_own"] == -0.02
