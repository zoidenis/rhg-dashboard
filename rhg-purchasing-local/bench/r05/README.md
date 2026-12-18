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
`hold` (every top-up of the current month fails; the last figures must stay); `restart` (SIGKILL in the middle of a
cold read, then the same period again); `scope` (a user limited to LIFT after the company-wide read).

## Results, 18 Dec 2026 (cgroup v1, Python 3.13, SQLite 3.53)

| | Before R05, 300 MB | Before R05, no limit (reference) | After R05, 300 MB |
|---|---|---|---|
| Cold YTD + LY | never finished (10 min) | 12.7 s | 33 s |
| OOM kills / restarts | 66 / restart loop | 0 / 0 | 0 / 0 |
| HTTP 502 | not counted: the tower kept restarting (nginx answers 502 meanwhile) | 0 | 0 |
| Peak anonymous memory (RSS) | 300 MB (limit) | 354 MB | 151 MB cold, 180 MB over the whole run |
| Peak cgroup usage, incl. page cache | 300 MB | 568 MB | 300 MB (page cache of `cache.db`, reclaimed) |
| BC requests, cold | ValueEntries 1,801, VendorLedgerEntries 1,728 in 10 min (loop) | 116 pages | 114 pages (VE 90, VLE 24) |
| Second identical request during the read | | | follows the same build: 114 pages in all, 1 build |
| Other heavy request during the read | built at the same time | | waits (pending, "follows it"), then built: max 1 build at a time |
| Warm (figures held) | | | 0.1 s, 0 pages |
| Page fails once + page served twice | | | 25 s, figures = the same range read without a fault |
| Top-up fails beyond its retries | | | last figures kept, `refresh_error` said, HTTP 200 |
| Killed in the middle of a read | | | 12,247 entries staged, 0 published; 0 staged after restart; figures as expected |
| One-location user after the company read | | | 10 s, from the local file, only LIFT in the answer |

With the same fixture, the old and new answers are identical field by field (`compare.py`: cold, other:first,
other:second, scope). Sums made in another order may differ in the last binary digit.

Limits of this test:

- The host has no swap, so the effective limit is a hard 300 MB. Production allows 500 MB of swap
  (`memswap_limit: 800m`), so the test is stricter: the old code would swap there rather than be killed at once.
- The data is synthetic: one entry pattern, uniform days. Real BC pages carry more fields (they are slimmed before
  they are stored).
- The stand-in answers at once; real BC takes seconds a page, which lengthens the read but not the memory.
- `failcnt` is high because the cgroup's page cache (the 200 MB `cache.db`) is reclaimed while the summary is built.
  That costs time, not correctness, and is not an OOM.
