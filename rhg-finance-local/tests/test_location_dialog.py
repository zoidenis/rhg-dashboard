"""The location dialog of Finance and Sales (design standard v1.1, 18 Dec 2026): the three answers it reads (the
registry, Finance → Location intelligence, Sales) are cut to a person limited to one location, so the dialog of that
person can only find that place; and the Finance parts carry the time they were read."""
import time
from datetime import date
from unittest import mock

import access
import finloc
import locintel
import server

REG = [{"ref": "SALT-TR", "name": "SALT Tirana", "bc": "SALT1", "dept": "SALT1", "company": "SALT", "inactive": False},
       {"ref": "LIFT", "name": "LIFT", "bc": "LIFT", "dept": "LIFT", "company": "SALT", "inactive": False}]
ONE = {"scope": {"companies": ["SALT"], "locations": {"SALT": ["SALT1"]}}}


def test_registry_and_finance_locations_hold_the_own_location_only():
    with mock.patch.object(locintel, "registry", lambda *a, **k: REG):
        reg = server.access.filter_payload({"company": "SALT", "locations": REG}, ONE, "SALT", server.scope_expand)
        fin = access.filter_payload({"company": "SALT", "locations": {"SALT1": {"name": "SALT Tirana", "ref": "SALT-TR"},
                                                                       "LIFT": {"name": "LIFT", "ref": "LIFT"}}},
                                    ONE, "SALT", server.scope_expand)
    assert [r["ref"] for r in reg["locations"]] == ["SALT-TR"]
    assert list(fin["locations"]) == ["SALT1"]


def test_sales_holds_the_own_restaurant_only_and_its_totals():
    row = lambda ref, net: {"locRef": ref, "name": ref, "bc": "", "currency": "ALL", "company": "SALT",
                            "cur": dict.fromkeys(server.SALES_KEYS, 0) | {"net": net}, "prev": dict.fromkeys(server.SALES_KEYS, 0)}
    body = {"available": True, "locations": [row("SALT-TR", 100.0), row("LIFT", 900.0)], "days": [], "totals": {}}
    with mock.patch.object(locintel, "registry", lambda *a, **k: REG):
        out = server.sales_cut(body, ONE, "SALT")
    assert [l["locRef"] for l in out["locations"]] == ["SALT-TR"]
    assert out["totals"]["ALL"]["cur"]["net"] == 100.0


def test_ledgers_carry_their_read_time():
    a, b = date(2026, 12, 1), date(2026, 12, 17)
    assert finloc.ledgers_read_at("SALT", a, b) is None
    with finloc._lock:
        finloc._jobs[("SALT", a.isoformat(), b.isoformat())] = {"state": "done", "finished": time.time(), "status": "ready"}
    try:
        assert len(finloc.ledgers_read_at("SALT", a, b)) == 19          # 2026-12-18T07:50:00
    finally:
        with finloc._lock:
            finloc._jobs.pop(("SALT", a.isoformat(), b.isoformat()), None)
