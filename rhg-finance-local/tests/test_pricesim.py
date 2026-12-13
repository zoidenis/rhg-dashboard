"""Sales → Price simulator (pricesim.py): the suggested price by class, channel and competitors; the effect of a new
price; the competitors' price files; the base by channel (Geri, 24 Nov 2026)."""
import io

import pytest

import chanprof
import menueng
import pricesim
import simphony

P = dict(pricesim.DEFAULTS)


def test_star_small_rise_rounded_up():
    p, why = pricesim.suggest("star", 500, 120, 20, P=P, step=10)
    assert p == 520 and "Star" in why[0]                     # 500 × 1.04 = 520


def test_plowhorse_towards_the_cost_target_one_step_at_a_time():
    # cost 200 without VAT, target 32% → 625 without VAT = 750 with 20% VAT; at most 8% at once: 600 → 648 → 650
    p, why = pricesim.suggest("plowhorse", 600, 200, 20, target=32, P=P, step=10)
    assert p == 650 and any("cost target" in w for w in why)


def test_puzzle_dearer_than_competitors_is_lowered():
    p, _ = pricesim.suggest("puzzle", 700, 100, 20, comps=[560, 600, 640], P=P, step=10)
    assert p == 640                                          # median 600 + 5% = 630, but at most 8% at once: 644 → 640
    p2, _ = pricesim.suggest("puzzle", 600, 100, 20, comps=[600], P=P, step=10)
    assert p2 == 600


def test_competitor_cap_and_cost_floor():
    p, why = pricesim.suggest("star", 500, 120, 20, comps=[480, 500, 505], P=P, step=10)
    assert p == 520 and not any("Capped" in w for w in why)  # median 500 + 5% = 525: 520 stays under it
    p, _ = pricesim.suggest("star", 500, 120, 20, comps=[470, 480, 490], P=P, step=10)
    assert p == 500                                          # capped at 480 × 1.05 = 504: less than half a step, hold


def test_delivery_keeps_the_margin_of_eating_in():
    # eat in 500 with VAT = 416.67 without; Wolt 30% on the sales with VAT: a = 1/1.2 − 0.3 = 0.5333 → 781; at most 8%
    p, why = pricesim.suggest("star", 500, 120, 20, k=0.30, base="vat", eat_ex=500 / 1.2, P=P, step=10)
    assert p == 540 and any("Delivery" in w for w in why)


def test_effect_of_a_price():
    e = pricesim.effect(100, 500, 550, 150, 20, el=-1.0)
    assert round(e["new_qty"], 2) == round(100 * (550 / 500) ** -1, 2)
    assert round(e["cm_unit"], 2) == round(500 / 1.2 - 150, 2)
    assert e["be_pct"] < 0                                   # a dearer price can lose some items and keep the margin


def test_parse_csv_and_match():
    data = "Competitor;Our brand;Channel;Item;Price;Our item\nX;OPA;DE-Wolt;Pita gyros pule;450;\nX;OPA;;Something else;300;10025033\nX;SALT;;Pizza;900;\n".encode()
    rows = pricesim.parse("x.csv", data)
    assert [r["channel"] for r in rows] == ["DE-WOLT", "", ""] and rows[0]["price"] == 450
    items = [{"mi": 10025002, "name": "Pita Gyros Pule"}, {"mi": 10025033, "name": "Truffle Gyros"}]
    m, unmatched = pricesim.match(rows, items, ["OPA"])
    assert [r["price"] for r in m[10025002]] == [450] and [r["price"] for r in m[10025033]] == [300]
    assert unmatched == []                                   # SALT's row is another brand, left out


def test_template_reads_back():
    rows = pricesim.parse("t.xlsx", pricesim.template_xlsx())
    assert len(rows) == 2 and rows[0]["channel"] == "DE-WOLT"


