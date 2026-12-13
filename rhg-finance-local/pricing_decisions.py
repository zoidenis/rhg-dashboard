"""Price simulator v2.1 (Geri, 13 Dec 2026, approved; from the audit "RHG Price Simulator v2.1"): the price decision of
one item on one sales channel at one location, worked out in one place (the page asks /api/sales/pricesim/preview for
every price or commission typed, so there is one set of formulas, here).

For a line (item × location × channel) over the period read:
  realised net per unit      = historical net sales ÷ units sold at a price            (discounts and combos as sold)
  realised gross per unit    = realised net × (1 + historical VAT)
  gross at a new EMC price   = realised gross + new EMC price − old EMC price          (only the menu price moves)
  net per unit               = gross ÷ (1 + VAT)
  commission per unit        = k × gross (commission on the sales with VAT) or k × net (on the sales without)
  unit contribution          = net − commission − BC portion cost − verified extra variable cost per unit
The effects over the period read (never a year): the VAT effect at the same prices and volume (contribution at the
future VAT − at the historical VAT), the price effect at the same volume (new price − old, both at the future VAT),
and scenarios of the volume: units × (new ÷ old) ^ elasticity, at the base (−0.8 eat in, −1.2 delivery: the mean of
"food away from home", Andreyeva et al. 2010) and a stress (−2: an item's own demand moves more than a category's, the
guest switching to another dish), and RHG's own measured elasticity when the item has enough price changes behind it.
Break-even: how far the units can fall before the new price earns less than keeping today's at the future VAT.

The proposal: today's menu price with the VAT rise passed on (the same net per unit); towards the portion cost target
(Menu engineering's) when the cost is above it, no more than the largest step at once; a delivery line at least the
contribution of eating in after its commission, within the same step; capped by competitors only when their prices are
verified (same product, channel, date). The class of menu engineering is a signal shown beside it, not a rule.
Decision: review (a price to look at), hold (nothing to change), needs_input (a delivery commission is missing) or
blocked (no EMC price, several EMC prices, VAT unknown or mixed, no portion cost, no units at a price).

Nothing is written to Simphony or Business Central: a price is approved here, then set in EMC by whoever sets menus.
"""
import math

DEFAULTS = {"vat_on": True, "vat_from": 20.0, "vat_to": 21.0, "vat_date": "2027-01-01",
            "el_base_eat": -0.8, "el_base_del": -1.2, "el_stress": -2.0,
            "measured_events": 2, "measured_units": 100,
            "max_step_pct": 8.0, "comp_band_pct": 5.0, "target_pct": 32.0}


def _f(v):
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) else None


def rounded(p, step, up):
    if not step:
        return round(p, 2)
    return round((math.ceil(p / step - 1e-9) if up else math.floor(p / step + 1e-9)) * step, 2)


def factor(vat, k, base):
    """Net per unit after commission, per unit of gross price (VAT included)."""
    v = (vat or 0) / 100
    return (1 - k) / (1 + v) if base == "net" else 1 / (1 + v) - k


def contribution(gross, vat, k, base, cost, extra=0.0):
    """Unit contribution of a gross (VAT included) price: net − commission − portion cost − extra variable cost."""
    return gross * factor(vat, k, base) - (cost or 0) - (extra or 0)


def future_vat(vat_hist, P):
    """The VAT the line will carry: the scenario's new rate for the items at the old rate, else unchanged."""
    if P.get("vat_on") and vat_hist is not None and abs(vat_hist - P["vat_from"]) < 1e-6:
        return float(P["vat_to"])
    return vat_hist


def _reason(code, level, text):
    return {"code": code, "level": level, "text": text}


