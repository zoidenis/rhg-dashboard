"""R05 benchmark: the Purchasing tower (server.py, unchanged entry point) in a memory cgroup with the container's
limits (deploy/docker-compose.yml: mem_limit 300m, memswap_limit 800m), against mockbc.py; cgroup v1 counters.

  python3 run.py <app dir> <label> [scenario ...]        (as root: it makes the cgroup; mockbc.py on 9100 first)
  R05_LIMIT_MB=3000 python3 run.py <old app dir> base-ref cold other scope    the old code's own peak (reference)
scenarios: cold, same, other, warm, fault, hold, restart, scope (default: all, in that order, one server, restarted on a crash like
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
    t0, codes, polls = time.time(), [], 0
    s = requests.Session()
    s.cookies.set("rhg_session", token)
    while time.time() - t0 < until:
        try:
            r = s.get(f"http://127.0.0.1:{PORT}{path}", timeout=330)
            codes.append(r.status_code)
            CODES[r.status_code] = CODES.get(r.status_code, 0) + 1
            if r.status_code == 200 and (r.json() or {}).get("pending"):
                polls += 1
                time.sleep(3)
                continue
            if r.status_code == 200:
                return {"ok": True, "s": round(time.time() - t0, 1), "codes": sorted(set(codes)), "polls": polls, "body": r.json()}
            if r.status_code not in (202,):
                return {"ok": False, "s": round(time.time() - t0, 1), "codes": codes[-5:], "error": r.text[:300]}
        except requests.RequestException as exc:
            codes.append("conn:" + type(exc).__name__)
            CODES["conn"] = CODES.get("conn", 0) + 1
        polls += 1
        time.sleep(3)
    return {"ok": False, "s": round(time.time() - t0, 1), "codes": codes[-5:], "error": "timeout"}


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
    scen = sys.argv[3:] or ["cold", "same", "other", "warm", "fault", "hold", "restart", "scope"]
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
    peak = {"usage": 0, "rss": 0, "swap": 0}
    oom0 = oom_kills()

    def sampler():
        while not ev.is_set():
            try:
                peak["usage"] = max(peak["usage"], int(cg("memory.usage_in_bytes")))
                st = dict(l.split() for l in cg("memory.stat").splitlines())
                peak["rss"] = max(peak["rss"], int(st.get("total_rss", st.get("rss", 0))))
                peak["swap"] = max(peak["swap"], int(st.get("total_swap", st.get("swap", 0))))
            except OSError:
                pass
            time.sleep(.1)
    threading.Thread(target=sampler, daemon=True).start()
    out = {"label": label, "limit_mb": LIMIT >> 20, "memsw_mb": MEMSW >> 20, "scenarios": {}}

    def mark(name, res, t0, bc0):
        st = bc_stats()
        out["scenarios"][name] = dict(res, wall_s=round(time.time() - t0, 1), bc_pages=st["pages"] - bc0["pages"],
                                      bc_rows={k: v - bc0["rows"].get(k, 0) for k, v in st["rows"].items()},
                                      bc_requests={k: v - bc0["requests"].get(k, 0) for k, v in st["requests"].items()},
                                      peak_mb=round(int(cg("memory.max_usage_in_bytes")) / 2**20, 1),
                                      memsw_peak_mb=round(int(cg("memory.memsw.max_usage_in_bytes")) / 2**20, 1),
                                      rss_peak_mb_sampled=round(peak["rss"] / 2**20, 1),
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
        bc0, t0 = bc_stats(True), time.time()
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
            bc0, t0 = bc_stats(True), time.time()
            res = {}
            th = threading.Thread(target=lambda: res.__setitem__("first", ask(YTD)))
            th.start(); time.sleep(4)
            res["second"] = ask(second)
            th.join()
            bodies[name + ":first"], bodies[name + ":second"] = res["first"].get("body"), res["second"].get("body")
            r = {"first": {k: v for k, v in res["first"].items() if k != "body"}, "second": {k: v for k, v in res["second"].items() if k != "body"},
                 "first_summary": summary(res["first"]["body"]) if res["first"].get("body") else None,
                 "second_summary": summary(res["second"]["body"]) if res["second"].get("body") else None}
            mark(name, r, t0, bc0)
    if "warm" in scen:
        bc0, t0 = bc_stats(True), time.time()
        r = ask(YTD); body = r.pop("body", None); r["summary"] = summary(body) if body else None
        mark("warm", r, t0, bc0)
    if "fault" in scen:
        # a page fails in the middle of a cold read of another period, and another page is served twice
        bc0, t0 = bc_stats(True), time.time()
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
        bc0, t0 = bc_stats(True), time.time()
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
        bc0, t0 = bc_stats(True), time.time()
        th = threading.Thread(target=lambda: requests.get(f"http://127.0.0.1:{PORT}{P}", cookies={"rhg_session": "full"}, timeout=60))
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
    if "scope" in scen:
        bc0, t0 = bc_stats(True), time.time()
        r = ask(YTD, token='scope:{"companies": ["SALT"], "locations": {"SALT": ["LIFT"]}}')
        body = r.pop("body", None)
        r["summary"] = summary(body) if body else None
        bodies["scope"] = body
        if body:
            r["locations_in_answer"] = sorted({m for x in body.get("movers") or [] for m in x.get("locations") or []} | set((body.get("by_location") or {}).keys()))
        mark("scope", r, t0, bc0)
    out["heavy_end"] = health().get("heavy")
    ev.set()
    tw.stop()
    out["peak_sampled_mb"] = round(peak["usage"] / 2**20, 1)
    out["http_codes"] = CODES
    out["restarts"], out["oom_kills"] = tw.restarts, oom_kills() - oom0
    out["rss_peak_sampled_mb"], out["swap_peak_sampled_mb"] = round(peak["rss"] / 2**20, 1), round(peak["swap"] / 2**20, 1)
    json.dump(out, open(os.path.join(HERE, label + ".json"), "w"), indent=1, default=str)
    json.dump(bodies, open(os.path.join(HERE, label + "-bodies.json"), "w"), default=str)


if __name__ == "__main__":
    main()