@pytest.fixture
def base(tmp_path, monkeypatch):
    monkeypatch.setattr(pricesim, "COMP_FILE", tmp_path / "c.json")
    monkeypatch.setattr(pricesim, "PARAMS_FILE", tmp_path / "p.json")
    monkeypatch.setattr(pricesim, "SCEN_FILE", tmp_path / "s.json")
    monkeypatch.setattr(pricesim.store, "audit", lambda *a, **k: None)
    an = {"title": "OPA", "level": "brand", "key": "OPA", "currency": "ALL", "converted": False, "settings": {"target": 32.0},
          "selection": [{"ref": "OPA_B", "name": "OPA Bllok", "currency": "ALL"}], "brands": ["OPA"], "locations": [],
          "labels": menueng.LABEL, "period": {"from": "2026-11-01", "to": "2026-11-30", "days": 30}, "read_at": "x",
          "items": [{"mi": 1, "name": "Pita Gyros Pule", "section": "PITA", "family": "PITA", "major": "FOOD", "cls": "star",
                     "cost": 120.0, "qty": 100, "combo_qty": 0, "net": 41667, "emc_incl": 400.0}]}
    calls = []
    monkeypatch.setattr(menueng, "analyse", lambda *a, **k: calls.append(a[1:3]) or an)
    monkeypatch.setattr(pricesim.locintel, "registry", lambda settings=None: [
        {"ref": "OPA_B", "brand": "OPA", "price_group": "OPA"}, {"ref": "OPA_TI", "brand": "OPA", "price_group": "OPA · AIRPORT"}])
    monkeypatch.setattr(menueng, "items_by_order_type", lambda ref, a, b: [("2026-11-02", 1, 1, 33333.3, 80, 0), ("2026-11-02", 2, 1, 7000, 20, 0)])
    monkeypatch.setattr(simphony, "order_type_dims", lambda ref: {1: "Eat in", 2: "DE-Wolt"})
    monkeypatch.setattr(chanprof, "load_config", lambda: {"vat_pct": 20, "channels": {"DE-WOLT": {"commission_pct": 30, "commission_base": "vat"}}})
    ds = {"locations": [{"ref": "OPA_B", "name": "OPA Bllok", "brand": "OPA", "currency": "ALL"},
                        {"ref": "OPA_TI", "name": "OPA · TIA Airport", "brand": "OPA", "currency": "ALL"}], "_calls": calls,
          "rows": {"OPA_B": [{"mi": 1, "vat": 20.0}]}, "period": an["period"], "errors": []}
    return ds


def test_build_by_channel(base):
    pricesim.import_competitors("c.csv", "Competitor,Our brand,Channel,Item,Price\nY,OPA,DE-Wolt,Pita gyros pule,470\n".encode(), "geri")
    r = pricesim.build(base, "brand", "OPA")
    assert r["eat_in"] == "EAT IN" and {c["channel"]: c["delivery"] for c in r["channels"]} == {"EAT IN": False, "DE-WOLT": True}
    ch = r["items"][0]["channels"]
    assert ch["EAT IN"]["price"] == 500.0 and ch["DE-WOLT"]["price"] == 420.0
    assert ch["EAT IN"]["suggested"] == 520                  # Star: +4%
    # Wolt: parity would need 781, the step allows 8%: 453.6 → 460, under the competitor cap (470 + 5%)
    assert ch["DE-WOLT"]["suggested"] == 460 and ch["DE-WOLT"]["comp_median"] == 470
    assert r["competitors"]["matched"] == 1


def test_scenarios(base):
    s = pricesim.save_scenario({"name": "Wolt +8%", "changes": {"1|DE-WOLT": 460}}, "geri")
    assert pricesim.load_scenarios()[0]["changes"] == {"1|DE-WOLT": 460.0}
    with pytest.raises(ValueError):
        pricesim.delete_scenario(s["id"], "other")
    assert pricesim.delete_scenario(s["id"], "geri")
    with pytest.raises(ValueError):
        pricesim.save_scenario({"name": "empty", "changes": {}}, "geri")


def test_no_suggestion_that_earns_less_at_the_elasticity():
    # a Dog with a cheap cost: 8% dearer at −1.68 sells ~12% fewer and earns less margin: hold
    p, why = pricesim.suggest("dog", 800, 149, 20, k=0.30, base="vat", target=32, eat_ex=800 / 1.2, P=P, step=10, el=-1.68)
    e0, e1 = pricesim.effect(1, 800, 800, 149, 20, 0.3, "vat", -1.68), pricesim.effect(1, 800, 870, 149, 20, 0.3, "vat", -1.68)
    assert e1["new_cm"] < e0["new_cm"] and p == 800 and "elasticity" in why[-1]
    # a Star at −0.6: +4% earns more, kept
    assert pricesim.suggest("star", 500, 120, 20, P=P, step=10, el=-0.6)[0] == 520


