"""R05 benchmark: the Purchasing tower (server.py, unchanged entry point) in a memory cgroup with the container's
limits (deploy/docker-compose.yml: mem_limit 300m, memswap_limit 800m), against mockbc.py; cgroup v1 counters.

  python3 run.py <app dir> <label> [scenario ...]        (as root: it makes the cgroup; mockbc.py on 9100 first)
  R05_LIMIT_MB=3000 python3 run.py <old app dir> base-ref cold other scope    the old code's own peak (reference)
scenarios: cold, same, other, warm, fault, hold, suppliers, streams, poll, midfail, restart, scope (default: all, in that order, one server, restarted on a crash like
Docker's restart: unless-stopped). Writes <label>.json and <label>-bodies.json into $R05_OUT (/tmp/r05-bench).
"""
import json
import os
import shutil
import signal
import subprocess
import sys
import threading
import time

import requests

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))     # mockbc, for the oracle

HERE = os.environ.get("R05_OUT") or "/tmp/r05-bench"          # results and the copies of the app: never in the repo
os.makedirs(HERE, exist_ok=True)
CG = "/sys/fs/cgroup/memory/rhgtest"
BC = "http://127.0.0.1:9100"
PORT = 8799
LIMIT = int(os.environ.get("R05_LIMIT_MB", "300")) * 2**20      # the container's mem_limit; raised only to measure
MEMSW = max(800 * 2**20, LIMIT)                                  # the old code's own peak (reference run)


def cg(name, value=None):
    p = os.path.join(CG, name)
    if value is None:
        return open(p).read()
    with open(p, "w") as f:
        f.write(str(value))


def setup_cgroup():
    os.makedirs(CG, exist_ok=True)
    for pid in open(os.path.join(CG, "cgroup.procs")).read().split():
        try:
            os.kill(int(pid), signal.SIGKILL)
        except OSError:
            pass
    time.sleep(.3)
    for name, value in (("memory.memsw.limit_in_bytes", MEMSW), ("memory.limit_in_bytes", LIMIT),
                        ("memory.memsw.limit_in_bytes", MEMSW)):      # memsw >= limit at every step
        try:
            cg(name, value)
        except OSError:
            pass
    assert int(cg("memory.limit_in_bytes")) == LIMIT, cg("memory.limit_in_bytes")
    for k in ("memory.max_usage_in_bytes", "memory.memsw.max_usage_in_bytes", "memory.failcnt", "memory.memsw.failcnt"):
        try:
            cg(k, 0)
        except OSError:
            pass
    cg("memory.force_empty", 0) if False else None


def oom_kills():
    for line in cg("memory.oom_control").splitlines():
        if line.startswith("oom_kill "):
            return int(line.split()[1])
    return 0


class Tower:
    def __init__(self, app, run_dir):
        self.app, self.dir, self.proc, self.restarts, self.log = app, run_dir, None, 0, open(os.path.join(run_dir, "server.log"), "ab")
        self.lock = threading.Lock()            # a stop/start of ours is not a crash for the watcher

    def start(self):
        env = dict(os.environ, BC_BASE_URL=f"{BC}/ODataV4", BC_USERNAME="r05", BC_PASSWORD="x", IDENTITY_URL=BC,
                   APP_PORT=str(PORT), APP_HOST="127.0.0.1", BC_COMPANY="SALT", SERVICE_TOKEN="t", RHG_APP="purchasing",
                   COOKIE_NAME="rhg_session", MALLOC_ARENA_MAX="2", MALLOC_TRIM_THRESHOLD_="65536", PYTHONUNBUFFERED="1",
                   WARM_AT="03:00")
        self.proc = subprocess.Popen(["sh", "-c", f"echo $$ > {CG}/cgroup.procs; exec python3 server.py --no-browser"],
                                     cwd=self.dir, env=env, stdout=self.log, stderr=self.log)
        for _ in range(100):
            try:
                requests.get(f"http://127.0.0.1:{PORT}/api/health", timeout=1)
                return
            except requests.RequestException:
                time.sleep(.2)

    def alive(self):
        return self.proc and self.proc.poll() is None

    def watch(self, stop):
        """Docker's restart: unless-stopped."""
        while not stop.is_set():
            with self.lock:
                if self.proc and self.proc.poll() is not None:
                    self.restarts += 1
                    self.start()
            time.sleep(.5)

    def stop(self):
        if self.proc:
            self.proc.kill()
            self.proc.wait()


