"""RHG Purchasing Control Tower - local server.

Business Central is read-only. Actions, comments and thresholds created in the
app are stored locally under ./data and never written back to BC.

Run:  python server.py     then open http://127.0.0.1:8765
"""
import base64
import gzip
import io
import access
import hmac
import html
import json
from collections import defaultdict
import re
import sys
from concurrent.futures import ThreadPoolExecutor
import contextlib
import zlib
from itertools import islice
import contextvars
import threading
import time
import traceback
import webbrowser
from calendar import monthrange
from datetime import date, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, parse_qsl, urlencode, urlparse

import analytics
import locpur
import rowstream
import xlsxpdf
import xlsxtable
import exportmail
import auth
import brief
import classify
import compliance
import executive
import notify
import savings
import savings_report
import poreco
import negotiations
import importpo
import importpo_doc
import planner
import supcmp
import supplylead
import fx
import suppliers as supplier_view
import itemhist
import pricechg
import purchasers
import weekly_report
import unicorn_facts
import unicorn_tools
import contracts
import comparisons
import config
import localdb
import postings
import requisitions as requisition_view
import memuse
import stock
import currency
import exreg
import history
import invoices
import operations
import todayloc
import quality
import recipients
import reportcat
import reports
import sharepoint
import smtp_config
import store
from bc_client import BCClient, BCError, PeriodCache

STATIC = config.BASE_DIR / "static"
STATIC_FILES = {"brand.css": "text/css; charset=utf-8", "logo.svg": "image/svg+xml",
                "logo.png": "image/png", "favicon.ico": "image/x-icon",
                "icon.svg": "image/svg+xml",
                "manifest.webmanifest": "application/manifest+json",
                "sw.js": "application/javascript; charset=utf-8",
                "select.js": "application/javascript; charset=utf-8",
                "recipients.js": "application/javascript; charset=utf-8",
                "select.css": "text/css; charset=utf-8",
                "tables.js": "application/javascript; charset=utf-8",
                "pulse.js": "application/javascript; charset=utf-8",
                "locdialog.js": "application/javascript; charset=utf-8",   # the shared location dialog (v1.3)
                "layout.js": "application/javascript; charset=utf-8",
                "login.html": "text/html; charset=utf-8"}
client = BCClient()
cache = PeriodCache(client)
_last = {}          # cached period rows for drill-down, per request signature
_last_lock = threading.Lock()


def company_currency(company, settings=None):
    """The currency a company posts in.

    Business Central keeps each company's amounts in that company's own currency, so
    RKS and Zoi figures are already euro. This only fixes the label; nothing is converted.
    """
    settings = settings or store.get_settings()
    block = settings.get("currencies") or {}
    mapping = {}
    for part in (block.get("map") or "").split(","):
        if "=" in part:
            k, _, v = part.partition("=")
            mapping[k.strip().lower()] = v.strip().upper()
    return mapping.get((company or "").lower(), (block.get("default") or "ALL").upper())


def _period(start, mode="week"):
    """start: the anchor date, or "from..until" for a chosen range (mode "range")."""
    a_txt, _, b_txt = str(start or "").partition("..")
    try:
        anchor = date.fromisoformat(a_txt.strip()[:10]) if a_txt.strip() else None
        until = date.fromisoformat(b_txt.strip()[:10]) if b_txt.strip() else None
    except ValueError:
        # a date that cannot be read is refused (HTTP 400): it silently gave this week's figures under the
        # period asked for (audit R25, 17 Dec 2026); no date at all still means today
        raise ValueError(f"The date {str(start)[:40]!r} cannot be read: use YYYY-MM-DD.") from None
    return analytics.periods_for(anchor, mode, end=until)


def mode_of(q):
    """The period mode of a request, with "+ly" when it compares with the same dates last year."""
    base, _ = analytics.split_mode(q.get("mode", "week"))
    return base + ("+ly" if q.get("compare") == "last_year" else "")


def _month_chunks(c_from, c_to):
    out, cur = [], c_from
    while cur <= c_to:
        end = min(c_to, cur.replace(day=monthrange(cur.year, cur.month)[1]))
        out.append((cur, end))
        cur = end + timedelta(days=1)
    return out


def in_parallel(jobs, workers=6):
    """Runs independent Business Central reads at the same time.

    Each read is a separate HTTP conversation, so waiting for them one after another
    added up: a month and its comparison period are 40,000+ rows between them. Failures
    are returned, not raised, so one slow or missing source cannot take the screen down.
    """
    out = {}
    with ThreadPoolExecutor(max_workers=workers) as pool:
        # each job runs in a copy of the request's context, so it keeps the request's currency label (audit R07)
        futures = {name: pool.submit(contextvars.copy_context().run, fn) for name, fn in jobs.items()}
        for name, fut in futures.items():
            try:
                out[name] = (fut.result(), None)
            except Exception as exc:                      # noqa: BLE001
                # kept without its traceback: it pointed back to the frame that asked, and so held every row that
                # build had read until the garbage collector ran (audit R05, 17 Dec 2026)
                out[name] = (None, exc.with_traceback(None))
    return out


def period_rows(company, c_from, c_to, max_age, kind="value"):
    """Reads a date range from BC, split into monthly chunks for long periods.
    Settled months are cached for a day; only the current one is refreshed often."""
    if (c_to - c_from).days > 31:
        # a long period (a quarter, a year to date) is a stream of the local file, never a list of every entry: the
        # Supplier performance, the streams, the comparisons and the drill-downs read it as the summary does (R05)
        return period_stream(company, c_from, c_to, max_age, kind)
    today = date.today()
    chunks = [(c_from, c_to)]
    rows, checked, new = [], 0.0, 0
    for a, b in chunks:
        age = max_age if b >= today - timedelta(days=1) else 86400
        item = cache.get(company, a.isoformat(), b.isoformat(), age, kind=kind)
        rows.extend(item["rows"])
        checked = max(checked, item["checked_at"])
        new += item.get("new_since_last", 0)
    return {"rows": rows, "checked_at": checked or time.time(), "new_since_last": new}


def period_stream(company, c_from, c_to, max_age, kind="value", locations=None):
    """period_rows() for the long reads (R05): the same chunks read the same way (page by page into the local file),
    then handed over as a stream from the file (rowstream.Rows) instead of a list. locations: the read cut to these
    codes in SQLite (a person or a screen limited to some locations)."""
    today = date.today()
    chunks = _month_chunks(c_from, c_to) if (c_to - c_from).days > 31 else [(c_from, c_to)]
    checked, new = 0.0, 0
    for a, b in chunks:
        age = max_age if b >= today - timedelta(days=1) else 86400
        item = cache.ensure(company, a.isoformat(), b.isoformat(), age, kind=kind)
        checked = max(checked, item["checked_at"])
        new += item.get("new_since_last", 0)
    return {"rows": rowstream.Rows(kind, company, [(a.isoformat(), b.isoformat()) for a, b in chunks], locations),
            "checked_at": checked or time.time(), "new_since_last": new}


# ---------------------------------------------------------------- one long read at a time (audit R05, 17 Dec 2026)
# A year to date and its comparison year are some 24 months of ledger entries held while the figures are built.
# Two of them at once (two screens, or the summary and Supplier performance) took the tower past its memory and
# Docker restarted it (HTTP 502). Builds of a period longer than HEAVY_DAYS now take one slot in turn; short
# periods never wait. A build that cannot get the slot in time, or finds too many already waiting, says so and the
# screen asks again.
HEAVY_DAYS = 62
HEAVY_WAIT_SECONDS = 270
MAX_HEAVY_WAITING = 4
_heavy_lock = threading.RLock()            # re-entrant: a build that starts another in the same thread goes on
_heavy_waiting = [0]
_heavy_count_lock = threading.Lock()
_heavy_local = threading.local()           # how deep this thread is inside heavy_read (re-entry counts once)
# what /api/health shows of the long reads (R05): running now and the most at once, started, waiting now and the
# most at once, refused (too many waiting) and given up (waited too long)
HEAVY = {"running": 0, "max_running": 0, "started": 0, "waiting": 0, "max_waiting": 0, "refused": 0, "timed_out": 0,
         "what": "", "tag": None, "recent": []}           # recent: the last 20 builds, start and end (seconds)


class HeavyBusy(BCError):
    """A long read that did not get its turn: the screen says it waits (pending, or its last figures), never an
    error page (R05)."""


@contextlib.contextmanager
def heavy_read(week, mode, what="this period", tag=None):
    a, b = _period(week, mode)[:2]
    depth = getattr(_heavy_local, "depth", 0)
    if (b - a).days <= HEAVY_DAYS or depth:
        if depth:
            _heavy_local.depth = depth + 1
            try:
                yield
            finally:
                _heavy_local.depth = depth
        else:
            yield
        return
    with _heavy_count_lock:
        if _heavy_waiting[0] >= MAX_HEAVY_WAITING:
            HEAVY["refused"] += 1
            raise HeavyBusy(f"Several long periods are being read already; {what} is asked again in a moment.")
        _heavy_waiting[0] += 1
        HEAVY["waiting"] = _heavy_waiting[0]
        HEAVY["max_waiting"] = max(HEAVY["max_waiting"], _heavy_waiting[0])
    try:
        got = _heavy_lock.acquire(timeout=HEAVY_WAIT_SECONDS)
    finally:
        with _heavy_count_lock:
            _heavy_waiting[0] -= 1
            HEAVY["waiting"] = _heavy_waiting[0]
    if not got:
        with _heavy_count_lock:
            HEAVY["timed_out"] += 1
        raise HeavyBusy(f"Another long period is being read; {what} is asked again in a moment.")
    with _heavy_count_lock:
        HEAVY["running"] += 1
        HEAVY["started"] += 1
        HEAVY["max_running"] = max(HEAVY["max_running"], HEAVY["running"])
        HEAVY["what"], HEAVY["tag"] = what, tag
    _heavy_local.depth = 1
    started, ok = time.time(), False
    try:
        yield
        ok = True
    finally:
        _heavy_local.depth = 0
        with _heavy_count_lock:
            HEAVY["running"] -= 1
            HEAVY["what"], HEAVY["tag"] = "", None
            HEAVY["recent"] = (HEAVY["recent"] + [{"what": what, "tag": tag, "start": round(started, 2),
                                                   "end": round(time.time(), 2), "ok": ok}])[-20:]
        _heavy_lock.release()          # released on success, failure and cancel alike


class Packed:
    """A large part of a held summary kept as zlib-compressed JSON, opened when asked for (R05)."""
    __slots__ = ("data",)

    def __init__(self, value):
        self.data = zlib.compress(json.dumps(value, separators=(",", ":")).encode(), 6)

    def open(self):
        return json.loads(zlib.decompress(self.data))


_dash_cache = {}
_dash_building = set()
_dash_lock = threading.Lock()


_dash_failed = {}                 # key -> (time, error) of a first read that failed, for the screen that waits on it
FIRST_WAIT = 25                   # seconds a request waits for a first read before it answers "pending"


def dashboard(company, week, location, mode="week", wait=FIRST_WAIT):
    """Answers from what is already held and refreshes behind the screen.

    Waiting for Business Central is what made the app feel slow, not the figures
    themselves. The last good payload goes out at once, marked as refreshing, and the
    new one replaces it as soon as it arrives. A period read for the first time (a year,
    a long range) can take minutes, longer than the proxy in front of the app waits, which
    then answered with an HTML error page ("Unexpected token '<'"). So the first read runs
    in the background: the request waits up to `wait` seconds and otherwise answers
    {"pending": True}; the screen asks again until the figures are there. wait=None waits
    for the read (the reports).
    """
    key = (company, week or "", location or "", mode)
    if not config.SERVE_WHILE_REFRESHING:
        with heavy_read(week, mode, "the summary"):
            return _dashboard_build(company, week, location, mode)
    with _dash_lock:
        held = _dash_cache.get(key)
        age = time.time() - held[0] if held else None
        fresh_for = max(config.REFRESH_SECONDS - 5, 5)
        if held and age < fresh_for:
            return held[1]
        building = key in _dash_building
        failed = _dash_failed.get(key)
        # after a failed read, wait before the next one even while older figures are held (audit R21): every
        # request of every open screen started a new read of Business Central
        retry_after = 5 if failed and isinstance(failed[1], HeavyBusy) else (60 if held else 30)
        if not building and (not failed or time.time() - failed[0] > retry_after):
            _dash_building.add(key)
            _dash_failed.pop(key, None)
            building = True
            threading.Thread(target=_refresh_dashboard, args=(key, company, week, location, mode),
                             daemon=True, name="dashboard").start()
    if held:
        payload = dict(held[1])
        payload["meta"] = {**payload["meta"], "serving": "held figures, refreshing now",
                           "held_seconds": int(age)}
        if failed:
            payload["meta"]["refresh_error"] = str(failed[1])[:200]
        return payload
    started = time.time()
    while wait is None or time.time() - started < wait:
        with _dash_lock:
            got, failed = _dash_cache.get(key), _dash_failed.get(key)
            building = key in _dash_building
        if got:
            return got[1]
        if failed and not building:
            if isinstance(failed[1], HeavyBusy):
                break                       # it did not get its turn: pending, and asked again (R05)
            raise failed[1] if isinstance(failed[1], Exception) else BCError(str(failed[1]))
        time.sleep(0.5)
    c_from, c_to, _p0, _p1, _lfl, label = _period(week, mode)
    with _dash_lock:
        prog = dict(_dash_progress.get(key) or {})
    with _heavy_count_lock:
        queued = bool(HEAVY["running"]) and HEAVY["tag"] != key
    # what the build is doing, said as it is (R05): it was always "read for the first time", even when nothing was
    # read and the figures were being worked out from the local file
    stage = prog.get("stage") or "starting"
    if stage in ("queued", "checking", "starting") and (queued or failed and isinstance(failed[1], HeavyBusy)):
        stage = "queued"
    out = {"pending": True, "period": [c_from.isoformat(), c_to.isoformat()], "label": label, "stage": stage,
           "stage_seconds": int(time.time() - prog["since"]) if prog.get("since") else 0,
           "pages": max(cache.reads["pages"] - prog.get("pages0", cache.reads["pages"]), 0),
           "note": {"queued": "Another long period is being worked out first; this one follows it.",
                    "reading": "Reading Business Central: the months not yet in the local file, and the newer entries.",
                    "calculating": "Working out the figures from the entries already read.",
                    }.get(stage, "Starting.") + " The screen asks again on its own."}
    out["waiting"] = stage == "queued"
    return out


_sup_jobs, _sup_lock = {}, threading.Lock()


def supplier_summary(company, week, location, mode):
    """Supplier performance (suppliers.py): read in the background, {"pending": True, "step": …} until ready.
    location: one code, "" for all, or a frozenset (a person limited to some locations)."""
    loc, only = _scope_of(location)
    key = (company, week or "", loc, tuple(sorted(only)) if only else None, mode)
    with _sup_lock:
        j = _sup_jobs.get(key)
        if j and j["state"] == "done" and time.time() - j["at"] < 600:
            return j["value"]
        if j and j["state"] == "running":
            return {"pending": True, "step": j.get("step", "")}
        if j and j["state"] == "failed" and time.time() - j["at"] < 30:
            return {"error": j["error"]}
        j = _sup_jobs[key] = {"state": "running", "at": time.time(), "step": "starting"}
        for k in [k for k, v in _sup_jobs.items() if time.time() - v["at"] > 3600]:
            _sup_jobs.pop(k, None)

    def go():
        try:
            with heavy_read(week, mode, "Supplier performance"):
                build()
        except Exception as exc:                                 # noqa: BLE001
            traceback.print_exc()
            j.update(state="failed", at=time.time(), error=str(exc)[:300])

    def build():
        if True:                                # the body of the read, kept as it was
            c_from, c_to, p_from, p_to, lfl, label = _period(week, mode)
            settings = store.get_settings()
            local = company_currency(company, settings)
            j["step"] = "posted purchase invoices"
            ci = supplier_view.headers(client, company, config.BC_PINV_ENTITY, supplier_view.INV_FIELDS, c_from, c_to)
            j["step"] = "posted purchase credit memos"
            cc = supplier_view.headers(client, company, config.BC_PCR_ENTITY, supplier_view.CR_FIELDS, c_from, c_to)
            j["step"] = "the comparison period"
            pi = supplier_view.headers(client, company, config.BC_PINV_ENTITY, supplier_view.INV_FIELDS, p_from, p_to)
            pc = supplier_view.headers(client, company, config.BC_PCR_ENTITY, supplier_view.CR_FIELDS, p_from, p_to)
            j["step"] = "the vendor ledger and the item lines"
            cv = period_rows(company, c_from, c_to, 600, kind="vendor")["rows"]
            pv = period_rows(company, p_from, p_to, 3600, kind="vendor")["rows"]
            try:
                ve = period_rows(company, c_from, c_to, 600)["rows"]
            except BCError:
                ve = []
            out = supplier_view.build(ci, cc, cv, pi, pc, pv, ve, local, settings, loc or None,
                                      {x.upper() for x in only} if only else None)
            out.update(available=True, company=company, location=loc, currency=local,
                       meta={"current": [c_from.isoformat(), c_to.isoformat()], "prior": [p_from.isoformat(), p_to.isoformat()],
                             "period_label": label, "mode": analytics.split_mode(mode)[0],
                             "compare": analytics.split_mode(mode)[1], "checked_at": datetime.now().isoformat(timespec="seconds")})
            j.update(state="done", at=time.time(), value=out)
    threading.Thread(target=go, daemon=True, name="suppliers").start()
    return {"pending": True, "step": "starting"}


_tr_jobs, _tr_lock = {}, threading.Lock()


def transfers_request(company, period, refresh=False):
    """Supplier performance → the goods each location received from the other locations of the company in the
    period (operations.transfer_matrix), read in the background: {"pending": True} until it is ready."""
    if not period or len(period) != 2:
        return {"error": "No period."}
    key = (company, period[0], period[1])
    with _tr_lock:
        j = _tr_jobs.get(key)
        if j and j["state"] == "done" and not refresh and time.time() - j["at"] < 600:
            return j["value"]
        if j and j["state"] == "running":
            return {"pending": True}
        if j and j["state"] == "failed" and not refresh and time.time() - j["at"] < 60:
            return {"error": j["error"]}
        j = _tr_jobs[key] = {"state": "running", "at": time.time()}
        for k in [k for k, v in _tr_jobs.items() if time.time() - v["at"] > 3600]:
            _tr_jobs.pop(k, None)

    def go():
        try:
            start = (date.fromisoformat(period[0]) - timedelta(days=45)).isoformat()
            rows = client.transfer_entries(company, start, period[1], 0 if refresh else 600)
            out = operations.transfer_matrix(rows, period[0], period[1])
            try:
                catalog = client.item_catalog(company)
            except BCError:
                catalog = {}
            out["items"] = {}
            for r in out["rows"]:
                if r[2] not in out["items"]:
                    c = catalog.get(r[2]) or {}
                    out["items"][r[2]] = [c.get("desc") or "", c.get("code") or c.get("posting_group") or "", c.get("uom") or ""]
            j.update(state="done", at=time.time(), value=out)
        except Exception as exc:                                 # noqa: BLE001
            j.update(state="failed", at=time.time(), error=str(exc)[:300])
    threading.Thread(target=go, daemon=True, name="transfers").start()
    return {"pending": True}


def _trim_dash(keep=6):
    with _dash_lock:
        if len(_dash_cache) > keep:
            for k, _ in sorted(_dash_cache.items(), key=lambda kv: kv[1][0])[:len(_dash_cache) - keep]:
                _dash_cache.pop(k, None)


_dash_sig = {}                    # key -> the ledger entries its held figures were built from (see _ledger_signature)
_dash_progress = {}               # key -> {"stage", "since", "pages0"}: what a build waited on is doing (R05)
_build_local = threading.local()  # the key of the build running in this thread


def _stage(name):
    """The build of this thread has reached a stage ("reading", "calculating"), said to the screen waiting on it."""
    key = getattr(_build_local, "key", None)
    if key is not None:
        with _dash_lock:
            p = _dash_progress.get(key)
            if p is not None and p["stage"] != name:
                p.update(stage=name, since=time.time())


def _is_heavy(week, mode):
    a, b = _period(week, mode)[:2]
    return (b - a).days > HEAVY_DAYS


def _ledger_signature(company, week, mode):
    """What the figures of a period are built from: the ledger entries held for it and its comparison (count and
    highest Entry_No, value and vendor). The months still open are topped up first (one short read of Business
    Central each, the newer entries only), so a signature equal to the one of the held figures means nothing new was
    posted: they are still right (R05)."""
    c_from, c_to, p_from, p_to, like_for_like, _label = _period(week, mode)
    today = date.today()
    cur_age = max(config.REFRESH_SECONDS - 5, 5) if like_for_like else 600
    for a, b in _month_chunks(c_from, c_to):
        if b >= today - timedelta(days=1):
            for kind in ("value", "vendor"):
                cache.ensure(company, a.isoformat(), b.isoformat(), cur_age, kind=kind)
    return _file_signature(company, c_from, c_to, p_from, p_to)


def _file_signature(company, c_from, c_to, p_from, p_to):
    return tuple(tuple(localdb.aggregate(kind, company, a.isoformat(), b.isoformat(), "COUNT(*), MAX(entry_no)")[0])
                 for kind in ("value", "vendor") for a, b in ((c_from, c_to), (p_from, p_to)))


def _refresh_dashboard(key, company, week, location, mode):
    _build_local.key = key
    with _dash_lock:
        _dash_progress[key] = {"stage": "checking", "since": time.time(), "pages0": cache.reads["pages"]}
    try:
        sig = None
        if _is_heavy(week, mode):
            # a long period is built again only when something was posted since, or its other sources are old
            # (HEAVY_REBUILD_SECONDS): an open screen asks every 30 s, and each build of a year takes minutes
            sig = _ledger_signature(company, week, mode)
            with _dash_lock:
                held = _dash_cache.get(key)
                built_at = (held[1].get("meta") or {}).get("_built_at", 0) if held else 0
                if held and _dash_sig.get(key) == sig and time.time() - built_at < config.HEAVY_REBUILD_SECONDS:
                    out = dict(held[1])
                    out["meta"] = {**out["meta"], "checked_at": datetime.now().isoformat(timespec="seconds"),
                                   "new_since_last": 0}
                    _dash_cache[key] = (time.time(), out)
                    UNCHANGED[0] += 1
                    return
        with _dash_lock:
            _dash_progress[key].update(stage="queued", since=time.time())
        with heavy_read(week, mode, "the summary", tag=key):
            _stage("reading")
            out = _dashboard_build(company, week, location, mode)
        out["meta"]["_built_at"] = time.time()
        if sig is not None:
            # what the figures were built from: the file once every month of both periods was read (taken before the
            # build, it missed the months a first read brought in, and the next refresh built everything again).
            # An entry another read adds while this build streams is taken in at the latest HEAVY_REBUILD_SECONDS on
            sig = _file_signature(company, *_period(week, mode)[:4])
        with _dash_lock:
            _dash_cache[key] = (time.time(), out)
            if sig is not None:
                _dash_sig[key] = sig
        _trim_dash()
    except Exception as exc:                                     # noqa: BLE001
        print(f"[{datetime.now():%H:%M:%S}] background refresh failed: {exc}")
        # kept without its traceback: that held the failed build's frames, every row it had read (R05, R21)
        kept = (HeavyBusy if isinstance(exc, HeavyBusy) else BCError if isinstance(exc, BCError)
                else RuntimeError)(str(exc)[:300])
        with _dash_lock:
            _dash_failed[key] = (time.time(), kept)
    finally:
        _build_local.key = None
        with _dash_lock:
            _dash_building.discard(key)
            _dash_progress.pop(key, None)


