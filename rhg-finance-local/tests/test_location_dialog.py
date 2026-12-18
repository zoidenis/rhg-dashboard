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


# ---- v1.2: the Inventory section reads one location of the stock position
SS = {"available": True, "company": "SALT", "period": ["2026-12-01", "2026-12-17"], "checked_at": "2026-12-18T07:40:00",
      "opening_date": "2026-11-30", "as_of": "2026-12-17", "settled": False, "missing_locations": ["WH-BEV"],
      "totals": {"location_value": 900.0, "location_opening": 800.0},
      "locations": [{"location": "SALT1", "opening": 80.0, "closing": 100.0, "change": 20.0, "change_pct": 25.0, "items": 7,
                     "negative_items": 1, "negative_value": -4.0, "no_cost_items": 0, "share_pct": 11.1},
                    {"location": "LIFT", "opening": 720.0, "closing": 800.0, "change": 80.0, "change_pct": 11.1, "items": 9,
                     "negative_items": 0, "negative_value": 0.0, "no_cost_items": 2, "share_pct": 88.9}]}


def _stock(code):
    with mock.patch.object(server, "stock_summary", lambda *a: SS), \
            mock.patch.object(server, "company_currency", lambda c, s=None: "ALL"), \
            mock.patch.object(server.client, "locations", lambda c, max_age=3600: ["SALT1", "LIFT", "WH-BEV", "EMPTY"]):
        return server.stock_location("SALT", "2026-12-01", "month", code)


def test_stock_location_holds_its_own_figures_only():
    r = _stock("salt1")
    assert r["code"] == "SALT1" and r["location"]["closing"] == 100.0 and r["currency"] == "ALL"
    assert r["opening_date"] == "2026-11-30" and r["as_of"] == "2026-12-17" and r["checked_at"]
    # nothing that tells the company total or another location
    assert "share_pct" not in r["location"] and "totals" not in r and "locations" not in r
    assert "800" not in repr(r) and "900" not in repr(r)


def test_stock_location_tells_zero_from_not_read_and_unknown():
    assert _stock("WH-BEV")["missing"] is True and _stock("WH-BEV")["location"] is None
    empty = _stock("EMPTY")
    assert empty["missing"] is False and empty["unknown"] is False and empty["location"] is None   # read, nothing held: 0
    assert _stock("NOPE")["unknown"] is True


def _handler():
    h = server.Handler.__new__(server.Handler)
    h._scope_filter, h._allowed = None, None
    return h


def test_stock_location_refuses_a_location_outside_the_access():
    with mock.patch.object(locintel, "registry", lambda *a, **k: REG):
        h = _handler()
        assert h._access("/api/stock-summary/location", {"company": "SALT", "code": "SALT1"}, ONE) is None
        assert h._scope_filter is None
        # the restaurant's department and Simphony reference count as the same place
        assert _handler()._access("/api/stock-summary/location", {"company": "SALT", "code": "salt1"}, ONE) is None
        refused = _handler()._access("/api/stock-summary/location", {"company": "SALT", "code": "LIFT"}, ONE)
        assert refused and refused["access"] == "location"
        # the whole stock position stays refused to them
        assert _handler()._access("/api/stock-summary", {"company": "SALT"}, ONE)
