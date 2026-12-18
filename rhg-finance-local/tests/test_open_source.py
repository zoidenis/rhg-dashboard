"""Action Center → Open source (design standard v1.4, 18 Dec 2026): each register item says, from its structured
fields only, which section opens it, for which place and dates; the Purchasing register's copy does the same."""
import re
from pathlib import Path

import exreg


def item(source, subject, location="SALT-BLL", kind="", extra=None, last="2026-12-17T06:00:00", status="Open", title="x"):
    return {"source": source, "subject": subject, "location": location, "kind": kind, "extra": extra or {},
            "last_seen": last, "status": status, "title": title, "detail": "y"}


def test_negative_stock_opens_inventory_at_the_balance_date():
    e = exreg.evidence(item("negative_stock", "A101", extra={"as_of": "2026-12-11"}))
    assert (e["section"], e["key"], e["locs"], e["from"], e["to"], e["doc"]) == ("inv", "bc", ["SALT-BLL"], "2026-12-11", "2026-12-11", "A101")
    # an item recorded before the date was kept: the day the control last found it
    assert exreg.evidence(item("negative_stock", "A1"))["from"] == "2026-12-17"


def test_the_title_never_decides():
    # a title that names another place or source changes nothing
    a = exreg.evidence(item("negative_stock", "A1", extra={"as_of": "2026-12-11"}, title="Sales drop at LIFT, invoice without PO"))
    assert (a["section"], a["locs"]) == ("inv", ["SALT-BLL"])
    assert exreg.evidence(item("manual", "x", title="Negative stock at SALT-BLL"))["section"] == ""


def test_each_type():
    E = lambda *a, **k: exreg.evidence(item(*a, **k))
    assert E("sales_rec", "2026-12-16 not_posted")["section"] == "sal" and E("sales_rec", "2026-12-16 x")["key"] == "any"
    assert E("sales_rec", "item 1234", location="")["section"] == ""                    # a mapping: company-wide
    assert E("receipts_rec", "2026-12-15 CARD", location="SALT1", kind="not_received")[["section", "key"][0]] == "fin"
    assert E("receipts_rec", "tips 2026-12-01", location="SALT1", kind="tips")["section"] == ""
    assert E("discharge", "A1")["section"] == "" and E("discharge", "A1", extra={"from": "2026-12-01", "to": "2026-12-17"})["section"] == "inv"
    dq = E("data_quality", "2026-11 late 601", location="")
    assert (dq["section"], dq["view"], dq["from"], dq["to"]) == ("view", "gaps", "2026-11-01", "2026-11-30")
    assert E("statements", "pl-x", location="")["view"] == "pl"
    assert E("ap_ar", "ap-overdue", location="")["view"] == "ap" and E("ap_ar", "ap-overdue", location="", status="Closed")["section"] == ""
    po = E("orders", "po-invoice-PO1", location="LIFT", extra={"document": "PO1"})
    assert (po["section"], po["from"], po["to"], po["vs_from"], po["vs_to"]) == ("pur", "2026-12-01", "2026-12-17", "2026-11-01", "2026-11-17")
    pr = E("prices", "price-A100-2026-12-01", location="", extra={"locations": ["SALT-BLL", "LIFT"], "period": "2026-12-01"})
    assert pr["locs"] == ["SALT-BLL", "LIFT"] and pr["loc"] == ""                         # one link each, none chosen
    inv = E("invoices", "late-PI9", extra={"posting": "2026-12-09", "locations": ["CK"]})
    assert (inv["section"], inv["locs"], inv["from"]) == ("pur", ["CK"], "2026-12-09")
    assert E("invoices", "noloc-PI9", extra={"posting": "2026-12-09"})["section"] == ""
    assert E("requisitions", "req-1")["section"] == "" and E("requisitions", "req-1")["reason"]


def test_producers_keep_their_dates():
    f = exreg.from_negative({"as_of": "2026-12-11", "lines": [{"item": "A1", "owner": "stock", "location": "CK", "desc": "x", "qty": -1,
                                                                 "unit": "kg", "cause": "c", "why": "w", "days": 2, "value": -5}]})
    assert f[0]["extra"] == {"as_of": "2026-12-11"}
    d = exreg.from_discharge({"from": "2026-12-01", "as_of": "2026-12-17", "interventions": [
        {"item": "A1", "status": "over", "location": "CK", "desc": "x", "action": "a", "value": 5}]})
    assert d[0]["extra"] == {"from": "2026-12-01", "to": "2026-12-17"}


def test_the_purchasing_register_has_the_same_function():
    block = lambda p: re.search(r"# -{60,} where an item opens.*?\n# -{60,} the owners' daily email", p.read_text(), re.S).group(0)
    here = Path(exreg.__file__)
    assert block(here) == block(here.parent.parent / "rhg-purchasing-local" / "exreg.py")