UNCHANGED = [0]                   # refreshes of a long period that found nothing new (no build), for /api/health


def _scope_of(location):
    """location: "" (every location), one code, or a frozenset of codes (a person or a report limited to some
    locations, who reads them all together): (the one code or "", the set in upper case or None)."""
    if isinstance(location, (frozenset, set)):
        return "", {str(x).strip().upper() for x in location}
    return location or "", None


def _in_scope(only, code):
    return only is None or str(code or "").strip().upper() in only


def _contract_above(rows, settings):
    """Purchasing charts → price variance: the items paid above the contracted price beyond the tolerance, every one
    counted (the screen lists the largest), and those paid below it."""
    tol = float(settings["thresholds"].get("price_above_contract_pct", 2) or 0)
    matched = [r for r in rows if r.get("basis", "matched") == "matched"]      # like for like only (audit R09)
    up = [r for r in matched if r["pct"] > tol]
    down = [r for r in matched if r["pct"] < -tol]
    return {"tolerance": tol, "compared": len(matched), "indicative": len(rows) - len(matched),
            "count": len(up), "value": round(sum(r["overpaid"] for r in up), 2),
            "below": len(down), "below_value": round(-sum(r["overpaid"] for r in down), 2),
            "items": [{k: r[k] for k in ("item_no", "desc", "paid", "contract", "pct", "overpaid", "qty", "vendor", "locations")}
                      for r in sorted(up, key=lambda r: -r["overpaid"])[:25]]}


def _dashboard_build(company, week, location, mode="week", remember=True):
    location, only = _scope_of(location)
    c_from, c_to, p_from, p_to, like_for_like, label = _period(week, mode)
    cur_age = max(config.REFRESH_SECONDS - 5, 5) if like_for_like else 600
    t0 = time.time()
    settings = store.get_settings()
    currency.set_current(company_currency(company, settings))

    first = in_parallel({
        # the four ledger reads go page by page into the local file and come back as streams of it (R05)
        "cur": lambda: period_stream(company, c_from, c_to, cur_age),
        "prev": lambda: period_stream(company, p_from, p_to, 600),
        "vcur": lambda: period_stream(company, c_from, c_to, cur_age, kind="vendor"),
        "vprev": lambda: period_stream(company, p_from, p_to, 600, kind="vendor"),
        "po": lambda: client.purchase_order_list(company),
        "prices": lambda: client.price_list(company),
        "requisitions": lambda: client.requisition_lines(company),
        "lines": lambda: client.purchase_lines(company),
    }, workers=8)
    _stage("calculating")
    if first["cur"][1]:
        raise first["cur"][1]
    cur = first["cur"][0]
    # a source that could not be read is said, never shown as zero (audit R06, 17 Dec 2026)
    partial = []

    def missing(name, exc):
        partial.append({"source": name, "error": str(exc)[:200]})
    if first["prev"][1]:
        missing("the comparison period", first["prev"][1])
    prev = first["prev"][0] if not first["prev"][1] else {"rows": rowstream.ListRows(), "checked_at": time.time(),
                                                          "new_since_last": 0}
    # the locations this read is for: a person's set, or the one chosen above, or None for the whole company. Every
    # source below is cut to it before anything is summed (audit R01, 17 Dec 2026)
    scope = only if only is not None else ({location.upper()} if location else None)
    cur_all, prev_all = cur["rows"], prev["rows"]       # every location: which documents are split across others
    if only is not None:                    # some locations only: everything below is built from their entries
        cut = lambda rows: rows.where(locations=only) if hasattr(rows, "where") else \
            [r for r in rows if _in_scope(only, r.get("Location_Code"))]
        cur = dict(cur, rows=cut(cur["rows"]))       # cut in the query itself (SQLite), before anything is summed
        prev = dict(prev, rows=cut(prev["rows"]))
    data = analytics.build(cur["rows"], prev["rows"], location or None)
    if first["prev"][1]:
        # with no comparison period every large item would read as "new": no comparison exception is raised
        data["exceptions"] = [e for e in data.get("exceptions") or [] if e.get("type") not in ("new", "missing", "price")]
    # Location intelligence (Overview): every location's purchase figures, on the all-locations read
    data["by_location"] = analytics.by_location(cur["rows"], prev["rows"]) if not location else None

    meta = {
        "company": company, "location": location or "", "scope": sorted(only) if only is not None else None,
        "current": [c_from.isoformat(), c_to.isoformat()],
        "prior": [p_from.isoformat(), p_to.isoformat()],
        "like_for_like": like_for_like, "mode": analytics.split_mode(mode)[0], "compare": analytics.split_mode(mode)[1], "period_label": label,
        "currency": company_currency(company, settings),
        "currency_note": "Amounts are in the company's own posting currency, as Business Central "
                         "stores them; nothing is converted.",
        "checked_at": datetime.fromtimestamp(cur["checked_at"]).isoformat(timespec="seconds"),
        "new_since_last": cur.get("new_since_last", 0),
        "refresh_seconds": config.REFRESH_SECONDS,
        "expected_cost_included": config.INCLUDE_EXPECTED_COST,
        "late_days": settings["thresholds"]["invoice_posting_late_days"],
        "read_only": True,
    }

    ve_cur = cur["rows"].where(lambda r: r.get("Location_Code") == location) if location else cur["rows"]
    inv_data, ops = None, None
    try:
        if first["vcur"][1]:
            raise first["vcur"][1]
        vcur = first["vcur"][0]
        if first["vprev"][1]:
            missing("the comparison period's supplier invoices", first["vprev"][1])
        vprev = first["vprev"][0] if not first["vprev"][1] else {"rows": []}
        split_docs = 0
        v_named = vcur["rows"]              # the vendor of each document, for naming it (never its amount)
        if scope is not None:
            # A vendor ledger entry is a whole invoice: its amount can hold lines of other locations and services
            # with no location at all. Only invoices whose item lines are all at these locations count in the
            # supplier figures; an invoice split with other locations keeps its item lines (above) and is left out
            # of the invoice totals, said on the screen (audit R01).
            def pure_and_touched(rows_all):
                inside, outside = set(), set()
                for r in rows_all:
                    (inside if _in_scope(scope, r.get("Location_Code")) else outside).add(str(r.get("Document_No")))
                return inside - outside, inside
            pc, tc = pure_and_touched(cur_all)
            pp, _tp = pure_and_touched(prev_all)
            split_docs = len({str(r.get("Document_No")) for r in vcur["rows"]
                              if str(r.get("Document_No")) in tc - pc and r.get("Document_Type") == "Invoice"})
            v_named = [dict(r, Amount_LCY=None) for r in vcur["rows"] if str(r.get("Document_No")) in tc]
            # the vendor entries of their own invoices only, as a stream of the file (R05)
            sel = lambda rows, keep: rows.where(lambda r: str(r.get("Document_No")) in keep) if hasattr(rows, "where") \
                else [r for r in rows if str(r.get("Document_No")) in keep]
            vcur = dict(vcur, rows=sel(vcur["rows"], pc))
            vprev = dict(vprev, rows=sel(vprev["rows"], pp))
        registers, reg_status = None, None
        lo, hi = cur["rows"].entry_range()            # asked of SQLite, not a list of every entry (R05)
        if lo is not None:
            try:
                registers, reg_status = client.registers_for(company, lo or 0, hi or 0)
            except BCError as exc:
                reg_status = {"error": str(exc)}
        else:
            reg_status = client.register_fields(company)
            registers = [] if reg_status and "error" not in reg_status else None
        inv_data = invoices.build(vcur["rows"], vprev["rows"], cur["rows"], prev["rows"],
                                  registers, reg_status, location or None)
        if scope is not None:
            inv_data["kpis"]["split_left_out"] = split_docs
            inv_data["scope_note"] = (
                "Supplier invoice figures count only the invoices whose item lines are all at "
                + ", ".join(sorted(scope)) + "; invoices for services and " + f"{split_docs} invoices shared with "
                "other locations are left out of them (their item lines are in the purchase figures).")

        suppliers = operations.supplier_index(v_named)
        lookup = None
        if registers:
            starts = [r["from"] for r in registers]
            from bisect import bisect_right

            def lookup(entry):
                i = bisect_right(starts, entry) - 1
                if i >= 0 and registers[i]["from"] <= entry <= registers[i]["to"]:
                    return registers[i]["user"]
                return ""
        docs = operations.documents(ve_cur, suppliers, lookup)
        # an order list that could not be read was taken as no open orders: po_error stayed empty, so the
        # daily run could close the orders' exceptions as resolved (audit R06)
        po_rows, po_error = (first["po"][0] or [], None) if not first["po"][1] else ([], str(first["po"][1])[:300])
        if po_error:
            missing("the open purchase orders", po_error)
        pos = operations.purchase_orders(po_rows, settings)
        if scope is not None:
            pos = [p for p in pos if _in_scope(scope, p.get("location"))]
        if data.get("by_location") is not None:
            # suppliers and open orders of every location, for the location squares
            from collections import defaultdict as _dd
            # Only invoice and credit-memo lines name a supplier (receipt lines carry the
            # receipt number, which the vendor ledger does not know), and on those the
            # actual cost is the purchase: the expected cost there is the receipt's reversal.
            loc_sup = _dd(lambda: _dd(float))
            for r in ve_cur:
                if r.get("Document_Type") not in (operations.INV, operations.CM):
                    continue
                sup = (suppliers.get(str(r.get("Document_No"))) or {}).get("vendor")
                if not sup:
                    continue
                loc_sup[r.get("Location_Code") or "?"][sup] += float(r.get("Cost_Amount_Actual") or 0)
            for loc, sups in loc_sup.items():
                tot = sum(v for v in sups.values() if v > 0)
                best = max(sups.items(), key=lambda kv: kv[1]) if sups else ("", 0)
                rec = data["by_location"].setdefault(loc, {"cur": 0, "prev": 0})
                rec["suppliers"] = sum(1 for v in sups.values() if v > 0)
                rec["top_supplier"] = [best[0], best[1], (best[1] / tot * 100) if tot else None]
            for p in pos:
                rec = data["by_location"].get(p["location"] or "?")
                if rec is None:
                    continue
                o = rec.setdefault("orders", {"open": 0, "value": 0.0, "awaiting": 0.0, "awaiting_orders": 0, "stale": 0})
                o["open"] += 1
                if p.get("currency", currency.code()) == currency.code():   # one currency in a sum (R07)
                    o["value"] += p.get("amount") or 0
                o["awaiting"] += p["received_not_invoiced"]
                o["awaiting_orders"] += 1 if p["received_not_invoiced"] > 0 else 0
                o["stale"] += 1 if p.get("flag") else 0
        if location:
            pos = [p for p in pos if p["location"] == location]
        order_hist = history.track_orders(company, pos)
        for p in pos:
            h = order_hist.get(p["no"], {})
            p["hours_in_status"] = h.get("hours_in_status")
            p["released_after_hours"] = h.get("released_after_hours")
            p["first_seen"] = h.get("first_seen")

        # ---- requisitions (only if the worksheet is published) ----
        if first["requisitions"][1]:
            req_rows, req_status = None, {"error": str(first["requisitions"][1])[:300]}
        else:
            req_rows, req_status = first["requisitions"][0]
        data["postings"] = postings.build(ve_cur, settings, label)
        data["requisitions"] = (requisition_view.build(req_rows, settings) if req_rows is not None
                                else {"unavailable": req_status})
        if req_rows is not None:
            # the planning leftovers are not requisitions, so they must not reach the
            # events feed, the exception list or the counters either
            req_rows, _leftovers = requisition_view.split(req_rows)
        reqs, closed_reqs, req_exceptions = [], [], []
        if req_rows is not None:
            if location:
                req_rows = [r for r in req_rows if r["location"] == location]
            if only is not None:
                req_rows = [r for r in req_rows if _in_scope(only, r.get("location"))]
            # a read of some locations closes only their vanished lines, never those of the others
            req_hist, closed_reqs = history.track_requisitions(
                company, req_rows, {location.upper()} if location else only)
            reqs = operations.requisitions(req_rows, req_hist, settings)
            req_exceptions = operations.requisition_exceptions(reqs, settings)

        prices, price_status = (first["prices"][0] if not first["prices"][1]
                                else (None, {"available": False, "reason": str(first["prices"][1])[:300]}))
        item_avg = operations.item_averages(ve_cur)
        try:
            catalog = client.item_catalog(company)
        except BCError:
            catalog = {}
        # like for like only (audit R09): each item's agreed lines, the suppliers' own invoiced prices, its unit
        lines_by_item = {}
        for x in (price_status or {}).get("_lines") or []:
            lines_by_item.setdefault(str(x.get("item")), []).append(x)
        contract_rows, contract_exceptions = operations.contract_exceptions(
            item_avg, prices, settings, lines_by_item, operations.vendor_averages(ve_cur, suppliers), catalog,
            c_to.isoformat())
        try:
            vendor_names = {str(v.get("No") or ""): v.get("Name") or "" for v in client.vendor_cards(company)}
        except BCError:
            vendor_names = {}
        data["contracts"] = contracts.build(ve_cur, prices or {}, price_status, catalog, settings, label,
                                            suppliers, vendor_names)
        if data.get("by_location") is not None:
            # Supplier performance → Location intelligence / Whole company (sent by /api/suppliers/locations only)
            # held packed (zlib of its JSON): a year by location, supplier and item is some 300,000 lines, 20 MB as
            # Python lists in every summary held, against 3 MB packed; opened only by /api/suppliers/locations (R05)
            data["_supplier_matrix"] = Packed(operations.supplier_matrix(
                ve_cur, suppliers, prev["rows"], operations.supplier_index(vprev["rows"]), catalog))

        sla = (operations.sla_exceptions(docs, pos, data["movers"], settings, meta)
               + req_exceptions + contract_exceptions)
        rank = {"critical": 0, "warning": 1, "info": 2}
        sla.sort(key=lambda e: (rank.get(e["severity"], 3), -abs(e.get("impact") or 0)))
        if data.get("by_location") is not None:
            for e in sla:
                for loc in {x.strip() for x in str(e.get("location") or "").split(",") if x.strip()}:
                    rec = data["by_location"].get(loc)
                    if rec is not None:
                        x = rec.setdefault("exceptions", {"critical": 0, "warning": 0, "info": 0})
                        x[e.get("severity") if e.get("severity") in x else "info"] += 1
        sup_all, sup_total = operations.supplier_summary(docs, settings, limit=None)
        sup_rows = sup_all[:20]
        ops = {
            "events": operations.events(docs, pos, reqs=reqs, closed_reqs=closed_reqs, order_hist=order_hist),
            "purchase_orders": pos[:500],
            "requisitions": reqs, "closed_requisitions": closed_reqs,
            "requisition_status": ({"available": True, "open": len(reqs),
                                    "note": (req_status or {}).get("_note", ""),
                                    "fields": (req_status or {}).get("_fields", [])}
                                   if req_rows is not None else
                                   {"available": False, "reason": (req_status or {}).get("error", "")}),
            "history": history.stats(),
            "contract_prices": contract_rows[:40], "price_status": price_status,
            "contract_above": _contract_above(contract_rows, settings),
            "po_error": po_error, "sla": sla, "suppliers": sup_rows, "supplier_total": sup_total,
            # Purchasing charts → Pareto: every supplier's invoiced spend, largest first (name, spend)
            "supplier_pareto": {"rows": [[r["supplier"], round(r["spend"], 2)] for r in sup_all if r["spend"] > 0][:60],
                                "count": sum(1 for r in sup_all if r["spend"] > 0),
                                "total": round(sum(r["spend"] for r in sup_all if r["spend"] > 0), 2)},
            "pending_invoice_value": sum(p["received_not_invoiced"] for p in pos),
            "open_orders": len(pos),
            # totals are counted on every order, not on the sixty carried to the screen
            "po_summary": {
                "orders": len(pos),
                "released": sum(1 for p in pos if p.get("status") == "Released"),
                "open_status": sum(1 for p in pos if p.get("status") == "Open"),
                "awaiting_invoice": sum(p["received_not_invoiced"] for p in pos),
                "awaiting_invoice_orders": sum(1 for p in pos if p["received_not_invoiced"] > 0),
                # orders in the company's currency only; an order in another currency is never added to them
                # (audit R07): their totals by currency are below
                "value": sum(p.get("amount") or 0 for p in pos if p.get("currency", currency.code()) == currency.code()),
                "other_currencies": {c: round(sum(p.get("amount") or 0 for p in pos if p.get("currency") == c), 2)
                                     for c in sorted({p.get("currency") for p in pos} - {currency.code(), None})},
                "shown": min(len(pos), 500),
                "invoice_due": sum(1 for p in pos if p.get("flag") == "invoice_due"),
                "stale": sum(1 for p in pos if p.get("flag") == "stale"),
                "note": "Every open purchase order Business Central holds today, whatever its date. An "
                        "order raised in August and still open counts here, so this figure is larger than "
                        "an extract filtered to one month.",
            },
            "documents_total": len(docs),
            "documents_shown": min(len(docs), 800),
            "documents": sorted(
                [{"no": d["no"], "type": d["type"], "supplier": d["supplier"], "user": d["user"],
                  "posting": d["posting"], "document_date": d["document_date"], "lines": d["lines"],
                  "value": d["value"], "locations": sorted(d["locations"]), "neg_lines": d["neg_lines"],
                  "zero_lines": d["zero_lines"]} for d in docs.values()],
                key=lambda d: d["posting"] or "", reverse=True)[:800],
        }
        data["invoices"] = inv_data

        prev_items = operations.item_averages(prev["rows"] if not location else
                                              analytics._only(prev["rows"], location))
        free_text = []
        if first["lines"][1]:
            missing("the purchase order lines (free-text lines)", first["lines"][1])
        for l in (first["lines"][0] or []) if not first["lines"][1] else []:
            if scope is not None and not _in_scope(scope, l.get("Location_Code")):
                continue
            if l.get("Document_Type") == "Order" and not (l.get("No_") or "").strip() and (l.get("Description") or "").strip():
                free_text.append({"Description": (l.get("Description") or "").strip(),
                                  "Quantity": l.get("Quantity"), "Location": l.get("Location_Code") or "",
                                  "Unit of measure": l.get("Unit_of_Measure_Code") or "",
                                  "Order date": l.get("Order_Date")})
        data["quality"] = quality.build(ve_cur, vcur["rows"], docs, prev_items, item_avg, free_text)
    except BCError as exc:
        print(f"[{datetime.now():%H:%M:%S}] Operations data unavailable: {exc}", file=sys.stderr)
        data["invoices"] = {"error": str(exc)}
        data["quality"] = {"checks": [], "totals": {"findings": 0}, "error": str(exc)}
        # nothing of the orders was read: their figures are None and said as not read, never 0 (design standard v1)
        missing("the operations data (orders, supplier invoices)", exc)
        ops = {"error": str(exc), "po_error": str(exc)[:300], "events": [], "purchase_orders": [], "sla": [], "suppliers": [],
               "pending_invoice_value": None, "open_orders": None, "documents": [], "documents_total": 0,
               "documents_shown": 0, "requisitions": [],
               "closed_requisitions": [], "requisition_status": {"available": False, "reason": str(exc)}}

    data["operations"] = ops
    gaps = list(operations.DATA_GAPS)
    if (ops.get("requisition_status") or {}).get("available"):
        gaps = [g for g in gaps if g is not operations.REQUISITION_GAP]
    if (ops.get("price_status") or {}).get("available"):
        gaps = [g for g in gaps if g is not operations.CONTRACT_PRICE_GAP]
    data["gaps"] = gaps
    data["settings"] = settings
    # the Exceptions register: what it holds of the company (found by the daily run or tracked by hand)
    week_ago = (date.today() - timedelta(days=7)).isoformat()
    reg_all = [x for x in exreg.query("all", company=company, limit=100000)["items"]
               if (scope is None or _in_scope(scope, x.get("location")))
               and (x["status"] in exreg.ACTIVE or (x["closed_at"] or "") >= week_ago)]
    reg = [x for x in reg_all if x["status"] in exreg.ACTIVE]
    data["register"] = {x["subject"]: {"id": x["id"], "status": x["status"], "owner": x["owner"], "due": x["due"],
                                       "source": x["source"], "overdue": x["overdue"]} for x in reg}
    tracked = set(data["register"])
    # the reports read the register as they read the Action center (title, owner, priority, due, status)
    pri = {"critical": "Critical", "warning": "High", "info": "Low"}
    data["actions"] = [{"title": x["title"], "owner": x["owner"], "priority": pri.get(x["severity"], "Medium"),
                        "due_date": x["due"], "source_exception": x["subject"], "id": x["id"],
                        "status": "Overdue" if x["overdue"] else {"Closed": "Resolved"}.get(x["status"], x["status"])}
                       for x in reg_all]
    untracked = [e for e in (ops.get("sla") or []) if e["code"] not in tracked]
    data["untracked"] = {
        "critical": [e for e in untracked if e["severity"] == "critical"][:40],
        "warning": [e for e in untracked if e["severity"] == "warning"][:40],
        "counts": {"critical": sum(1 for e in untracked if e["severity"] == "critical"),
                   "warning": sum(1 for e in untracked if e["severity"] == "warning"),
                   "impact": sum(abs(e.get("impact") or 0) for e in untracked
                                 if e["severity"] in ("critical", "warning"))},
        "note": "Exceptions of the selected period that the Exceptions register does not hold yet: the daily run "
                "reads the month in progress, so another period, or what appeared since this morning, is not in it.",
    }
    data["action_keys"] = sorted(tracked)
    if "error" not in ops:
        data["brief"] = brief.build(data, inv_data, ops, settings, meta, len(operations.DATA_GAPS))
    meta["query_ms"] = int((time.time() - t0) * 1000)
    meta["partial"] = partial
    data["meta"] = meta
    first.clear()        # the errors kept in it hold this frame (its rows) through their tracebacks (R05)

    # the drill-down no longer reads the last result built by anyone: it asks for the read of the company, period
    # and location of the screen it is opened from (drill(), audit R12, 17 Dec 2026)
    return data


_stock_cache = {}


def _month_bounds(month):
    """'2026-08' -> (2026-07-31, 2026-08-01, 2026-08-31). The day before the month is the
    opening balance date, because BC answers 'stock up to and including' this date."""
    year, mon = int(month[:4]), int(month[5:7])
    start = date(year, mon, 1)
    end = date(year + (mon == 12), (mon % 12) + 1, 1) - timedelta(days=1)
    return start - timedelta(days=1), start, end


