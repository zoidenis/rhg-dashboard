"""SQLite storage: one connection, one writer at a time, numbered migrations.

    with db.tx() as c:   everything inside is saved together or not at all
"""
import os
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timezone

import config

_lock = threading.RLock()
_conn = None
_depth = 0


def now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _split(sql):
    """The statements of a migration (triggers hold semicolons of their own)."""
    buf = ""
    for line in sql.splitlines(keepends=True):
        buf += line
        if sqlite3.complete_statement(buf):
            yield buf
            buf = ""
    if buf.strip() and not all(x.strip().startswith("--") or not x.strip() for x in buf.splitlines()):
        raise ValueError("The migration ends in the middle of a statement.")


def migrate(conn):
    """Runs the migrations not yet applied, each in its own transaction. Returns the ones it ran."""
    conn.execute("CREATE TABLE IF NOT EXISTS schema_migrations (name TEXT PRIMARY KEY, at TEXT NOT NULL)")
    have = {r[0] for r in conn.execute("SELECT name FROM schema_migrations")}
    ran = []
    todo = [f.name for f in sorted((config.BASE_DIR / "migrations").glob("[0-9]*.sql")) if f.name not in have]
    path = conn.execute("PRAGMA database_list").fetchone()[2]
    if have and todo and path:                             # the way back to the version before: a whole copy, made first
        copy = f"{path}.before-{todo[0][:3]}"
        if not os.path.exists(copy):
            conn.execute("VACUUM INTO ?", (copy + ".part",))
            os.replace(copy + ".part", copy)
    for f in sorted((config.BASE_DIR / "migrations").glob("[0-9]*.sql")):
        if f.name in have:
            continue
        conn.execute("PRAGMA foreign_keys=OFF")          # a table built again would trip over the rows that point to it
        conn.execute("BEGIN IMMEDIATE")
        try:
            for st in _split(f.read_text(encoding="utf-8")):
                conn.execute(st)
            conn.execute("INSERT INTO schema_migrations VALUES (?,?)", (f.name, now()))
            broken = conn.execute("PRAGMA foreign_key_check").fetchall()
            if broken:
                raise sqlite3.IntegrityError(f"{f.name}: {len(broken)} rows would point to nothing")
            conn.execute("COMMIT")
        except Exception:
            conn.execute("ROLLBACK")
            raise
        finally:
            conn.execute("PRAGMA foreign_keys=ON")
        ran.append(f.name)
    return ran


def connect():
    global _conn
    with _lock:
        if _conn is None:
            config.DATA_DIR.mkdir(parents=True, exist_ok=True)
            c = sqlite3.connect(config.DB_PATH, check_same_thread=False, isolation_level=None, timeout=30)
            c.row_factory = sqlite3.Row
            c.execute("PRAGMA journal_mode=WAL")
            c.execute("PRAGMA foreign_keys=ON")
            migrate(c)
            _conn = c
        return _conn


def close():
    global _conn
    with _lock:
        if _conn is not None:
            _conn.close()
            _conn = None


@contextmanager
def tx():
    global _depth
    with _lock:
        c = connect()
        name = f"sp{_depth}"
        c.execute("BEGIN IMMEDIATE" if _depth == 0 else f"SAVEPOINT {name}")
        _depth += 1
        try:
            yield c
        except BaseException:
            _depth -= 1
            if _depth == 0:
                c.execute("ROLLBACK")
            else:                                  # only this part is undone; the caller may go on (bulk changes)
                c.execute(f"ROLLBACK TO {name}")
                c.execute(f"RELEASE {name}")
            raise
        _depth -= 1
        c.execute("COMMIT" if _depth == 0 else f"RELEASE {name}")


def q(sql, args=()):
    with _lock:
        return [dict(r) for r in connect().execute(sql, args).fetchall()]


def one(sql, args=()):
    rows = q(sql, args)
    return rows[0] if rows else None


def run(sql, args=()):
    with tx() as c:
        return c.execute(sql, args)


def insert(table, **v):
    cols = ",".join(v)
    return run(f"INSERT INTO {table} ({cols}) VALUES ({','.join('?' * len(v))})", tuple(v.values())).lastrowid