S = requests.Session()
S.cookies.set("rhg_session", "full")


CODES = {}


def ask(path, token="full", until=900):
    """A screen asking until its figures are there (202 pending → asks again every 3 s, as the page does)."""
    t0, codes, polls, trace = time.time(), [], 0, []
    s = requests.Session()
    s.cookies.set("rhg_session", token)
    while time.time() - t0 < until:
        try:
            r = s.get(f"http://127.0.0.1:{PORT}{path}", timeout=330)
            codes.append(r.status_code)
            CODES[r.status_code] = CODES.get(r.status_code, 0) + 1
            j = r.json() if r.headers.get("Content-Type", "").startswith("application/json") else {}
            m = (j or {}).get("meta") or {}
            trace.append({"t": round(time.time() - t0, 1), "code": r.status_code, "pending": bool(j.get("pending")),
                          "waiting": bool(j.get("waiting")), "period": j.get("period") or m.get("current"),
                          "serving": m.get("serving")})
            if r.status_code == 200 and (r.json() or {}).get("pending"):
                polls += 1
                time.sleep(3)
                continue
            if r.status_code == 200:
                return {"ok": True, "s": round(time.time() - t0, 1), "codes": sorted(set(codes)), "polls": polls, "trace": trace, "body": r.json()}
            if r.status_code not in (202,):
                return {"ok": False, "s": round(time.time() - t0, 1), "codes": codes[-5:], "error": r.text[:300]}
        except requests.RequestException as exc:
            codes.append("conn:" + type(exc).__name__)
            CODES["conn"] = CODES.get("conn", 0) + 1
        polls += 1
        time.sleep(3)
    return {"ok": False, "s": round(time.time() - t0, 1), "codes": codes[-5:], "error": "timeout"}


def oracle(cur, prior, loc):
    """A one-location user's figures worked out from the stand-in's entries themselves (not by the tower): the
    location's value entries, and of the supplier invoices only those whose item lines are all at it (an invoice
    shared with another location is left out and counted)."""
    import mockbc
    from datetime import date, timedelta
    mockbc.ARGS = type("A", (), {"per_day": 500})

    def days(a, b):
        d, b = date.fromisoformat(a), min(date.fromisoformat(b), date.today())
        while d <= b:
            yield d
            d += timedelta(days=1)
    tot, lines, docs, inside, outside, prev = 0.0, 0, set(), set(), set(), 0.0
    for d in days(*cur):
        for x in mockbc.day_rows(d, 500):
            if (x["Location_Code"] or "").upper() == loc:
                tot += x["Cost_Amount_Actual"] + x["Cost_Amount_Expected"]
                lines += 1
                docs.add(x["Document_No"])
                inside.add(x["Document_No"])
            else:
                outside.add(x["Document_No"])
    for d in days(*prior):
        prev += sum(x["Cost_Amount_Actual"] + x["Cost_Amount_Expected"] for x in mockbc.day_rows(d, 500)
                    if (x["Location_Code"] or "").upper() == loc)
    inv = [v for d in days(*cur) for v in mockbc.vendor_rows(d, 500) if v["Document_Type"] == "Invoice"]
    pure = [v for v in inv if v["Document_No"] in inside - outside]
    return {"total_cur": round(tot, 2), "total_prev": round(prev, 2), "lines": lines, "documents": len(docs),
            "invoices": len(pure), "invoice_value": round(sum(-v["Amount_LCY"] for v in pure), 2),
            "split_left_out": sum(1 for v in inv if v["Document_No"] in inside & outside)}


def bc_stats(reset=False):
    if reset:
        requests.get(f"{BC}/__reset")
    return requests.get(f"{BC}/__stats").json()


def health():
    try:
        return requests.get(f"http://127.0.0.1:{PORT}/api/health", cookies={"rhg_session": "full"}, timeout=10).json()
    except requests.RequestException:
        return {}


