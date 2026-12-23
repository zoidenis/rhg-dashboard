"""Who is calling. RHG Work holds no passwords: Pulse (rhg-identity) says who a session or an account is.

Two ways in, both ending in the same person with their own access:
  * the Pulse cookie (the screens), checked with identity's /internal/validate;
  * a personal MCP key (Unicorn and other agents), which names a person; the account is asked of identity each time
    (/internal/recipients/resolve), so a disabled account or a right taken away stops the key too.
Unicorn inside Pulse passes the session of the person who is asking (X-Service-Token + X-Session-Token): it never
acts with an access of its own.

In the test environment (WORK_ENV=test) the people are the demo ones and no password is asked; that mode refuses to
start with a connection to identity (server.main).
"""
import hashlib
import json
import secrets
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone

import config
import db
from errors import WorkError, bad, missing

CACHE_SECONDS = 20
_cache, _lock = {}, threading.Lock()
_test_sessions = {}


class IdentityDown(WorkError):
    def __init__(self):
        super().__init__(503, "identity_down", "Hyrja nuk mund të verifikohet tani. Provo përsëri pas pak.")


def _identity(path, body):
    req = urllib.request.Request(config.IDENTITY_URL + path, data=json.dumps(body).encode(), method="POST",
                                 headers={"Content-Type": "application/json", "X-Service-Token": config.SERVICE_TOKEN})
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            return json.loads(r.read() or b"{}") or {}
    except (urllib.error.URLError, OSError, ValueError) as exc:
        raise IdentityDown() from exc            # not verified = refused


def _cached(key, read):
    now = time.time()
    with _lock:
        hit = _cache.get(key)
        if hit and now - hit[0] < CACHE_SECONDS:
            return hit[1]
    value = read()
    with _lock:
        if len(_cache) > 1000:
            _cache.clear()
        _cache[key] = (now, value)
    return value


def forget():
    with _lock:
        _cache.clear()


def _remember(u):
    """Keeps the name, email and language of a Pulse account (people are never invented here)."""
    old = db.one("SELECT * FROM people WHERE username=?", (u["username"],))
    row = (u.get("name") or u["username"], u.get("email") or "", u.get("lang") or "sq")
    if not old or (old["name"], old["email"], old["lang"]) != row or not old["active"]:
        db.run("""INSERT INTO people(username,name,email,lang,active,seen_at) VALUES(?,?,?,?,1,?)
                  ON CONFLICT(username) DO UPDATE SET name=excluded.name,email=excluded.email,lang=excluded.lang,active=1,
                  seen_at=excluded.seen_at""", (u["username"], *row, db.now()))
    return u


def account(username):
    """The active Pulse account of a username or email, or None."""
    if config.TEST:
        return _test_user(username)
    u = _cached("a:" + username, lambda: (_identity("/internal/recipients/resolve", {"emails": [username]})
                                          .get("accounts") or {}).get(username))
    return _remember(u) if u else None


def by_session(token):
    if not token:
        return None
    if config.TEST:
        s = _test_sessions.get(token)
        u = _test_user(s["username"]) if s else None
        return {**u, "csrf": s["csrf"]} if u else None
    u = _cached("s:" + token, lambda: _identity("/internal/validate", {"token": token}).get("user"))
    if not u or u.get("report") or u.get("must_change"):
        return None
    return _remember(u)


# ---------------------------------------------------------------- MCP keys
def new_key(username, label, days=90):
    label = (label or "").strip()[:60]
    if not label:
        raise bad("label_required", "Jepi çelësit një emër.")
    raw = "rhgw_" + secrets.token_urlsafe(32)
    exp = (datetime.now(timezone.utc) + timedelta(days=max(1, min(int(days), 180)))).strftime("%Y-%m-%dT%H:%M:%SZ")
    kid = db.insert("mcp_keys", username=username, label=label, hash=hashlib.sha256(raw.encode()).hexdigest(),
                    created_at=db.now(), expires_at=exp)
    return {"id": kid, "key": raw, "label": label, "expires_at": exp}


def keys(username):
    return db.q("SELECT id,label,created_at,expires_at,revoked_at,last_used FROM mcp_keys WHERE username=? ORDER BY id DESC", (username,))


def revoke_key(username, kid):
    if not db.run("UPDATE mcp_keys SET revoked_at=? WHERE id=? AND username=? AND revoked_at IS NULL",
                  (db.now(), kid, username)).rowcount:
        raise missing()


def by_key(raw):
    if not (raw or "").startswith("rhgw_"):
        return None
    k = db.one("SELECT * FROM mcp_keys WHERE hash=?", (hashlib.sha256(raw.encode()).hexdigest(),))
    if not k or k["revoked_at"] or k["expires_at"] < db.now():
        return None
    db.run("UPDATE mcp_keys SET last_used=? WHERE id=?", (db.now(), k["id"]))
    return account(k["username"])


# ---------------------------------------------------------------- the test environment
_test_rights = {}


def _test_user(username):
    p = db.one("SELECT * FROM people WHERE (username=? OR email=?) AND demo=1 AND active=1", (username, username))
    if not p:
        return None
    rights = _test_rights.get(p["username"], ["work.use"] + (["work.admin"] if p["username"] == "demo.admin" else []))
    return {"username": p["username"], "name": p["name"], "email": p["email"], "lang": p["lang"], "permissions": rights,
            "scope": {"companies": "*", "locations": {}}}


def test_login(username):
    if not config.TEST or not _test_user(username):
        raise missing()
    token = secrets.token_urlsafe(24)
    _test_sessions[token] = {"username": username, "csrf": secrets.token_urlsafe(24)}
    return token


def test_rights(username, rights):
    """Tests: what Pulse would answer after a right is given or taken away."""
    _test_rights[username] = rights
