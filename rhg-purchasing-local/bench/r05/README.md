# R05 benchmark: year to date + same dates last year within the container's memory

`mockbc.py` stands in for Business Central (OData V4, server-driven paging with `@odata.nextLink`, pages of 5,000) and
for the identity service. It serves deterministic value entries from 2025-01-01, 500 a day (receipts at expected cost,
invoices reversing it, credit memos negative), over 20 locations, 140 vendors and 3,200 items, plus one vendor ledger
entry per invoice and credit memo. A YTD request on 18 Dec 2026 reads about 176,000 value entries for 2026 and
176,000 for the same dates of 2025. It can inject faults: a page that fails, or a page served twice.

`run.py` runs the tower's own `server.py` in a memory cgroup with the limits of `deploy/docker-compose.yml`
(`mem_limit: 300m`, `memswap_limit: 800m`). It restarts the tower when it dies, as `restart: unless-stopped` does,
and asks `/api/dashboard` the way the page does: every 3 s until the figures arrive.

```
python3 mockbc.py --bc 9100 &                                   # once
sudo python3 run.py ../.. new                                   # this tower, every scenario
R05_LIMIT_MB=3000 sudo python3 run.py <old tower> base-ref cold other scope     # the old code's own peak
python3 compare.py /tmp/r05-bench/base-ref-bodies.json /tmp/r05-bench/new-bodies.json   # same figures?
```

Scenarios: `cold` (empty local file); `same` and `other` (a second request 4 s into a cold read, for the same
period or another one); `warm`; `fault` (a page fails once and a page is served twice, on a period never read);
`hold` (every top-up of the current month fails; the last figures must stay); `suppliers` / `streams` (Supplier performance, Purchase streams of
the year to date); `poll` (an open screen asks every 3 s with
nothing posted, then 40 entries are posted); `midfail` (a top-up fails on its 2nd page, then a top-up whose 2nd page is
served twice); `restart` (SIGKILL in the middle of a
cold read, then the same period again); `scope` (a user limited to LIFT after the company-wide read).

## Results, 18 Dec 2026 (cgroup v1, Python 3.13, SQLite 3.53; one invoice or credit memo in five shared by two locations)

Memory, the whole cgroup (`memory.max_usage_in_bytes`, the v1 name of `memory.peak`), each scenario on its own:

| Scenario (limit 300 MB) | Time | cgroup peak | working set | anonymous (RSS) | kmem | page cache at the peak | OOM |
|---|---|---|---|---|---|---|---|
| cold YTD + LY | 34 s | 300.0 | 294.2 | 152.7 | 7.2 | 175.7 (173.4 active, dirty 0) | 0 |
| same request during the read | 34 s | 300.0 | 275.4 | 158.3 | 7.3 | 168.9 | 0 |
| other request during the read | 61 s | 300.0 | 296.1 | 157.7 | 7.2 | 177.6 | 0 |
| page fails once + page served twice | 56 s | 300.0 | 292.7 | 171.6 | 4.2 | 173.1 | 0 |
| top-up fails, figures held | 71 s | 300.0 | 268.0 | 187.7 | 4.0 | 158.9 | 0 |
| top-up fails on page 2 of 2, then a page twice | 161 s | 300.0 | 291.9 | 172.5 | 3.2 | 175.6 | 0 |
| one-location user | 16 s | 300.0 | 293.2 | 135.0 | 1.7 | 165.2 | 0 |

The cgroup peak is the limit in every scenario, and the working set (usage − inactive file) is close to it, because
the kernel fills the room left by the process with `cache.db`'s pages (clean: dirty and writeback stay near 0) and
takes them back when the process needs them (`failcnt` counts those reclaims, 0.9 million in the run; `memsw.failcnt`
0, `oom_kill` 0 before and 0 after, `under_oom` 0). So the peak does not show the reserve; the limit at which the same
scenarios still pass does:

