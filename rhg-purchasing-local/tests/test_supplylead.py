"""Import or local, and the import lead time from the purchase order to its receipt (Geri, 11 Dec 2026)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import history
import supplylead


def test_vendor_leads_median_of_the_last_kept_between_30_and_45():
    rec = [{"vendor_no": "F1643", "order_date": "2026-09-01", "received": "2026-10-09"},    # 38
           {"vendor_no": "F1643", "order_date": "2026-10-01", "received": "2026-11-06"},    # 36
           {"vendor_no": "F1643", "order_date": "2026-11-02", "received": "2026-12-12"},    # 40
           {"vendor_no": "F0345", "order_date": "2026-11-01", "received": "2026-11-20"},    # 19 → 30
           {"vendor_no": "F9", "order_date": "2026-01-01", "received": "2026-04-01"},       # 90 → 45
           {"vendor_no": "F8", "order_date": "x", "received": "2026-04-01"}]
    L = supplylead.vendor_leads(rec)
    assert L["F1643"] == {"days": 38, "measured": 38, "orders": 3}
    assert L["F0345"]["days"] == 30 and L["F0345"]["measured"] == 19 and L["F9"]["days"] == 45 and "F8" not in L


def test_classify_by_the_main_vendor_of_six_months():
    R = lambda kind, day, v, item, bq: (kind, "D", day, v, "EUR", item, "", bq, bq * 10, 1)   # noqa: E731
    rows = [R("inv", "2026-07-07", "F1643", "KR4113E", 460), R("inv", "2026-08-10", "F0345", "KR4113E", 600),
            R("inv", "2026-09-01", "L001", "KR4113E", 50), R("cr", "2026-09-02", "F1643", "KR4113E", 100),
            R("inv", "2026-11-01", "L001", "A6041", 30), R("inv", "2026-11-04", "L002", "A6041", 40),
            R("inv", "2026-11-08", "L002", "A6041", 40)]
    out = supplylead.classify(rows, {"F1643", "F0345"}, {"F0345": {"days": 33}}, window_days=182)
    k = out["KR4113E"]
    assert k["kind"] == "import" and k["vendor"] == "F0345" and k["lead"] == 33 and k["lead_measured"] is True
    assert k["deliveries"] == 2 and k["cycle"] == 91.0
    a = out["A6041"]
    assert a["kind"] == "local" and a["vendor"] == "L002" and a["lead"] is None and a["deliveries"] == 3


def test_orders_followed_give_their_receipts(tmp_path, monkeypatch):
    monkeypatch.setattr(history, "HISTORY_FILE", tmp_path / "h.json")
    po = {"no": "300279", "status": "Released", "received_not_invoiced": 0, "vendor_no": "F1643", "order_date": "2026-11-02",
          "location": "MAGAZINE"}
    history.track_orders("SALT", [po])
    assert history.receipts("SALT") == []
    history.track_orders("SALT", [dict(po, received_not_invoiced=1000)])
    r = history.receipts("SALT")
    assert r[0]["no"] == "300279" and r[0]["order_date"] == "2026-11-02" and r[0]["vendor_no"] == "F1643"
