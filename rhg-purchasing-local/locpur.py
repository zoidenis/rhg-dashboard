"""The Purchasing section of the shared location dialog (design standard v1.3, 18 Dec 2026).

One location's purchases for the dates of the figures the person is looking at, wherever the dialog was opened
(Purchasing, Finance, Sales, Inventory):

- spend: the purchase value entries posted at that location (line by line, so an invoice that covers several
  locations adds only its own lines here, never its total), against the comparison dates when those were read;
- open orders and receipts not yet invoiced: only the orders whose every line is at that location, as Business
  Central holds them at the time they were read. An order with lines at other locations, or with no location, is
  counted apart and left out of the figures.

Nothing long is read by itself: the answer is built from what this tower already holds (the local copy of the
ledger, the orders read in the last minutes). When something is not held, the answer says so and the dialog offers
to read it; that read (read=1) runs in the background, one long period at a time like every other read here.
Business Central is only read, never written.
"""
import threading
import time
from datetime import date, timedelta

import analytics
import localdb
from bc_client import BCError

MAX_DAYS = 3 * 366
_jobs, _lock = {}, threading.Lock()


def dates(q, today=None):
    """(from, to, vs_from, vs_to) from the request: the dates of the figures in view and their comparison (by default
    the same number of days just before). Refused (ValueError) when a date cannot be read or a span is too long."""
    today = today or date.today()

    def day(k, default=None):
        v = (q.get(k) or "").strip()
        if not v:
            if default is None:
                raise ValueError(f"{k} is missing")
            return default
        return date.fromisoformat(v[:10])
    a, b = day("from"), day("to")
    b = min(b, today)
    if b < a:
        raise ValueError("the period ends before it starts")
    span = (b - a).days
    va = day("vs_from", a - timedelta(days=span + 1))
    vb = day("vs_to", a - timedelta(days=1))
    if vb < va:
        raise ValueError("the comparison ends before it starts")
    if span > MAX_DAYS or (vb - va).days > MAX_DAYS:
        raise ValueError("a period of more than three years")
    return a, b, va, vb


def _rows(company, code, a, b):
    """This location's purchase value entries of a..b when the period is held, else (None, None)."""
    at = localdb.covered("value", company, a.isoformat(), b.isoformat())
    if at is None:
        return None, None
    up = code.upper()
    return localdb.rows("value", company, a.isoformat(), b.isoformat(),
                        keep=lambda r: str(r.get("Location_Code") or "").strip().upper() == up), at


def _orders(client, company, code, cur_code, allow_read):
    """The open orders of this location whose lines are all here, as read from Business Central (page 50)."""
    held = client._po_cards_cache.get(company)
    if held is None and not allow_read:
        return {"state": "not_held"}
    try:
        cards = client.purchase_order_cards(company)
    except BCError as exc:
        return {"state": "failed", "error": str(exc)[:200]}
    as_of = (client._po_cards_cache.get(company) or (time.time(),))[0]
    up = code.upper()
    loc = lambda x: str(x or "").strip().upper()
    out = {"state": "ok", "as_of": time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(as_of)),
           "open": 0, "value": 0.0, "other_currencies": {}, "awaiting": 0.0, "awaiting_orders": 0, "left_out": 0}
    for o in cards:
        lines = o.get("lines") or []
        touches = loc(o.get("location")) == up or any(loc(l.get("location")) == up for l in lines)
        if not touches:
            continue
        # verified: the order and every line of it at this location (a line with no location is not)
        if loc(o.get("location")) != up or any(loc(l.get("location")) != up for l in lines):
            out["left_out"] += 1
            continue
        out["open"] += 1
        cur = (o.get("currency") or cur_code).upper()
        if cur == cur_code.upper():
            out["value"] += o.get("amount") or 0
        else:
            out["other_currencies"][cur] = round(out["other_currencies"].get(cur, 0) + (o.get("amount") or 0), 2)
        rni = o.get("received_not_invoiced") or 0
        if rni > 0 and cur == cur_code.upper():
            out["awaiting"] += rni
            out["awaiting_orders"] += 1
    out["value"], out["awaiting"] = round(out["value"], 2), round(out["awaiting"], 2)
    return out


def _start_read(key, company, a, b, va, vb, client, period_rows, heavy_read):
    """Reads what the dialog asked for in the background: the period, its comparison and the orders."""
    def go():
        try:
            with heavy_read(f"{a.isoformat()}..{b.isoformat()}", "range", "the purchases of this location"):
                period_rows(company, a, b, 600)
                period_rows(company, va, vb, 600)
            try:
                client.purchase_order_cards(company)
            except BCError:
                pass                                         # said by the answer as not read
            state = {"state": "done", "at": time.time()}
        except Exception as exc:                             # noqa: BLE001
            state = {"state": "failed", "at": time.time(), "error": str(exc)[:200]}
        with _lock:
            _jobs[key] = state
    with _lock:
        j = _jobs.get(key)
        if j and j["state"] == "running":
            return
        _jobs[key] = {"state": "running", "at": time.time()}
        for k in [k for k, v in _jobs.items() if time.time() - v["at"] > 3600 and v["state"] != "running"]:
            _jobs.pop(k, None)
    threading.Thread(target=go, daemon=True, name="location purchases").start()


def build(company, code, a, b, va, vb, cur_code, client, period_rows, heavy_read, allow_read=False):
    code = (code or "").strip()
    key = (company, code.upper(), a, b, va, vb)
    out = {"company": company, "location": code, "currency": cur_code, "period": [a.isoformat(), b.isoformat()],
           "compare": [va.isoformat(), vb.isoformat()], "days": (b - a).days + 1}
    with _lock:
        job = dict(_jobs.get(key) or {})
    cur, cur_at = _rows(company, code, a, b)
    prev, prev_at = _rows(company, code, va, vb)
    if allow_read and (cur is None or prev is None or client._po_cards_cache.get(company) is None) \
            and job.get("state") != "running":
        _start_read(key, company, a, b, va, vb, client, period_rows, heavy_read)
        job = {"state": "running"}
    if job.get("state") == "running":
        out["pending"] = True
    if job.get("state") == "failed":
        out["read_error"] = job.get("error")
    if cur is None:
        out["spend"] = {"state": "pending" if out.get("pending") else "not_held"}
    else:
        # every row is this location's: the same figures as its square in Location intelligence (analytics.by_location)
        rec = next(iter(analytics.by_location(cur, prev or []).values()), None) or {"cur": 0.0, "prev": 0.0, "pct": None}
        out["spend"] = {"state": "ok", "read_at": time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(cur_at)),
                        "cur": round(rec.get("cur") or 0.0, 2), "documents": rec.get("documents", 0),
                        "items": rec.get("items", 0), "lines": rec.get("lines", 0),
                        "price_up": rec.get("price_up", [0, 0]) if prev is not None else None,
                        "credits": round(rec.get("credits") or 0.0, 2), "top_items": rec.get("top_items", [])}
        # the comparison only when its dates were read and the location bought something then
        if prev is None:
            out["spend"]["compare"] = {"state": "pending" if out.get("pending") else "not_held"}
        elif not rec.get("prev"):
            out["spend"]["compare"] = {"state": "none", "prev": 0.0}
        else:
            out["spend"]["compare"] = {"state": "ok", "prev": round(rec["prev"], 2), "pct": rec.get("pct")}
    out["orders"] = _orders(client, company, code, cur_code, allow_read and not out.get("pending"))
    if out["orders"]["state"] == "not_held" and out.get("pending"):
        out["orders"] = {"state": "pending"}
    return out