def test_a_scenario_keeps_its_moves(base):
    s = pricesim.save_scenario({"name": "Pita +5%", "changes": {"1|EAT IN": 530},
                                "state": {"cat": {"PITA": 5, "X": "bad"}, "item": {}, "sug": {}, "manual": {}, "channels": ["EAT IN"]}}, "geri")
    assert s["state"]["cat"] == {"PITA": 5.0} and s["state"]["channels"] == ["EAT IN"]


def test_brand_is_its_price_group_and_locations_can_be_chosen(base):
    r = pricesim.build(base, "brand", "OPA")
    assert base["_calls"][-1] == ("locations", "OPA_B") and r["title"] == "OPA (brand)"   # OPA · TIA Airport stays out
    assert r["brands"] == ["OPA", "OPA · AIRPORT"]
    pricesim.build(base, "locations", "OPA_B,OPA_TI")
    assert base["_calls"][-1] == ("locations", "OPA_B,OPA_TI")


def test_menu_engineering_reads_several_locations():
    ds = {"locations": [{"ref": "A", "name": "One", "brand": "X", "currency": "ALL"}, {"ref": "B", "name": "Two", "brand": "X", "currency": "ALL"},
                        {"ref": "C", "name": "Three", "brand": "Y", "currency": "ALL"}],
          "rows": {}, "period": {"from": "2026-11-01", "to": "2026-11-02", "days": 2}, "read_at": "", "errors": []}
    r = menueng.analyse(ds, "locations", "A,C", settings={})
    assert [x["ref"] for x in r["selection"]] == ["A", "C"] and r["title"] == "One, Three"


def test_units_at_no_price_are_left_out(base, monkeypatch):
    # Wolt rang 2,446 Chicken Gyros for 30,575 without VAT (15 lek each with VAT): most inside combo meals at no price
    monkeypatch.setattr(menueng, "items_by_order_type", lambda ref, a, b: [("2026-11-02", 1, 1, 33333.3, 80, 0),
                                                                          ("2026-11-02", 2, 1, 30575, 2446, 0)])
    w = pricesim.build(base, "brand", "OPA")["items"][0]["channels"]["DE-WOLT"]
    assert w["price"] == 400.0 and round(w["qty"]) == 92 and round(w["unpriced"]) == 2354    # 30,575 × 1.2 / 400
    assert "at no price" in w["why"][0]


def test_the_channel_price_from_its_emc_level(base, monkeypatch):
    # every Wolt order is on DE - WOLT; EMC has a price level "Wolt" (480): the units at a price are counted at it
    monkeypatch.setattr(menueng, "items_by_order_type", lambda ref, a, b: [("2026-11-02", 1, 1, 33333.3, 80, 0),
                                                                          ("2026-11-02", 2, 1, 30575, 2446, 0)])
    monkeypatch.setattr(simphony, "menu_item_prices", lambda ref, max_age=3600, history=False: [
        {"num": 1, "rvc": 1, "level": 1, "level_name": "Base", "price": 400.0}, {"num": 1, "rvc": 1, "level": 3, "level_name": "Wolt", "price": 480.0}])
    monkeypatch.setattr(simphony, "rvc_dims", lambda ref: {1: "Restaurant"})
    w = pricesim.build(base, "brand", "OPA")["items"][0]["channels"]["DE-WOLT"]
    assert w["price"] == 480.0 and round(w["qty"]) == 76 and w["menu_source"] == "EMC level Wolt"
    assert pricesim.channel_words("DE - WOLT") == {"WOLT"} and pricesim.channel_words("EAT IN") == set()


def test_delivery_items_are_paired_with_their_eat_in_item():
    assert pricesim.is_del("Chicken Gyros Big DEL") and pricesim.is_del("Pita (DEL)") and not pricesim.is_del("Delight")
    assert pricesim.base_name("Chicken Gyros Big DEL") == "Chicken Gyros Big"