| Limit | cold | other during the read | held after failure | one location | OOM / restarts | figures |
|---|---|---|---|---|---|---|
| 300 MB | 34 s | 61 s | yes | right | 0 / 0 | = old code |
| 220 MB | 40 s | 73 s | yes | right | 0 / 0 | = old code |
| 190 MB | 45 s | 90 s | yes | right | 0 / 0 | = old code |
| old code, 3000 MB (reference) | 14 s | 22 s | | right | 0 / 0 | cgroup peak 626 MB, RSS 351 MB |
| old code, 300 MB | never finished (10 min) | | | | 66 OOM kills, restart loop | |

Reserve at 300 MB: at least 110 MB (190 MB passes; the anonymous peak is 176–188 MB).

Two YTD requests (`/api/health` `heavy.recent`: every build with its start and end):

- Same filter, second request 4 s into the read: one build (0.2–33.0 s); the second request got "pending" for its own
  period, then the same figures at 29 s; BC requests 92 + 25 against 90 + 24 for one request alone (the difference is
  the warm-up's top-up of this and last month at start, not a second read).
- Other filter (1 Jan–30 Nov): builds 0.1–35.3 s (YTD), then 35.3–58.7 s (its own), no overlap; the second request got
  "pending, waiting" for 2026-01-01..2026-11-30 (its own period, never the other's figures), then its figures at 56 s.
  Its months were already read by the first: 113 pages in all.

An open screen with nothing new (`poll`, after 18 Dec's A): 50 asks in 150 s, 0 builds, 5 checks of the open month
(5 + 5 requests, 0 rows), every answer the held figures (HTTP 200). Then 40 entries posted today: one build, the
figures take them in (176,000 → 176,040 lines) 43 s later. A long period is built again only when its ledger changed,
or after `HEAVY_REBUILD_SECONDS` (600 s: its open orders, requisitions and prices).

Supplier performance and Purchase streams of the year to date (`suppliers`, `streams`, 18 Dec 2026), after the
summary, with SALT's volumes from BC (206,000 value entries, 34,788 posted invoices, 1,868 credit memos to date; the
stand-in: 580 value entries, 100 invoices, 5 credit memos and 200 purchase postings a day):

| | Before | After |
|---|---|---|
| Purchase streams | OOM-killed 54 times, restart loop (each classified item row held: 200,000 dicts) | 14 s, RSS peak 222 MB, 0 OOM |
| Supplier performance | headers of both years held 6 h (~100 MB) | 6 s, RSS 145 MB; long ranges not held |
| Answers | | identical to the old code's on the same file (streams and suppliers) |

Recovery: the top-up of December fails on its 2nd page beyond its retries (8,000 entries posted since the last read):
the screen keeps the last complete figures with `refresh_error`; the local file holds 350,500 entries (nothing of the
failed read), stage 0. Then the 2nd page served twice: 358,500 entries, all distinct, December 9,000, the figures as
before. Killed in the middle of a read: 16,117 entries staged and 0 published; 0 staged after the restart; the
figures equal the same range read whole.

One-location user (LIFT) after the company-wide read, worked out independently from the stand-in's entries
(`oracle()` in run.py): purchases 95,749,949.15 (LY 81,005,734.87), 8,660 lines, 1,288 documents, 483 supplier
invoices worth 86,492,938.15 whose lines are all at LIFT, 223 invoices shared with other locations left out of the
invoice totals: the answer is the same in every figure, and only LIFT appears in it.

With the same fixture, the old and new answers are identical field by field (`compare.py`: cold, other:first,
other:second, scope), at 300, 220 and 190 MB.

Limits of this test:

- The host has no swap, so each limit is hard. Production allows 500 MB of swap (`memswap_limit: 800m`).
- The data is synthetic: one entry pattern, uniform days. Real BC pages carry more fields (they are slimmed before
  they are stored), and real BC takes seconds a page, which lengthens the read but not the memory.
- Not run in the Docker image (Docker Hub was not reachable from here): the same cgroup v1 limits, Python 3.13
  instead of 3.12.
