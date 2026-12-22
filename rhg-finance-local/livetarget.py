"""Marketing & Sales → Live target (Geri, 22 Dec 2026): each restaurant's sales of the day against its daily target.

The target comes from the budget (decisions of 22 Dec 2026):
  * the approved version of Budget & forecast → Build the budget, for the company and year: its G/L budget entries
    on the sales accounts (the KPI mapping's revenue line; 70* where the company has no mapping), by department and
    month. A year without an approved build has no target, and the screen says so: nothing is made up;
  * the month split over its days by the restaurant's own sales pattern: each day weighs the average net sales of
    the same weekday in the same month last year (Saturday heavier than Monday); the days still sum to the month.
    A restaurant without last year's sales (new) gets the month evenly over its days;
  * the sales of the day: Simphony's net sales (netSlsTtl, as the Sales screen and the budget's base), read every
    15 minutes for the open business day (the days read before are held, final days never read again).

A restaurant is its department of the registry (Settings → Location intelligence): the budget is by department, and
the Simphony references of the same department are summed. Each person sees only the restaurants of their access;
the server cuts the answer (cut). Read only: nothing is written to Simphony or Business Central.
"""
import threading
import time
import traceback
from calendar import monthrange
from datetime import date, timedelta

import budgetbuild
import kpilib
import locintel
import simphony

KEEP = 120                      # an answer is kept two minutes (Simphony's own day refreshes every 15)
PATTERN_KEEP = 6 * 3600         # the weekday weights of a month, kept six hours
_lock = threading.Lock()
_held, _jobs, _patterns = {}, {}, {}


# ---------------------------------------------------------------- the budget of a month
def sales_accounts(company):
    """account number → True when it is a sales account of the KPI mapping (the revenue line)."""
    m = kpilib.mapping(company)
    if not m:
        return lambda no: str(no).startswith("70")
    line_of = kpilib.classifier(m)
    return lambda no: line_of(str(no)) == "revenue"


def month_budget(company, year, month):
    """({DEPARTMENT: net sales budget of the month}, the approved version's facts) or ({}, None)."""
    v = budgetbuild.approved_entries(company, year)
    if not v:
        return {}, None
    is_sales = sales_accounts(company)
    out = {}
    for e in v.get("entries") or []:
        if int(e.get("m") or 0) != month or not is_sales(e.get("a")):
            continue
        d = str(e.get("d") or "").strip().upper()
        out[d] = out.get(d, 0.0) - float(e.get("v") or 0)          # income is held negative, as in BC
    facts = {"name": v.get("name") or f"BUDGET{year}", "approved_by": v.get("approved_by") or "",
             "approved_at": str(v.get("approved_at") or "")[:16]}
    return {d: round(x, 2) for d, x in out.items() if x}, facts


# ---------------------------------------------------------------- the days of a month
def _net(ref, day, latest):
    h = simphony.daily_totals(ref, day, latest)
    return simphony.day_figures((h or {}).get("rvcs") or [])["net"]


def weekday_weights(refs, year, month, latest_of, parallel_fn):
    """{weekday 0-6: average net sales} of the same month last year, the restaurant's references summed; {} when
    last year has no sales (a new restaurant)."""
    key = (tuple(sorted(refs)), year, month)
    hit = _patterns.get(key)
    if hit and time.time() - hit[0] < PATTERN_KEEP:
        return hit[1]
    ly = year - 1
    days = [date(ly, month, d) for d in range(1, monthrange(ly, month)[1] + 1)]
    jobs = {(r, d.isoformat()): (lambda x=r, dd=d.isoformat(): _net(x, dd, latest_of(x)))
            for r in refs for d in days if latest_of(r) and d.isoformat() <= latest_of(r)}
    res = parallel_fn(jobs, workers=4) if jobs else {}
    by_day = {}
    for (r, d), (v, e) in res.items():
        if not e and v:
            by_day[d] = by_day.get(d, 0.0) + v
    sums, counts = [0.0] * 7, [0] * 7
    for d, v in by_day.items():
        w = date.fromisoformat(d).weekday()
        sums[w] += v
        counts[w] += 1
    out = {w: sums[w] / counts[w] for w in range(7) if counts[w] and sums[w] > 0}
    _patterns[key] = (time.time(), out)
    return out


def day_targets(month_total, year, month, weights):
    """[target of day 1, day 2 …]: the month over its days by the weekday weights (evenly without them); a weekday
    last year did not trade on takes the average of the others."""
    n = monthrange(year, month)[1]
    if not weights:
        return [month_total / n] * n, "even"
    avg = sum(weights.values()) / len(weights)
    w = [weights.get(date(year, month, d).weekday(), avg) for d in range(1, n + 1)]
    s = sum(w)
    return [month_total * x / s for x in w], "pattern"


# ---------------------------------------------------------------- the report
def units(company, settings=None):
    """The restaurants of the company by department: [{key, name, brand, refs}] (franchises and inactive units out)."""
    out = {}
    for r in locintel.registry(settings):
        if (r.get("company") or "").strip().upper() != (company or "").strip().upper() or locintel.is_franchise(r):
            continue
        if not r.get("ref"):
            continue
        k = (r.get("dept") or r.get("bc") or r["ref"]).strip().upper()
        u = out.setdefault(k, {"key": k, "name": r.get("name") or k, "brand": r.get("brand") or "", "refs": [],
                               "codes": set()})
        u["refs"].append(r["ref"])
        u["codes"] |= {(r.get(x) or "").strip().upper() for x in ("dept", "bc", "ref")} - {""}
    return list(out.values())


