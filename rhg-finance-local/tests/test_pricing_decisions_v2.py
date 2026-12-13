"""Price simulator v2.1 (pricing_decisions.py): one line's decision, its effects and its reasons."""
import pytest

import pricing_decisions as pd
import pricesim

P = dict(pd.DEFAULTS)


def line(**k):
    x = {"key": "1|EAT IN", "mi": 1, "name": "Ribeye", "cls": "star", "channel": "EAT IN", "delivery": False,
         "units": 100, "rung": 100, "net": 100 * 1000 / 1.2, "vat": 20.0, "vat_mixed": False, "emc": 1000.0,
         "emc_prices": [1000.0], "cost": 250.0, "commission_pct": None, "commission_base": "vat", "extra_cost": 0.0,
         "comps_verified": [], "comps_unverified": 0, "el_measured": None}
    x.update(k)
    return x


def test_vat_20_to_21_at_the_same_gross_price_only_the_vat_moves():
    d = pd.decide(line(new_price=1000.0), P)
    e = d["effects"]
    assert d["vat_future"] == 21.0 and e["price_effect"] == 0
    assert e["vat_effect"] == pytest.approx(100 * (1000 / 1.21 - 1000 / 1.2), abs=0.01)     # ≈ −688.7
    assert e["fixed_volume"] == e["vat_effect"]


def test_the_proposal_passes_the_vat_on_rounded_up_to_the_step():
    d = pd.decide(line(), P, step=10)
    assert d["status"] == "review" and d["proposed"] == 1010.0                  # 1000 × 1.21 / 1.20 = 1008.3 → 1010
    assert d["effects"]["vat_effect"] < 0 < d["effects"]["price_effect"]
    assert d["effects"]["break_even_pct"] is not None and d["effects"]["break_even_pct"] > 0
    assert set(d["scenarios"]) == {"base", "stress"}                           # no measured elasticity
    assert d["scenarios"]["stress"]["units"] < d["scenarios"]["base"]["units"] < 100


def test_outside_albania_no_vat_change_and_nothing_to_do():
    d = pd.decide(line(), dict(P, vat_on=False))
    assert d["status"] == "hold" and d["proposed"] == 1000.0 and d["effects"]["vat_effect"] == 0


def test_the_cost_target_moves_the_price_no_more_than_the_largest_step():
    d = pd.decide(line(cost=450.0), P, step=10)                                 # 45% of the net: above 32%
    assert d["proposed"] == 1080.0                                             # capped at +8%
    assert any(r["code"] == "cost_target" for r in d["reasons"])


def test_discounts_and_combos_stay_in_the_realised_price():
    # sold on average at 900 with VAT (discounts) against a menu price of 1000: only the menu price change moves it
    d = pd.decide(line(net=100 * 900 / 1.2, new_price=1100.0), dict(P, vat_on=False))
    assert d["realised_gross"] == 900.0
    assert d["effects"]["unit_new"] == pytest.approx(1000 / 1.2 - 250, abs=0.01)


def test_blocked_and_needs_input():
    assert pd.decide(line(vat=None), P)["reasons"][0]["code"] == "no_vat"
    assert pd.decide(line(vat_mixed=True), P)["status"] == "blocked"
    assert pd.decide(line(cost=None), P)["reasons"][0]["code"] == "no_cost"
    m = pd.decide(line(emc_prices=[530.0, 590.0]), P)
    assert m["status"] == "blocked" and m["reasons"][0]["code"] == "mixed_emc"
    assert pd.decide(line(emc=None), P)["status"] == "blocked"
    w = pd.decide(line(channel="DE - WOLT", delivery=True), P)
    assert w["status"] == "needs_input" and w["reasons"][0]["code"] == "no_commission"


def test_a_delivery_line_with_the_commission_typed():
    w = pd.decide(line(channel="DE - WOLT", delivery=True, commission_pct=30, new_price=1000.0), dict(P, vat_on=False))
    assert w["effects"]["unit_now"] == pytest.approx(1000 / 1.2 - 300 - 250, abs=0.01)
    on_net = pd.decide(line(delivery=True, commission_pct=30, commission_base="net", new_price=1000.0), dict(P, vat_on=False))
    assert on_net["effects"]["unit_now"] == pytest.approx(1000 / 1.2 * 0.7 - 250, abs=0.01)
    assert any(r["code"] == "partial" for r in w["reasons"])


def test_delivery_keeps_the_contribution_of_eating_in_within_the_step():
    lines = [line(), line(key="1|WOLT", channel="WOLT", delivery=True, commission_pct=30)]
    eat, wolt = pd.decide_all(lines, dict(P, vat_on=False), 10, "EAT IN")
    assert eat["status"] == "hold" and wolt["proposed"] == 1080.0
    assert any(r["code"] == "delivery_parity" for r in wolt["reasons"])


def test_competitors_only_when_verified():
    d = pd.decide(line(cost=450.0, comps_unverified=3), P, 10)
    assert d["proposed"] == 1080.0 and any(r["code"] == "comp_unverified" for r in d["reasons"])
    c = pd.decide(line(cost=450.0, comps_verified=[1000.0]), P, 10)
    assert c["proposed"] == 1050.0                                             # capped at the median + 5%


def test_the_measured_elasticity_only_with_enough_behind_it():
    few = pd.decide(line(el_measured={"value": -0.5, "events": 1, "units": 500}), P)
    assert "measured" not in few["scenarios"]
    ok = pd.decide(line(el_measured={"value": -0.5, "events": 2, "units": 120}), P)
    assert ok["scenarios"]["measured"]["elasticity"] == -0.5


def test_euro_step_and_totals():
    d = pd.decide_all([line(emc=10.0, net=100 * 10 / 1.2, cost=2.0)], P, 0.1)
    assert d[0]["proposed"] == 10.1                                            # 10.083 → 10.10
    t = pd.totals(d + [dict(pd.decide(line(cost=None), P), key="x")])
    assert t["decided"] == 1 and t["by_status"]["blocked"] == 1 and t["vat_effect"] < 0


def test_preview_overrides_from_the_page():
    lines = [line(), line(key="1|WOLT", channel="WOLT", delivery=True)]
    r = pricesim.preview(lines, {"1|WOLT": {"commission_pct": "30", "commission_base": "vat"}, "1|EAT IN": {"new_price": 1100}},
                         {"vat_on": True}, 10, "EAT IN")
    st = {d["key"]: d for d in r["decisions"]}
    assert st["1|WOLT"]["status"] == "review" and st["1|EAT IN"]["new_price"] == 1100.0
    assert r["totals"]["decided"] == 2


def test_a_v2_scenario_keeps_vat_commission_and_approval(tmp_path, monkeypatch):
    monkeypatch.setattr(pricesim, "SCEN_FILE", tmp_path / "s.json")
    monkeypatch.setattr(pricesim.store, "audit", lambda *a, **k: None)
    body = {"name": "SALT VAT 2027", "v2": {"location": "SALT", "vat_on": True, "vat_from": 20, "vat_to": 21, "vat_date": "2027-01-01",
                                            "lines": {"1|WOLT": {"commission_pct": 30, "commission_base": "net", "approval": "approved"},
                                                      "1|EAT IN": {"new_price": 1010, "approval": "applied"}}}}
    s = pricesim.save_scenario(body, "geri")
    assert s["version"] == 1 and s["v2"]["lines"]["1|WOLT"] == {"commission_pct": 30, "commission_base": "net", "approval": "approved"}
    s2 = pricesim.save_scenario(dict(body, id=s["id"]), "geri")
    assert s2["version"] == 2 and s2["v2"]["vat_date"] == "2027-01-01"