def summary(body):
    k, m, bl = body.get("kpis") or {}, body.get("meta") or {}, body.get("by_location") or {}
    return {"total_cur": round(k.get("total_cur") or 0, 2), "total_prev": round(k.get("total_prev") or 0, 2),
            "documents": k.get("documents"), "lines": k.get("lines"), "items": k.get("items"), "current": m.get("current"),
            "prior": m.get("prior"), "partial": m.get("partial"), "location": m.get("location"), "scope": m.get("scope"),
            "locations": len(bl), "movers": len(body.get("movers") or [])}


YTD = "/api/dashboard?company=SALT&week=2026-01-01&mode=ytd&compare=last_year"
OTHER = "/api/dashboard?company=SALT&week=2026-01-01..2026-11-30&mode=range&compare=last_year"


def main():
    app, label = sys.argv[1], sys.argv[2]
    scen = sys.argv[3:] or ["cold", "same", "other", "warm", "fault", "hold", "suppliers", "streams", "poll", "midfail",
                            "restart", "scope"]
    run_dir = os.path.join(HERE, "run-" + label)
    shutil.rmtree(run_dir, ignore_errors=True)
    shutil.copytree(app, run_dir, ignore=shutil.ignore_patterns("data", "__pycache__", "tests", ".env"))
    os.makedirs(os.path.join(run_dir, "data"))
    setup_cgroup()
    tw = Tower(app, run_dir)
    tw.start()
    stop = threading.Thread
    ev = threading.Event()
    threading.Thread(target=tw.watch, args=(ev,), daemon=True).start()
    MB = lambda b: round(b / 2**20, 1)
    oom_before = {"oom_kill": oom_kills(), "failcnt": int(cg("memory.failcnt")), "memsw_failcnt": int(cg("memory.memsw.failcnt"))}
    oom0 = oom_before["oom_kill"]
    run = {"usage": 0, "rss": 0, "ws": 0, "swap": 0}
    peak = dict(run)                                  # since the start of the scenario (reset by begin())
    at_peak = {}

    def stat():
        st = dict(l.split() for l in cg("memory.stat").splitlines())
        return {k: int(st.get("total_" + k, st.get(k, 0))) for k in
                ("rss", "cache", "mapped_file", "dirty", "writeback", "active_file", "inactive_file", "swap", "unevictable")}

    def sampler():
        while not ev.is_set():
            try:
                u = int(cg("memory.usage_in_bytes"))
                st = stat()
                ws = u - st["inactive_file"]             # the working set: what docker stats / the kubelet count
                for d in (peak, run):
                    d["usage"], d["rss"] = max(d["usage"], u), max(d["rss"], st["rss"])
                    d["swap"] = max(d["swap"], st["swap"])
                    if ws > d["ws"]:
                        d["ws"] = ws
                        if d is peak:
                            at_peak.clear()
                            at_peak.update({k: MB(v) for k, v in st.items()}, usage=MB(u), working_set=MB(ws))
            except OSError:
                pass
            time.sleep(.1)

    def begin():
        """A scenario's own peaks: the cgroup's maximum and the sampled ones start again."""
        for k in ("memory.max_usage_in_bytes", "memory.memsw.max_usage_in_bytes", "memory.kmem.max_usage_in_bytes"):
            try:
                cg(k, 0)
            except OSError:
                pass
        for k in peak:
            peak[k] = 0
        at_peak.clear()
    threading.Thread(target=sampler, daemon=True).start()
    out = {"label": label, "limit_mb": LIMIT >> 20, "memsw_mb": MEMSW >> 20, "scenarios": {}}

    def mark(name, res, t0, bc0):
        st = bc_stats()
        out["scenarios"][name] = dict(res, wall_s=round(time.time() - t0, 1), bc_pages=st["pages"] - bc0["pages"],
                                      bc_rows={k: v - bc0["rows"].get(k, 0) for k, v in st["rows"].items()},
                                      bc_requests={k: v - bc0["requests"].get(k, 0) for k, v in st["requests"].items()},
                                      memory={"cgroup_peak_mb": MB(int(cg("memory.max_usage_in_bytes"))),
                                              "cgroup_memsw_peak_mb": MB(int(cg("memory.memsw.max_usage_in_bytes"))),
                                              "kmem_peak_mb": MB(int(cg("memory.kmem.max_usage_in_bytes"))),
                                              "working_set_peak_mb": MB(peak["ws"]), "rss_peak_mb": MB(peak["rss"]),
                                              "swap_peak_mb": MB(peak["swap"]), "at_working_set_peak": dict(at_peak)},
                                      failcnt=int(cg("memory.failcnt")), oom_kills=oom_kills() - oom0, restarts=tw.restarts,
                                      heavy=health().get("heavy"))
        print(name, json.dumps({k: v for k, v in out["scenarios"][name].items() if k not in ("body", "bodies")})[:900], flush=True)

    bodies = {}

    def fresh():
        """A new container with an empty local file (the second request arrives during a cold read)."""
        with tw.lock:
            tw.stop(); time.sleep(1)
            shutil.rmtree(os.path.join(run_dir, "data")); os.makedirs(os.path.join(run_dir, "data"))
            tw.start()
    if "cold" in scen:
        bc0, t0 = bc_stats(True), time.time(); begin()
        r = ask(YTD)
        bodies["cold"] = r.pop("body", None)
        r["summary"] = summary(bodies["cold"]) if bodies["cold"] else None
        mark("cold", r, t0, bc0)
    if "same" in scen or "other" in scen:
        # a fresh server: the second request arrives while the first is reading (cold)
        fresh()
        for name, second in (("same", YTD), ("other", OTHER)):
            if name not in scen:
                continue
            if name == "other":
                fresh()
            bc0, t0 = bc_stats(True), time.time(); begin()
            res = {}
            th = threading.Thread(target=lambda: res.__setitem__("first", ask(YTD)))
            th.start(); time.sleep(4)
            res["second"] = ask(second)
            th.join()
            bodies[name + ":first"], bodies[name + ":second"] = res["first"].get("body"), res["second"].get("body")
            r = {"first": {k: v for k, v in res["first"].items() if k != "body"}, "second": {k: v for k, v in res["second"].items() if k != "body"},
                 "first_summary": summary(res["first"]["body"]) if res["first"].get("body") else None,
                 "second_summary": summary(res["second"]["body"]) if res["second"].get("body") else None}
            # the builds of this server (/api/health heavy.recent): which ran, from when to when
            builds = [b for b in (health().get("heavy") or {}).get("recent") or [] if b["start"] >= t0 - 1]
            r["builds"] = [{"tag": b["tag"], "ok": b["ok"], "from_s": round(b["start"] - t0, 1), "to_s": round(b["end"] - t0, 1)}
                           for b in builds]
            r["builds_overlap"] = any(a["end"] > b["start"] for a, b in zip(builds, builds[1:]))
            r["second_answers"] = res["second"].get("trace")
            r["second_pending_for_own_period"] = all(x["period"] == (res["second"]["body"] or {}).get("meta", {}).get("current")
                                                     for x in res["second"].get("trace") or [] if x["pending"])
            mark(name, r, t0, bc0)
    if "warm" in scen:
        bc0, t0 = bc_stats(True), time.time(); begin()
        r = ask(YTD); body = r.pop("body", None); r["summary"] = summary(body) if body else None
        mark("warm", r, t0, bc0)
    if "fault" in scen:
        # a page fails in the middle of a cold read of another period, and another page is served twice
        bc0, t0 = bc_stats(True), time.time(); begin()
        # company LIFT: nothing of it is in the local file yet, so every page is read (the stand-in serves the same
        # entries for every company: its figures must equal SALT's for the same range, read without a fault)
        requests.post(f"{BC}/__fault", json={"fail_page": 7, "repeat_page": 12, "entity": "ValueEntries"})
        r = ask("/api/dashboard?company=LIFT&week=2025-03-01..2025-08-31&mode=range")
        body = r.pop("body", None); r["summary"] = summary(body) if body else None
        bodies["fault"] = body
        requests.post(f"{BC}/__fault", json={})
        ref = ask("/api/dashboard?company=SALT&week=2025-03-01..2025-08-31&mode=range")
        r["expected"] = summary(ref.get("body") or {})
        bodies["fault-expected"] = ref.get("body")
        r["same_as_expected"] = r["summary"] == r["expected"]
        requests.post(f"{BC}/__fault", json={})
        mark("fault", r, t0, bc0)
    def idle(limit=600):
        t = time.time()
        while time.time() - t < limit:
            h = health().get("heavy") or {}
            if not h.get("running") and not h.get("waiting"):
                return
            time.sleep(1)

    if "hold" in scen:
        # the last complete figures are kept while a top-up of the current month fails beyond its retries
        bc0, t0 = bc_stats(True), time.time(); begin()
        idle()
        before = ask(YTD)
        idle()                                                  # a refresh that ask started has finished
        time.sleep(31)                                          # older than REFRESH_SECONDS: the next ask refreshes
        requests.post(f"{BC}/__fault", json={"fail_page": 1, "fail_times": 1000, "entity": "ValueEntries"})
        seen, err, b2, t1 = [], None, {}, time.time()
        while time.time() - t1 < 300:
            x = requests.get(f"http://127.0.0.1:{PORT}{YTD}", cookies={"rhg_session": "full"}, timeout=60)
            seen.append(x.status_code)
            CODES[x.status_code] = CODES.get(x.status_code, 0) + 1
            b2 = x.json() if x.status_code == 200 else {}
            err = (b2.get("meta") or {}).get("refresh_error")
            if err:
                break
            time.sleep(3)
        requests.post(f"{BC}/__fault", json={})
        r = {"before": summary(before.get("body") or {}), "codes": sorted(set(seen)), "asks": len(seen),
             "held": summary(b2), "serving": (b2.get("meta") or {}).get("serving"), "refresh_error": err,
             "same_figures": summary(before.get("body") or {}) == summary(b2)}
        mark("hold", r, t0, bc0)
    if "restart" in scen:
        # the process is killed in the middle of a cold read (pages staged, nothing published); after the restart
        # nothing of that read is in the figures, and the period is read again whole
        import sqlite3
        P = "/api/dashboard?company=LIFT&week=2025-09-01..2025-12-31&mode=range"     # nothing of LIFT's autumn read yet
        bc0, t0 = bc_stats(True), time.time(); begin()
        def asked():
            try:
                requests.get(f"http://127.0.0.1:{PORT}{P}", cookies={"rhg_session": "full"}, timeout=60)
            except requests.RequestException:
                pass                                            # the process is killed while it answers
        th = threading.Thread(target=asked)
        th.start()
        while bc_stats()["pages"] - bc0["pages"] < 6 and time.time() - t0 < 120:
            time.sleep(.05)
        db = os.path.join(run_dir, "data", "cache.db")
        restarts0 = tw.restarts
        tw.proc.kill()                                          # SIGKILL, like an OOM kill: no clean-up runs
        th.join()
        con = sqlite3.connect(db); staged = con.execute("SELECT COUNT(*) FROM stage").fetchone()[0]
        marked = con.execute("SELECT COUNT(*) FROM periods WHERE kind='value' AND company='LIFT' AND date_from >= '2025-09-01' AND date_to <= '2025-12-31'").fetchone()[0]
        con.close()
        while tw.restarts == restarts0:                         # the watcher restarts it
            time.sleep(.2)
        time.sleep(1)
        con = sqlite3.connect(db); staged_after = con.execute("SELECT COUNT(*) FROM stage").fetchone()[0]; con.close()
        r = ask(P)
        body = r.pop("body", None); r["summary"] = summary(body) if body else None
        bodies["restart"] = body
        r.update(staged_when_killed=staged, periods_marked_when_killed=marked, staged_after_restart=staged_after)
        ref = ask(P.replace("LIFT", "SALT"))
        r["expected"] = summary(ref.get("body") or {})
        r["same_as_expected"] = r["summary"] == r["expected"]
        mark("restart", r, t0, bc0)
        tw.restarts = restarts0                                 # the kill was ours, not a crash
    for name, path in (("suppliers", "/api/suppliers/summary?company=SALT&week=2026-01-01&mode=ytd&compare=last_year"),
                       ("streams", "/api/streams?company=SALT&week=2026-01-01&mode=ytd&compare=last_year")):
        # Supplier performance and Purchase streams of the year to date (Geri, 18 Dec: the tower restarted after them)
        if name not in scen:
            continue
        idle(); bc0, t0 = bc_stats(True), time.time(); begin()
        r = ask(path, until=1200)
        body = r.pop("body", None) or {}
        r["answer"] = {k: (len(v) if isinstance(v, (list, dict)) else v) for k, v in list(body.items())[:12]}
        r["answer_kb"] = round(len(json.dumps(body, default=str)) / 1024)
        mark(name, r, t0, bc0)
    if "poll" in scen:
        # an open screen asks every 3 s for 150 s with nothing posted in BC: no build, only the check of the open
        # month; then 40 entries are posted today: the next refresh builds once and the figures take them in
        idle(); bc0, t0 = bc_stats(True), time.time(); begin()
        h0 = health()
        base = ask(YTD).get("body") or {}
        asks, codes = 0, set()
        while time.time() - t0 < 150:
            x = requests.get(f"http://127.0.0.1:{PORT}{YTD}", cookies={"rhg_session": "full"}, timeout=60)
            asks += 1; codes.add(x.status_code); CODES[x.status_code] = CODES.get(x.status_code, 0) + 1
            time.sleep(3)
        h1, st1 = health(), bc_stats()
        quiet = {"asks": asks, "codes": sorted(codes), "builds": h1["heavy"]["started"] - h0["heavy"]["started"],
                 "unchanged_refreshes": h1.get("unchanged_refreshes", 0) - h0.get("unchanged_refreshes", 0),
                 "bc_requests": {k: v - bc0["requests"].get(k, 0) for k, v in st1["requests"].items()},
                 "bc_rows": {k: v - bc0["rows"].get(k, 0) for k, v in st1["rows"].items()}}
        requests.post(f"{BC}/__post", json={"n": 40})
        t1, after = time.time(), {}
        while time.time() - t1 < 300:
            x = requests.get(f"http://127.0.0.1:{PORT}{YTD}", cookies={"rhg_session": "full"}, timeout=60)
            j = x.json() if x.status_code == 200 else {}
            if (j.get("kpis") or {}).get("lines") == (base.get("kpis") or {}).get("lines", 0) + 40:
                after = j
                break
            time.sleep(3)
        h2 = health()
        r = {"quiet_150s": quiet,
             "after_posting": {"seconds": round(time.time() - t1, 1), "builds": h2["heavy"]["started"] - h1["heavy"]["started"],
                               "lines_before": (base.get("kpis") or {}).get("lines"), "lines_after": (after.get("kpis") or {}).get("lines")}}
        mark("poll", r, t0, bc0)
    if "midfail" in scen:
        # BC has posted 8,000 entries since the last read (taken out of the local file here, so the next top-up of
        # December reads them in 2 pages of 5,000); the top-up fails on its 2nd page beyond its retries: the last complete
        # figures stay, nothing of the failed read is published. Then a top-up whose 2nd page is served twice:
        # every entry once, the figures as before.
        import sqlite3
        db = os.path.join(run_dir, "data", "cache.db")
        bc0, t0 = bc_stats(True), time.time(); begin()
        idle(); before = ask(YTD); idle()
        q = lambda sql, *a: (lambda c: (c.execute(sql, a).fetchone()[0], c.close())[0])(sqlite3.connect(db, timeout=30))
        DEC = ("value", "SALT", "2026-12-01", "2026-12-18")
        n_all = q("SELECT COUNT(*) FROM entries WHERE kind='value' AND company='SALT'")
        n_dec = q("SELECT COUNT(*) FROM entries WHERE kind=? AND company=? AND posting_date BETWEEN ? AND ?", *DEC)
        con = sqlite3.connect(db, timeout=30)
        cut = con.execute("SELECT entry_no FROM entries WHERE kind=? AND company=? AND posting_date BETWEEN ? AND ? "
                          "ORDER BY entry_no DESC LIMIT 1 OFFSET 7999", DEC).fetchone()[0]
        con.execute("DELETE FROM entries WHERE kind='value' AND company='SALT' AND entry_no >= ?", (cut,))
        con.commit(); con.close()
        time.sleep(31)
        requests.post(f"{BC}/__fault", json={"fail_page": 2, "fail_times": 1000, "entity": "ValueEntries"})
        err, held = None, {}
        for _ in range(100):
            x = requests.get(f"http://127.0.0.1:{PORT}{YTD}", cookies={"rhg_session": "full"}, timeout=60)
            CODES[x.status_code] = CODES.get(x.status_code, 0) + 1
            held = x.json() if x.status_code == 200 else {}
            err = (held.get("meta") or {}).get("refresh_error")
            if err:
                break
            time.sleep(3)
        after_fail = {"entries": q("SELECT COUNT(*) FROM entries WHERE kind='value' AND company='SALT'"),
                      "staged": q("SELECT COUNT(*) FROM stage"), "held_same_figures": summary(held) == summary(before.get("body") or {}),
                      "refresh_error": err}
        requests.post(f"{BC}/__fault", json={"repeat_page": 2, "entity": "ValueEntries"})
        n_builds = len((health().get("heavy") or {}).get("recent") or [])
        t1, fresh_body = time.time(), {}
        while time.time() - t1 < 240:                   # the next refresh (60 s after a failed one, figures held)
            x = requests.get(f"http://127.0.0.1:{PORT}{YTD}", cookies={"rhg_session": "full"}, timeout=60)
            CODES[x.status_code] = CODES.get(x.status_code, 0) + 1
            rec = (health().get("heavy") or {}).get("recent") or []
            if len(rec) > n_builds and rec[-1]["ok"] and not (x.json().get("meta") or {}).get("serving"):
                fresh_body = x.json()
                break
            time.sleep(3)
        requests.post(f"{BC}/__fault", json={})
        r = {"entries_before": n_all, "dec_before": n_dec, "taken_out": 8000,
             "after_failed_topup": after_fail,
             "after_retry": {"entries": q("SELECT COUNT(*) FROM entries WHERE kind='value' AND company='SALT'"),
                             "dec": q("SELECT COUNT(*) FROM entries WHERE kind=? AND company=? AND posting_date BETWEEN ? AND ?", *DEC),
                             "distinct": q("SELECT COUNT(DISTINCT entry_no) FROM entries WHERE kind='value' AND company='SALT'"),
                             "staged": q("SELECT COUNT(*) FROM stage"),
                             "same_figures": summary(fresh_body) == summary(before.get("body") or {}) if fresh_body else None}}
        bodies["midfail"] = fresh_body or None
        mark("midfail", r, t0, bc0)
    if "scope" in scen:
        bc0, t0 = bc_stats(True), time.time(); begin()
        r = ask(YTD, token='scope:{"companies": ["SALT"], "locations": {"SALT": ["LIFT"]}}')
        body = r.pop("body", None)
        r["summary"] = summary(body) if body else None
        bodies["scope"] = body
        if body:
            r["locations_in_answer"] = sorted({m for x in body.get("movers") or [] for m in x.get("locations") or []} | set((body.get("by_location") or {}).keys()))
            k, ik = body.get("kpis") or {}, (body.get("invoices") or {}).get("kpis") or {}
            got = {"total_cur": round(k.get("total_cur") or 0, 2), "total_prev": round(k.get("total_prev") or 0, 2),
                   "lines": k.get("lines"), "documents": k.get("documents"), "invoices": ik.get("invoices"),
                   "invoice_value": round(ik.get("value") or 0, 2), "split_left_out": ik.get("split_left_out")}
            exp = oracle((body["meta"]["current"]), body["meta"]["prior"], "LIFT")
            r["oracle"] = {"answer": got, "expected": exp,       # sums in another order: equal to the cent
                           "same": all(abs((got[x] or 0) - exp[x]) < 0.05 if isinstance(exp[x], float) else got[x] == exp[x] for x in exp)}
        mark("scope", r, t0, bc0)
    out["heavy_end"] = health().get("heavy")
    ev.set()
    tw.stop()
    out["http_codes"] = CODES
    out["restarts"], out["oom_kills"] = tw.restarts, oom_kills() - oom0
    out["counters"] = {"before": oom_before, "after": {"oom_kill": oom_kills(), "failcnt": int(cg("memory.failcnt")),
                                                       "memsw_failcnt": int(cg("memory.memsw.failcnt")),
                                                       "under_oom": cg("memory.oom_control").split("under_oom ")[1].split()[0]}}
    out["run_peaks_mb"] = {k: MB(v) for k, v in run.items()}
    json.dump(out, open(os.path.join(HERE, label + ".json"), "w"), indent=1, default=str)
    json.dump(bodies, open(os.path.join(HERE, label + "-bodies.json"), "w"), default=str)


if __name__ == "__main__":
    main()