def test_a_del_item_keeps_the_margin_of_its_eat_in_twin(base, monkeypatch):
    an = menueng.analyse(base, "locations", "OPA_B")
    it2 = dict(an["items"][0], mi=2, name="Pita Gyros Pule DEL", emc_incl=440.0)
    monkeypatch.setattr(menueng, "analyse", lambda *a, **k: dict(an, items=an["items"] + [it2]))
    monkeypatch.setattr(menueng, "items_by_order_type", lambda ref, a, b: [("2026-11-02", 1, 1, 33333.3, 80, 0),
                                                                          ("2026-11-02", 2, 2, 7333.3, 20, 0)])
    base["rows"]["OPA_B"].append({"mi": 2, "vat": 20.0})
    r = {i["mi"]: i for i in pricesim.build(base, "brand", "OPA")["items"]}
    assert r[2]["delivery"] and r[2]["twin"] == 1 and r[1]["twin"] == 2
    # 440 on Wolt at 30%: the eat-in margin (500 → 416.67 without VAT) needs 781; the step allows 8%: 475.2 → 480
    assert r[2]["channels"]["DE-WOLT"]["suggested"] == 480 and any("Delivery" in w for w in r[2]["channels"]["DE-WOLT"]["why"])


def test_each_location_at_its_own_price(base, monkeypatch):
    # Chicken Gyros Pita Combo: 530 at OPA Bllok, 590 at OPA Arena; Wolt sells it at Arena only: 590, not the mix
    base["locations"].append({"ref": "OPA_A", "name": "OPA Arena", "brand": "OPA", "currency": "ALL"})
    monkeypatch.setattr(pricesim.locintel, "registry", lambda settings=None: [
        {"ref": "OPA_B", "brand": "OPA", "price_group": "OPA"}, {"ref": "OPA_A", "brand": "OPA", "price_group": "OPA"}])
    an = menueng.analyse(base, "locations", "OPA_B")
    an = dict(an, selection=[{"ref": "OPA_B", "name": "OPA Bllok", "currency": "ALL"}, {"ref": "OPA_A", "name": "OPA Arena", "currency": "ALL"}],
              items=[dict(an["items"][0], emc_incl=541.0)])
    monkeypatch.setattr(menueng, "analyse", lambda *a, **k: an)
    monkeypatch.setattr(menueng, "emc_prices", lambda ref: {1: ({"OPA_B": 530.0, "OPA_A": 590.0}[ref], 530.0)})
    monkeypatch.setattr(simphony, "rvc_dims", lambda ref: {1: "Restaurant"})
    monkeypatch.setattr(simphony, "menu_item_prices", lambda ref, max_age=3600, history=False: [])
    sold = {"OPA_B": [("2026-11-02", 1, 1, 530 / 1.2 * 50, 50, 0)],
            "OPA_A": [("2026-11-02", 1, 1, 590 / 1.2 * 30, 30, 0), ("2026-11-02", 2, 1, 590 / 1.2 * 39, 39, 0)]}
    monkeypatch.setattr(menueng, "items_by_order_type", lambda ref, a, b: sold[ref])
    ch = pricesim.build(base, "brand", "OPA")["items"][0]["channels"]
    assert ch["DE-WOLT"]["price"] == 590.0 and round(ch["DE-WOLT"]["qty"]) == 39 and ch["DE-WOLT"]["menu_price"] == 590.0
    assert [(x["name"], x["price"]) for x in ch["DE-WOLT"]["locs"]] == [("OPA Arena", 590.0)]
    assert ch["EAT IN"]["price"] == 552.5 and ch["EAT IN"]["menu_price"] == 552.5              # 50 at 530 and 30 at 590


def test_a_franchise_is_left_out(base, monkeypatch):
    # OPA Shkodër is a franchise: not in the brand, not in the location box, named in the answer
    base["locations"].append({"ref": "OPA_SK", "name": "OPA Shkodër", "brand": "OPA", "currency": "ALL"})
    monkeypatch.setattr(pricesim.locintel, "registry", lambda settings=None: [
        {"ref": "OPA_B", "brand": "OPA", "price_group": "OPA"}, {"ref": "OPA_SK", "brand": "OPA", "price_group": "OPA", "ownership": "Franchise"}])
    r = pricesim.build(base, "brand", "OPA")
    assert base["_calls"][-1] == ("locations", "OPA_B") and r["franchises"] == ["OPA Shkodër"]


