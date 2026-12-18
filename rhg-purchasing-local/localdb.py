"""A local SQLite copy of the Business Central ledger rows the app reads.

Ledger entries in BC are append-only: a posted entry never changes, only new ones
arrive with a higher Entry_No. So a month only has to be read once in its life. The
rows are kept here, and the next time the same period is asked for, the app reads
the local file and asks BC only for entries newer than the highest one it holds.

The file is a cache, not a source of truth: it can be deleted at any time and the
app will simply read everything again from BC.
"""
import json
import sqlite3
import sys
import threading
import time

import config

DB_PATH = config.BASE_DIR / "data" / "cache.db"
_lock = threading.Lock()
_conn = None


def _connect():
    global _conn
    if _conn is None:
        DB_PATH.parent.mkdir(exist_ok=True)
        _conn = sqlite3.connect(DB_PATH, check_same_thread=False)
        _conn.execute("PRAGMA journal_mode=WAL")
        _conn.execute("PRAGMA synchronous=NORMAL")
        _conn.executescript("""
            CREATE TABLE IF NOT EXISTS entries (
                kind TEXT NOT NULL, company TEXT NOT NULL, entry_no INTEGER NOT NULL,
                posting_date TEXT, payload TEXT NOT NULL,
                PRIMARY KEY (kind, company, entry_no)
            );
            CREATE INDEX IF NOT EXISTS entries_period
                ON entries (kind, company, posting_date);
            CREATE TABLE IF NOT EXISTS periods (
                kind TEXT NOT NULL, company TEXT NOT NULL,
                date_from TEXT NOT NULL, date_to TEXT NOT NULL,
                loaded_at REAL NOT NULL, rows INTEGER NOT NULL,
                PRIMARY KEY (kind, company, date_from, date_to)
            );
        """)
    return _conn


def slim(row):
    """The same entry in a third of the memory: OData's per-row "@odata.etag" left out, the field names and the
    short texts (item, location, document, dates) shared between the rows instead of held once per row. A SALT
    month is some 15,000 purchase value entries; at 1.8 KB each, a year to date and its comparison year took the
    Purchasing tower past its memory and Docker restarted it (HTTP 502, 16 Dec 2026). About 600 bytes now."""
    return {sys.intern(k): (sys.intern(v) if isinstance(v, str) and len(v) <= 80 else v)
            for k, v in row.items() if not k.startswith("@odata")}


def rows(kind, company, date_from, date_to, keep=None):
    """Everything stored for this period, oldest entry first (slim rows, made one at a time). keep: a test on each
    row, so a read of one location of a long period holds only that location's rows in memory."""
    with _lock:
        cur = _connect().execute(
            "SELECT payload FROM entries WHERE kind=? AND company=? "
            "AND posting_date >= ? AND posting_date <= ? ORDER BY entry_no",
            (kind, company, date_from, date_to))
        out = []
        for r in cur:
            row = json.loads(r[0])
            if keep is None or keep(row):
                out.append(slim(row))
        return out


def covered(kind, company, date_from, date_to):
    """When every day of date_from..date_to (ISO) has been read whole into this file: the time the part holding the
    last day was read, or None when a day of it never was. Nothing is asked of Business Central."""
    with _lock:
        found = _connect().execute(
            "SELECT date_from, date_to, loaded_at FROM periods WHERE kind=? AND company=? AND date_to >= ? "
            "AND date_from <= ? ORDER BY date_from", (kind, company, date_from, date_to)).fetchall()
    from datetime import date, timedelta
    day, end = date.fromisoformat(date_from), date.fromisoformat(date_to)
    for a, b, loaded in found:
        a, b = date.fromisoformat(a), date.fromisoformat(b)
        if a > day:
            break                                   # a day between the parts read was never read
        if b >= end:
            return loaded
        day = max(day, b + timedelta(days=1))
    return None


def max_entry(kind, company, date_from=None, date_to=None):
    sql = "SELECT MAX(entry_no) FROM entries WHERE kind=? AND company=?"
    args = [kind, company]
    if date_from:
        sql += " AND posting_date >= ? AND posting_date <= ?"
        args += [date_from, date_to]
    with _lock:
        value = _connect().execute(sql, args).fetchone()[0]
    return int(value) if value is not None else None


def store(kind, company, rows_in):
    """Writes rows, ignoring ones already held. Returns how many were new."""
    if not rows_in:
        return 0
    payload = []
    for r in rows_in:
        entry_no = r.get("Entry_No")
        if entry_no is None:
            continue
        payload.append((kind, company, int(entry_no), str(r.get("Posting_Date") or "")[:10],
                        json.dumps({k: v for k, v in r.items() if not k.startswith("@odata")},
                                   separators=(",", ":"))))
    if not payload:
        return 0
    with _lock:
        conn = _connect()
        before = conn.total_changes
        conn.executemany("INSERT OR IGNORE INTO entries (kind, company, entry_no, posting_date, payload) "
                         "VALUES (?,?,?,?,?)", payload)
        conn.commit()
        return conn.total_changes - before


def period_loaded(kind, company, date_from, date_to):
    with _lock:
        row = _connect().execute(
            "SELECT loaded_at, rows FROM periods WHERE kind=? AND company=? AND date_from=? AND date_to=?",
            (kind, company, date_from, date_to)).fetchone()
    return {"loaded_at": row[0], "rows": row[1]} if row else None


def mark_period(kind, company, date_from, date_to, row_count):
    with _lock:
        conn = _connect()
        conn.execute("INSERT OR REPLACE INTO periods (kind, company, date_from, date_to, loaded_at, rows) "
                     "VALUES (?,?,?,?,?,?)",
                     (kind, company, date_from, date_to, time.time(), row_count))
        conn.commit()


def stats():
    with _lock:
        conn = _connect()
        total = conn.execute("SELECT COUNT(*) FROM entries").fetchone()[0]
        by_kind = conn.execute(
            "SELECT kind, company, COUNT(*), MIN(posting_date), MAX(posting_date) "
            "FROM entries GROUP BY kind, company").fetchall()
        periods = conn.execute("SELECT COUNT(*) FROM periods").fetchone()[0]
    size = DB_PATH.stat().st_size if DB_PATH.exists() else 0
    return {"rows": total, "periods": periods, "file_mb": round(size / 1048576, 1),
            "path": str(DB_PATH),
            "detail": [{"kind": k, "company": c, "rows": n, "from": a, "to": b}
                       for k, c, n, a, b in by_kind]}


def forget(kind=None, company=None):
    """Drops what is stored. The app simply reads it again from BC."""
    with _lock:
        conn = _connect()
        if kind and company:
            conn.execute("DELETE FROM entries WHERE kind=? AND company=?", (kind, company))
            conn.execute("DELETE FROM periods WHERE kind=? AND company=?", (kind, company))
        else:
            conn.executescript("DELETE FROM entries; DELETE FROM periods;")
        conn.commit()
        conn.execute("VACUUM")