def stock_screen(company, location, month, mode="bridge", header_period=None):
    """The monthly stock bridge for one location, reconciled against Business Central."""
    key = (company, location or "", month, mode)
    hit = _stock_cache.get(key)
    if hit and time.time() - hit[0] < 900:
        return hit[1]
    before, start, end = _month_bounds(month)
    settings = store.get_settings()
    currency.set_current(company_currency(company, settings))
    sources, t0 = [], time.time()
    settled = end < date.today()
    age = 86400 if settled else 900
    reads = in_parallel({
        "opening": lambda: client.inventory_at(company, location, before.isoformat(), age),
        "closing": lambda: client.inventory_at(company, location, end.isoformat(), age),
        # the raw movements are read once and turned into the bridge; they are not kept,
        # because a month of one location is 40,000 rows and the bridge is a few hundred
        "ile": lambda: client.item_ledger(company, location, start.isoformat(), end.isoformat(), 0),
        "sku": lambda: client.stockkeeping_units(company, location),
    }, workers=4)
    for name, label in (("opening", f"Stock at {before.isoformat()}"),
                        ("closing", f"Stock at {end.isoformat()}"),
                        ("ile", "Item ledger entries for the month")):
        value, err = reads[name]
        sources.append({"source": label, "status": "unavailable" if err else "verified",
                        "reason": str(err)[:300] if err else "",
                        "rows": (len(value[0]) if name != "ile" and value else
                                 len(value) if value else 0)})
    if any(reads[n][1] for n in reads if n != "sku"):
        out = {"available": False, "sources": sources, "month": month, "location": location,
               "error": "Data unavailable or not verified in Business Central."}
        _stock_cache[key] = (time.time(), out)
        return out

    opening, cards_open = reads["opening"][0]
    closing, cards_close = reads["closing"][0]
    cards = {**cards_open, **cards_close}
    ile = reads["ile"][0]
    expected_ile = client.count(company, config.BC_ILE_ENTITY,
                                f"Posting_Date ge {start.isoformat()} and Posting_Date le {end.isoformat()}"
                                + (f" and Location_Code eq '{location}'" if location else ""))

    skus, sku_status = reads["sku"][0] if not reads["sku"][1] else ({}, {
        "available": False, "reason": str(reads["sku"][1])[:300]})
    rows = stock.build(ile, opening, closing, cards, skus, location or "")
    cadence = stock.parse_cadence((settings.get("stock") or {}).get("cadence"))
    policy = stock.policy_for(location or "*", cadence)
    totals = stock.summary(rows, sku_status, location or "", month)
    exceptions = stock.exceptions(rows, settings, location or "all locations", policy)
    categories = stock.category_view(rows, policy)
    why = stock.causes(rows, totals, categories, policy, sku_status)
    this_week = stock.decisions(rows, categories, policy, location or "all locations", settings)
    out = {
        "available": True, "company": company, "location": location or "", "month": month,
        "period": [start.isoformat(), end.isoformat()], "opening_date": before.isoformat(),
        "currency": currency.code(), "settled": settled,
        "rows": rows[:400], "row_count": len(rows), "totals": totals, "exceptions": exceptions[:80],
        "sku_status": sku_status, "proposed": stock.proposed_parameters(rows, policy),
        "policy": policy, "categories": categories, "causes": why, "decisions": this_week,
        "header_period": header_period or "",
        "period_mismatch": bool(header_period and not header_period.startswith(month)),
        "sources": sources, "ms": int((time.time() - t0) * 1000),
        "completeness": {"ile_rows_read": len(ile), "ile_rows_expected": expected_ile,
                         "complete": expected_ile is None or len(ile) >= expected_ile},
        "provenance": {
            "datasets": [f"{config.BC_ILE_ENTITY} (posted movements of the month)",
                         f"{config.BC_ITEMS_ENTITY} InventorybyDate with Date_Filter '..date' "
                         f"(opening and closing balance)"],
            "method": "Opening plus receipts less returns, plus transfers in less transfers out, plus "
                      "assembly output less assembly consumption, less sales and other consumption, plus "
                      "and less inventory adjustments. The result is compared with the balance Business "
                      "Central itself reports at the month end.",
            "valuation": "Quantities are posted movements. Values are quantity times the item card's unit "
                         "cost, which is a management valuation, not the posted inventory value in the "
                         "general ledger.",
            "unavailable": [
                "Variant codes: not published on the item ledger, so a bridge line covers all variants.",
                ("Reorder point and maximum inventory: read from the published stockkeeping unit cards. "
                 f"{sku_status.get('with_maximum', 0):,} of {sku_status.get('cards', 0):,} cards carry a "
                 f"maximum and {sku_status.get('with_reorder_point', 0):,} a reorder point, so the check "
                 f"applies only to those items."
                 if sku_status.get("available") else
                 "Reorder point and maximum inventory: the stockkeeping unit service could not be read."),
                "Supplier lead time: not published, so a reorder point is measured against usage only.",
                "Physical inventory ledger entries: not published, so a count is visible only as the "
                "adjustment it produced.",
                "Expiry: only where the entry carries a lot with an expiration date.",
            ],
        },
    }
    _stock_cache[key] = (time.time(), out)
    if len(_stock_cache) > 4:          # each entry is a whole month of one location
        for k, _ in sorted(_stock_cache.items(), key=lambda kv: kv[1][0])[:2]:
            _stock_cache.pop(k, None)
    return out


def stock_overview(company, month):
    """Stock value by location at the month end against the month before. Read from the
    item cards, so it needs no movement history and stays quick."""
    before, start, end = _month_bounds(month)
    settings = store.get_settings()
    currency.set_current(company_currency(company, settings))
    locations = [l["code"] for l in client.locations(company)]
    settled = end < date.today()
    age = 86400 if settled else 900
    jobs = {}
    for loc in locations:
        jobs[f"end::{loc}"] = (lambda l=loc: client.inventory_at(company, l, end.isoformat(), age))
        jobs[f"start::{loc}"] = (lambda l=loc: client.inventory_at(company, l, before.isoformat(), age))
    got = in_parallel(jobs, workers=6)
    rows, failed = [], []
    for loc in locations:
        e, e_err = got[f"end::{loc}"]
        s_, s_err = got[f"start::{loc}"]
        if e_err or s_err:
            failed.append(loc)
            continue
        bal_end, cards = e
        bal_start, _ = s_
        value_end = sum(q * (cards.get(i, {}).get("unit_cost") or 0) for i, q in bal_end.items())
        value_start = sum(q * (cards.get(i, {}).get("unit_cost") or 0) for i, q in bal_start.items())
        rows.append({"location": loc, "items": len(bal_end), "value": value_end,
                     "previous": value_start, "change": value_end - value_start,
                     "negative_items": sum(1 for q in bal_end.values() if q < 0)})
    rows.sort(key=lambda r: -r["value"])
    return {"company": company, "month": month, "currency": currency.code(), "rows": rows,
            "unavailable": failed, "settled": settled,
            "total": sum(r["value"] for r in rows), "previous": sum(r["previous"] for r in rows),
            "note": "Value is quantity on hand at the month end times the item card's unit cost. It is a "
                    "management figure, not the posted inventory value in the general ledger; the finance "
                    "tower shows the accounting value."}


_compliance_cache = {}


def nopo_screen(company, month):
    """Document control → Invoices without PO: the month's reading (compliance_screen) with the follow-up each
    invoice has in this tower's register."""
    out = dict(compliance_screen(company, month))
    if out.get("available"):
        keys = {f"nopo-{company}-{i['invoice']}" for i in out.get("invoices") or []}
        out["followup"] = {x["subject"]: {"status": x["status"], "owner": x["owner"], "due": x["due"]}
                           for x in exreg.query("all", company=company, limit=100000)["items"]
                           if x["subject"] in keys}
    return out


def transit_screen(company, refresh=False, scope=None):
    """Document control → Transfers in transit, moved here from Finance (Geri, 22 Nov 2026). Read by the Finance
    tower (transit.py, its BC reading and the in-transit threshold of its settings) over the internal network;
    scope = the BC locations of a person limited to some (Finance cuts to the transfers leaving or reaching them).
    The follow-up: the items tracked earlier in Finance's register and those tracked here since."""
    import requests
    params = {"company": company, "refresh": "1" if refresh else ""}
    if scope is not None:
        params["locations"] = ",".join(sorted(scope))
    try:
        r = requests.get(f"{config.FINANCE_URL.rstrip('/')}/internal/transit", params=params, timeout=180,
                         headers={"X-Service-Token": auth.SERVICE_TOKEN})
        out = r.json()
    except (requests.RequestException, ValueError) as exc:
        return {"available": False, "error": "The Finance tower could not be reached.", "reason": str(exc)[:200]}
    if not r.ok:
        return {"available": False, "error": out.get("error") or f"Finance answered {r.status_code}."}
    if out.get("available"):
        keys = {f"transit-{company}-{t['shipment']}" for t in out.get("transfers") or []}
        here = {x["subject"]: {"status": x["status"], "owner": x["owner"], "due": x["due"], "id": x["id"]}
                for x in exreg.query("all", company=company, limit=100000)["items"]
                if x["subject"] in keys and x["status"] in exreg.ACTIVE}
        out["followup"] = {**(out.get("followup") or {}), **here}
    return out


def compliance_screen(company, month, months_back=6):
    """Invoices posted without a purchase order, for one month and the months before it."""
    key = (company, month)
    hit = _compliance_cache.get(key)
    if hit and time.time() - hit[0] < 900:
        return hit[1]
    before, start, end = _month_bounds(month)
    settings = store.get_settings()
    currency.set_current(company_currency(company, settings))
    t0 = time.time()
    try:
        headers = client.posted_invoices(company, start.isoformat(), end.isoformat())
    except BCError as exc:
        return {"available": False,
                "error": "Data unavailable or not verified in Business Central.",
                "reason": str(exc)[:300]}
    docs = sorted(str(h.get("No")) for h in headers if h.get("No"))
    blank_lines = []
    if docs:
        try:
            blank_lines = client.invoice_lines_without_order(company, docs[0], docs[-1])
            blank_lines = [l for l in blank_lines if str(l.get("Document_No")) in set(docs)]
        except BCError:
            blank_lines = None            # the lines could not be read; partial cases unknown
    out = compliance.build(headers, blank_lines or [], settings, month)
    out["available"] = True
    out["company"] = company
    out["lines_read"] = len(blank_lines) if blank_lines is not None else None
    out["lines_note"] = ("Only the lines carrying no order number are read, within the block of document "
                         "numbers this month used."
                         if blank_lines is not None else
                         "The invoice lines could not be read, so partly linked invoices are not detected "
                         "in this period.")

    # the months before, so the trend is real rather than a single reading
    trend_jobs = {}
    cursor = start
    for _ in range(months_back):
        cursor = (cursor - timedelta(days=1)).replace(day=1)
        m_before, m_start, m_end = _month_bounds(cursor.strftime("%Y-%m"))
        trend_jobs[cursor.strftime("%Y-%m")] = (
            lambda a=m_start, b=m_end: client.posted_invoices(company, a.isoformat(), b.isoformat(), 86400))
    trend = [{"month": month, "rate": out["kpis"]["rate"], "invoices": out["kpis"]["invoices"],
              "breaches": out["kpis"]["no_order"] + out["kpis"]["partial"],
              "value": out["kpis"]["value_breach"]}]
    for name, (rows, err) in in_parallel(trend_jobs, workers=3).items():
        if err or rows is None:
            trend.append({"month": name, "rate": None, "invoices": None, "breaches": None, "value": None})
            continue
        live = [h for h in rows if not (h.get("Cancelled") or h.get("Corrective"))]
        breaches = [h for h in live if not str(h.get("Order_No") or "").strip()]
        trend.append({"month": name, "invoices": len(live), "breaches": len(breaches),
                      "rate": len(breaches) / len(live) * 100 if live else 0,
                      "value": sum(float(h.get("Amount") or 0) for h in breaches),
                      "note": "Header order number only; partly linked invoices are not counted here."})
    out["trend"] = sorted(trend, key=lambda t: t["month"])
    out["ms"] = int((time.time() - t0) * 1000)
    _compliance_cache[key] = (time.time(), out)
    if len(_compliance_cache) > 4:
        for k, _ in sorted(_compliance_cache.items(), key=lambda kv: kv[1][0])[:2]:
            _compliance_cache.pop(k, None)
    return out


def nopo_window(company, date_from, date_to):
    """Invoices without an order over any window of days, for the daily email.

    The same proof as the Invoices without PO screen (compliance.build), without the
    monthly trend, and read fresh: the email goes out once a day and must not rely on
    a figure held from the evening before."""
    settings = store.get_settings()
    currency.set_current(company_currency(company, settings))
    try:
        headers = client.posted_invoices(company, date_from.isoformat(), date_to.isoformat(), 60)
    except BCError as exc:
        return {"available": False, "error": "Data unavailable or not verified in Business Central.",
                "reason": str(exc)[:300]}
    docs = sorted(str(h.get("No")) for h in headers if h.get("No"))
    blank_lines = []
    if docs:
        try:
            wanted = set(docs)
            blank_lines = [l for l in client.invoice_lines_without_order(company, docs[0], docs[-1], 60)
                           if str(l.get("Document_No")) in wanted]
        except BCError:
            blank_lines = []
    out = compliance.build(headers, blank_lines, settings,
                           f"{date_from.isoformat()} to {date_to.isoformat()}")
    out["available"] = True
    return out


notifier = notify.Notifier(nopo_window, config.BC_COMPANY)
weekly = weekly_report.Weekly(lambda company, week, location="": _dashboard_build(company, week, location or "", "week"), client,
                              lambda: notifier.companies(), company_currency)


_streams_cache = {}


_streams_lock, _streams_reading = threading.Lock(), set()


def streams(company, week, location, mode="week", _fresh=False):
    """A held answer at once; a new read of a long period in its turn (heavy_read)."""
    hit = _streams_cache.get((company, week or "", location or "", mode))
    if hit and (time.time() - hit[0] < 600 or not _fresh):
        return _streams(company, week, location, mode, _fresh)
    with heavy_read(week, mode, "Purchase streams"):
        return _streams(company, week, location, mode, _fresh)


def _streams(company, week, location, mode="week", _fresh=False):
    """Procurement split into its streams: food and beverage, non-food, supplies,
    services and CAPEX. Read on demand, because it needs the item catalogue and the
    purchase postings in the general ledger as well as the value entries."""
    key = (company, week or "", location or "", mode)
    hit = _streams_cache.get(key)
    if hit and time.time() - hit[0] < 600:
        return hit[1]
    if hit and not _fresh:                   # older: the last one at once, a new read behind it
        with _streams_lock:
            start = key not in _streams_reading
            _streams_reading.add(key)
        if start:
            def again():
                try:
                    streams(company, week, location, mode, _fresh=True)
                except Exception:                                   # noqa: BLE001
                    traceback.print_exc()
                finally:
                    with _streams_lock:
                        _streams_reading.discard(key)
            threading.Thread(target=again, daemon=True, name="streams-refresh").start()
        return dict(hit[1], reading=True)
    location, only = _scope_of(location)
    c_from, c_to, p_from, p_to, like_for_like, label = _period(week, mode)
    # a long period's postings and invoices are read for this answer and not held after it (_streams_cache holds the
    # answer): a year to date is ~50,000 postings and ~35,000 invoices, 100 MB as rows (R05, 18 Dec 2026)
    long_read = (c_to - c_from).days > HEAVY_DAYS
    settings = store.get_settings()
    sources = []

    def _read(name, call, fallback, critical=True):
        t = time.time()
        try:
            value = call()
            sources.append({"source": name, "status": "verified", "ms": int((time.time() - t) * 1000)})
            return value
        except BCError as exc:
            sources.append({"source": name, "status": "unavailable", "critical": critical,
                            "ms": int((time.time() - t) * 1000), "reason": str(exc)[:300]})
            return fallback

    ve_all = period_rows(company, c_from, c_to, 120)["rows"]
    # a long period is a stream of the local file (R05): cut, not copied into a list
    if location:
        ve = ve_all.where(lambda r: r.get("Location_Code") == location) if hasattr(ve_all, "where") else \
            [r for r in ve_all if r.get("Location_Code") == location]
    else:
        ve = ve_all
    if only is not None:
        ve = ve.where(locations=only) if hasattr(ve, "where") else [r for r in ve if _in_scope(only, r.get("Location_Code"))]
    ve_flt = (f"Posting_Date ge {c_from.isoformat()} and Posting_Date le {c_to.isoformat()}"
              + (f" and {config.BC_PURCHASE_FILTER}" if config.BC_PURCHASE_FILTER else ""))
    ve_expected = client.count(company, config.BC_ENTITY, ve_flt)
    ve_complete = ve_expected is None or len(ve_all) >= ve_expected
    sources.append({"source": "Value entries (item purchases)",
                    "status": "verified" if ve_complete else "partial",
                    "rows": len(ve_all), "expected": ve_expected,
                    "reason": ("" if ve_complete else
                               f"Business Central counts {ve_expected} rows but only {len(ve_all)} were "
                               f"returned, so this period is incomplete.")})

    catalog = _read("Item cards (category codes)", lambda: client.item_catalog(company), {})
    accounts = _read("Chart of accounts", lambda: client.chart_of_accounts(company), {})
    cl = settings["classification"]
    service_map = {}
    for part in (cl.get("service_accounts") or "").split(","):
        if "=" in part:
            k, _, v = part.partition("=")
            if v.strip() in classify.TYPES:
                service_map[k.strip()] = v.strip()
    capex_accounts = [a.strip() for a in (cl.get("capex_accounts") or "").split(",") if a.strip()] \
        or classify.DEFAULT_CAPEX_ACCOUNTS
    rules = {"capex_accounts": capex_accounts, "service_map": service_map,
             "goods_prefixes": (cl.get("goods_prefixes") or "").strip() or classify.DEFAULT_GOODS_PREFIXES,
             "service_prefix": (cl.get("service_prefix") or "").strip() or classify.DEFAULT_SERVICE_PREFIX,
             "prepayment_prefix": (cl.get("prepayment_prefix") or "").strip() or classify.DEFAULT_PREPAYMENT_PREFIX}
    wanted_accounts = classify.accounts_to_read(accounts, rules)
    gl = _read("Purchase postings in the general ledger",
               lambda: client.purchase_gl_entries(company, c_from.isoformat(), c_to.isoformat(),
                                                  wanted_accounts, keep=not long_read), [])
    gl_expected = client.count(
        company, config.BC_GL_ENTITY,
        f"Posting_Date ge {c_from.isoformat()} and Posting_Date le {c_to.isoformat()} "
        f"and Source_Code eq '{config.BC_PURCHASE_SOURCE_CODE}'")
    # the account-by-account read is deliberately narrower than the full purchase sweep,
    # so a smaller number here is expected; it is reported, not treated as a loss
    gl_source = next((x for x in sources if x["source"].startswith("Purchase postings")), None)
    if gl_source:
        gl_source["rows"] = len(gl)
        gl_source["all_purchase_postings"] = gl_expected
    vendor_rows = _read("Vendor ledger entries",
                        lambda: cache.get(company, c_from.isoformat(), c_to.isoformat(), 300,
                                          kind="vendor")["rows"], [])
    suppliers_by_doc = {str(r.get("Document_No")): {"vendor": r.get("Vendor_Name"),
                                                    "vendor_no": r.get("Vendor_No")}
                        for r in vendor_rows}

    maps = classify.parse_maps(cl)
    # the posted invoices name the location (else the department) of a posting in the general ledger
    heads = _read("Posted purchase invoices", lambda: client.posted_invoices(company, c_from.isoformat(),
                                                                             c_to.isoformat(), keep=not long_read),
                  [], critical=False)
    head_loc = {str(h.get("No") or ""): (h.get("Location_Code") or h.get("Shortcut_Dimension_1_Code") or "").strip()
                for h in heads}
    if only is not None:                    # some locations only: their postings and invoices
        gl = [g for g in gl if _in_scope(only, head_loc.get(str(g.get("Document_No") or ""), ""))]
        heads = [h for h in heads if _in_scope(only, head_loc.get(str(h.get("No") or ""), ""))]

    item_streams, item_rows, unclassified, by_field = classify.item_types(ve, catalog, maps)
    n_gl = len(gl)
    gl_streams, gl_rows, skipped, unknown_accounts, goods = classify.gl_types(
        gl, accounts, suppliers_by_doc, rules, consume=long_read)
    summary = classify.summarize(item_streams, gl_streams)
    exceptions = classify.service_exceptions(gl_rows, settings, suppliers_by_doc)

    unclassified_rows = sorted(({"item": k, **v} for k, v in unclassified.items()),
                               key=lambda r: -r["value"])
    services = [r for r in gl_rows if r["type"] not in ("CAPEX",)]
    capex = [r for r in gl_rows if r["type"] == "CAPEX"]
    gl_source = next((x for x in sources if x["source"].startswith("Purchase postings")), {})

    # ---- Buying → Location intelligence: everything above by location. Item lines carry their location;
    # postings in the general ledger take the location (else the department) of their posted invoice.
    by_loc = {}

    def bl(code):
        return by_loc.setdefault(code or "", {"types": {}, "item_value": 0.0, "services": 0.0, "capex": 0.0,
                                              "prepay": 0.0, "svc_accounts": {}, "capex_docs": [], "invoices": 0,
                                              "invoiced": 0.0, "no_po": 0, "no_po_value": 0.0, "credit_memos": 0,
                                              "suppliers": {}, "nopo_docs": []})
    # the detail behind each purchase type of a location: by category (group 3 of the item card, else group 4) and
    # by item; postings in the general ledger by account and by document
    det = {}

    def dt(code, ptype):
        return det.setdefault((code or "", ptype), {"cats": {}, "items": {}, "lines": 0})
    for r in item_rows:
        L = bl(r["location"])
        L["types"][r["type"]] = L["types"].get(r["type"], 0.0) + r["value"]
        L["item_value"] += r["value"]
        D = dt(r["location"], r["type"])
        cat = (r["group3"] or r["group4"] or "").strip()
        c = D["cats"].setdefault(cat or "(no category 3 or 4)", {"value": 0.0, "items": set(), "level": "3" if r["group3"] else "4" if r["group4"] else ""})
        c["value"] += r["value"]
        c["items"].add(r["item"])
        it = D["items"].setdefault(r["item"] or r["description"], {"no": r["item"], "desc": r["description"], "cat": cat,
                                                                   "qty": 0.0, "value": 0.0, "lines": 0, "docs": set(),
                                                                   "sup": defaultdict(float), "last": ""})
        it["qty"] += r["quantity"]
        it["value"] += r["value"]
        it["lines"] += 1
        it["docs"].add(r["document"])
        it["last"] = max(it["last"], str(r["posting"] or "")[:10])
        sup = (suppliers_by_doc.get(str(r["document"])) or {}).get("vendor")
        if sup:
            it["sup"][sup] += r["value"]
        D["lines"] += 1
    for r in gl_rows:
        D = dt(head_loc.get(str(r["document"]), ""), r["type"])
        acc = f"{r['account']} {r['account_name']}".strip()
        c = D["cats"].setdefault(acc, {"value": 0.0, "items": set(), "level": "account"})
        c["value"] += r["value"]
        c["items"].add(r["document"])
        it = D["items"].setdefault(str(r["document"]), {"no": str(r["document"]), "desc": r["supplier"], "cat": acc, "qty": None,
                                                        "value": 0.0, "lines": 0, "docs": {r["document"]},
                                                        "sup": defaultdict(float), "last": ""})
        it["value"] += r["value"]
        it["lines"] += 1
        it["last"] = max(it["last"], str(r["posting"] or "")[:10])
        if r["supplier"]:
            it["sup"][r["supplier"]] += r["value"]
        D["lines"] += 1
    for (code, ptype), D in det.items():
        items = sorted(D["items"].values(), key=lambda x: -abs(x["value"]))
        bl(code).setdefault("detail", {})[ptype] = {
            "cats": sorted(([k, round(v["value"]), len(v["items"]), v["level"]] for k, v in D["cats"].items()), key=lambda x: -x[1]),
            "items": [{"no": x["no"], "desc": x["desc"], "cat": x["cat"], "qty": round(x["qty"], 2) if x["qty"] is not None else None,
                       "value": round(x["value"]), "lines": x["lines"], "docs": len(x["docs"]), "last": x["last"],
                       "sup": max(x["sup"].items(), key=lambda kv: kv[1])[0] if x["sup"] else ""} for x in items[:120]],
            "count": len(items), "lines": D["lines"]}
    for r in gl_rows:
        L = bl(head_loc.get(str(r["document"]), ""))
        if r["type"] == "CAPEX":
            L["capex"] += r["value"]
            if len(L["capex_docs"]) < 10:
                L["capex_docs"].append([r["document"], r["supplier"], f"{r['account']} {r['account_name']}", round(r["value"])])
        elif r["type"] == "Prepayments and advances":
            L["prepay"] += r["value"]
        elif r["type"] == "Unclassified":
            pass
        else:
            L["services"] += r["value"]
            k = f"{r['account']} {r['account_name']}"
            L["svc_accounts"][k] = L["svc_accounts"].get(k, 0.0) + r["value"]
        L["types"][r["type"]] = L["types"].get(r["type"], 0.0) + r["value"]
    for h in heads:
        if h.get("Cancelled"):
            continue
        L = bl((h.get("Location_Code") or h.get("Shortcut_Dimension_1_Code") or "").strip())
        amt = float(h.get("Amount") or 0)
        if h.get("Corrective") or amt < 0:
            L["credit_memos"] += 1
            continue
        L["invoices"] += 1
        L["invoiced"] += amt
        v = (h.get("Buy_from_Vendor_Name") or "").strip()
        L["suppliers"][v] = L["suppliers"].get(v, 0.0) + amt
        if not (h.get("Order_No") or "").strip():
            L["no_po"] += 1
            L["no_po_value"] += amt
            L["nopo_docs"].append([str(h.get("No") or ""), v, str(h.get("Posting_Date") or "")[:10], round(amt)])
    for L in by_loc.values():
        for k in ("item_value", "services", "capex", "prepay", "invoiced", "no_po_value"):
            L[k] = round(L[k])
        L["types"] = {k: round(v) for k, v in sorted(L["types"].items(), key=lambda kv: -kv[1]) if round(v)}
        L["svc_accounts"] = sorted(([k, round(v)] for k, v in L["svc_accounts"].items()), key=lambda kv: -kv[1])[:8]
        L["suppliers"] = sorted(([k, round(v)] for k, v in L["suppliers"].items()), key=lambda kv: -kv[1])[:6]
        L["nopo_docs"] = sorted(L["nopo_docs"], key=lambda x: -x[3])[:10]

    critical_missing = [x for x in sources if x["status"] == "unavailable" and x.get("critical")]
    out = {
        "by_location": by_loc,
        "period": [c_from.isoformat(), c_to.isoformat()], "label": label, "mode": analytics.split_mode(mode)[0], "compare": analytics.split_mode(mode)[1],
        "company": company, "location": location or "", "scope": sorted(only) if only is not None else None,
        "summary": summary,
        "item_rows": item_rows.first(600), "gl_rows": gl_rows[:600],
        "services": services[:400], "capex": capex[:200],
        "unclassified": unclassified_rows[:200],
        "unclassified_value": sum(r["value"] for r in unclassified_rows),
        "exceptions": exceptions, "sources": sources, "skipped": skipped,
        "classified_by": sorted(({"field": k, "value": v} for k, v in by_field.items()),
                                key=lambda x: -x["value"]),
        "unknown_accounts": unknown_accounts, "gl_rows_read": n_gl,
        "accounts_queried": len(wanted_accounts),
        "completeness": {
            "value_entries_read": len(ve_all), "value_entries_expected": ve_expected,
            "gl_rows_read": n_gl, "gl_purchase_postings_total": gl_expected,
            "note": "Row counts are checked against Business Central's own count. Value entries must "
                    "match exactly. The purchase postings are read only for the accounts a purchase can "
                    "land on, so that figure is smaller than the total by design: the rest are supplier, "
                    "VAT and other counter-entries.",
        },
        "goods_mirror": {**goods,
                         "item_stream": sum(v["value"] for k, v in item_streams.items()),
                         "difference": goods["total"] - sum(v["value"] for k, v in item_streams.items()),
                         "note": "These are the goods accounts in the general ledger. The same purchases "
                                 "already arrive through the value entries as items, so they are excluded "
                                 "from the streams to avoid counting the spend twice. The difference "
                                 "against the item stream is a reconciliation figure: it should be small, "
                                 "and is usually free-text purchase lines posted straight to a goods "
                                 "account without an item, or cost adjustments."},
        "gl_status": gl_source.get("status", "unknown"), "gl_reason": gl_source.get("reason", ""),
        "rules": {"capex_accounts": capex_accounts, "service_prefix": rules["service_prefix"],
                  "prepayment_prefix": rules["prepayment_prefix"],
                  "goods_prefixes": rules["goods_prefixes"]},
        "catalog_size": len(catalog), "accounts_size": len(accounts),
        "status": ("unavailable" if critical_missing else
                   "partial" if any(x["status"] == "unavailable" for x in sources) else "verified"),
        "provenance": {
            "environment": config.BC_BASE_URL, "company": company,
            "datasets": ["ValueEntries (Item_Ledger_Entry_Type eq 'Purchase')",
                         f"{config.BC_GL_ENTITY} (Source_Code eq '{config.BC_PURCHASE_SOURCE_CODE}', "
                         f"read account by account for {len(wanted_accounts)} accounts)",
                         config.BC_ITEMS_ENTITY, config.BC_ACCOUNTS_ENTITY, config.BC_VENDOR_ENTITY],
            "date_field": "Posting_Date", "date_range": f"{c_from.isoformat()} .. {c_to.isoformat()}",
            "filters": f"location={location or (', '.join(sorted(only)) if only is not None else 'all')}",
            "records": {"value_entries": len(ve), "gl_purchase_entries": n_gl,
                        "item_cards": len(catalog), "accounts": len(accounts)},
            "currency": company_currency(company),
            "vat": "Costs are ex-VAT: value entries hold cost, and the VAT lines of purchase postings "
                   "sit on liability accounts, which are excluded.",
            "credit_notes": "Credit notes reduce the stream they belong to, because their value entries "
                            "and postings are negative.",
            "uom": "Not normalized: value entries carry no unit of measure.",
            "method": "Item purchases are classified from the item card, trying Item Category Group 3 "
                      "(what the goods are), then Group 2 (how they are handled), then the Item Category "
                      "Code; the field that decided each line is shown. Non-item purchase postings are "
                      "classified by the G/L account and its category. The mappings are application "
                      "settings, not Business Central data.",
            "limitations": [
                "Purchase orders cannot be linked to posted invoices: the published vendor ledger has no "
                "order number, so 'invoice without PO' cannot be tested.",
                "Contracts do not exist in the published services, so contract compliance is not tested.",
                "Approvals are not published, so no approval status is shown.",
            ],
        },
    }
    _streams_cache[key] = (time.time(), out)
    return out


