"""R05 (18 Dec 2026): a long period is read page by page into a staging area of the local file, published only when
its last page arrived, and the Overview is built from a stream of the file. A failed read, a page served twice or a
restart before publishing never leaves part of a period or counts an entry twice; the figures are the same as when
the rows were lists; a person limited to one location gets nothing of the others."""
import json
import os
import random
import sqlite3
import tempfile
import threading
import time
import unittest
from datetime import date, timedelta
from unittest import mock

import analytics
import bc_client
import exreg
import localdb
import rowstream
import server

LOCS = ["SALT", "LIFT", "OPA1", "CK"]


def ve_rows(a, b, seed, per_day=12):
    """Value entries: receipts at expected cost, invoices reversing it, credit memos, one document over two places."""
    r, out, d = random.Random(seed), [], a
    while d <= b:
        base = (d - date(2025, 1, 1)).days * 1000
        for i in range(per_day):
            typ = ["Purchase Receipt", "Purchase Invoice", "Purchase Invoice", "Purchase Credit Memo"][i % 4]
            doc = f"{typ[9:11].upper()}{d:%y%m%d}-{i // 3}"
            q = round(r.uniform(1, 9), 2) * (-1 if "Credit" in typ else 1)
            cost = round(q * (100 + i * 7) * (1.05 if seed else 1), 2)
            out.append({"Entry_No": base + i, "Item_No": f"I{i % 7}", "Item_Description": f"Item {i % 7}",
                        "Posting_Date": d.isoformat(), "Location_Code": LOCS[(i + d.day) % 4], "Document_No": doc,
                        "Item_Ledger_Entry_Quantity": q, "Cost_Amount_Actual": 0.0 if "Receipt" in typ else cost,
                        "Cost_Amount_Expected": cost if "Receipt" in typ else (-cost if i % 5 == 1 else 0.0),
                        "Cost_per_Unit": cost / q if q else 0, "Gen_Prod_Posting_Group": "FOOD",
                        "Document_Type": typ, "Document_Date": d.isoformat()})
        d += timedelta(days=1)
    return out


def vle_rows(ve):
    docs = {}
    for v in ve:
        if "Receipt" in v["Document_Type"]:
            continue
        docs.setdefault(v["Document_No"], [v, 0.0])[1] += v["Cost_Amount_Actual"]
    return [{"Entry_No": 900000 + i, "Vendor_No": f"V{i % 3}", "Vendor_Name": f"Vendor {i % 3}", "Posting_Date": v["Posting_Date"],
             "Document_Date": v["Posting_Date"], "Document_Type": "Invoice" if "Invoice" in v["Document_Type"] else "Credit Memo",
             "Document_No": no, "Amount_LCY": -round(amt, 2)} for i, (no, (v, amt)) in enumerate(sorted(docs.items()))]


A, B = date(2026, 1, 1), date(2026, 3, 20)          # a 79-day period (month chunks, a heavy read)
PA, PB = date(2025, 1, 1), date(2025, 3, 20)
DATA = {"value": ve_rows(PA, PB, 0) + ve_rows(A, B, 1)}
DATA["vendor"] = vle_rows(DATA["value"])


class FakeClient:
    """fetch_pages() over DATA in pages of 50, with faults on request; everything else as an unpublished service."""
    def __init__(self, page=50):
        self.page, self.calls, self.fail_after, self.repeat = page, [], None, False

    def fetch_pages(self, kind, company, a, b, after=None):
        self.calls.append((kind, a, b, after))
        rows = [x for x in DATA[kind] if a <= x["Posting_Date"] <= b and (after is None or x["Entry_No"] > after)]
        pages = [rows[i:i + self.page] for i in range(0, len(rows), self.page)] or [[]]
        for n, p in enumerate(pages):
            if self.fail_after is not None and n == self.fail_after:
                raise bc_client.BCError("timeout after 180 s")
            yield [dict(x, **{"@odata.etag": "W/x"}) for x in p]
            if self.repeat and n == 1:
                yield [dict(x) for x in p]                          # the same page served again

    def __getattr__(self, name):                                  # orders, prices, catalog…: not published
        def no(*a, **k):
            raise bc_client.BCError(f"{name} not published")
        return no