def build(company, day, latest_fn, parallel_fn, progress=lambda *_: None, today=None):
    today = today or date.today()
    year, month = day.year, day.month
    progress("The budget")
    budget, facts = month_budget(company, year, month)
    U = units(company)
    refs = sorted({r for u in U for r in u["refs"]})
    progress("Simphony: the latest business day of each restaurant")
    latest = {}
    for ref, (v, e) in parallel_fn({r: (lambda x=r: latest_fn(x)) for r in refs}).items():
        latest[ref] = v if not e else None
    errors = sorted(r for r in refs if latest.get(r) is None)
    # the sales of the month so far (the day asked and every day before it in the month)
    progress("Simphony: the sales of the month so far")
    days = [date(year, month, d).isoformat() for d in range(1, day.day + 1)]
    jobs = {(r, d): (lambda x=r, dd=d: _net(x, dd, latest.get(x)))
            for r in refs for d in days if latest.get(r) and d <= latest[r]}
    res = parallel_fn(jobs, workers=4)
    simphony.flush_days()
    failed = sorted({r for (r, d), (v, e) in res.items() if e})
    sales = {}
    for (r, d), (v, e) in res.items():
        if not e:
            sales[(r, d)] = v or 0.0
    out = []
    for u in U:
        progress(f"The pattern of {u['name']}")
        mb = budget.get(u["key"])
        tg, split = (None, None)
        if mb:
            w = weekday_weights(u["refs"], year, month, lambda x: latest.get(x), parallel_fn)
            tg, split = day_targets(mb, year, month, w)
        iso = day.isoformat()
        read = [r for r in u["refs"] if latest.get(r) and iso <= latest[r] and (r, iso) in sales]
        day_sales = sum(sales.get((r, iso), 0.0) for r in u["refs"])
        mtd_sales = sum(sales.get((r, d), 0.0) for r in u["refs"] for d in days)
        target = tg[day.day - 1] if tg else None
        mtd_target = sum(tg[:day.day]) if tg else None
        not_read = [r for r in u["refs"] if r in failed or latest.get(r) is None]
        open_day = day >= today
        out.append({
            "key": u["key"], "name": u["name"], "brand": u["brand"], "refs": u["refs"], "codes": sorted(u["codes"]),
            "target": round(target) if target is not None else None, "sales": round(day_sales),
            "pct": round(day_sales / target * 100, 1) if target else None,
            "remaining": round(target - day_sales) if target is not None else None,
            "mtd_target": round(mtd_target) if mtd_target is not None else None, "mtd_sales": round(mtd_sales),
            "mtd_pct": round(mtd_sales / mtd_target * 100, 1) if mtd_target else None,
            "month_budget": round(mb) if mb else None, "split": split,
            "latest": max((latest.get(r) or "" for r in u["refs"]), default="") or None,
            # the day is not in Simphony yet (not opened, or the business date has not moved), or could not be read
            "state": "not_read" if not_read and len(not_read) == len(u["refs"]) else
                     "partial" if not_read else "waiting" if not read else "live" if open_day else "closed",
            "not_read": not_read})
    out.sort(key=lambda x: (x["pct"] is None, -(x["pct"] or 0), x["name"]))
    return {"company": company, "day": day.isoformat(), "today": today.isoformat(), "read_at": time.strftime("%H:%M"),
            "at": time.time(), "budget": dict(facts or {}, available=bool(facts), year=year,
                                              departments=len(budget)),
            "units": out, "errors": [f"Simphony could not say the business day of {', '.join(errors)}"] if errors else []}


def request(company, day, latest_fn, parallel_fn, refresh=False):
    """The answer, read in the background: {"pending": true, "stage": …} until it is ready."""
    key = (company.upper(), day.isoformat())
    with _lock:
        hit = _held.get(key)
        if hit and not refresh and time.time() - hit["at"] < KEEP:
            return hit
        job = _jobs.get(key)
        if job and job["thread"].is_alive():
            return {"pending": True, "stage": job["stage"], **({"stale": hit} if hit else {})}
        job = _jobs[key] = {"stage": "Starting", "thread": None}

    def say(text):
        job["stage"] = text

    def go():
        try:
            r = build(company, day, latest_fn, parallel_fn, say)
        except Exception as exc:                                   # noqa: BLE001
            traceback.print_exc()
            r = {"error": f"Could not read the live target: {str(exc)[:300]}", "at": time.time()}
        with _lock:
            _held[key] = r
            for k in [k for k, v in _held.items() if time.time() - v.get("at", 0) > 3600]:
                _held.pop(k, None)
    t = threading.Thread(target=go, daemon=True, name="livetarget")
    job["thread"] = t
    t.start()
    t.join(timeout=8)                     # a quick read answers at once
    with _lock:
        r = _held.get(key)
    if r and (r is not hit):
        return r
    return {"pending": True, "stage": job["stage"], **({"stale": hit} if hit else {})}


def cut(body, allowed):
    """Only the restaurants of the person's access (allowed: their codes, upper case; None = every one)."""
    if allowed is None or not isinstance(body, dict):
        return body
    out = dict(body)
    out["units"] = [u for u in body.get("units") or [] if set(u.get("codes") or []) & allowed]
    if isinstance(body.get("stale"), dict):
        out["stale"] = cut(body["stale"], allowed)
    out["limited"] = True
    return out
