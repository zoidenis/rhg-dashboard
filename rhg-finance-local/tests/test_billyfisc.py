"""The fiscalization of each invoice (QA Dec 2026, the SelfCare anomaly of November): time, delay, status, business day,
and the Simphony check shown with it."""
from datetime import date, datetime

import billy
import billyrec

S = billyrec.settings_of({"billy_rec": {"allday": "OPA_TIA"}})


def test_an_invoice_fiscalized_four_days_late_is_late_with_its_delay():
    # T1: 161887/2026/ze224sq836, issued 24.11 13:22:10, fiscalized 28.11 13:03:13
    i = {"fic": "f1", "issue": "2026-11-24T13:22:10", "sent": "2026-11-28T13:03:13"}
    fisc, delay, st = billyrec.fiscal_of(i, S)
    assert fisc == "2026-11-28T13:03:13" and st == "late" and round(delay / 60, 1) == 95.7
    assert billyrec.fiscal_of({"fic": "f", "issue": "2026-11-24T13:22:10", "sent": "2026-11-24T13:22:40"}, S)[2] == "ok"
    assert "fisc_late" in billyrec.book_row(dict(i, total=11430, wo_vat=9525, vat=1905), S)[1]


def test_without_a_fic_refused_waiting_or_without():
    now = datetime(2026, 11, 25, 12).timestamp()
    assert billyrec.fiscal_of({"fic": "", "issue": "2026-11-24T13:00:00", "err": "TCR not found"}, S, now)[2] == "refused"
    assert billyrec.fiscal_of({"fic": "", "issue": "2026-11-24T13:00:00"}, S, now)[2] == "waiting"
    assert billyrec.fiscal_of({"fic": "", "issue": "2026-11-20T13:00:00"}, S, now)[2] == "no_fic"


def test_the_business_day_runs_from_five_except_where_open_all_night():
    assert billyrec.business_day("2026-11-28T04:59:00") == "2026-11-27"
    assert billyrec.business_day("2026-11-28T05:00:00") == "2026-11-28"
    assert billyrec.is_allday({"loc": "OPA_TIA", "tcr": "ex458hl086"}, S)
    assert billyrec.business_day("2026-11-28T03:00:00", billyrec.is_allday({"loc": "OPA_TIA"}, S)) == "2026-11-28"


def test_a_check_open_overnight_is_flagged():
    # T8: check 5463, opened 27.11 21:35, closed 28.11 16:07
    c = billyrec.check_info({"num": 5463, "opn": "2026-11-27T21:35:00", "clsd": "2026-11-28T16:07:00", "day": "2026-11-28", "emp": 12})
    assert c["chk_long"] and c["chk_open_h"] == 18.53 and c["chk_day"] == "2026-11-28"


def test_the_kind_of_document_when_billy_does_not_name_it():
    assert billyrec.doc_type_of({"corr": True}) == "Korrigjuese"
    assert billyrec.doc_type_of({"refs": ["X"]}) == "Përmbledhëse"
    assert billyrec.doc_type_of({"buyer_type": "NUIS", "buyer_id": "L91520027A"}) == "B2B"
    assert billyrec.doc_type_of({"total": 100}) == "Normale"


def test_billy_subsequent_delivery_and_the_days_read_again(tmp_path, monkeypatch):
    c = billy.compact({"iic": "a", "isSubseqDeliv": "true", "subseqDelivType": "TECHNICALERROR", "issueDateTime": "2026-11-24T13:22:10+01:00"}, "bridge")
    assert c["subseq"] is True and c["subseq_type"] == "TECHNICALERROR"
    assert billy.compact({"iic": "a"}, "bridge")["subseq"] is None
    # a day five days old marked final by the old rule (two days) is read again; one past REREAD_DAYS is not
    monkeypatch.setattr(billy, "DB_PATH", tmp_path / "b.db")
    monkeypatch.setattr(billy, "_conn", None)
    calls = []
    monkeypatch.setattr(billy, "_post", lambda acct, name, body: calls.append(body) or [])
    acct = {"nuis": "L91520027A"}
    today = date(2026, 12, 10)
    with billy._db_lock:
        billy._db().execute("INSERT INTO days VALUES (?,?,?,?,?,?)", ("L91520027A", "bridge", "2026-12-05", 1, 0, 3))
        billy._db().execute("INSERT INTO days VALUES (?,?,?,?,?,?)", ("L91520027A", "bridge", "2026-11-20", 1, 0, 3))
    billy.read_day(acct, "bridge", date(2026, 12, 5), today)
    billy.read_day(acct, "bridge", date(2026, 11, 20), today)
    assert len(calls) == 1
    billy.read_day(acct, "bridge", date(2026, 11, 20), today, force=True)
    assert len(calls) == 2