class TempDB(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        for p in (mock.patch.object(localdb, "DB_PATH", type(localdb.DB_PATH)(os.path.join(self.tmp, "cache.db"))),
                  mock.patch.object(localdb, "_conn", None)):
            p.start()
            self.addCleanup(p.stop)

    def count(self, kind="value"):
        return localdb._connect().execute("SELECT COUNT(*) FROM entries WHERE kind=?", (kind,)).fetchone()[0]


class Staging(TempDB):
    def test_a_read_is_published_whole_and_only_then(self):
        cl = FakeClient()
        c = bc_client.PeriodCache(cl)
        c.ensure("SALT", "2026-01-01", "2026-01-31", 60)
        n = sum(1 for x in DATA["value"] if "2026-01-01" <= x["Posting_Date"] <= "2026-01-31")
        self.assertEqual(self.count(), n)
        self.assertEqual(localdb.period_loaded("value", "SALT", "2026-01-01", "2026-01-31")["rows"], n)
        self.assertEqual(localdb._connect().execute("SELECT COUNT(*) FROM stage").fetchone()[0], 0)

    def test_a_failed_read_leaves_the_last_complete_result(self):
        cl = FakeClient()
        c = bc_client.PeriodCache(cl)
        c.ensure("SALT", "2026-01-01", "2026-01-31", 60)
        before, marker = self.count(), localdb.period_loaded("value", "SALT", "2026-01-01", "2026-01-31")
        cl.fail_after = 2                                         # a longer period fails on its third page
        with self.assertRaises(bc_client.BCError):
            c.ensure("SALT", "2026-01-01", "2026-03-20", 60)
        self.assertEqual(self.count(), before)
        self.assertIsNone(localdb.period_loaded("value", "SALT", "2026-01-01", "2026-03-20"))
        self.assertEqual(localdb.period_loaded("value", "SALT", "2026-01-01", "2026-01-31"), marker)
        self.assertEqual(localdb._connect().execute("SELECT COUNT(*) FROM stage").fetchone()[0], 0)

    def test_a_page_served_twice_counts_once(self):
        cl = FakeClient()
        cl.repeat = True
        bc_client.PeriodCache(cl).ensure("SALT", "2026-01-01", "2026-03-20", 60)
        n = sum(1 for x in DATA["value"] if "2026-01-01" <= x["Posting_Date"] <= "2026-03-20")
        self.assertEqual(self.count(), n)
        total = localdb.aggregate("value", "SALT", "2026-01-01", "2026-03-20",
                                  "SUM(json_extract(payload, '$.Cost_Amount_Actual'))")[0][0]
        self.assertAlmostEqual(total, sum(x["Cost_Amount_Actual"] for x in DATA["value"] if "2026-01-01" <= x["Posting_Date"] <= "2026-03-20"), 2)

    def test_a_restart_before_publishing_publishes_nothing(self):
        localdb.stage("job1", "value", "SALT", DATA["value"][:30])
        localdb._conn.close()
        localdb._conn = None                                      # the process starts again
        self.assertEqual(localdb._connect().execute("SELECT COUNT(*) FROM stage").fetchone()[0], 0)
        self.assertEqual(self.count(), 0)
        self.assertIsNone(localdb.covered("value", "SALT", "2025-01-01", "2025-01-31"))

    def test_top_up_reads_only_newer_entries(self):
        cl = FakeClient()
        c = bc_client.PeriodCache(cl)
        c.ensure("SALT", "2026-03-01", "2026-03-20", 60)
        c.store.clear()                                           # older than max_age
        c.ensure("SALT", "2026-03-01", "2026-03-20", 60)
        self.assertEqual(cl.calls[-1][3], max(x["Entry_No"] for x in DATA["value"] if "2026-03-01" <= x["Posting_Date"] <= "2026-03-20"))

    def test_the_stream_is_the_list(self):
        bc_client.PeriodCache(FakeClient()).ensure("SALT", "2026-01-01", "2026-01-31", 60)
        R = rowstream.Rows("value", "SALT", [("2026-01-01", "2026-01-31")])
        want = [x for x in DATA["value"] if "2026-01-01" <= x["Posting_Date"] <= "2026-01-31"]
        self.assertEqual(list(R), want)
        self.assertEqual(len(R), len(want))
        lift = R.where(locations={"lift"})
        self.assertEqual(list(lift), [x for x in want if x["Location_Code"] == "LIFT"])
        self.assertEqual(lift.entry_range(), (min(x["Entry_No"] for x in want if x["Location_Code"] == "LIFT"),
                                              max(x["Entry_No"] for x in want if x["Location_Code"] == "LIFT")))
        with mock.patch.object(localdb, "stream", wraps=localdb.stream) as s:
            list(localdb.stream("value", "SALT", "2026-01-01", "2026-01-31", batch=40))
        self.assertTrue(s.called)


class PagesRetry(unittest.TestCase):
    def test_a_failed_page_is_asked_again(self):
        c = bc_client.BCClient.__new__(bc_client.BCClient)
        ok = mock.Mock(status_code=200, json=lambda: {"value": [{"Entry_No": 1}], "@odata.nextLink": "http://x/next"})
        last = mock.Mock(status_code=200, json=lambda: {"value": [{"Entry_No": 2}]})
        err = mock.Mock(status_code=503, text="busy")
        c.session = mock.Mock(get=mock.Mock(side_effect=[ok, err, last]))
        with mock.patch.object(bc_client.time, "sleep"):
            self.assertEqual(list(c.pages("http://x/first")), [[{"Entry_No": 1}], [{"Entry_No": 2}]])
        self.assertEqual(c.session.get.call_args_list[1][0][0], "http://x/next")
        self.assertEqual(c.session.get.call_args_list[2][0][0], "http://x/next")       # the same page again


def strip(d):
    """The figures, without the times of the read (the supplier matrix opened: it is held packed)."""
    if isinstance(d.get("_supplier_matrix"), server.Packed):
        d = dict(d, _supplier_matrix=d["_supplier_matrix"].open())
    d = json.loads(json.dumps(d, default=str))
    m = d.get("meta") or {}
    for k in ("checked_at", "query_ms", "new_since_last", "served_from", "build_s"):
        m.pop(k, None)
    (d.get("brief") or {}).pop("generated_at", None)          # the time of the read, said in words
    return d


def rounded(x):
    """Sums made in another order differ in the last binary digit (1e-12): compared to the cent's millionth."""
    if isinstance(x, float):
        return round(x, 6)
    if isinstance(x, dict):
        return {k: rounded(v) for k, v in x.items()}
    if isinstance(x, list):
        return [rounded(v) for v in x]
    return x


class SameFigures(TempDB):
    """The Overview built from streams of the file equals the one built from lists of the same rows."""
    def build(self, location, streams):
        cl = FakeClient()
        cache = bc_client.PeriodCache(cl)

        def as_lists(company, a, b, max_age, kind="value", locations=None):
            rows = rowstream.ListRows(x for x in DATA[kind] if a.isoformat() <= x["Posting_Date"] <= b.isoformat())
            return {"rows": rows if locations is None else rows.where(locations=locations), "checked_at": 1.0,
                    "new_since_last": 0}
        with mock.patch.object(server, "client", cl), mock.patch.object(server, "cache", cache), \
                mock.patch.object(exreg, "query", lambda *a, **k: {"items": []}), \
                mock.patch.object(server, "_period", lambda w, m="week": (A, B, PA, PB, False, "2026 to date")), \
                mock.patch.object(server, "period_stream", server.period_stream if streams else as_lists):
            return strip(server._dashboard_build("SALT", "2026-01-01", location, "ytd+ly", remember=False))

    def test_whole_company(self):
        self.assertEqual(self.build("", True), self.build("", False))

    def test_one_location_chosen(self):
        self.assertEqual(self.build("LIFT", True), self.build("LIFT", False))

    def test_a_person_limited_to_one_location(self):
        new = self.build(frozenset({"LIFT"}), True)
        self.assertEqual(new, self.build(frozenset({"LIFT"}), False))
        self.assertEqual(set(new["by_location"]), {"LIFT"})
        self.assertNotIn("SALT", json.dumps(new["movers"]))
        # worked out here from the entries themselves: LIFT's lines, and of the supplier invoices only those whose
        # item lines are all at LIFT; an invoice shared with another location is left out of them and counted
        cur = [x for x in DATA["value"] if A.isoformat() <= x["Posting_Date"] <= B.isoformat()]
        inside = {x["Document_No"] for x in cur if x["Location_Code"] == "LIFT"}
        outside = {x["Document_No"] for x in cur if x["Location_Code"] != "LIFT"}
        inv = [v for v in DATA["vendor"] if A.isoformat() <= v["Posting_Date"] <= B.isoformat() and v["Document_Type"] == "Invoice"]
        pure = [v for v in inv if v["Document_No"] in inside - outside]
        split = [v for v in inv if v["Document_No"] in inside & outside]
        self.assertTrue(split)                                     # the fixture has invoices over several locations
        k = new["invoices"]["kpis"]
        self.assertEqual((k["invoices"], k["split_left_out"]), (len(pure), len(split)))
        self.assertAlmostEqual(k["value"], sum(-v["Amount_LCY"] for v in pure), 2)
        lift = [x for x in cur if x["Location_Code"] == "LIFT"]
        self.assertAlmostEqual(new["kpis"]["total_cur"], sum(x["Cost_Amount_Actual"] + x["Cost_Amount_Expected"] for x in lift), 2)
        self.assertEqual(new["kpis"]["lines"], len(lift))


def old_by_location(cur_rows, prior_rows):
    """analytics.by_location before R05 (lists grouped by location), to compare with."""
    from collections import defaultdict
    cur_by, prev_by = defaultdict(list), defaultdict(list)
    for r in cur_rows:
        cur_by[r.get("Location_Code") or "?"].append(r)
    for r in prior_rows:
        prev_by[r.get("Location_Code") or "?"].append(r)
    out = {}
    for loc in set(cur_by) | set(prev_by):
        c, p = cur_by.get(loc, []), prev_by.get(loc, [])
        ci, pi = analytics._by_item(c), analytics._by_item(p)
        tc, tp = sum(i["cost"] for i in ci.values()), sum(i["cost"] for i in pi.values())
        up, down = [], []
        for no, x in ci.items():
            y = pi.get(no)
            if not y or not x["avg"] or not y["avg"] or y["avg"] <= 0 or x["cost"] < analytics.config.MIN_SPEND_FOR_MOVER:
                continue
            pct = (x["avg"] - y["avg"]) / y["avg"] * 100
            if abs(pct) < analytics.config.MIN_PCT_FOR_MOVER:
                continue
            impact = (x["avg"] - y["avg"]) * x["qty"]
            (up if pct > 0 else down).append((impact, x["desc"] or no, pct))
        un = analytics.uninvoiced_in_period(c)
        top = sorted(ci.items(), key=lambda kv: kv[1]["cost"], reverse=True)[:3]
        out[loc] = {"cur": tc, "prev": tp, "pct": ((tc - tp) / tp * 100) if tp else None,
                    "lines": len(c), "documents": len({r.get("Document_No") for r in c}), "items": len(ci),
                    "price_up": [len(up), sum(m[0] for m in up)], "price_down": [len(down), -sum(m[0] for m in down)],
                    "top_up": [[m[1], m[2], m[0]] for m in sorted(up, key=lambda m: -m[0])[:3]],
                    "uninvoiced": un["value"], "open_receipts": un["open_receipts"],
                    "credits": sum(analytics._cost(r) for r in c if analytics._cost(r) < 0),
                    "top_items": [[v["desc"] or no, v["cost"]] for no, v in top],
                    "daily": dict(sorted(analytics._sum(c, lambda r: r.get("Posting_Date")).items()))}
    return out


class ByLocation(unittest.TestCase):
    def test_one_pass_equals_the_lists(self):
        cur = [x for x in DATA["value"] if x["Posting_Date"] >= "2026"]
        prev = [x for x in DATA["value"] if x["Posting_Date"] < "2026"]
        self.assertEqual(rounded(json.loads(json.dumps(analytics.by_location(cur, prev)))),
                         rounded(json.loads(json.dumps(old_by_location(cur, prev)))))


class FailedTopUp(TempDB):
    def test_a_top_up_that_fails_keeps_the_last_read(self):
        cl = FakeClient()
        c = bc_client.PeriodCache(cl)
        c.ensure("SALT", "2026-01-01", "2026-03-20", 60)
        n, calls = self.count(), len(cl.calls)
        c.store.clear()
        cl.fail_after = 0
        with self.assertRaises(bc_client.BCError):
            c.ensure("SALT", "2026-01-01", "2026-03-20", 60)
        self.assertEqual(len(cl.calls), calls + 1)                # a timeout is not read again whole
        self.assertEqual(self.count(), n)


class OneHeavyBuildAtATime(unittest.TestCase):
    """Two screens ask for long periods at once: the same one follows the build already running, another waits
    (pending, never an error page) and is built after it; the slot is given back when a build fails."""
    LONG = (date(2026, 1, 1), date(2026, 12, 17), date(2025, 1, 1), date(2025, 12, 17), True, "ytd")

    def setUp(self):
        self.builds, self.inside, self.most = [], [0], [0]
        self.fail = set()
        self.gate = threading.Event()
        self.addCleanup(self.gate.set)

        def build(company, week, location, mode="week", remember=True):
            self.builds.append((company, location))
            self.inside[0] += 1
            self.most[0] = max(self.most[0], self.inside[0])
            self.gate.wait(10)                                    # held until the test lets it go
            self.inside[0] -= 1
            if location in self.fail:
                raise bc_client.BCError("timeout after 180 s")
            return {"meta": {"company": company, "location": location}}
        self.sig = [("ledger", 1)]
        for p in (mock.patch.object(server, "_dashboard_build", build),
                  mock.patch.object(server, "_period", lambda w, m="week": self.LONG),
                  mock.patch.object(server, "_ledger_signature", lambda c, w, m: self.sig[0]),
                  mock.patch.object(server, "_file_signature", lambda *a: self.sig[0]),
                  mock.patch.object(server, "_dash_cache", {}), mock.patch.object(server, "_dash_failed", {}),
                  mock.patch.object(server, "_dash_building", set()), mock.patch.object(server, "_dash_sig", {})):
            p.start()
            self.addCleanup(p.stop)
        server.HEAVY.update(running=0, max_running=0, started=0, recent=[])

    def wait_idle(self):
        for _ in range(200):
            if not server._dash_building:
                return
            time.sleep(0.05)

    def held_and_old(self, location=""):
        """Figures built once and held, then older than the 30 s refresh: the next request refreshes them."""
        self.gate.set()
        self.assertEqual(server.dashboard("SALT", "2026-01-01", location, "ytd+ly", wait=5)["meta"]["location"], location)
        self.wait_idle()
        key = ("SALT", "2026-01-01", location, "ytd+ly")
        t, payload = server._dash_cache[key]
        server._dash_cache[key] = (t - 60, payload)
        return key, len(self.builds)

    def test_polling_with_nothing_new_builds_nothing(self):
        key, n = self.held_and_old()
        before = server.UNCHANGED[0]
        for _ in range(3):                                         # three polls of an open screen, 30 s apart
            out = server.dashboard("SALT", "2026-01-01", "", "ytd+ly", wait=0.1)
            self.assertFalse(out.get("pending"))                   # the held figures, at once
            self.wait_idle()
            t, payload = server._dash_cache[key]
            server._dash_cache[key] = (t - 60, payload)
        self.assertEqual(len(self.builds), n)                      # no build
        self.assertEqual(server.UNCHANGED[0] - before, 3)
        self.assertEqual(server.HEAVY["started"], 1)               # the heavy slot was never taken again

    def test_new_entries_build_again(self):
        key, n = self.held_and_old()
        self.sig[0] = ("ledger", 2)                                # an entry was posted since
        server.dashboard("SALT", "2026-01-01", "", "ytd+ly", wait=0.1)
        self.wait_idle()
        self.assertEqual(len(self.builds), n + 1)

    def test_old_orders_build_again_after_the_longest_wait(self):
        key, n = self.held_and_old()
        with mock.patch.object(server.config, "HEAVY_REBUILD_SECONDS", 0):
            server.dashboard("SALT", "2026-01-01", "", "ytd+ly", wait=0.1)
            self.wait_idle()
        self.assertEqual(len(self.builds), n + 1)

    def test_the_wait_says_what_the_build_does(self):
        first = server.dashboard("SALT", "2026-01-01", "", "ytd+ly", wait=0.1)
        other = server.dashboard("SALT", "2026-01-01", "LIFT", "ytd+ly", wait=0.1)
        self.assertEqual((first["stage"], other["stage"]), ("reading", "queued"))
        self.assertGreaterEqual(first["stage_seconds"], 0)
        self.assertIn("Reading Business Central", first["note"])
        self.assertIn("follows it", other["note"])
        self.gate.set()
        self.wait_idle()                                           # no build left running into the next test

    def test_same_follows_other_waits(self):
        first = server.dashboard("SALT", "2026-01-01", "", "ytd+ly", wait=0.1)
        again = server.dashboard("SALT", "2026-01-01", "", "ytd+ly", wait=0.1)
        other = server.dashboard("SALT", "2026-01-01", "LIFT", "ytd+ly", wait=0.1)
        self.assertTrue(first["pending"] and again["pending"] and other["pending"])
        self.assertTrue(other.get("waiting"))                     # it waits for the other read, said so
        self.assertEqual(self.builds, [("SALT", "")])               # nothing else started meanwhile
        self.gate.set()
        self.assertEqual(server.dashboard("SALT", "2026-01-01", "", "ytd+ly", wait=5)["meta"]["location"], "")
        self.assertEqual(server.dashboard("SALT", "2026-01-01", "LIFT", "ytd+ly", wait=5)["meta"]["location"], "LIFT")
        self.wait_idle()
        self.assertEqual(sorted(self.builds), [("SALT", ""), ("SALT", "LIFT")])   # one build each, one after the other
        self.assertEqual((self.most[0], server.HEAVY["max_running"], server.HEAVY["running"]), (1, 1, 0))
        done = [b for b in server.HEAVY["recent"] if b["tag"] and b["tag"][0] == "SALT"][-2:]
        self.assertLessEqual(done[0]["end"], done[1]["start"])     # the second began after the first ended

    def test_the_slot_is_given_back_after_a_failure(self):
        self.fail.add("CK")
        self.gate.set()
        server.dashboard("SALT", "2026-01-01", "CK", "ytd+ly", wait=0.1)
        self.wait_idle()
        self.assertTrue(server._heavy_lock.acquire(timeout=1))
        server._heavy_lock.release()
        self.assertEqual(server.dashboard("SALT", "2026-01-01", "LIFT", "ytd+ly", wait=5)["meta"]["location"], "LIFT")

    def test_too_many_waiting_is_pending_not_an_error(self):
        self.gate.set()
        with mock.patch.object(server, "_heavy_waiting", [server.MAX_HEAVY_WAITING]):
            out = server.dashboard("SALT", "2026-01-01", "OPA1", "ytd+ly", wait=1.5)
        self.assertTrue(out["pending"] and out.get("waiting"))


class RefreshOnlyWhenNew(TempDB):
    """The real build over the local file: once a long period is built, an open screen's refreshes find nothing new
    and build nothing; an entry posted since builds it again (R05, 18 Dec 2026)."""
    def test_first_read_then_quiet_polling(self):
        cl = FakeClient()
        for p in (mock.patch.object(server, "client", cl), mock.patch.object(server, "cache", bc_client.PeriodCache(cl)),
                  mock.patch.object(exreg, "query", lambda *a, **k: {"items": []}),
                  mock.patch.object(server, "_period", lambda w, m="week": (A, B, PA, PB, False, "2026 to date")),
                  mock.patch.object(server, "_dash_cache", {}), mock.patch.object(server, "_dash_failed", {}),
                  mock.patch.object(server, "_dash_building", set()), mock.patch.object(server, "_dash_sig", {})):
            p.start()
            self.addCleanup(p.stop)
        key = ("SALT", "2026-01-01", "", "ytd")
        first = server.dashboard(*key, wait=None)                  # read page by page, then built
        started, unchanged = server.HEAVY["started"], server.UNCHANGED[0]

        def poll():
            t, payload = server._dash_cache[key]
            server._dash_cache[key] = (t - 60, payload)            # 60 s later
            out = server.dashboard(*key, wait=0.1)
            for _ in range(200):
                if not server._dash_building:
                    break
                time.sleep(0.05)
            return out
        for _ in range(3):
            self.assertEqual(poll()["kpis"]["lines"], first["kpis"]["lines"])
        self.assertEqual((server.HEAVY["started"] - started, server.UNCHANGED[0] - unchanged), (0, 3))
        new = dict(DATA["value"][-1], Entry_No=DATA["value"][-1]["Entry_No"] + 1)
        with mock.patch.dict(DATA, value=DATA["value"] + [new]):
            localdb.forget()                                       # the period is read again whole, with it
            server.cache.store.clear()
            poll()
        self.assertEqual(server.HEAVY["started"] - started, 1)
        self.assertEqual(server._dash_cache[key][1]["kpis"]["lines"], first["kpis"]["lines"] + 1)


if __name__ == "__main__":
    unittest.main()


class StreamsWithoutCopies(unittest.TestCase):
    """Purchase streams of a year (R05, 18 Dec 2026): the item rows are made again at each pass, not held, and the
    postings read are let go as they are classified; the answer is the same."""
    def test_item_rows_and_postings(self):
        import classify
        ve = [x for x in DATA["value"] if x["Posting_Date"] >= "2026"]
        cat = {"I1": {"g3": "FOOD", "code": "F"}, "I2": {"g3": "BEV"}}
        s1, rows, u1, f1 = classify.item_types(ve, cat, classify.parse_maps({}))
        self.assertFalse(isinstance(rows, list))
        self.assertEqual(len(list(rows)), len(ve))
        self.assertEqual(rows.first(3)[0]["item"], ve[0]["Item_No"])
        self.assertNotIn("_value", rows.first(1)[0])
        accounts = {"6011": {"Account_Category": "Expense", "Name": "Food"}, "615": {"Account_Category": "Expense", "Name": "Repairs"},
                    "2181": {"Account_Category": "Assets", "Name": "Kitchen"}}
        gl = [{"G_L_Account_No": a, "Amount": amt, "Document_No": f"D{i}", "Posting_Date": "2026-03-01", "Source_Code": "PURCHASES"}
              for i, (a, amt) in enumerate([("615", 100.0), ("2181", 50.0), ("6011", 70.0), ("615", -5.0)] * 50)]
        rules = {"capex_accounts": ["2181"], "goods_prefixes": "601"}
        kept = classify.gl_types(list(gl), accounts, {}, rules)
        work = list(gl)
        gone = classify.gl_types(work, accounts, {}, rules, consume=True)
        self.assertEqual(work, [])
        self.assertEqual(json.dumps(kept, default=str, sort_keys=True), json.dumps(gone, default=str, sort_keys=True))