_compare_cache = {}


def compare(company, week, location, mode="week"):
    """A held answer at once; a new read of a long period in its turn (heavy_read)."""
    hit = _compare_cache.get((company, week or "", location or "", mode))
    if hit and time.time() - hit[0] < 900:
        return hit[1]
    with heavy_read(week, mode, "the comparisons"):
        return _compare(company, week, location, mode)


def _compare(company, week, location, mode="week"):
    """Equivalent-period comparisons and the budget benchmark. Cached for 15 minutes
    because these are settled periods; the live 30-second refresh does not touch them."""
    key = (company, week or "", location or "", mode)
    location, only = _scope_of(location)
    mine = (lambda rows: rows) if only is None else \
        (lambda rows: [r for r in rows if _in_scope(only, r.get("Location_Code"))])
    hit = _compare_cache.get(key)
    if hit and time.time() - hit[0] < 900:
        return hit[1]
    c_from, c_to, _, _, like_for_like, label = _period(week, mode)
    settings = store.get_settings()
    cur = period_rows(company, c_from, c_to, 60)
    current_total = comparisons.total(mine(cur["rows"]), location or None)

    specs, rolling_label = comparisons.specs(c_from, c_to, mode)
    periods = []
    for spec in specs:
        rows = period_rows(company, spec["from"], spec["to"], 3600)["rows"]
        periods.append({**spec, "from": spec["from"].isoformat(), "to": spec["to"].isoformat(),
                        "total": comparisons.total(mine(rows), location or None)})
    rows = comparisons.build(current_total, periods, rolling_label)

    # ---- budget benchmark ----
    accounts = [a.strip() for a in (settings["budget"].get("cogs_accounts") or "").split(",") if a.strip()]
    budget = {"available": False, "reason": "No cost-of-goods accounts configured in Settings."}
    if accounts and only is not None:
        budget = {"available": False, "reason": "The budget is the whole company's; it is not compared with "
                                                "some locations."}
    elif accounts:
        try:
            b_rows = client.budget_entries(company, (c_from.replace(day=1)).isoformat(), c_to.isoformat(),
                                           accounts, settings["budget"].get("name") or "")
            names = sorted({r.get("Budget_Name") for r in b_rows if r.get("Budget_Name")})
            pro = comparisons.prorate_budget(b_rows, c_from, c_to)
            gl = client.gl_entries(company, c_from.isoformat(), c_to.isoformat(), accounts)
            actual_cogs = sum(float(g.get("Amount") or 0) for g in gl)
            budget = {
                "available": bool(b_rows), "accounts": accounts, "budget_names": names,
                "budget_name": settings["budget"].get("name") or (names[0] if names else ""),
                "amount": pro["amount"], "days": pro["days"], "detail": pro["detail"],
                "actual_cogs": actual_cogs, "purchases": current_total,
                "variance": actual_cogs - pro["amount"],
                "variance_pct": ((actual_cogs - pro["amount"]) / pro["amount"] * 100) if pro["amount"] else None,
                "note": "Budget is a cost-of-goods figure, pro-rated by days from the monthly budget rows. "
                        "Actual cost of goods comes from the G/L entries of the same accounts; purchases are shown "
                        "beside it because buying and consuming are not the same thing.",
                "reason": "" if b_rows else "No budget rows for these accounts and period.",
            }
            if not b_rows:
                budget["available"] = False
        except BCError as exc:
            budget = {"available": False, "reason": str(exc)}

    out = {"current": {"from": c_from.isoformat(), "to": c_to.isoformat(), "total": current_total,
                       "like_for_like": like_for_like, "mode": analytics.split_mode(mode)[0], "compare": analytics.split_mode(mode)[1], "period_label": label,
                       "company": company, "location": location or ""},
           "rows": rows, "budget": budget, "generated_at": datetime.now().isoformat(timespec="seconds")}
    _compare_cache[key] = (time.time(), out)
    return out


def drill(kind, key, company=None, week=None, location="", mode="week"):
    """Returns the underlying BC records behind any KPI, card or exception, of the company, period and location of
    the screen it is opened from: the held figures of that read (dashboard) and its value entries (period_rows).
    It used to read the last result built by anyone, which a second person's read could replace before the pop-up
    opened (audit R12)."""
    company = company or config.BC_COMPANY
    snap = dashboard(company, week, location or "", mode, wait=None)
    snap = snap if isinstance(snap, dict) else {}
    c_from, c_to = _period(week, mode)[:2]
    rows = period_rows(company, c_from, c_to, 600)["rows"]
    if location:                    # a stream of the file for a long period (R05): kept a filter, not a list
        rows = (rows.where(lambda r: r.get("Location_Code") == location) if hasattr(rows, "where")
                else [r for r in rows if r.get("Location_Code") == location])
    inv = (snap.get("invoices") or {}) if isinstance(snap.get("invoices"), dict) else {}
    ops = snap.get("operations") or {}
    cols, out, title = [], [], kind

    def line_rows(filtered):
        return [{"Posting date": r.get("Posting_Date"), "Document": r.get("Document_No"),
                 "Type": r.get("Document_Type"), "Item": r.get("Item_No"),
                 "Description": (r.get("Item_Description") or "").strip(), "Location": r.get("Location_Code"),
                 "Quantity": r.get("Item_Ledger_Entry_Quantity"),
                 "Cost (ALL)": round(float(r.get("Cost_Amount_Actual") or 0)
                                     + (float(r.get("Cost_Amount_Expected") or 0)
                                        if r.get("Document_Type") == "Purchase Receipt" else 0), 2),
                 "Unit cost": r.get("Cost_per_Unit"), "Entry no.": r.get("Entry_No")} for r in islice(filtered, 500)]

    if kind in ("purchases", "lines"):
        title, out = "All purchase value entries in the period", line_rows(rows)
    elif kind == "item":
        title, out = f"Purchase lines for item {key}", line_rows(r for r in rows if r.get("Item_No") == key)
    elif kind == "document":
        title, out = f"Lines of document {key}", line_rows(r for r in rows if str(r.get("Document_No")) == str(key))
    elif kind == "location":
        title, out = f"Purchase lines at {key}", line_rows(r for r in rows if r.get("Location_Code") == key)
    elif kind in ("movers", "increases", "decreases"):
        movers = snap.get("movers") or []
        if kind == "increases":
            movers = [m for m in movers if m["pct"] > 0]
        elif kind == "decreases":
            movers = [m for m in movers if m["pct"] < 0]
        title = "Items with a changed unit cost"
        out = [{"Item": m["item_no"], "Description": m["desc"], "Locations": ", ".join(m["locations"]),
                "Previous avg": round(m["prev_avg"], 2), "Current avg": round(m["cur_avg"], 2),
                "Change %": round(m["pct"], 1), "Quantity": round(m["cur_qty"], 2),
                "Impact (ALL)": round(m["impact"])} for m in movers]
    elif kind == "spreads":
        title = "Same item, different price by location"
        out = [{"Item": s["item_no"], "Description": s["desc"], "Cheapest": s["low_loc"],
                "Low cost": round(s["low"], 2), "Dearest": s["high_loc"], "High cost": round(s["high"], 2),
                "Spread %": round(s["spread"]), "Extra paid (ALL)": round(s["overpay"])}
               for s in (snap.get("spreads") or [])]
    elif kind == "top_spend":
        title = "Top spend items"
        out = [{"Item": t["item_no"], "Description": t["desc"], "Quantity": round(t["qty"], 2),
                "Avg cost": round(t["avg"], 2) if t["avg"] else None, "Spend (ALL)": round(t["cost"]),
                "Comparison spend": round(t["prev_cost"])} for t in (snap.get("top_spend") or [])]
    elif kind in ("invoices", "documents"):
        title = "Posted purchase documents"
        out = [{"Document": d["no"], "Type": d["type"], "Supplier": d["supplier"], "Posted by": d["user"],
                "Invoice date": d["document_date"], "Posted": d["posting"], "Lines": d["lines"],
                "Value (ALL)": round(d["value"]), "Locations": ", ".join(d["locations"])}
               for d in ops.get("documents", [])]
    elif kind == "suspicious":
        title = "Invoices with negative or zero-cost lines"
        out = [{"Invoice": x["doc"], "Posted by": x.get("user") or "", "Lines": x["lines"],
                "Negative lines": x["neg_lines"], "Zero-cost lines": x["zero_lines"],
                "Value (ALL)": round(x["value"]), "Locations": ", ".join(x["locations"])}
               for x in inv.get("suspicious", [])]
    elif kind == "late":
        title = "Invoices posted after the threshold"
        out = [{"Invoice": x["doc"], "Supplier": x["vendor"], "Invoice date": x["document_date"],
                "Posted": x["posting_date"], "Days": x["lag"], "Value (ALL)": round(x["value"])}
               for x in inv.get("late", [])]
    elif kind in ("po", "po_pending", "purchase_orders"):
        pos = ops.get("purchase_orders", [])
        if kind == "po_pending":
            pos = [p for p in pos if p["received_not_invoiced"] > 0]
        title = "Open purchase orders"
        out = [{"Order": p["no"], "Supplier": p["supplier"], "Location": p["location"], "Status": p["status"],
                "Document date": p["document_date"], "Age (working days)": p["age_days"],
                "Order amount": round(p["amount"]), "Currency": p.get("currency") or currency.code(),
                f"Received not invoiced ({currency.code()})": round(p["received_not_invoiced"])}
               for p in pos]
    elif kind == "suppliers":
        title = "Suppliers by posted value"
        out = [{"Supplier": s["supplier"], "Spend (ALL)": round(s["spend"]), "Share %": round(s["share"], 1),
                "Invoices": s["invoices"], "Credit notes": s["credit_notes"], "Items": s["items"],
                "Locations": ", ".join(s["locations"]), "Documents with issues": s["issues"]}
               for s in ops.get("suppliers", [])]
    elif kind == "users":
        title = "Posting activity by user"
        out = [{"User": u["user"], "Invoices": u["invoices"], "Lines": u["lines"], "Value (ALL)": round(u["value"]),
                "Receipts": u["receipts"], "Credit notes": u["credit_memos"], "Negative lines": u["neg_lines"],
                "Zero-cost lines": u["zero_lines"], "Avg delay (days)": round(u["avg_lag"], 1) if u["avg_lag"] is not None else None,
                "Late": u["late"], "Backdated": u["backdated"]} for u in inv.get("users", [])]
    elif kind == "user":
        title = f"Documents posted by {key}"
        out = [{"Document": d["no"], "Type": d["type"], "Supplier": d["supplier"], "Posted": d["posting"],
                "Lines": d["lines"], "Value (ALL)": round(d["value"])}
               for d in ops.get("documents", []) if d["user"] == key]
    elif kind == "sla":
        title = "Service-level exceptions"
        out = [{"Severity": e["severity"], "Rule": e["rule"], "Exception": e["title"],
                "Document": e.get("document", ""), "Supplier": e.get("supplier", ""),
                "Impact (ALL)": round(e.get("impact") or 0), "Recommended action": e.get("next_action", "")}
               for e in ops.get("sla", [])]
    elif kind == "requisitions":
        title = "Open requisition worksheet lines"
        out = [{"Item": r["item"], "Description": r["description"], "Quantity": r["quantity"], "UOM": r["uom"],
                "Location": r["location"], "Supplier": r["vendor"], "Requested by": r["user"],
                "Due date": r["due_date"], "First seen by the app": r["first_seen"],
                "Hours open": r["hours_open"], "Value (ALL)": round(r["value"])}
               for r in ops.get("requisitions", [])]
    elif kind == "requisitions_closed":
        title = "Requisitions carried out or cleared (measured by this app)"
        out = [{"Item": c["item"], "Description": c["description"], "Location": c["location"],
                "Supplier": c["vendor"], "Requested by": c["user"], "First seen": c["first_seen"],
                "Closed": c["closed_at"], "Hours open": c["hours_open"]}
               for c in ops.get("closed_requisitions", [])]
    elif kind.startswith("quality:"):
        code = kind.split(":", 1)[1]
        q = snap.get("quality") or {}
        check = next((c for c in q.get("checks", []) if c["code"] == code), None)
        title = check["title"] if check else "Data quality finding"
        out = check["rows"] if check else []
    elif kind in ("services", "capex", "stream_items", "unclassified"):
        st = streams(company, week, location or "", mode) or {}
        if kind == "services":
            title = "Service and other non-item purchase postings"
            out = [{"Document": r["document"], "Posted": r["posting"], "Supplier": r["supplier"],
                    "Account": r["account"], "Account name": r["account_name"], "Type": r["type"],
                    "Amount (ALL)": round(r["value"])} for r in st.get("services", [])]
        elif kind == "capex":
            title = "CAPEX postings in the period"
            out = [{"Document": r["document"], "Posted": r["posting"], "Supplier": r["supplier"],
                    "Account": r["account"], "Account name": r["account_name"],
                    "Amount (ALL)": round(r["value"])} for r in st.get("capex", [])]
        elif kind == "unclassified":
            title = "Purchases that could not be classified"
            out = [{"Item": r["item"], "Description": r["desc"], "Value on the card": r["category"],
                    "Why": r["reason"], "Value (ALL)": round(r["value"])}
                   for r in st.get("unclassified", [])]
        else:
            title = "Item purchases by purchase type"
            out = [{"Item": r["item"], "Description": r["description"], "Sub-category": r["category"],
                    "Group 3": r["group3"], "Group 2": r["group2"], "Classified by": r["classified_by"],
                    "Purchase type": r["type"], "Document": r["document"], "Posted": r["posting"],
                    "Location": r["location"], "Quantity": round(r["quantity"], 2),
                    "Value (ALL)": round(r["value"])} for r in st.get("item_rows", [])
                   if not key or r["type"] == key]
    elif kind == "contract":
        title = "Paid price against the contracted price"
        out = [{"Item": r["item_no"], "Description": r["desc"], "Contracted": round(r["contract"], 2),
                "Paid (avg)": round(r["paid"], 2), "Difference %": round(r["pct"], 1),
                "Quantity": round(r["qty"], 2), "Over/under paid (ALL)": round(r["overpaid"]),
                "Supplier": r["vendor"], "Locations": ", ".join(r["locations"]),
                "Basis": "like for like" if r.get("basis", "matched") == "matched" else "indicative: " + (r.get("why") or "")}
               for r in ops.get("contract_prices", [])]
    elif kind == "gaps":
        title = "KPIs that BC does not currently expose"
        out = [{"KPI": g["kpi"], "What is missing": g["missing"], "Technical requirement": g["requirement"]}
               for g in operations.DATA_GAPS]
    if out:
        cols = list(out[0].keys())
    return {"title": title, "kind": kind, "key": key, "columns": cols, "rows": out[:500], "count": len(out)}


PUBLIC_PATHS = {"/login", "/login.html", "/api/login", "/api/session", "/brand.css", "/logo.svg", "/logo.png", "/icon.svg", "/favicon.ico", "/manifest.webmanifest", "/sw.js"}
WRITE_PERMISSIONS = {"/api/settings": "settings", "/api/actions": "actions", "/api/control/nopo/track": "actions",
                     "/api/register/settings": "settings", "/api/register/run": "settings", "/api/register/test": "settings",
                     "/api/notify/test": "settings", "/api/notify/smtp": "settings",
                     "/api/savings/send": "export", "/api/weekly/job": "settings", "/api/recipients": "settings",
                     "/api/price-changes/send": "settings",
                     "/api/users": "users", "/api/password": "view"}


# ---------------------------------------------------------------- access scope (access.py)
# downloads: the export action of the role (Admin → Roles & permissions → Actions)
EXPORT_PATHS = {"/api/savings/pdf", "/api/savings/xlsx", "/api/purchasers/xlsx", "/api/price-changes/xlsx",
                "/api/negotiations/xlsx", "/api/importpo/xlsx", "/api/supcmp/xlsx"}
IMPORTPO_SCREEN = "purchasing.s.reqs.importpo"
IMPORTPO_ACTIONS = {"prepare": "purchasing.importpo.prepare", "verify": "purchasing.importpo.verify",
                    "approve": "purchasing.importpo.approve", "cfo": "purchasing.importpo.cfo"}
NEGOTIATIONS_SCREEN = "purchasing.s.compare.negotiations"
NEGOTIATIONS_EDIT = "purchasing.negotiations.edit"
ACCESS_FREE = {"/api/session", "/api/logout", "/api/password", "/api/health", "/api/users", "/api/cache",
               "/api/notify/status", "/api/weekly/status",
               # the exceptions register cuts every answer to the person's scope itself (register_allow)
               "/api/register", "/api/register/update"}