def test_the_measured_elasticity_is_used_unless_switched_off(base, monkeypatch):
    calls = []
    monkeypatch.setattr(pricesim.elastic, "measure", lambda refs, items, fam: calls.append(refs) or
                        {"items": {1: {"value": -0.3, "source": "item", "events": 2, "units": 400, "last": "2026-06-01"}},
                         "status": {"measured": 1, "family": 0, "missing_days": 0, "running": False, "done": 0, "total": 0, "errors": []}})
    r = pricesim.build(base, "brand", "OPA")
    assert calls == [["OPA_B"]] and r["items"][0]["el_m"]["value"] == -0.3 and r["elasticity"]["measured"] == 1
    pricesim.save_params({"el_measured": False}, "geri")
    r = pricesim.build(base, "brand", "OPA")
    assert len(calls) == 1 and r["items"][0]["el_m"] is None and pricesim.DEFAULTS["el_plowhorse"] == -0.8


def test_a_plan_is_saved_with_its_targets(base):
    st = {"plan": {"code": "2027-Q1", "growth": 3, "from": "2027-02-01", "infl": {"*": 4, "PITA": 6},
                   "targets": {"OPA_B": {"*": {"ac": 1700, "chk": 5000}, "EAT IN": {"ac": 1650, "bad": 1}}, "X": "no"}}}
    s = pricesim.save_scenario({"name": "Q1 plan", "changes": {}, "state": st}, "geri")
    assert s["state"]["plan"] == {"code": "2027-Q1", "growth": 3.0, "from": "2027-02-01", "infl": {"*": 4.0, "PITA": 6.0},
                                  "targets": {"OPA_B": {"*": {"ac": 1700.0, "chk": 5000.0}, "EAT IN": {"ac": 1650.0}}}}
    with pytest.raises(ValueError):
        pricesim.save_scenario({"name": "empty", "changes": {}, "state": {}}, "geri")


def test_plan_inflation_raises_the_suggestion(base):
    a = pricesim.build(base, "brand", "OPA")["items"][0]["channels"]["EAT IN"]["suggested"]
    b = pricesim.build(base, "brand", "OPA", infl={"*": 50})["items"][0]["channels"]["EAT IN"]["suggested"]
    assert b >= a


def test_v2_decisions_for_one_location_and_the_list(base, monkeypatch):
    monkeypatch.setattr(menueng, "emc_prices", lambda ref: {1: (500.0, 500.0)})
    monkeypatch.setattr(simphony, "rvc_dims", lambda ref: {1: "Restaurant"})
    monkeypatch.setattr(simphony, "menu_item_prices", lambda ref, max_age=3600, history=False: [{"num": 1, "level": 1, "price": 500.0, "rvc": 1}])
    r = pricesim.build(base, "brand", "OPA")
    d = r["decisions"]
    assert "error" not in d and d["location"]["ref"] == "OPA_B" and d["params"]["vat_on"] is True
    st = {x["channel"]: x for x in d["decisions"]}
    assert st["EAT IN"]["status"] == "review" and st["EAT IN"]["proposed"] == 510.0          # 500 × 1.21 / 1.20 → 510
    assert st["DE-WOLT"]["commission_pct"] == 30 and st["DE-WOLT"]["status"] in ("review", "hold")
    assert d["totals"]["decided"] == 2 and d["totals"]["vat_effect"] < 0
    lst = pricesim.build(base, "list")
    assert lst["list"] and [x["ref"] for x in lst["locations"]] == ["OPA_B", "OPA_TI"]
    monkeypatch.setattr(pricesim, "load_params", lambda: dict(pricesim.DEFAULTS, vat_off_companies="RKS"))
    assert pricesim.vat_params("RKS Revo Hospitality Group")["vat_on"] is False and pricesim.vat_params("SALT")["vat_on"] is True