def decide(line, P=None, step=10.0, eat_contribution=None):
    """The decision of one line. line: {units, rung, net, vat (historical, or None), vat_mixed, emc (old menu price with
    VAT), emc_prices (the distinct EMC prices of the item on the channel at the location), cost, commission_pct (None
    when not known), commission_base, delivery, extra_cost, comps_verified [prices], comps_unverified (count), cls,
    el_measured {value, events, units} or None, new_price (typed, or None for the proposal)}."""
    P = dict(DEFAULTS, **(P or {}))
    u, net = _f(line.get("units")) or 0.0, _f(line.get("net")) or 0.0
    vh, emc, cost = _f(line.get("vat")), _f(line.get("emc")), _f(line.get("cost"))
    delivery = bool(line.get("delivery"))
    k_pct = _f(line.get("commission_pct"))
    base = "net" if line.get("commission_base") == "net" else "vat"
    extra = _f(line.get("extra_cost")) or 0.0
    reasons, block = [], []
    prices = sorted({round(p, 2) for p in (line.get("emc_prices") or []) if _f(p)})
    if u < 1 or net <= 0:
        block.append(_reason("no_units", "block", "No units sold at a price in the period."))
    if not emc or emc <= 1:
        block.append(_reason("no_emc", "block", "No EMC menu price for this channel at the location."))
    elif len(prices) > 1:
        block.append(_reason("mixed_emc", "block", "Several EMC prices for this item on this channel ("
                             + ", ".join(f"{p:,.2f}".rstrip("0").rstrip(".") for p in prices)
                             + "): split the price level or revenue centre before proposing one."))
    if vh is None:
        block.append(_reason("no_vat", "block", "The VAT of the item is not known from the sales read."))
    elif line.get("vat_mixed"):
        block.append(_reason("mixed_vat", "block", "The item was sold at more than one VAT rate in the period."))
    if cost is None or cost <= 0:
        block.append(_reason("no_cost", "block", "No portion cost from the BC recipe."))
    need = []
    if delivery and not k_pct:
        need.append(_reason("no_commission", "input", "Delivery channel: type the commission % and its base (with or "
                                                       "without VAT) to see the contribution and a proposal."))
    out = {"units": round(u, 2), "net": round(net, 2), "vat": vh, "vat_future": None, "emc": emc, "cost": cost,
           "commission_pct": k_pct, "commission_base": base, "extra_cost": extra}
    if block or need:
        out.update(status="blocked" if block else "needs_input", reasons=block + need, proposed=None, new_price=None,
                   effects=None, scenarios=None)
        return out
    k = (k_pct or 0) / 100
    vf = future_vat(vh, P)
    g0 = net / u * (1 + vh / 100)                                   # realised gross per unit, as sold
    c_now = contribution(g0, vh, k, base, cost, extra)
    c_vat = contribution(g0, vf, k, base, cost, extra)
    if vf != vh:
        reasons.append(_reason("vat_change", "info", f"VAT {vh:g}% → {vf:g}% from {P['vat_date']} (the scenario): "
                                                     f"at the same menu price the net per unit falls."))
    # ---- the proposal
    a = factor(vf, k, base)
    p_pass = emc * (1 + vf / 100) / (1 + vh / 100)
    cand, cap = p_pass, emc * (1 + P["max_step_pct"] / 100)
    if vf != vh:
        reasons.append(_reason("vat_pass", "info", f"Passing the VAT on keeps the net per unit: {p_pass:,.0f}."))
    target = P["target_pct"] / 100
    if a > 0 and target > 0:
        fc = cost / (g0 * a) if g0 * a > 0 else None
        p_target = cost / target / a + (emc - g0)                   # the menu price whose realised net meets the target
        if fc is not None and fc > target and p_target > cand:
            cand = max(cand, min(p_target, cap))
            reasons.append(_reason("cost_target", "info", f"Portion cost {fc * 100:.0f}% of the net after commission, above the "
                                                          f"{P['target_pct']:g}% target ({p_target:,.0f} meets it); no more than "
                                                          f"{P['max_step_pct']:g}% at once."))
    if delivery and eat_contribution is not None and a > 0:
        p_par = (eat_contribution + cost + extra) / a + (emc - g0)
        if p_par > cand * 1.005:
            cand = max(cand, min(p_par, cap))
            reasons.append(_reason("delivery_parity", "info", f"{p_par:,.0f} keeps the contribution of eating in after the "
                                                              f"{k * 100:g}% commission" + (f"; no more than {P['max_step_pct']:g}% at once." if p_par > cap else ".")))
    ver = [p for p in (line.get("comps_verified") or []) if _f(p)]
    if ver and cand > emc:
        med = sorted(ver)[len(ver) // 2]
        ccap = med * (1 + P["comp_band_pct"] / 100)
        if cand > ccap:
            cand = max(emc, ccap)
            reasons.append(_reason("comp_cap", "info", f"Capped at the verified competitors' median + {P['comp_band_pct']:g}% ({ccap:,.0f})."))
    if line.get("comps_unverified"):
        reasons.append(_reason("comp_unverified", "info", f"{line['comps_unverified']} competitor price(s) not verified "
                                                          "(product, channel, date): not used."))
    # a rise is rounded up to the step (holding the price would leave the VAT unpassed); a move under 0.5% is no move
    proposed = emc if abs(cand - emc) < emc * 0.005 else rounded(cand, step, cand > emc)
    new = _f(line.get("new_price"))
    new = new if new and new > 0 else proposed
    # ---- the effects, over the period read
    g1 = g0 + new - emc
    c_new = contribution(g1, vf, k, base, cost, extra)
    eff = {"contribution_now": round(c_now * u, 2), "unit_now": round(c_now, 2), "unit_vat": round(c_vat, 2),
           "unit_new": round(c_new, 2), "vat_effect": round((c_vat - c_now) * u, 2),
           "price_effect": round((c_new - c_vat) * u, 2), "fixed_volume": round((c_new - c_now) * u, 2),
           "break_even_pct": round((1 - c_vat / c_new) * 100, 1) if c_new > 0 and c_vat > 0 and new != emc else None}
    em = line.get("el_measured") or {}
    els = {"base": P["el_base_del"] if delivery else P["el_base_eat"], "stress": P["el_stress"]}
    if _f(em.get("value")) is not None and (em.get("events") or 0) >= P["measured_events"] and (em.get("units") or 0) >= P["measured_units"]:
        els["measured"] = float(em["value"])
    sc = {}
    for name, e in els.items():
        q1 = u * (new / emc) ** e if emc and new else u
        sc[name] = {"elasticity": e, "units": round(q1, 1), "effect": round(c_new * q1 - c_now * u, 2)}
    if line.get("cls") and line["cls"] not in ("noprice",):
        reasons.append(_reason("class", "info", f"Menu engineering: {line['cls']} (a signal for the review, not a rule)."))
    if delivery:
        reasons.append(_reason("partial", "info", "Contribution before packaging, platform fees and other variable delivery "
                                                  "costs (not verified yet): orientative."))
    unp = (_f(line.get("rung")) or 0) - u
    if unp >= 1 and unp >= 0.1 * (_f(line.get("rung")) or 0):
        reasons.append(_reason("unpriced", "info", f"{unp:,.0f} units rung at no price (inside combos or the platform's lines) "
                                                   f"are left out."))
    out.update(status="review" if proposed != emc else "hold", reasons=reasons, proposed=proposed, new_price=new,
               vat_future=vf, effects=eff, scenarios=sc, realised_gross=round(g0, 2))
    return out


def decide_all(lines, P=None, step=10.0, eat_channel=None):
    """Every line of one location; a delivery line compares with the same item's eat-in line (its unit contribution at
    the future VAT and today's price), when that one is not blocked."""
    eat = {}
    if eat_channel:
        for ln in lines:
            if ln.get("channel") == eat_channel and not ln.get("delivery"):
                d = decide(dict(ln, new_price=None), P, step)
                if d.get("effects"):
                    eat[ln.get("mi")] = d["effects"]["unit_vat"]
    out = []
    for ln in lines:
        twin = ln.get("eat_mi") if ln.get("eat_mi") is not None else ln.get("mi")
        d = decide(ln, P, step, eat.get(twin) if ln.get("delivery") else None)
        out.append(dict({k: ln.get(k) for k in ("key", "mi", "name", "section", "family", "cls", "channel", "delivery", "bc_item")}, **d))
    return out


def totals(decisions):
    """The four figures on top, over the lines that can be decided (review or hold)."""
    ok = [d for d in decisions if d.get("effects")]
    s = lambda k: round(sum(d["effects"][k] for d in ok), 2)                     # noqa: E731
    vat_c = sum(d["effects"]["unit_vat"] * d["units"] for d in ok)
    new_c = sum(d["effects"]["unit_new"] * d["units"] for d in ok)
    sc = {}
    for name in ("base", "stress"):
        sc[name] = round(sum(d["scenarios"][name]["effect"] for d in ok if name in (d.get("scenarios") or {})), 2)
    return {"lines": len(decisions), "decided": len(ok), "contribution_now": s("contribution_now"), "vat_effect": s("vat_effect"),
            "price_effect": s("price_effect"), "fixed_volume": s("fixed_volume"),
            "break_even_pct": round((1 - vat_c / new_c) * 100, 1) if new_c > 0 and vat_c > 0 and abs(new_c - vat_c) > 1e-6 else None,
            "scenarios": sc, "by_status": {st: sum(1 for d in decisions if d["status"] == st) for st in ("review", "hold", "needs_input", "blocked")}}