# read for one location (the "location" parameter) by a person limited to some locations of the company
ACCESS_ONE_LOCATION = {"/api/dashboard", "/api/streams", "/api/comparisons", "/api/savings", "/api/savings/pdf",
                       "/api/savings/xlsx", "/api/stock", "/api/report",
                       # the Purchasing section of the shared location dialog: one location of theirs (v1.3)
                       "/api/location/purchases"}
# read without a location by a person limited to some locations: all of theirs together, built from their entries
# only (the Location intelligence screens, Live operations, the Action center, Supplier performance)
ACCESS_SCOPE_SET = {"/api/dashboard", "/api/streams", "/api/comparisons", "/api/report", "/api/suppliers/locations",
                    "/api/suppliers/summary", "/api/items/history"}
# the handler cuts the answer to the locations in scope itself (Document control → Transfers in transit)
ACCESS_SELF_CUT = {"/api/transit"}
# answered cut to the locations in scope
ACCESS_FILTERED = {"/api/today/locations", "/api/locations", "/api/recipients/locations"}


# ---------------------------------------------------------------- Buying → Import orders: who is told of a step
IMPORTPO_ROLES = {"verification": ["cost_controller"], "approval": ["purchasing_manager"], "cfo": ["cfo"]}


def importpo_notify(company, v, actor):
    """An email at each step of an import form: to the Cost Controller, the Head of purchasing (Purchasing manager in
    Email recipients) or the CFO of the company when the form waits for them; to who prepared it when it is
    approved, rejected or sent back. A notice that cannot be sent is said on the screen, the step stands."""
    st = v["status"]
    if st in IMPORTPO_ROLES:
        d = recipients.load()
        people = {str(k).strip().upper(): row for k, row in (d.get("people") or {}).items()}
        to = []
        for c in (company, recipients.GROUP):
            row = people.get(str(c).upper()) or {}
            for role in IMPORTPO_ROLES[st]:
                to += recipients.parse(row.get(role, ""))[0]
        to = list(dict.fromkeys(to))
        ask = {"verification": "verify the consumption", "approval": "approve", "cfo": "approve as CFO"}[st]
    else:
        to = [x for x in [importpo._row(v["id"])["created_email"]] if x]
        ask = ""
    if not to:
        return {"sent": False, "note": "Nobody to tell: set the people in Settings → Email recipients."}
    po = v["po_no"] or "(order not created yet)"
    tot = (v.get("eval") or {}).get("totals") or {}
    link = f"{config.PUBLIC_URL.rstrip('/')}/purchasing/#importpo"
    who = actor.get("name") or actor.get("username") or ""
    head = (f"Import order {po} · {v['vendor_name']}: please {ask}" if ask else
            f"Import order {po} · {v['vendor_name']}: {v['status_label'].lower()}")
    last = next((e for e in reversed(v["events"]) if e["comment"]), None)
    body_t = (f"{head}.\nForm no. {v['id']}, {company}. Value {tot.get('landed') or 0:,.0f} {tot.get('local') or ''} "
              f"landed. Last step by {who}." + (f" Comment: {last['comment']}" if last else "") + f"\nOpen it in pulse: {link}")
    esc = lambda t: html.escape(str(t))                                      # noqa: E731
    body_h = (f"<p><b>{esc(head)}</b></p><p>Form no. {v['id']}, {esc(company)}. Landed value "
              f"{tot.get('landed') or 0:,.0f} {esc(tot.get('local') or '')}. Last step by {esc(who)}.</p>"
              + (f"<p>Comment: {esc(last['comment'])}</p>" if last else "") +
              f"<p><a href=\"{esc(link)}\">Open Buying → Import orders in pulse</a></p>")
    try:
        notify.send_mail(to, [], head[:200], body_h, body_t)
        return {"sent": True, "to": to}
    except Exception as exc:                                       # noqa: BLE001
        return {"sent": False, "to": to, "note": f"The email could not be sent: {str(exc)[:200]}"}


# ---------------------------------------------------------------- Reports center (identity, reportcat.py)
def report_catalog():
    """Every email Purchasing sends on its own: on or paused, when next, the last sends (identity's Reports center)."""
    rc, items = reportcat, []
    n = store.get_settings().get("notifications") or {}
    items.append(rc.safe(lambda: rc.item(
        "purchasing_daily", "Invoices without a PO · daily", "Purchasing", "daily",
        rc.days_schedule(range(5) if n.get("working_days_only") else range(7), n.get("time"), "08:00"),
        n.get("enabled"), notifier.next_run(), rc.runs(notify.recent_runs(40)), "settings", "ntCard",
        routing="purchasing_daily", toggle=("notifications", "enabled")),
        "purchasing_daily", "Invoices without a PO · daily", "Purchasing", "settings", "ntCard"))
    items.append(rc.safe(lambda: rc.item(
        "purchasing_weekly", "Purchasing report · weekly", "Purchasing", "weekly",
        rc.weekly_schedule(n.get("weekly_day"), n.get("time"), "08:00"), n.get("weekly_report"), weekly_report.next_run(),
        rc.runs(weekly_report.recent_runs(40)), "settings", "ntCard", routing="purchasing_weekly",
        toggle=("notifications", "weekly_report")),
        "purchasing_weekly", "Purchasing report · weekly", "Purchasing", "settings", "ntCard"))
    items.append(rc.safe(lambda: rc.item(
        "price_changes", "Purchase price changes · weekly", "Purchasing", "weekly",
        rc.weekly_schedule(0, pricechg.settings()["time"], "08:30"), pricechg.settings()["enabled"], pricechg.next_run(),
        rc.runs(pricechg.recent_runs(40)), "prices", "pqMailCard", routing="price_changes",
        toggle=("notifications", "price_changes")),
        "price_changes", "Purchase price changes · weekly", "Purchasing", "prices", "pqMailCard"))
    items.append(rc.safe(lambda: rc.item(
        "savings_monthly", "Price savings · monthly", "Purchasing", "monthly",
        rc.monthly_schedule("first working day", n.get("time"), True, "08:00"), n.get("savings_monthly"),
        savings_report.next_monthly(), rc.runs(savings_report.recent_runs(40), target=lambda e: (lambda p: p.get("label") or " → ".join(str(p.get(k) or "") for k in ("from", "to")).strip(" →")
                                                  if isinstance(p, dict) else str(p or ""))(e.get("period"))),
        "settings", "ntCard", routing="savings_monthly", toggle=("notifications", "savings_monthly")),
        "savings_monthly", "Price savings · monthly", "Purchasing", "settings", "ntCard"))

    def register_item():
        s = exreg.settings()
        combined = bool((exreg.policy() or {}).get("combined_digest"))
        return rc.item("register_owners", "Daily controls · the owners' email", "Purchasing", "daily",
                       rc.days_schedule(range(7), s.get("time"), "08:15"), s.get("enabled"), None, [], "register",
                       "rgSetCard", toggle=("exception_register", "enabled"), combined=combined, logged=False,
                       note="Sent in the Executive Action Center's email" if combined else "")
    items.append(rc.safe(register_item, "register_owners", "Daily controls · the owners' email", "Purchasing",
                         "register", "rgSetCard"))
    try:
        m = notify.smtp_info()
        mail = {"configured": bool(m.get("configured")), "from": m.get("from") or ""}
    except Exception:                                               # noqa: BLE001
        mail = None
    return reportcat.catalog(items, mail, "Purchasing")


# ---------------------------------------------------------------- the exceptions register (exreg.py)
# What Exceptions and the Action center were: the rules of the screens, read every day for the month in progress
# and kept until the data shows them gone, and what people track by hand. Owners come from Email recipients.
exreg.configure(
    sources={"orders": "Purchase orders", "requisitions": "Requisitions", "prices": "Prices & contracts",
             "invoices": "Invoice postings", "manual": "Tracked by hand"},
    owner_role={("orders", "*"): "purchasing_coordinator", ("requisitions", "*"): "purchasing_coordinator",
                ("prices", "*"): "purchasing_manager", ("invoices", "*"): "inputer",
                ("manual", "*"): "purchasing_coordinator"},
    role_label=dict(recipients.ROLES), default_role="purchasing_coordinator", tower="Purchasing",
    link="/purchasing/#register", mailer=lambda to, cc, subject, body, text: notify.send_mail(to, cc, subject, body, text))
RULE_GROUP = (("po-", "orders"), ("req-", "requisitions"), ("price-", "prices"), ("contract-", "prices"),
              ("neg-", "invoices"), ("zero-", "invoices"), ("noloc-", "invoices"), ("late-", "invoices"),
              ("nosup-", "invoices"))


def register_rules(company, actor="control run"):
    """The rules of the month in progress into the register, by group; a group whose Business Central read failed
    is not synced, so nothing closes for a failed read. Invoice postings close only for invoices still inside the
    month read (those posted before it leave the register with a note); a price rise belongs to its month."""
    d = _dashboard_build(company, None, "", "month", remember=False)
    ops = d.get("operations") or {}
    if ops.get("error"):
        return {"skipped": "Business Central did not answer: " + str(ops["error"])[:200]}
    c_from = (d.get("meta") or {}).get("current", [""])[0]
    posted = {x["no"]: x.get("posting") or "" for x in ops.get("documents") or []}
    groups = {g: [] for _, g in RULE_GROUP}
    for e in ops.get("sla") or []:
        code = str(e.get("code") or "")
        g = next((g for p, g in RULE_GROUP if code.startswith(p)), None)
        if g is None:
            continue
        locs = [x.strip() for x in str(e.get("location") or "").split(",") if x.strip()]
        extra = {k: e.get(k) for k in ("rule", "next_action", "document", "document_type", "supplier", "drill") if e.get(k)}
        if len(locs) > 1:
            extra["locations"] = locs
        if g == "invoices":
            extra["posting"] = posted.get(code.split("-", 1)[1], "")
        if code.startswith("price-"):
            extra["period"] = c_from
        groups[g].append({"subject": code, "kind": e.get("rule") or g, "location": locs[0] if len(locs) == 1 else "",
                          "title": e.get("title") or code,
                          "detail": " · ".join(x for x in (e.get("detail"), ("To do: " + e["next_action"]) if e.get("next_action") else "") if x),
                          "severity": e.get("severity"), "value": abs(float(e.get("impact") or 0)), "extra": extra})
    failed = {"orders": bool(ops.get("po_error")),
              "requisitions": not (ops.get("requisition_status") or {}).get("available"),
              "prices": not (ops.get("price_status") or {}).get("available"), "invoices": False}
    out = {}
    for g, found in groups.items():
        if failed[g]:
            out[g] = {"skipped": "Business Central did not answer for this group"}
            continue
        scope = None
        if g == "invoices":
            scope = lambda x: (x["extra"].get("posting") or c_from) >= c_from
        elif g == "prices":
            scope = lambda x: not x["subject"].startswith("price-") or x["extra"].get("period") == c_from
        out[g] = exreg.sync(g, company, found, actor=actor, in_scope=scope)
        if g == "invoices":
            out[g]["left"] = exreg.retire(g, company, lambda x: (x["extra"].get("posting") or c_from) < c_from,
                                          f"Left the month the control reads (posted before {c_from})", actor)
        elif g == "prices":
            out[g]["left"] = exreg.retire(g, company, lambda x: x["subject"].startswith("price-")
                                          and x["extra"].get("period") != c_from,
                                          "A new month: price rises are read again for it", actor)
    return out


def register_controls(actor="scheduler", force=False):
    """The daily run: every company of the daily notice, and the default one."""
    out = []
    for c in dict.fromkeys([config.BC_COMPANY] + list(notifier.companies())):
        if not force and exreg.synced_today("invoices", c):
            out.append({"company": c, "control": "rules", "status": "already read today"})
            continue
        try:
            out.append({"company": c, "control": "rules", "status": "synced", "rules": register_rules(c)})
        except Exception as exc:                                    # noqa: BLE001
            traceback.print_exc()
            out.append({"company": c, "control": "rules", "status": "failed", "detail": str(exc)[:300]})
    store.audit("controls", "exceptions register", actor, {}, {"companies": len(out)}, "")
    return out


def register_allow(user):
    """What a person limited to some companies or locations may see of the register; None = everything."""
    if not access.limited(user):
        return None

    def ok(company, location):
        if not access.company_ok(user, company):
            return False
        L = access.locations(user, company)
        return L is None or (location or "").upper() in L
    return ok


def register_status(user):
    return {"settings": exreg.settings(), "job": exreg.job(), "recent": exreg.recent_runs(),
            "mail": {"configured": bool(notify.smtp_info().get("configured"))}, "me": (user.get("email") or "").strip().lower(),
            "can_manage": auth.can(user, "actions") or auth.can(user, "settings"), "can_settings": auth.can(user, "settings")}


def register_as_actions():
    """The register as the daily notice reads the Action center: an invoice without a PO is closed when its item is."""
    return [{"source_exception": x["subject"], "status": {"Closed": "Resolved"}.get(x["status"], x["status"]),
             "owner": x["owner"], "due_date": x["due"]} for x in exreg.query("all", limit=100000)["items"]]


notify.ACTIONS = register_as_actions


class Handler(BaseHTTPRequestHandler):
    def _redirect(self, to):
        self.send_response(302)
        self.send_header("Location", to)
        self.send_header("Content-Length", "0")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()

    def _cookie(self, name=None):
        name = name or auth.cookie_name()
        raw = self.headers.get("Cookie") or ""
        for part in raw.split(";"):
            if "=" in part:
                k, _, v = part.partition("=")
                if k.strip() == name:
                    return v.strip()
        return None

    def _user(self):
        return getattr(self, "_as_user", None) or auth.session(self._cookie())

    def _set_session_cookie(self, token, clear=False):
        if clear:
            self.send_header("Set-Cookie", "session=; Path=/; HttpOnly; SameSite=Strict; Max-Age=0")
        else:
            self.send_header("Set-Cookie",
                             f"session={token}; Path=/; HttpOnly; SameSite=Strict; "
                             f"Max-Age={auth.SESSION_HOURS * 3600}")

    def log_message(self, fmt, *args):
        pass

    def _send(self, status, body, ctype="application/json; charset=utf-8"):
        if status == 200 and getattr(self, "_scope_filter", None) and isinstance(body, dict):
            body = self._scope_filter(body)
        payload = body if isinstance(body, bytes) else json.dumps(body, default=str).encode("utf-8")
        zipped = (len(payload) > 16 * 1024 and "gzip" in (self.headers.get("Accept-Encoding") or "")
                  and ctype.startswith("application/json"))
        # JSON only: the pages, scripts and styles of this tower pass through nginx's sub_filter, which rewrites
        # "/api/" into "/finance/api/" (or /purchasing/) and cannot read a compressed body (deploy/nginx/default.conf)
        if zipped:                                       # a large answer or page travels compressed
            payload = gzip.compress(payload, compresslevel=5)
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        if zipped:
            self.send_header("Content-Encoding", "gzip")
            self.send_header("Vary", "Accept-Encoding")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def _body(self):
        length = int(self.headers.get("Content-Length") or 0)
        if not length:
            return {}
        try:
            return json.loads(self.rfile.read(length).decode("utf-8"))
        except ValueError:
            return {}

    # ---- Prices & contracts → Supplier comparison: two suppliers' prices for the same items (supcmp.py)
    def _supcmp_get(self, url, q, user):
        if not auth.can(user, "purchasing.s.compare.supcmp"):
            self._send(403, {"error": "Your role does not hold Supplier comparison."})
            return
        company = q.get("company") or config.BC_COMPANY
        try:
            a, b = savings_report.parse_range(q.get("from"), q.get("to"))
        except ValueError as exc:
            self._send(400, {"error": str(exc)})
            return
        local = company_currency(company)
        period = {"from": a.isoformat(), "to": b.isoformat()}
        progress = negotiations.ensure(client, company, a, b, q.get("refresh") == "1" and url.path == "/api/supcmp")
        if progress:
            if url.path.endswith("/xlsx"):
                self._send(409, {"error": "The months are still being read; try again in a moment."})
            else:
                self._send(200, {"pending": True, "progress": progress, "period": period})
            return
        va, vb = (q.get("a") or "").strip()[:30], (q.get("b") or "").strip()[:30]
        out = {"period": period, "currency": local, "vendors": supcmp.vendor_list(company, a, b, local),
               "errors": negotiations.last_errors(company)}
        catalog = {}
        if q.get("items") == "1" or (va and vb and va != vb):
            try:
                catalog = client.item_catalog(company)
            except Exception:                                          # noqa: BLE001
                catalog = {}
        if q.get("items") == "1" and not url.path.endswith("/xlsx"):
            out["items"] = supcmp.item_list(company, a, b, catalog)      # the search's options, every supplier
        if not (va and vb and va != vb):
            self._send(200, out)
            return
        try:
            series, _sk, errs = fx.parse(client.exchange_rates(company))
        except Exception as exc:                                       # noqa: BLE001
            series, errs = {}, [f"Currency Exchange Rates could not be read: {str(exc)[:120]}"]
        try:
            contracts = supcmp.contracts_of(client, company, local)
        except Exception as exc:                                       # noqa: BLE001
            contracts = {}
            errs = list(errs) + [f"Price lists could not be read: {str(exc)[:120]}"]
        r = supcmp.build(company, a, b, va, vb, local, series, contracts, catalog, q.get("q") or "", (q.get("item") or "")[:40])
        if url.path.endswith("/xlsx"):
            body = supcmp.render_xlsx(r, {"a": va, "b": vb, "local": local, "company": company, **period})
            store.audit("export", "supplier comparison", user["username"], {}, {"company": company, "a": va, "b": vb}, "")
            self.send_response(200)
            self.send_header("Content-Type", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
            self.send_header("Content-Disposition", f'attachment; filename="Supplier_comparison_{va}_{vb}_{a.isoformat()}_{b.isoformat()}.xlsx"')
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        out.update(r, a=va, b=vb, fx_errors=list(errs), read_at=time.strftime("%Y-%m-%d %H:%M"))
        self._send(200, out)

    # ---- Buying → Import orders: the import purchase approval form (importpo.py)
    def _importpo_can(self, user):
        can = {k: auth.can(user, p) for k, p in IMPORTPO_ACTIONS.items()}
        can["settings"] = auth.can(user, "settings") or can["approve"]
        can["export"] = auth.can(user, "export")
        return can

    def _importpo_file(self, body, ctype, name, inline=False):
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Disposition", f'{"inline" if inline else "attachment"}; filename="{name}"')
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _importpo_get(self, url, q, user):
        if not auth.can(user, IMPORTPO_SCREEN):
            self._send(403, {"error": "Your role does not hold Import orders."})
            return
        company = q.get("company") or config.BC_COMPANY
        can = self._importpo_can(user)
        P = importpo.params()
        try:
            if url.path == "/api/importpo":
                r = importpo.listing(client, company, P)
                r.update(can=can, params=P, waiting=importpo.waiting_for(r["forms"], can), currency=company_currency(company))
                self._send(200, r)
            elif url.path == "/api/importpo/plan":
                # the order planner: the recommended quantity of each item of a vendor (planner.py)
                vendor = (q.get("vendor") or "").strip()[:30]
                if not vendor:
                    self._send(400, {"error": "Choose the vendor."})
                    return
                items = [x.strip()[:30] for x in (q.get("items") or "").split(",") if x.strip()][:200]
                PP = planner.clean_params(q)
                d, stage = planner.request(client, company, vendor, items, PP["receiving"], q.get("refresh") == "1")
                if d is None:
                    self._send(200, {"pending": True, "stage": stage})
                    return
                if d.get("error"):
                    self._send(400, {"error": d["error"]})
                    return
                out = {"vendor": d["vendor"], "read_at": d["read_at"], "errors": d["errors"], "groups": planner.groups(company),
                       "vendor_items": [{"no": i, "description": ((d.get("cards") or {}).get(i) or {}).get("description") or "",
                                         "last": d["bought_last"].get(i, "")} for i in d.get("vendor_items") or []],
                       "plan": planner.plan_of(company, vendor), "can": can, "currency": company_currency(company),
                       "bases": planner.BASES, "ledger_rows": d.get("ledger_rows")}
                if d.get("items"):
                    W = importpo.windows(date.today(), PP["months"], date.today(), 1)["base"]
                    a = importpo._first(W[0])
                    b = importpo._last(W[-1])
                    theory = importpo.theoretical(company, d["all_items"], a, b) if d["all_items"] else {}
                    r = planner.compute(d, PP, out["groups"], importpo.memory_of(company, d["items"]), theory)
                    out.update(r, theory={k: theory.get(k) for k in ("pending", "error", "stage", "method")})
                else:
                    out.update(lines=[], kpis={}, params=PP)
                self._send(200, out)
            elif url.path == "/api/importpo/allvendors":
                imp = {}
                try:
                    imp = importpo.vendors(client, company, P)
                except BCError:
                    pass
                rows = [{"no": str(v.get("No")), "name": v.get("Name") or "", "import": str(v.get("No")) in imp}
                        for v in client.vendor_cards(company) if v.get("No") and not str(v.get("Blocked") or "").strip()]
                rows.sort(key=lambda x: (not x["import"], x["name"].lower()))
                self._send(200, {"vendors": rows})
            elif url.path == "/api/importpo/vendors":
                v = importpo.vendors(client, company, P, 0 if q.get("refresh") == "1" else 1800)
                self._send(200, {"vendors": sorted(v.values(), key=lambda x: x["name"].lower())})
            elif url.path == "/api/importpo/items":
                # the items to choose for a form without an order: the vendor's items on its orders first, then a search
                cat = client.item_catalog(company)
                vendor, text = (q.get("vendor") or "").strip(), (q.get("q") or "").strip().upper()
                mine = {}
                for o in client.purchase_order_cards(company):
                    if vendor and o.get("vendor_no") == vendor:
                        for ln in o.get("lines") or []:
                            if str(ln.get("type") or "").lower() == "item" and ln.get("no"):
                                mine[str(ln["no"])] = o.get("order_date") or ""
                out = []
                for no, c in cat.items():
                    hay = f"{no} {c.get('desc') or ''} {c.get('barcode') or ''}".upper()
                    if (text and all(w in hay for w in text.split())) or (not text and no in mine):
                        out.append({"no": no, "description": c.get("desc") or "", "uom": c.get("uom") or "",
                                    "group": c.get("g4") or c.get("g3") or "", "vendor_item": no in mine})
                out.sort(key=lambda x: (not x["vendor_item"], x["description"].lower()))
                self._send(200, {"items": out[:60]})
            elif url.path == "/api/importpo/form":
                v = importpo.view(int(q.get("id") or 0), P)
                if v["company"] != company:
                    raise ValueError("The form belongs to another company.")
                self._send(200, dict(v, can=can, me=user.get("username") or ""))
            elif url.path == "/api/importpo/pdf":
                v = importpo.view(int(q.get("id") or 0), P)
                store.audit("export", "import form pdf", user["username"], {}, {"form": v["id"], "po": v["po_no"]}, "")
                self._importpo_file(importpo_doc.render_pdf(v), "application/pdf",
                                    f"Formular_Import_{v['po_no'] or 'pa-PO'}_{v['id']}.pdf", inline=True)
            elif url.path == "/api/importpo/xlsx":
                fid = int(q.get("id") or 0)
                v = importpo.view(fid, P)
                store.audit("export", "import form xlsx", user["username"], {}, {"form": v["id"], "po": v["po_no"]}, "")
                self._importpo_file(importpo_doc.render_xlsx(v, importpo.ledger_rows(fid)),
                                    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                                    f"Import_{v['po_no'] or 'pa-PO'}_{v['id']}_Item_Ledger_Entries.xlsx")
            elif url.path == "/api/importpo/file":
                name, mime, data = importpo.file_of(int(q.get("id") or 0), int(q.get("file") or 0))
                self._importpo_file(data, mime, name.replace('"', ""))
            else:
                self._send(404, {"error": "Not found"})
        except ValueError as exc:
            self._send(404, {"error": str(exc)})
        except BCError as exc:
            self._send(502, {"error": str(exc)[:300]})

    def _importpo_post(self, url, body, user):
        if not auth.can(user, IMPORTPO_SCREEN):
            self._send(403, {"error": "Your role does not hold Import orders."})
            return
        if self.headers.get("X-Requested-With") != "RHG-Purchasing":
            self._send(403, {"error": "This request must come from the Purchasing tower."})
            return
        can = self._importpo_can(user)
        company = str(body.get("company") or config.BC_COMPANY)
        fid = int(body.get("id") or 0)
        need = {"/api/importpo/create": "prepare", "/api/importpo/save": "prepare", "/api/importpo/refresh": "prepare",
                "/api/importpo/submit": "prepare", "/api/importpo/copy": "prepare", "/api/importpo/link": "prepare",
                "/api/importpo/attach": None, "/api/importpo/detach": "prepare", "/api/importpo/verify": "verify",
                "/api/importpo/decide": None, "/api/importpo/settings": "settings", "/api/importpo/plan/save": "prepare",
                "/api/importpo/group": "prepare", "/api/importpo/plan/form": "prepare"}
        if url.path not in need:
            self._send(404, {"error": "Not found"})
            return
        right = need[url.path]
        if url.path == "/api/importpo/decide":
            try:
                right = "cfo" if importpo.view(fid)["status"] == "cfo" else "approve"
            except ValueError as exc:
                self._send(404, {"error": str(exc)})
                return
        if url.path == "/api/importpo/attach":          # whoever takes part in a step may add a file to it
            right = None if any(can[k] for k in ("prepare", "verify", "approve", "cfo")) else "prepare"
        if right and not can.get(right):
            labels = {"prepare": "prepare import forms", "verify": "verify the consumption (Cost Controller)",
                      "approve": "approve import forms (Head of purchasing)", "cfo": "approve as CFO",
                      "settings": "change the import form thresholds"}
            self._send(403, {"error": f"Your role cannot {labels[right]}."})
            return
        P = importpo.params()
        local = company_currency(company)
        who = user.get("name") or user.get("username") or ""
        try:
            if url.path == "/api/importpo/plan/save":
                self._send(200, {"plan": planner.save_plan(company, str(body.get("vendor") or "").strip()[:30],
                                                           body.get("params") or {}, body.get("items") or [], who)})
                return
            if url.path == "/api/importpo/group":
                if body.get("delete"):
                    out = planner.delete_group(company, str(body.get("name") or ""))
                else:
                    out = planner.save_group(company, body.get("name"), body.get("items"), who, str(body.get("old") or ""))
                store.audit("import planner", "product", user["username"], {}, {"name": body.get("name"), "items": body.get("items"),
                                                                                "delete": bool(body.get("delete"))}, "")
                self._send(200, {"groups": out})
                return
            if url.path == "/api/importpo/plan/form":
                # the planner's quantities become an import form (Sections A–F), read from BC in the background
                qty = {str(k)[:30]: v for k, v in (body.get("qty") or {}).items() if importpo._opt(v) and importpo._opt(v) > 0}
                if not qty:
                    raise ValueError("No quantity to order.")
                pp = planner.clean_params(body.get("params") or {})
                fid = importpo.create(company, body.get("po_no") or "", body.get("vendor"), body.get("vendor_name"), list(qty), user)
                importpo.save_inputs(fid, {"header": {"lead_days": "" if pp["lead"] is None else str(pp["lead"]),
                                                      "next_order_days": str(pp["next"]), "season": pp["season"]},
                                           "lines": {k: {"qty": str(v)} for k, v in qty.items()}}, user)
                importpo.start_read(client, fid, P, local)
                store.audit("import form", "from planner", user["username"], {}, {"form": fid, "vendor": body.get("vendor")}, "")
                self._send(200, {"ok": True, "id": fid})
                return
            if fid and url.path not in ("/api/importpo/create", "/api/importpo/settings") and importpo.view(fid, P)["company"] != company:
                raise ValueError("The form belongs to another company.")
            out = {"ok": True}
            before = importpo.view(fid, P)["status"] if fid and url.path != "/api/importpo/settings" else None
            if url.path == "/api/importpo/create":
                fid = importpo.create(company, body.get("po_no"), body.get("vendor_no"), body.get("vendor_name"),
                                      body.get("items") or [], user)
                importpo.start_read(client, fid, P, local)
            elif url.path == "/api/importpo/save":
                importpo.save_inputs(fid, body.get("patch") or {}, user)
                if body.get("reread"):
                    importpo.start_read(client, fid, P, local)
            elif url.path == "/api/importpo/refresh":
                if importpo.view(fid, P)["status"] != "draft":
                    raise ValueError("A sent form keeps the figures it was signed on.")
                importpo.start_read(client, fid, P, local)
            elif url.path == "/api/importpo/link":
                importpo.link_po(fid, body.get("po_no"), user)
                if importpo.view(fid, P)["status"] == "draft":
                    importpo.start_read(client, fid, P, local)
            elif url.path == "/api/importpo/submit":
                importpo.submit(fid, user, str(body.get("comment") or "")[:600])
            elif url.path == "/api/importpo/verify":
                importpo.verify(fid, user, body.get("verified") or {}, str(body.get("comment") or "")[:600])
            elif url.path == "/api/importpo/decide":
                importpo.decide(fid, user, str(body.get("action") or ""), str(body.get("comment") or "")[:600], body.get("qty"))
            elif url.path == "/api/importpo/copy":
                fid = importpo.copy(fid, user)
                importpo.start_read(client, fid, P, local)
            elif url.path == "/api/importpo/attach":
                importpo.attach(fid, user, body.get("name"), str(body.get("mime") or ""), body.get("data"))
            elif url.path == "/api/importpo/detach":
                importpo.detach(fid, body.get("file"), user)
            elif url.path == "/api/importpo/settings":
                out["params"] = importpo.save_params(body.get("params") or {}, user.get("username") or "")
                store.audit("settings", "import orders", user["username"], {}, out["params"], "")
                self._send(200, out)
                return
            after = importpo.view(fid, P)
            if before != after["status"] and url.path in ("/api/importpo/submit", "/api/importpo/verify", "/api/importpo/decide"):
                out["notified"] = importpo_notify(company, after, user)
            store.audit("import form", url.path.rsplit("/", 1)[-1], user["username"], {"status": before},
                        {"form": fid, "status": after["status"], "po": after["po_no"]}, "")
            out.update(id=fid, status=after["status"])
            self._send(200, out)
        except ValueError as exc:
            self._send(400, {"error": str(exc)})
        except BCError as exc:
            self._send(502, {"error": str(exc)[:300]})

    # ---- Purchasing → Prices & contracts → Negotiations (negotiations.py)
    def _negotiations_get(self, url, q, user):
        if not auth.can(user, NEGOTIATIONS_SCREEN):
            self._send(403, {"error": "Your role does not hold the Negotiations screen."})
            return
        company = q.get("company") or config.BC_COMPANY
        try:
            a, b = savings_report.parse_range(q.get("from"), q.get("to"))
        except ValueError as exc:
            self._send(400, {"error": str(exc)})
            return
        local_cur = company_currency(company)
        if url.path == "/api/negotiations/audit":
            try:
                self._send(200, {"audit": negotiations.audit_of(company, int(q.get("scenario") or 0), q.get("target") or "")})
            except ValueError as exc:
                self._send(404, {"error": str(exc)})
            return
        if url.path == "/api/negotiations/detail":
            self._send(200, negotiations.detail(company, a, b, q.get("item") or "", q.get("variant") or "",
                                                q.get("vendor") or "", q.get("currency") or local_cur, local_cur))
            return
        progress = negotiations.ensure(client, company, a, b, q.get("refresh") == "1" and url.path == "/api/negotiations")
        period = {"from": a.isoformat(), "to": b.isoformat()}
        if progress:
            if url.path == "/api/negotiations/xlsx":
                self._send(409, {"error": "The months are still being read; try again in a moment."})
            else:
                self._send(200, {"pending": True, "progress": progress, "period": period,
                                 "note": "Reading the posted purchase invoices and credit memos of these months from "
                                         "Business Central. A month is read once; the next view is immediate."})
            return
        f = {k: (q.get(k) or "")[:120] for k in ("location", "dept", "brand", "vendor", "purchaser", "currency",
                                                  "contract", "ptype", "sub", "q")}
        f["_company_currency"] = local_cur
        view = negotiations.build(client, company, a, b, f)
        rates, no_rate, fx_err = negotiations.fx_rates(client, company, local_cur,
                                                       {r["currency"] for r in view["rows"]}, a, b)
        scen = negotiations.scenarios(company)
        if url.path == "/api/negotiations/xlsx":
            sid = int(q.get("scenario") or 0)
            sc = next((x for x in scen if x["id"] == sid), None)
            meta = {"company": company, "assumptions": [
                ("Company", company), ("Period (posting date)", f"{a.isoformat()} to {b.isoformat()}"),
                ("Contract validity checked on", date.today().isoformat()),
                ("Scenario", f"{sc['name']} · {sc['status']} · owner {sc['owner'] or '-'} · target {sc['target'] or '-'}"
                 if sc else "none"),
                ("Filters", ", ".join(f"{k}={v}" for k, v in f.items() if v and not k.startswith("_")) or "none"),
                ("Quantity", "Posted purchase invoices minus posted credit memos (Type = Item), in the item's base unit"),
                ("Paid price", "Amount excluding VAT after line and invoice discounts ÷ base quantity, in the document's "
                               "currency. Freight, item charges and rebates are not included"),
                ("Contract", "Price list lines active today, of the vendor (or every vendor), item, variant and currency; "
                             "taken back to excluding VAT when the price list includes VAT; per base unit after the "
                             "line discount; minimum quantity per invoice line"),
                ("Baseline", "The contract when exactly one price applies, else the weighted average; several prices = "
                             "ambiguous, no baseline"),
                ("Potential Savings at Historical Volume", "(Baseline − proposed price) × quantity of the period. "
                                                           "Positive = saving, negative = cost increase"),
                ("Note", "Scenario based on quantities purchased in the selected period. Actual savings depend on future "
                         "purchase volume, effective date, supplier terms, and implementation. 'Agreed' does not mean a "
                         "BC price list or a signed contract has been updated."),
                ("Exchange rates", ", ".join(f"1 {c} = {r:g} {local_cur}" for c, r in rates.items()) +
                 " (period average of BC Currency Exchange Rates, page 483)" if rates else "none needed"),
                ("Calculated at", time.strftime("%Y-%m-%d %H:%M")),
                ("Read from Business Central", "Posted purchase invoices and credit memos, price lists, item cards")]}
            body = negotiations.render_xlsx(view, sc, meta)
            store.audit("export", "negotiations", user["username"], {}, {"company": company, "scenario": sid}, "")
            self.send_response(200)
            self.send_header("Content-Type", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
            self.send_header("Content-Disposition", f'attachment; filename="Negotiations_{company}_{a.isoformat()}_{b.isoformat()}.xlsx"')
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        view.update(period=period, company=company, scenarios=scen, can_edit=auth.can(user, NEGOTIATIONS_EDIT),
                    fx={"rates": rates, "missing": no_rate, "error": fx_err,
                        "source": "period average of BC Currency Exchange Rates (page 483), as the Executive group view"},
                    errors=negotiations.last_errors(company), today=date.today().isoformat(),
                    read_at=time.strftime("%Y-%m-%d %H:%M"), statuses=list(negotiations.STATUSES))
        self._send(200, view)

    def _negotiations_post(self, url, body, user):
        if not (auth.can(user, NEGOTIATIONS_SCREEN) and auth.can(user, NEGOTIATIONS_EDIT)):
            self._send(403, {"error": "Your role can read Negotiations but not change proposed prices."})
            return
        if self.headers.get("X-Requested-With") != "RHG-Purchasing":
            self._send(403, {"error": "This request must come from the Purchasing tower."})
            return
        company = str(body.get("company") or config.BC_COMPANY)
        who = user.get("name") or user["username"]
        try:
            if url.path == "/api/negotiations/scenario":
                sid = negotiations.save_scenario(company, body, who)
            elif url.path == "/api/negotiations/price":
                negotiations.set_price(company, body, who)
                sid = int(body.get("scenario"))
            elif url.path == "/api/negotiations/switch":
                negotiations.set_switch(company, body, who)
                sid = int(body.get("scenario"))
            else:
                self._send(404, {"error": "Not found"})
                return
        except (ValueError, TypeError) as exc:
            self._send(400, {"error": str(exc)})
            return
        self._send(200, {"ok": True, "scenario": sid,
                         "scenarios": negotiations.scenarios(company)})

    # ---- Export → PDF: any Excel export (an address ending in /xlsx) asked with format=pdf is built as usual and
    # handed back as a PDF of the same workbook (xlsxpdf.py); an answer that is not a workbook passes unchanged
    def _capture_get(self, path, as_user=None):
        """This tower's answer to a GET of path, with this request's session, kept instead of sent:
        (status, [(header, value)], body). For Export → PDF and Export → Send by email."""
        saved = self.path
        scope = {k: getattr(self, k, None) for k in ("_scope_filter", "_scope_set", "_allowed")}
        self.path = path
        cap = {"status": 200, "headers": []}
        real = (self.wfile, self.send_response, self.send_header, self.end_headers)
        buf = io.BytesIO()
        self.wfile = buf
        self.send_response = lambda code, message=None: cap.update(status=code)
        self.send_header = lambda k, v: cap["headers"].append((k, v))
        self.end_headers = lambda: None
        self._pdf_inner = True
        self._as_user = as_user                             # the export as this account would download it (R08)
        try:
            self.do_GET()
        finally:
            self._as_user = None
            self.wfile, self.send_response, self.send_header, self.end_headers = real
            self._pdf_inner = False
            self.path = saved
            for k, v in scope.items():                      # the inner answer's scope filter stays with it
                setattr(self, k, v)
        return cap["status"], cap["headers"], buf.getvalue()

    def _as_pdf(self, url):
        rest = [(k, v) for k, v in parse_qsl(url.query, keep_blank_values=True) if k != "format"]
        status, headers, body = self._capture_get(url.path + ("?" + urlencode(rest) if rest else ""))
        cap = {"status": status, "headers": headers}
        h = {k.lower(): v for k, v in cap["headers"]}
        if cap["status"] != 200 or not str(h.get("content-type", "")).startswith(xlsxpdf.XLSX):
            self.send_response(cap["status"])
            for k, v in cap["headers"]:
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(body)
            return
        m = re.search(r'filename="([^"]+)"', h.get("content-disposition", ""))
        name = m.group(1) if m else "export.xlsx"
        try:
            pdf = xlsxpdf.render(body, re.sub(r"\.xlsx$", "", name, flags=re.I).replace("_", " "))
        except Exception:                                          # noqa: BLE001
            traceback.print_exc()
            self._send(500, {"error": "The PDF could not be made from this export; Export → Excel gives the same data."})
            return
        self.send_response(200)
        self.send_header("Content-Type", "application/pdf")
        self.send_header("Content-Disposition", f'attachment; filename="{xlsxpdf.pdf_name(name)}"')
        self.send_header("Content-Length", str(len(pdf)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(pdf)

    def _export_email(self, body, user, tower, send):
        """Export → Send by email (exportmail.py): the file built here as its download would be, then sent.

        Only to active Pulse accounts, each within its own access (audit R08, 17 Dec 2026): an export of a screen is
        built again as each recipient would download it (their screens, companies and locations), so a person limited
        to SALT gets SALT only; a recipient who may not open that export is refused. A table as the sender's screen
        shows it (built by the page) goes only to accounts whose access includes the sender's. Recipients with the
        same file share one email."""
        try:
            to, fmt = exportmail.check(body)
            accounts = auth.recipients(to)
            outsiders = [e for e in to if not accounts.get(e)]
            if outsiders:
                raise ValueError("Exports go only to active Pulse accounts; not one: " + ", ".join(outsiders[:5]) + ".")
            me = (user.get("email") or "").strip()
            people = [(e, accounts[e]) for e in to]
            if body.get("copy_me") and me and me.lower() not in {e.lower() for e in to}:
                people.append((me, user))
            screen = str(body.get("title") or "")[:200]
            files = {}                                     # one file -> who gets it
            if body.get("table"):                  # a table or a pop-up as the screen shows it (xlsxtable.py)
                narrower = [e for e, u in people if u is not user and (
                    not auth.can(u, "view") or not access.covers(u.get("scope") or {}, user.get("scope") or {}))]
                if narrower:
                    raise ValueError("These accounts may not see everything this table shows: "
                                     + ", ".join(narrower[:5]) + ".")
                t = body["table"]
                fname = xlsxtable.filename(t.get("name"))
                data = xlsxtable.render(t.get("sheets"), t.get("notes") or [])
                files[data] = (fname, str(t.get("name") or ""), [e for e, _ in people])
            else:
                path = exportmail.clean_url(body.get("url"))
                refused = []
                for e, u in people:
                    status, headers, data = self._capture_get(path, as_user=u)
                    h = {k.lower(): v for k, v in headers}
                    if status in (401, 403):
                        refused.append(e)
                        continue
                    if status != 200 or not str(h.get("content-type", "")).startswith(exportmail.XLSX):
                        try:
                            j = json.loads(gzip.decompress(data) if h.get("content-encoding") == "gzip" else data)
                        except (ValueError, OSError):
                            j = {}
                        msg = j.get("error") or ("The report is still being read; send it again in a moment."
                                                 if status in (200, 202) else f"The export answered {status}.")
                        self._send(409 if status in (200, 202) else status, {"error": msg})
                        return
                    m = re.search(r'filename="([^"]+)"', h.get("content-disposition", ""))
                    fname = m.group(1) if m else "export.xlsx"
                    title = re.sub(r"\.xlsx$", "", fname, flags=re.I).replace("_", " ")
                    files.setdefault(data, (fname, title, []))[2].append(e)
                if refused:
                    raise ValueError("These accounts may not open this export in Pulse (their role or access does not "
                                     "include it): " + ", ".join(refused[:5]) + ".")
            sent_to, cc = [], []
            for data, (fname, title, who) in files.items():
                ctype = exportmail.XLSX
                if fmt == "pdf":
                    data = xlsxpdf.render(data, title)
                    fname, ctype = xlsxpdf.pdf_name(fname), "application/pdf"
                if len(data) > exportmail.MAX_BYTES:
                    raise ValueError("The file is too large to send by email; download it instead.")
                subject, html_body, text_body = exportmail.compose(user, title, fname, fmt, body.get("note"), tower, screen)
                send(who, [], subject, html_body, text_body, fname, ctype, data, me or None)
                sent_to += [e for e in who if e != me or e in to]
                cc += [e for e in who if e == me and e not in to]
        except ValueError as exc:
            self._send(400, {"error": str(exc)})
            return
        except Exception as exc:                                   # noqa: BLE001
            traceback.print_exc()
            self._send(502, {"error": f"Could not send: {str(exc)[:240]}"})
            return
        store.audit("email", f"export · {fname}", user["username"], {},
                    {"to": sent_to, "cc": cc, "format": fmt, "title": title, "files": len(files)},
                    str(body.get("note") or "")[:300])
        self._send(200, {"sent": {"to": sent_to, "cc": cc, "file": fname, "files": len(files)}})

    def do_GET(self):
        if not getattr(self, "_pdf_inner", False) and "format=pdf" in self.path:
            u = urlparse(self.path)
            if u.path.endswith("/xlsx") and parse_qs(u.query).get("format", [""])[0] == "pdf":
                return self._as_pdf(u)
        url = urlparse(self.path)
        q = {k: v[0] for k, v in parse_qs(url.query).items()}
        self._scope_filter = None
        self._scope_set = None
        self._currency_for(q.get("company"))
        if url.path == "/internal/recipients":
            if not self._service_call():
                self._send(403, {"error": "Forbidden."})
            else:
                self._send(200, recipients.public())
            return
        if url.path == "/internal/supply":
            # Finance's SKU planning: each item import or local, its main vendor, the import lead times (supplylead.py)
            if not self._service_call():
                self._send(403, {"error": "Forbidden."})
                return
            try:
                self._send(200, supplylead.supply(client, q.get("company") or config.BC_COMPANY))
            except Exception as exc:                                       # noqa: BLE001
                traceback.print_exc()
                self._send(200, {"error": str(exc)[:300]})
            return
        if url.path == "/internal/register":
            # the Executive Action Center (identity): this tower's exceptions register, active and recently closed
            if not self._service_call():
                self._send(403, {"error": "Forbidden."})
            else:
                self._send(200, exreg.for_action_center())
            return
        if url.path == "/internal/reports/catalog":
            # identity's Reports center: every email of this tower, on or paused, its schedule and last sends
            if not self._service_call():
                self._send(403, {"error": "Forbidden."})
            else:
                self._send(200, report_catalog())
            return
        if url.path == "/internal/sharepoint/navigation":
            # identity (Control center): the navigation register of RHG Home, read with the Graph app (sharepoint.py)
            if not self._service_call():
                self._send(403, {"error": "Forbidden."})
            else:
                self._send(200, sharepoint.navigation(force=parse_qs(url.query).get("refresh") == ["1"]))
            return
        if url.path == "/internal/sharepoint/documents":
            # identity (Contracts & SOPs): the columns of every contract and policy file, read with the Graph app
            if not self._service_call():
                self._send(403, {"error": "Forbidden."})
            else:
                self._send(200, sharepoint.documents(force=parse_qs(url.query).get("refresh") == ["1"]))
            return
        if url.path == "/internal/mail/status":
            if not self._service_call():
                self._send(403, {"error": "Forbidden."})
            else:
                info = smtp_config.info()
                self._send(200, {"configured": info.get("configured"), "from": info.get("from"),
                                 "host": "Microsoft Graph" if info.get("transport") == "graph" else info.get("host"),
                                 "transport": info.get("transport")})
            return
        user = self._user()
        try:
            if url.path in ("/login", "/login.html"):
                # Sign-in is central now.
                self._redirect("/")
            elif url.path == "/api/session":
                self._send(200, {"user": user, "roles": auth.ROLES} if user
                           else {"user": None, "roles": auth.ROLES})
            elif not user and url.path not in PUBLIC_PATHS:
                if url.path.startswith("/api/"):
                    self._send(401, {"error": "Not signed in."})
                else:
                    self._redirect("/")
            elif url.path not in PUBLIC_PATHS and not auth.can(user, "view"):
                # Signed in, but this role is not allowed into this tower.
                if url.path.startswith("/api/"):
                    self._send(403, {"error": "Your role does not have access to this application."})
                else:
                    self._redirect("/")
            elif url.path.startswith("/api/") and (refusal := self._access(url.path, q, user)):
                self._send(403, refusal)
            elif url.path in EXPORT_PATHS and not auth.can(user, "export"):
                self._send(403, {"error": "Your role cannot export."})
            elif url.path == "/api/users":
                if not auth.can(user, "users"):
                    self._send(403, {"error": "Your role cannot manage accounts."})
                else:
                    self._send(200, {"users": auth.list_users(), "roles": auth.ROLES,
                                     "sessions": auth.active_sessions()})
            elif url.path == "/api/logout":
                auth.logout(self._cookie())
                store.audit("logout", user["username"], user["username"], {}, {}, "")
                self._send(200, {"ok": True})
            elif url.path in ("/", "/index.html"):
                self._send(200, (STATIC / "index.html").read_bytes(), "text/html; charset=utf-8")
            elif url.path.lstrip("/") in STATIC_FILES and (STATIC / url.path.lstrip("/")).exists():
                name = url.path.lstrip("/")
                self._send(200, (STATIC / name).read_bytes(), STATIC_FILES[name])
            elif url.path.startswith("/fonts/") and url.path.endswith((".woff2", ".woff", ".otf", ".ttf")):
                font = (STATIC / "fonts" / url.path.rsplit("/", 1)[-1]).resolve()
                if font.exists() and str(font).startswith(str((STATIC / "fonts").resolve())):
                    self._send(200, font.read_bytes(), "font/woff2")
                else:
                    self._send(404, {"error": "Font not installed"})
            elif url.path == "/api/location/purchases":
                # the shared location dialog (Purchasing, Finance, Sales, Inventory): one location's purchases for the
                # dates in view, from what is held; read=1 reads what is missing in the background
                company = q.get("company") or config.BC_COMPANY
                code = (q.get("location") or "").strip()
                if not code:
                    self._send(400, {"error": "Choose a location."})
                    return
                a, b, va, vb = locpur.dates(q)
                self._send(200, locpur.build(company, code, a, b, va, vb, company_currency(company), client, period_rows,
                                             heavy_read, q.get("read") == "1"))
            elif url.path == "/api/dashboard":
                d = dashboard(q.get("company") or config.BC_COMPANY, q.get("week"), self._scope_set or q.get("location"),
                              mode_of(q))
                if isinstance(d, dict) and d.get("pending"):
                    self._send(202, d)
                else:
                    self._send(200, {k: v for k, v in d.items() if k != "_supplier_matrix"} if isinstance(d, dict) else d)
            elif url.path == "/api/suppliers/summary" and not auth.can(user, "purchasing.s.suppliers.suppliers"):
                self._send(403, {"error": "Your role does not include Supplier performance."})
            elif url.path == "/api/suppliers/summary":
                r = supplier_summary(q.get("company") or config.BC_COMPANY, q.get("week"),
                                     self._scope_set or q.get("location") or "", mode_of(q))
                self._send(500 if r.get("error") else 200, r)
            elif url.path == "/api/items/history" and not auth.can(user, "purchasing.s.compare.items"):
                self._send(403, {"error": "Your role does not include Item history."})
            elif url.path == "/api/items/history":
                company = q.get("company") or config.BC_COMPANY
                # the period chosen above and its comparison period
                a, b, pa, pb, _lfl, label = _period(q.get("week"), mode_of(q))
                if (b - a).days > 731:
                    self._send(400, {"error": "Choose a period of two years or less."})
                    return
                progress = itemhist.ensure(client, company, min(a, pa), max(b, pb), q.get("refresh") == "1")
                if progress:
                    self._send(200, {"pending": True, "progress": progress,
                                     "note": "Reading the purchase invoice lines of these months from Business Central. "
                                             "A month is read once; the next look at the same months is immediate."})
                else:
                    loc, only = _scope_of(self._scope_set or q.get("location") or "")
                    r = itemhist.report(client, company, a, b, pa, pb, loc, {x.upper() for x in only} if only else None,
                                        {k: (q.get(k) or "")[:120] for k in ("q", "vendor", "item", "category", "stream", "dept")},
                                        company_currency(company), itemhist.last_errors(company))
                    r["period_label"] = label
                    self._send(200, r)
            elif url.path == "/api/suppliers/locations" and not (
                    auth.can(user, "purchasing.s.suppliers.suploc") or auth.can(user, "purchasing.s.suppliers.supco")):
                self._send(403, {"error": "Your role does not include Supplier performance by location."})
            elif url.path == "/api/suppliers/locations":
                # Supplier performance → Location intelligence and Whole company: the company read of the period
                # (every location), by location, supplier and item
                d = dashboard(q.get("company") or config.BC_COMPANY, q.get("week"), self._scope_set or "",
                              mode_of(q))
                m = d.get("_supplier_matrix") if isinstance(d, dict) else None
                m = m.open() if isinstance(m, Packed) else m
                if isinstance(d, dict) and d.get("pending"):
                    self._send(200, {"pending": True, "note": d.get("note")})
                elif m is None:
                    self._send(200, {"available": False, "error": ((d or {}).get("operations") or {}).get("error")
                                     or "The supplier figures could not be read."})
                else:
                    tr = transfers_request(q.get("company") or config.BC_COMPANY, (d.get("meta") or {}).get("current"),
                                           q.get("refresh") == "1")
                    if self._scope_set and isinstance(tr, dict) and isinstance(tr.get("rows"), list):
                        # a person limited to some locations: what they received and what they sent
                        A = {x.upper() for x in self._scope_set}
                        mine = lambda to, fr: (to or "").upper() in A or (fr or "").upper() in A
                        rows = [r for r in tr["rows"] if mine(r[0], r[1])]
                        tr = dict(tr, rows=rows, docs=[x for x in tr.get("docs") or [] if mine(x[0], x[1])],
                                  items={r[2]: (tr.get("items") or {}).get(r[2]) for r in rows},
                                  unmatched_documents=None)
                    self._send(200, dict(m, available=True, meta=d.get("meta"), transfers=tr))
            elif url.path == "/api/cache":
                with _dash_lock:
                    held = [{"company": k[0], "period": k[1] or "current", "location": k[2] or "all",
                             "mode": k[3], "age_seconds": int(time.time() - v[0])}
                            for k, v in _dash_cache.items()]
                self._send(200, {"local_file": localdb.stats(), "screens_held": held,
                                 "warm_at": config.WARM_AT,
                                 "memory_mb": memuse.process_mb(),
                                 "memory_note": "Working set of this application only. The history lives in "
                                                "the local file, so memory holds just the periods in use.",
                                 "note": "Ledger entries never change once posted, so every period read "
                                         "is kept in a local file and only newer entries are fetched. "
                                         "Deleting the file changes nothing except the next read's speed."})
            elif url.path == "/api/today/locations":
                company = q.get("company") or config.BC_COMPANY
                self._send(200, todayloc.request(client, company, q.get("refresh") == "1"))
            elif url.path == "/api/locations":
                company = q.get("company") or config.BC_COMPANY
                try:
                    rows = client.locations(company)
                    self._send(200, {"locations": rows, "source": config.BC_LOCATIONS_ENTITY})
                except BCError as exc:
                    # fall back to the locations seen in this period's postings, so the
                    # screen still works when the location page cannot be read
                    with _last_lock:
                        seen = sorted((_last.get("full") or {}).get("all_locations") or [])
                    self._send(200, {"locations": [{"code": c, "name": c} for c in seen],
                                     "error": str(exc)[:300],
                                     "source": "posted movements (the location page could not be read)"})
            elif url.path == "/api/executive":
                company = q.get("company") or config.BC_COMPANY
                try:
                    year = int(q.get("year") or date.today().year)
                except ValueError:
                    year = date.today().year
                year = max(date.today().year - 3, min(year, date.today().year))
                self._send(200, executive.request(client, company, year, company_currency(company),
                                                  q.get("refresh") == "1", cache))
            elif url.path == "/api/poreco":
                # Live operations → Orders vs recommendation (poreco.py)
                if not auth.can(user, "purchasing.s.live.poreco"):
                    self._send(403, {"error": "Your role does not include Orders vs recommendation."})
                    return
                company = q.get("company") or config.BC_COMPANY
                today = date.today()
                a = (q.get("from") or "")[:10] or (today - timedelta(days=30)).isoformat()
                b = (q.get("to") or "")[:10] or (today - timedelta(days=1)).isoformat()
                try:
                    date.fromisoformat(a); date.fromisoformat(b)
                except ValueError:
                    self._send(400, {"error": "Give the period as YYYY-MM-DD."})
                    return
                if a > b or (date.fromisoformat(b) - date.fromisoformat(a)).days > 92:
                    self._send(400, {"error": "The period is up to 93 days, the first day before the last."})
                    return
                r = poreco.request(client, company, a, b, store.get_settings(), q.get("refresh") == "1")
                if not r.get("pending") and not r.get("error"):
                    r = dict(r, currency=company_currency(company))     # whole company (refused to a limited scope)
                self._send(200, r)
            elif url.path in ("/api/savings", "/api/savings/pdf", "/api/savings/xlsx"):
                company = q.get("company") or config.BC_COMPANY
                filters = {k: (q.get(k) or "")[:120] for k in ("location", "vendor", "category", "stream", "q")}
                try:
                    r = savings_report.request(client, company, q.get("from"), q.get("to"), filters,
                                               q.get("refresh") == "1" and url.path == "/api/savings")
                except ValueError as exc:
                    self._send(400, {"error": str(exc)})
                    return
                if url.path == "/api/savings":
                    r["currency"] = company_currency(company)
                    r["recipients"] = dict(zip(("to", "cc"), savings_report.recipients(company=company)))
                    r["next_monthly"] = savings_report.next_monthly()
                    r["runs"] = savings_report.recent_runs()
                    self._send(200, r)
                elif r.get("pending"):
                    self._send(409, {"error": "The months are still being read; try again in a moment."})
                else:
                    cur = company_currency(company)
                    pdf = url.path.endswith("pdf")
                    body = savings_report.render_pdf(r, cur) if pdf else savings_report.render_xlsx(r, cur)
                    self.send_response(200)
                    self.send_header("Content-Type", "application/pdf" if pdf else
                                     "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
                    self.send_header("Content-Disposition",
                                     f'{"inline" if pdf else "attachment"}; filename="'
                                     f'{savings_report.file_stem(r)}.{"pdf" if pdf else "xlsx"}"')
                    self.send_header("Cache-Control", "no-store")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
            elif url.path.startswith("/api/negotiations"):
                self._negotiations_get(url, q, user)
            elif url.path in ("/api/supcmp", "/api/supcmp/xlsx"):
                self._supcmp_get(url, q, user)
            elif url.path == "/api/importpo" or url.path.startswith("/api/importpo/"):
                self._importpo_get(url, q, user)
            elif url.path in ("/api/price-changes", "/api/price-changes/xlsx"):
                # Purchase price changes (pricechg.py): against the last purchase and the contract, by purchaser
                company = q.get("company") or config.BC_COMPANY
                try:
                    r = pricechg.request(client, company, q.get("from"), q.get("to"),
                                         q.get("refresh") == "1" and url.path == "/api/price-changes")
                except ValueError as exc:
                    self._send(400, {"error": str(exc)})
                    return
                cur = company_currency(company)
                if url.path == "/api/price-changes":
                    to, cc = pricechg.summary_recipients(company)
                    self._send(200, dict(r, currency=cur, schedule=pricechg.settings(), next_run=pricechg.next_run(),
                                         runs=pricechg.recent_runs(), summary_to=to, summary_cc=cc))
                elif r.get("pending"):
                    self._send(409, {"error": "The months are still being read; try again in a moment."})
                else:
                    if q.get("purchaser") is not None and q.get("purchaser") != "*":
                        r = pricechg.cut(r, q.get("purchaser"))
                    body = pricechg.render_xlsx(r, cur)
                    self.send_response(200)
                    self.send_header("Content-Type", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
                    self.send_header("Content-Disposition", f'attachment; filename="{pricechg.file_stem(r)}.xlsx"')
                    self.send_header("Cache-Control", "no-store")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
            elif url.path in ("/api/purchasers", "/api/purchasers/xlsx"):
                # Purchaser performance (purchasers.py): suppliers, invoices, prices, open orders and payables by
                # the Purchaser Code of Business Central.
                if not auth.can(user, "purchasing.spend.view"):
                    self._send(403, {"error": "Your role does not include purchase spend."})
                    return
                company = q.get("company") or config.BC_COMPANY
                try:
                    r = purchasers.request(client, company, q.get("from"), q.get("to"))
                except ValueError as exc:
                    self._send(400, {"error": str(exc)})
                    return
                cur = company_currency(company)
                if url.path == "/api/purchasers":
                    r["currency"] = cur
                    self._send(200, r)
                else:
                    body = purchasers.render_xlsx(r, cur)
                    self.send_response(200)
                    self.send_header("Content-Type", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
                    self.send_header("Content-Disposition", f'attachment; filename="Purchasers_{company}_'
                                                            f'{r["period"]["from"]}_{r["period"]["to"]}.xlsx"')
                    self.send_header("Cache-Control", "no-store")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                    store.audit("export", "purchaser performance", user["username"], {},
                                {"from": r["period"]["from"], "to": r["period"]["to"]}, company)
            elif url.path == "/api/control/nopo":
                # Control → Document control → Invoices without PO
                if not auth.can(user, "purchasing.s.doccontrol.nopo"):
                    self._send(403, {"error": "Your role does not include Invoices without PO."})
                    return
                month = (q.get("month") or "")[:7]
                if not re.match(r"^\d{4}-\d{2}$", month):
                    self._send(400, {"error": "Choose a month, e.g. 2026-10."})
                    return
                self._send(200, nopo_screen(q.get("company") or config.BC_COMPANY, month))
            elif url.path == "/api/transit":
                # Control → Document control → Transfers in transit (read by Finance, see transit_screen)
                if not auth.can(user, "purchasing.s.doccontrol.transit"):
                    self._send(403, {"error": "Your role does not include Transfers in transit."})
                    return
                company = q.get("company") or config.BC_COMPANY
                scope = access.locations(user, company) if access.limited(user) else None
                self._send(200, transit_screen(company, q.get("refresh") == "1", scope))
            elif url.path == "/api/stock":
                self._send(200, stock_screen(q.get("company") or config.BC_COMPANY, q.get("location"),
                                             q.get("month") or date.today().strftime("%Y-%m"),
                                             header_period=q.get("header")))
            elif url.path == "/api/stock-overview":
                self._send(200, stock_overview(q.get("company") or config.BC_COMPANY,
                                               q.get("month") or date.today().strftime("%Y-%m")))
            elif url.path == "/api/streams":
                self._send(200, streams(q.get("company") or config.BC_COMPANY, q.get("week"),
                                        self._scope_set or q.get("location"), mode_of(q)))
            elif url.path == "/api/comparisons":
                self._send(200, compare(q.get("company") or config.BC_COMPANY, q.get("week"),
                                        self._scope_set or q.get("location"), mode_of(q)))
            elif url.path == "/api/report":
                kind = q.get("type", "weekly")
                mode = mode_of(q)
                full = dashboard(q.get("company") or config.BC_COMPANY, q.get("week"), self._scope_set or q.get("location"),
                                 mode, wait=None)
                if kind == "daily":
                    day = date.fromisoformat(q["day"]) if q.get("day") else date.today() - timedelta(days=1)
                    company = q.get("company") or config.BC_COMPANY
                    day_rows = period_rows(company, day, day, 600)["rows"]
                    loc = q.get("location")
                    if loc:
                        day_rows = [r for r in day_rows if r.get("Location_Code") == loc]
                    elif self._scope_set:
                        day_rows = [r for r in day_rows if _in_scope({x.upper() for x in self._scope_set},
                                                                     r.get("Location_Code"))]
                    self._send(200, reports.daily(full, day_rows, day))
                else:
                    cmp_data = compare(q.get("company") or config.BC_COMPANY, q.get("week"),
                                       self._scope_set or q.get("location"), mode)
                    self._send(200, reports.weekly(full, cmp_data))
            elif url.path == "/api/drill":
                self._send(200, drill(q.get("kind", "purchases"), q.get("key", ""), q.get("company") or config.BC_COMPANY,
                                      q.get("week"), q.get("location") or "", mode_of(q)))
            elif url.path == "/api/actions":
                # the Action center is the Exceptions register now: its items tracked by hand
                d = exreg.query("all", source="manual", allow=register_allow(user))
                self._send(200, {"actions": d["items"], "moved": "The actions are in the Exceptions register.",
                                 "statuses": exreg.STATUSES})
            elif url.path == "/api/register":
                if not auth.can(user, "purchasing.s.register"):
                    self._send(403, {"error": "Your role does not include the Exceptions register."})
                    return
                owner = q.get("owner") or ""
                if q.get("mine") == "1":
                    owner = (user.get("email") or "").strip() or "(nobody has this address)"
                d = exreg.query(q.get("status") or "active", owner, q.get("source") or "", q.get("company") or "",
                                q.get("location") or "", q.get("q") or "", register_allow(user))
                self._send(200, dict(d, **register_status(user)))
            elif url.path == "/api/settings":
                self._send(200, store.get_settings())
            elif url.path == "/api/notify/status":
                self._send(200, {"smtp": notify.smtp_info(), "settings": store.get_settings()["notifications"],
                                 "recipients": notifier.recipients(), "companies": notifier.companies(),
                                 "next_run": notifier.next_run(), "runs": notify.recent_runs(),
                                 "test": notifier.test_status(user["username"]),
                                 "me": (user or {}).get("email") or ""})
            elif url.path == "/api/notify/test":
                if not auth.can(user, "settings"):
                    self._send(403, {"error": "Your role cannot send email tests."})
                else:
                    job = notifier.test_status(user["username"], q.get("id"))
                    self._send(200 if job else 404, job or {
                        "error": "Email test not found. The server may have restarted. "
                                 "Check email history and your inbox before sending again."})
            elif url.path == "/api/weekly/status":
                to, cc = weekly_report.recipients(company=(notifier.companies() or [None])[0])
                self._send(200, {"next_run": weekly_report.next_run(), "runs": weekly_report.recent_runs(),
                                 "to": to, "cc": cc, "companies": notifier.companies(),
                                 "week": [d.isoformat() for d in weekly_report.last_week()]})
            elif url.path in ("/api/weekly/job", "/api/weekly/preview"):
                job = weekly.job(q.get("id") or "", user["username"])
                if not job:
                    self._send(404, {"error": "This report is no longer held; build it again."})
                elif url.path == "/api/weekly/job":
                    self._send(200, {k: v for k, v in job.items() if k != "html"})
                elif job.get("html"):
                    self._send(200, job["html"].encode("utf-8"), "text/html; charset=utf-8")
                else:
                    msg = "Still reading Business Central…" if job["status"] == "running" else html.escape(job.get("detail") or "")
                    self._send(200, (f"<!doctype html><meta http-equiv='refresh' content='4'><p style='font-family:sans-serif;"
                                     f"padding:20px'>{msg}</p>").encode("utf-8"), "text/html; charset=utf-8")
            elif url.path == "/api/notify/preview":
                try:
                    body = notifier.preview(q.get("company") or notifier.companies()[0])
                except Exception as exc:                         # noqa: BLE001
                    body = (f"<p style='font-family:sans-serif'>The preview could not be built: "
                            f"{html.escape(str(exc)[:300])}</p>")
                self._send(200, body.encode("utf-8"), "text/html; charset=utf-8")
            elif url.path == "/api/audit":
                self._send(200, {"audit": store.get_audit()})
            elif url.path == "/api/companies":
                self._send(200, {"companies": client.list_companies(), "default": config.BC_COMPANY})
            elif url.path == "/api/recipients/locations":
                try:
                    locs = [x["code"] for x in client.locations(q.get("company") or config.BC_COMPANY)]
                except Exception as exc:                         # noqa: BLE001
                    self._send(200, {"locations": [], "error": str(exc)[:200]})
                    return
                self._send(200, {"locations": sorted(set(locs))})
            elif url.path == "/api/recipients":
                try:
                    companies = client.list_companies()
                except Exception:                                # noqa: BLE001
                    companies = []
                self._send(200, dict(recipients.public(), companies=companies, tower="Purchasing"))
            elif url.path == "/api/health":
                with _heavy_count_lock:
                    heavy = dict(HEAVY, recent=list(HEAVY["recent"]))
                with cache.lock:
                    reads = dict(cache.reads)
                self._send(200, {"ok": True, "bc": config.BC_BASE_URL, "company": config.BC_COMPANY,
                                 "heavy": heavy, "reads": reads, "unchanged_refreshes": UNCHANGED[0],
                                 "memory_peak_mb": memuse.process_mb()})
            else:
                self._send(404, {"error": "Not found"})
        except BCError as exc:
            print(f"[{datetime.now():%H:%M:%S}] BC error: {exc}", file=sys.stderr)
            self._send(502, {"error": str(exc)})
        except ValueError as exc:
            self._send(400, {"error": f"Bad request: {exc}"})
        except Exception as exc:  # noqa: BLE001
            traceback.print_exc()
            self._send(500, {"error": f"Unexpected error: {exc}"})

    def _access(self, path, q, user, body=None):
        """The company and location scope of the person (access.py): a refusal to send, or None. A person limited to
        some locations of a company reads each screen for one of them (the location filter) and the location
        lists cut to them; the screens of the whole company are refused."""
        if not access.limited(user) or path in ACCESS_FREE:
            return None
        if body is not None and not body.get("company"):
            return None                     # a change that names no company (an action, a setting): the role decides
        company = q.get("company") or (body or {}).get("company") or config.BC_COMPANY
        if path == "/api/companies":
            self._scope_filter = lambda b: dict(b, companies=access.filter_companies(b.get("companies"), user))
            return None
        if not access.company_ok(user, company):
            return access.refuse_company(company)
        L = access.locations(user, company)
        if L is not None and not L:           # an access with no location of this company left (audit R02)
            return access.refuse_company(company)
        if L is not None and path in ACCESS_SELF_CUT:
            return None                                 # the handler cuts to the locations itself
        if L is not None:
            if body is not None:
                return access.refuse_company_wide(user, company)
            loc = (q.get("location") or "").upper()
            if not loc and path in ACCESS_SCOPE_SET:
                self._scope_set = frozenset(L)          # every location of theirs, together
            elif not loc and path in ACCESS_ONE_LOCATION and len(L) == 1:
                q["location"] = next(iter(L))           # their one location
            elif path in ACCESS_ONE_LOCATION:
                if loc not in L:
                    return {"error": f"Choose one of your locations: {access.describe(user, company)}.",
                            "access": "location", "scope": access.describe(user, company)}
            elif path not in ACCESS_FILTERED:
                return access.refuse_company_wide(user, company)
        if L is not None and (path in ACCESS_ONE_LOCATION or path in ACCESS_SCOPE_SET):
            # read for one location of the scope, or for all of theirs: built from their entries, keep it whole
            self._scope_filter = lambda b: access.filter_payload(b, user, company, None, ("all_locations",), False)
        else:
            self._scope_filter = lambda b: access.filter_payload(b, user, company)
        return None

    def _service_call(self):
        """Another RHG service on the internal network, proven by the shared service token."""
        token = auth.SERVICE_TOKEN
        given = self.headers.get("X-Service-Token") or ""
        return bool(token) and hmac.compare_digest(given.encode(), token.encode())

    # what another tower may attach: content type -> (file extension, first bytes of the file)
    ATTACHMENT_TYPES = {"application/pdf": (".pdf", b"%PDF"), "text/csv": (".csv", b""),
                        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": (".xlsx", b"PK\x03\x04"),
                        # pictures of a screen (scheduled reports): shown in the body (cid) or attached
                        "image/png": (".png", b"\x89PNG"), "image/jpeg": (".jpg", b"\xff\xd8\xff")}

    def _internal_mail(self, body):
        """Sends one email for another tower (Finance) through the mail server set up here,
        so the password is entered once. Recipients are given by the calling tower."""
        if not self._service_call():
            self._send(403, {"error": "Forbidden."})
            return
        to, bad_to = notify.parse_emails(",".join(body.get("to") or []))
        cc, bad_cc = notify.parse_emails(",".join(body.get("cc") or []))
        subject = str(body.get("subject") or "")[:300]
        html_body, text_body = str(body.get("html") or ""), str(body.get("text") or "")
        if bad_to or bad_cc or not to or len(to) + len(cc) > 20 or not subject or len(html_body) > 2_000_000:
            self._send(400, {"error": "Recipients, subject or body are not valid."})
            return
        source = str(body.get("source") or "another tower")[:60]
        files, inline = [], []
        for a in (body.get("attachments") or [])[:5]:
            name = re.sub(r"[^A-Za-z0-9._ -]", "_", str(a.get("filename") or "attachment"))[:120]
            ctype = str(a.get("content_type") or "application/octet-stream")
            if ctype not in self.ATTACHMENT_TYPES:
                self._send(400, {"error": "Only PDF, CSV, Excel (.xlsx) and PNG / JPEG attachments are accepted."})
                return
            try:
                data = base64.b64decode(a.get("data") or "", validate=True)
            except (ValueError, TypeError):
                self._send(400, {"error": "An attachment could not be read."})
                return
            ext, magic = self.ATTACHMENT_TYPES[ctype]
            if not name.lower().endswith(ext) or (magic and not data.startswith(magic)):
                self._send(400, {"error": f"The attachment {name} is not a {ext} file."})
                return
            if len(data) > 10_000_000:
                self._send(400, {"error": "An attachment is larger than 10 MB."})
                return
            cid = re.sub(r"[^A-Za-z0-9._-]", "", str(a.get("cid") or ""))[:60]
            if cid and ctype.startswith("image/"):
                inline.append((cid, *ctype.split("/", 1), data))
            else:
                files.append((name, *ctype.split("/", 1), data))
        try:
            reply, _bad = notify.parse_emails(str(body.get("reply_to") or ""))
            notify.send_mail(to, [c for c in cc if c not in to], subject, html_body, text_body or subject, files,
                             inline, reply_to=reply[0] if reply else None)
        except Exception as exc:                                # noqa: BLE001
            store.audit("internal mail", source, "service", {}, {"to": to, "cc": cc, "status": "failed"},
                        str(exc)[:300])
            self._send(502, {"error": str(exc)[:300]})
            return
        store.audit("internal mail", source, "service", {}, {"to": to, "cc": cc, "status": "sent"}, subject)
        self._send(200, {"ok": True, "from": smtp_config.current().get("from")})

    def _currency_for(self, company):
        """The currency label of this request's company, held for this request only (currency.py, audit R07)."""
        try:
            currency.set_current(company_currency(str(company or config.BC_COMPANY)))
        except Exception:                                          # noqa: BLE001
            currency.set_current("ALL")

    def do_POST(self):
        url = urlparse(self.path)
        body = self._body()
        self._currency_for(parse_qs(url.query).get("company", [None])[0]
                           or (body.get("company") if isinstance(body, dict) else None))
        if url.path == "/internal/mail":
            self._internal_mail(body)
            return
        if url.path in ("/internal/export/table", "/internal/export/email"):
            # identity (the Executive Action Center) exporting one item: the workbook built here as every export is
            # (xlsxtable.py, a PDF of it with xlsxpdf.py), handed back or sent by email with the file attached
            if not self._service_call():
                self._send(403, {"error": "Forbidden."})
                return
            t = body.get("table") or {}
            actor = str(body.get("actor") or "Executive Action Center")[:120]
            try:
                fname, ctype = xlsxtable.filename(t.get("name")), xlsxpdf.XLSX
                data = xlsxtable.render(t.get("sheets"), t.get("notes") or [])
                if body.get("format") == "pdf":
                    data = xlsxpdf.render(data, str(t.get("name") or "")[:150])
                    fname, ctype = xlsxpdf.pdf_name(fname), "application/pdf"
                if url.path.endswith("/table"):
                    self.send_response(200)
                    self.send_header("Content-Type", ctype)
                    self.send_header("Content-Disposition", f'attachment; filename="{fname}"')
                    self.send_header("Content-Length", str(len(data)))
                    self.send_header("Cache-Control", "no-store")
                    self.end_headers()
                    self.wfile.write(data)
                    return
                to, _fmt = exportmail.check(body)
                cc = [c for c in exportmail.emails(body.get("cc"))[0] if c not in to][:exportmail.MAX_TO]
                if len(data) > exportmail.MAX_BYTES:
                    raise ValueError("The file is too large to send by email; download it instead.")
                notify.send_mail(to, cc, str(body.get("subject") or fname)[:200], str(body.get("html") or ""),
                                 str(body.get("text") or ""), [(fname, "application", ctype.split("/", 1)[1], data)],
                                 reply_to=str(body.get("reply_to") or "") or None)
                store.audit("email", f"export · {fname}", actor, {}, {"to": to, "cc": cc, "format": body.get("format") or "xlsx",
                                                                    "source": "Executive Action Center"}, "")
                self._send(200, {"sent": {"to": to, "cc": cc, "file": fname}})
            except ValueError as exc:
                self._send(400, {"error": str(exc)})
            except Exception as exc:                               # noqa: BLE001
                traceback.print_exc()
                self._send(502, {"error": f"Could not send: {str(exc)[:240]}"})
            return
        if url.path == "/internal/unicorn/facts":       # Unicorn (identity) asking for its morning figures
            if not self._service_call():
                self._send(403, {"error": "Forbidden."})
                return
            try:
                day = date.fromisoformat(str(body.get("date"))[:10]) if body.get("date") else None
                companies = [str(c).strip().upper() for c in (body.get("companies") or []) if str(c).strip()] \
                    or [config.BC_COMPANY]
                self._send(200, unicorn_facts.request(companies, dashboard, nopo_window, company_currency,
                                                      day, bool(body.get("refresh"))))
            except ValueError:
                self._send(400, {"error": "Bad date."})
            return
        if url.path in ("/internal/register/update", "/internal/register/apply-sla"):
            # the Executive Action Center changing an item for its user, or applying its SLA matrix
            if not self._service_call():
                self._send(403, {"error": "Forbidden."})
                return
            actor = str(body.get("actor") or "Executive Action Center")[:120]
            try:
                if url.path.endswith("apply-sla"):
                    exreg._policy["at"] = 0
                    self._send(200, {"changed": exreg.apply_sla(actor)})
                else:
                    patch = {k: body["patch"][k] for k in ("status", "comment", "owner", "due") if k in (body.get("patch") or {})}
                    if isinstance(body.get("ids"), list):              # a case of the Action Center: each of its lines
                        self._send(200, exreg.update_many([str(i) for i in body["ids"]][:2000], patch, actor))
                    else:
                        self._send(200, {"item": exreg.update(str(body.get("id") or ""), patch, actor)})
            except (KeyError, ValueError) as exc:
                self._send(400, {"error": str(exc).strip("'\"")})
            return
        if url.path == "/internal/reports/toggle":       # identity's Reports center, for its user (checked there)
            if not self._service_call():
                self._send(403, {"error": "Forbidden."})
                return
            actor = str(body.get("actor") or "Reports center")[:120]
            try:
                key = reportcat.toggle(report_catalog()["items"], str(body.get("key") or ""), bool(body.get("enabled")),
                                       store.save_settings, actor)
                self._send(200, {"item": next(x for x in report_catalog()["items"] if x["key"] == key)})
            except ValueError as exc:
                self._send(400, {"error": str(exc)})
            return
        if url.path == "/internal/unicorn/tool":         # Unicorn (identity) reading one figure for an investigation
            if not self._service_call():
                self._send(403, {"error": "Forbidden."})
                return
            self._send(200, unicorn_tools.call(
                {"client": client, "dashboard": dashboard, "supplier_summary": supplier_summary, "period": _period,
                 "nopo": nopo_window, "currency_of": company_currency, "default_company": config.BC_COMPANY},
                str(body.get("name") or ""), body.get("args") or {}))
            return
        if url.path == "/internal/recipients":           # Finance saving the directory for its user
            if not self._service_call():
                self._send(403, {"error": "Forbidden."})
                return
            try:
                self._send(200, recipients.save(body.get("data") or {}, f"{str(body.get('actor') or 'finance')[:60]} (Finance)"))
            except ValueError as exc:
                self._send(400, {"error": str(exc)})
            return
        user = self._user()
        if url.path == "/api/login":
            self._send(410, {"error": "Sign in at the site root; this tower no longer holds accounts."})
            return
        if not user:
            self._send(401, {"error": "Not signed in."})
            return
        if not auth.can(user, "view"):
            self._send(403, {"error": "Your role does not have access to this application."})
            return
        self._scope_filter = None
        self._scope_set = None
        refusal = self._access(url.path, {}, user, body) if url.path.startswith("/api/") else None
        if refusal:
            self._send(403, refusal)
            return
        if url.path == "/api/password":
            ok, err = auth.change_own_password(user["username"], body.get("current"), body.get("new"))
            store.audit("password change", user["username"], user["username"], {}, {"ok": ok}, err or "")
            self._send(200 if ok else 400, {"ok": ok} if ok else {"error": err})
            return
        if url.path.startswith("/api/users"):
            if not auth.can(user, "users"):
                self._send(403, {"error": "Your role cannot manage accounts."})
                return
            if url.path == "/api/users":
                created, err = auth.create_user(body.get("username"), body.get("name"), body.get("role"),
                                                body.get("password"), user["username"])
                store.audit("user created", body.get("username", ""), user["username"], {},
                            {"role": body.get("role")}, err or "")
                self._send(200 if created else 400, created or {"error": err})
            else:
                target = url.path.rsplit("/", 1)[-1]
                updated, err = auth.update_user(target, body, user["username"])
                store.audit("user updated", target, user["username"], {},
                            {k: v for k, v in body.items() if k != "password"}, err or "")
                self._send(200 if updated else 400, updated or {"error": err})
            return
        if url.path.startswith("/api/negotiations/"):
            self._negotiations_post(url, body, user)
            return
        if url.path.startswith("/api/importpo/"):
            self._importpo_post(url, body, user)
            return
        needed = WRITE_PERMISSIONS.get(url.path) or ("actions" if url.path.startswith("/api/actions") else None)
        if needed and not auth.can(user, needed):
            self._send(403, {"error": f"Your role ({user['role']}) cannot change this."})
            return
        actor = user["username"]
        try:
            if url.path == "/api/actions":
                # Track: an item of the Exceptions register, tracked by hand (or the one already there)
                try:
                    self._send(200, exreg.track(body or {}, actor, user.get("email") or ""))
                except ValueError as exc:
                    self._send(400, {"error": str(exc)})
            elif url.path == "/api/control/nopo/track":
                # Document control → Invoices without PO: Track puts the invoice in this register, where the daily
                # notice reads the follow-up
                if not auth.can(user, "purchasing.s.doccontrol.nopo"):
                    self._send(403, {"error": "Your role does not include Invoices without PO."})
                    return
                if not str((body or {}).get("source_exception") or "").startswith("nopo-"):
                    self._send(400, {"error": "Only an invoice without a PO is tracked here."})
                    return
                try:
                    self._send(200, exreg.track(body, actor, user.get("email") or ""))
                except ValueError as exc:
                    self._send(400, {"error": str(exc)})
            elif url.path.startswith("/api/actions/"):
                self._send(410, {"error": "The Action center is now the Exceptions register: change the item there."})
            elif url.path == "/api/register/update":
                if self.headers.get("X-Requested-With") != "RHG-Purchasing":
                    self._send(403, {"error": "This request must come from Purchasing."})
                    return
                if not auth.can(user, "purchasing.s.register"):
                    self._send(403, {"error": "Your role does not include the Exceptions register."})
                    return
                allow = register_allow(user)
                item = exreg.get(str(body.get("id") or ""))
                if not item or (allow is not None and not allow(item["company"], item["location"])):
                    self._send(404, {"error": "This exception is not in the register, or not in your scope."})
                    return
                me = (user.get("email") or "").strip().lower()
                mine = bool(me) and me in [o.lower() for o in (item["owner"] or "").split(", ")]
                if not mine and not (auth.can(user, "actions") or auth.can(user, "settings")):
                    self._send(403, {"error": "Only its owner, or a role with actions, can change this item."})
                    return
                patch = {k: body[k] for k in ("status", "comment", "owner", "due") if k in body}
                try:
                    self._send(200, {"item": exreg.update(item["id"], patch, actor)})
                except (KeyError, ValueError) as exc:
                    self._send(400, {"error": str(exc).strip("'\"")})
            elif url.path in ("/api/register/settings", "/api/register/run", "/api/register/test"):
                if self.headers.get("X-Requested-With") != "RHG-Purchasing":
                    self._send(403, {"error": "This request must come from Purchasing."})
                    return
                if url.path.endswith("/settings"):
                    store.save_settings({"exception_register": body}, actor)
                    self._send(200, register_status(user))
                elif url.path.endswith("/run"):
                    self._send(202, {"job": exreg.start_job(actor)})
                else:
                    to, bad = notify.parse_emails(body.get("to") or user.get("email") or "")
                    if bad or not to:
                        self._send(400, {"error": "Give the address to send the test to."
                                         if not bad else "Not an email address: " + ", ".join(bad)})
                        return
                    try:
                        self._send(200, {"sent": exreg.send_digests(to, body.get("owner") or None, actor)})
                    except ValueError as exc:
                        self._send(400, {"error": str(exc)})
            elif url.path == "/api/settings":
                self._send(200, store.save_settings(body, actor))
            elif url.path == "/api/xlsx/table":
                # a table or a pop-up as the person sees it (xlsxtable.py): nothing is read from BC here
                if self.headers.get("X-Requested-With") != "RHG-Purchasing":
                    self._send(403, {"error": "This request must come from Purchasing."})
                    return
                if not auth.can(user, "export"):
                    self._send(403, {"error": "Your role cannot export (needs purchasing.export)."})
                    return
                fname = xlsxtable.filename(body.get("name"))
                ctype = xlsxpdf.XLSX
                try:
                    data = xlsxtable.render(body.get("sheets"), body.get("notes") or [])
                    if body.get("format") == "pdf":
                        data = xlsxpdf.render(data, str(body.get("name") or "")[:150])
                        fname, ctype = xlsxpdf.pdf_name(fname), "application/pdf"
                except ValueError as exc:
                    self._send(400, {"error": str(exc)})
                    return
                self.send_response(200)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Disposition", f'attachment; filename="{fname}"')
                self.send_header("Content-Length", str(len(data)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(data)
                store.audit("export", "table · " + str(body.get("name") or "")[:120], actor, {},
                            {"rows": sum(len(x.get("rows") or []) for x in body.get("sheets") or [] if isinstance(x, dict))}, "")
            elif url.path == "/api/export/email":
                if self.headers.get("X-Requested-With") != "RHG-Purchasing":
                    self._send(403, {"error": "This request must come from Purchasing."})
                    return
                if not auth.can(user, "export"):
                    self._send(403, {"error": "Your role cannot export."})
                    return
                self._export_email(body, user, "Purchasing", lambda to, cc, subj, h, t, fname, ctype, data, reply:
                                   notify.send_mail(to, cc, subj, h, t, [(fname, "application", ctype.split("/", 1)[1], data)],
                                                    reply_to=reply))
            elif url.path == "/api/savings/send":
                if self.headers.get("X-Requested-With") != "RHG-Purchasing":
                    self._send(403, {"error": "This request must come from Purchasing."})
                    return
                company = body.get("company") or config.BC_COMPANY
                filters = {k: str(body.get(k) or "")[:120] for k in ("location", "vendor", "category", "stream", "q")}
                try:
                    r = savings_report.request(client, company, body.get("from"), body.get("to"), filters)
                except ValueError as exc:
                    self._send(400, {"error": str(exc)})
                    return
                if r.get("pending"):
                    self._send(409, {"error": "The months are still being read; send when the report is on screen."})
                    return
                only, bad = notify.parse_emails(body.get("only_to") or "")
                if bad:
                    self._send(400, {"error": "Not an email address: " + ", ".join(bad)})
                    return
                try:
                    entry = savings_report.send(r, company_currency(company), to=only or None, cc=[] if only else None,
                                                actor=actor, test=bool(only))
                    self._send(200, {"ok": True, "sent": entry})
                except Exception as exc:                        # noqa: BLE001
                    traceback.print_exc()
                    self._send(502, {"error": str(exc)[:300]})
            elif url.path == "/api/price-changes/send":
                if self.headers.get("X-Requested-With") != "RHG-Purchasing":
                    self._send(403, {"error": "This request must come from Purchasing."})
                    return
                company = body.get("company") or config.BC_COMPANY
                test_to, bad = notify.parse_emails(body.get("test_to") or "")
                if bad:
                    self._send(400, {"error": "Not an email address: " + ", ".join(bad)})
                    return
                try:
                    r = pricechg.request(client, company, body.get("from"), body.get("to"))
                except ValueError as exc:
                    self._send(400, {"error": str(exc)})
                    return
                if r.get("pending"):
                    self._send(409, {"error": "The months are still being read; send when the report is on screen."})
                    return
                only = body.get("purchaser")
                sent = pricechg.send_all(r, company_currency(company), actor=actor, test_to=test_to or None,
                                         only=None if only in (None, "", "*") else only)
                self._send(200, {"sent": sent, "runs": pricechg.recent_runs()})
            elif url.path == "/api/weekly/job":
                if self.headers.get("X-Requested-With") != "RHG-Purchasing":
                    self._send(403, {"error": "This request must come from Purchasing."})
                    return
                to, bad = notify.parse_emails(body.get("to") or "")
                if bad:
                    self._send(400, {"error": "Not an email address: " + ", ".join(bad)[:120]})
                    return
                company = body.get("company") or notifier.companies()[0]
                self._send(202, weekly.start_job(company, actor, to or None))
            elif url.path == "/api/recipients":
                if self.headers.get("X-Requested-With") != "RHG-Purchasing":
                    self._send(403, {"error": "This request must come from Purchasing."})
                    return
                self._send(200, dict(recipients.save(body, actor), companies=client.list_companies(), tower="Purchasing"))
            elif url.path == "/api/notify/smtp":
                if self.headers.get("X-Requested-With") != "RHG-Purchasing":
                    self._send(403, {"error": "This request must come from Purchasing."})
                    return
                self._send(200, {"smtp": smtp_config.save(body, actor)})
            elif url.path == "/api/notify/test":
                to, bad = notify.parse_emails(body.get("to") or "")
                if bad:
                    self._send(400, {"error": f"Not an email address: {', '.join(bad)[:120]}"})
                    return
                company = body.get("company") or notifier.companies()[0]
                self._send(202, notifier.start_test(company, only_to=to or None, actor=actor))
            else:
                self._send(404, {"error": "Not found"})
        except ValueError as exc:
            self._send(400, {"error": str(exc)})
        except Exception as exc:  # noqa: BLE001
            traceback.print_exc()
            self._send(500, {"error": f"Unexpected error: {exc}"})


def _warm(company):
    """Reads the periods people open first, so they are already in the local file."""
    today = date.today()
    first = today.replace(day=1)
    prev_end = first - timedelta(days=1)
    jobs = {
        "this month": lambda: period_rows(company, first, today, 600),
        "last month": lambda: period_rows(company, prev_end.replace(day=1), prev_end, 86400),
        "this month, vendors": lambda: period_rows(company, first, today, 600, kind="vendor"),
        "last month, vendors": lambda: period_rows(company, prev_end.replace(day=1), prev_end, 86400,
                                                   kind="vendor"),
        "item cards": lambda: client.item_catalog(company),
        "chart of accounts": lambda: client.chart_of_accounts(company),
        "stockkeeping units": lambda: client.stockkeeping_units(company),
    }
    started = time.time()
    done = in_parallel(jobs, workers=4)
    ok = [n for n, (_, err) in done.items() if not err]
    failed = {n: str(err)[:120] for n, (_, err) in done.items() if err}
    print(f"[{datetime.now():%H:%M:%S}] warm-up for {company}: {len(ok)} of {len(jobs)} sources in "
          f"{time.time() - started:.0f}s" + (f" · failed: {failed}" if failed else ""))


def _warm_loop():
    """Warms on start, then once a day at the configured time."""
    if config.WARM_ON_START:
        time.sleep(3)
        try:
            _warm(config.BC_COMPANY)
        except Exception as exc:                                 # noqa: BLE001
            print(f"warm-up failed: {exc}")
    if not config.WARM_AT:
        return
    while True:
        now = datetime.now()
        hour, _, minute = config.WARM_AT.partition(":")
        try:
            target = now.replace(hour=int(hour), minute=int(minute or 0), second=0, microsecond=0)
        except ValueError:
            return
        if target <= now:
            target += timedelta(days=1)
        time.sleep(max(60, (target - now).total_seconds()))
        try:
            _warm(config.BC_COMPANY)
        except Exception as exc:                                 # noqa: BLE001
            print(f"warm-up failed: {exc}")


def main():
    first_password = auth.bootstrap()
    if first_password:
        print("=" * 62)
        print("First run: an administrator account was created.")
        print("   username: admin")
        print(f"   password: {first_password}")
        print("Sign in with it and change the password when asked. It is shown only now.")
        print("=" * 62)
    if not config.BC_USERNAME:
        print("WARNING: BC_USERNAME is empty in .env - Business Central will probably refuse the connection.")
    server = ThreadingHTTPServer((config.APP_HOST, config.APP_PORT), Handler)
    shown_host = "127.0.0.1" if config.APP_HOST in ("0.0.0.0", "") else config.APP_HOST
    link = f"http://{shown_host}:{config.APP_PORT}"
    print(f"RHG Purchasing Control Tower running at {link}")
    print(f"Business Central: {config.BC_BASE_URL}  company: {config.BC_COMPANY}  (read-only)")
    print("Press Ctrl+C to stop.")
    try:
        localdb._connect()             # opens the local file at once: a read cut by the last stop is dropped (R05)
    except Exception as exc:           # noqa: BLE001
        print(f"local file not opened yet: {exc}")
    threading.Thread(target=_warm_loop, daemon=True).start()
    notifier.start()
    savings_report.Monthly(client, lambda: notifier.companies(), company_currency).start()
    weekly.start()
    try:
        moved = exreg.migrate_actions(store.list_actions())
        if moved:
            print(f"Exceptions register: {moved} actions of the Action center moved in.")
    except Exception:                                               # noqa: BLE001
        traceback.print_exc()
    exreg.start(register_controls)
    pricechg.Weekly(client, lambda: notifier.companies(), company_currency).start()
    smtp = notify.smtp_info()
    if smtp["transport"] == "graph":
        print("Email notices: Microsoft Graph from " + smtp["from"] if smtp["configured"]
              else "Email notices: Microsoft Graph not ready: " + (smtp["graph"].get("error") or "set the From mailbox"))
    else:
        print("Email notices: " + ("mail server " + smtp["host"] if smtp["configured"]
                                   else "mail server not configured in Settings"))
    if "--no-browser" not in sys.argv:
        threading.Timer(1.0, lambda: webbrowser.open(link)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("Stopped.")


if __name__ == "__main__":
    main()
