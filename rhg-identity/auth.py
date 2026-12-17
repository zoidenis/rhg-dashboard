"""Accounts, sessions and permission checks.

Passwords are stored only as a PBKDF2-HMAC-SHA256 hash with a per-user salt.
Sessions are random 32-byte tokens kept in SQLite and sent as an HttpOnly
cookie; every state-changing request must also carry the session's CSRF token,
which a cookie alone cannot supply.
"""
import hashlib
import hmac
import json
import sys
import re
import secrets
import time

import config
import controls
import permissions
import store


# ---------------------------------------------------------------- passwords
def hash_password(password, salt=None):
    salt = salt or secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"),
                                 salt.encode("utf-8"), config.PBKDF2_ITERATIONS)
    return salt, digest.hex()


def verify_password(password, salt, expected):
    _, got = hash_password(password, salt)
    return hmac.compare_digest(got, expected)


def password_problem(password):
    """Returns a message when the password is too weak, else None."""
    if len(password or "") < config.MIN_PASSWORD:
        return f"The password must be at least {config.MIN_PASSWORD} characters."
    checks = (re.search(r"[a-z]", password), re.search(r"[A-Z]", password),
              re.search(r"[0-9]", password))
    if not all(checks):
        return "The password must contain lower case, upper case and a digit."
    return None


# ---------------------------------------------------------------- accounts
ALL_SCOPE = {"companies": "*", "locations": {}}
# what a stored access that cannot be read gives: nothing. It used to give everything, so a damaged account or role
# restriction disappeared (audit R02, 17 Dec 2026); an empty access (never set) still means everything.
NO_SCOPE = {"companies": [], "locations": {}}


def _stored_scope(raw, what):
    """A stored access: everything when none is set, NO_SCOPE (and a line in the log) when it cannot be read."""
    if not raw:
        return dict(ALL_SCOPE)
    try:
        return clean_scope(json.loads(raw))
    except (ValueError, TypeError, AttributeError):
        print(f"[access] the stored access of {what} cannot be read: nothing is allowed until it is saved again",
              file=sys.stderr)
        return {"companies": [], "locations": {}}


def clean_scope(scope):
    """{"companies": "*" | [company], "locations": {company: "*" | [BC location code]}}; None = everything.
    A company missing from "locations" means all its locations."""
    if not scope:
        return dict(ALL_SCOPE)
    if not isinstance(scope, dict):
        raise ValueError("The access must be an object.")
    comps = scope.get("companies", "*")
    if comps != "*":
        if not isinstance(comps, list) or not comps:
            raise ValueError("Choose at least one company, or all companies.")
        comps = sorted({str(c).strip()[:80] for c in comps if str(c).strip()})[:50]
    locs = {}
    for c, v in (scope.get("locations") or {}).items():
        c = str(c).strip()[:80]
        if not c or (comps != "*" and c not in comps):
            continue
        if v == "*" or v is None:
            continue
        if not isinstance(v, list) or not v:
            raise ValueError(f"Choose at least one location of {c}, or all its locations.")
        locs[c] = sorted({str(x).strip()[:40] for x in v if str(x).strip()})[:200]
    return {"companies": comps, "locations": locs}


def scope_of(row):
    try:
        raw = row["scope"]
    except (IndexError, KeyError):
        raw = None
    try:
        who = row["username"]
    except (IndexError, KeyError):
        who = "an account"
    return _stored_scope(raw, who)


def intersect(a, b):
    """The access both scopes allow: companies in both, and of each company the locations in both."""
    ca, cb = a.get("companies", "*"), b.get("companies", "*")
    comps = cb if ca == "*" else ca if cb == "*" else [c for c in ca if c in cb]
    locs = {}
    for c in set((a.get("locations") or {})) | set((b.get("locations") or {})):
        if comps != "*" and c not in comps:
            continue
        la, lb = (a.get("locations") or {}).get(c, "*"), (b.get("locations") or {}).get(c, "*")
        locs[c] = lb if la == "*" else la if lb == "*" else [x for x in la if x in lb]
    return {"companies": comps, "locations": {c: v for c, v in locs.items() if v != "*"}}


def role_scope(role):
    """The companies and locations a role may see (Admin → Roles & permissions); everything when none is set."""
    return _stored_scope(store.role_scope(role), f"the role {role}")


def effective_scope(row):
    """What the account may see: its own access (Admin → Accounts) within its role's (Roles & permissions)."""
    own, rs = scope_of(row), role_scope(row["role"])
    return own if rs == ALL_SCOPE else rs if own == ALL_SCOPE else intersect(own, rs)


LANGS = ("sq", "en")


def lang_of(row):
    try:
        v = row["lang"]
    except (IndexError, KeyError):
        v = None
    return v if v in LANGS else "sq"


def set_lang(username, lang):
    if lang not in LANGS:
        return False
    store.run("UPDATE users SET lang=? WHERE username=?", (lang, username))
    return True


def screens_of(row):
    """The control tabs given to or refused to the account itself (Admin → Accounts → Controls)."""
    try:
        raw = row["screens"]
    except (IndexError, KeyError):
        raw = None
    try:
        return controls.clean_overrides(json.loads(raw)) if raw else {"add": [], "remove": []}
    except ValueError:
        return {"add": [], "remove": []}


def public(row):
    perms = permissions.effective(controls.apply_overrides(store.role_permissions(row["role"]), screens_of(row)))
    scope = effective_scope(row)
    if scope != ALL_SCOPE:
        # Unicorn reads the whole group: not for an account limited to some companies or locations.
        perms = [p for p in perms if not p.startswith("unicorn.")]
    return {"username": row["username"], "name": row["name"], "email": row["email"],
            "role": row["role"], "active": bool(row["active"]),
            "must_change": bool(row["must_change"]), "last_login": row["last_login"],
            "permissions": perms, "scope": scope, "lang": lang_of(row),
            "account_scope": scope_of(row), "role_scope": role_scope(row["role"]), "screens": screens_of(row)}


def find(username):
    return store.one("SELECT * FROM users WHERE username=?", ((username or "").strip().lower(),))


def recipient(email):
    """The active account a file may be sent to, by its email address or username: its public view (permissions and
    access), or None. Exports go to Pulse accounts only, each within its own access (audit R08, 17 Dec 2026)."""
    e = (email or "").strip().lower()
    if not e:
        return None
    row = store.one("SELECT * FROM users WHERE active=1 AND (LOWER(email)=? OR username=?) "
                    "ORDER BY (LOWER(email)=?) DESC LIMIT 1", (e, e, e))
    return public(row) if row else None


def covers(wide, narrow):
    """True when the access `wide` includes everything of `narrow` (companies, and the locations of each)."""
    wc, nc = wide.get("companies", "*"), narrow.get("companies", "*")
    if wc != "*" and (nc == "*" or not set(nc) <= set(wc)):
        return False
    comps = None if nc == "*" else set(nc)
    for c, wl in (wide.get("locations") or {}).items():
        if wl == "*" or (comps is not None and c not in comps):
            continue                                   # all of that company, or a company narrow does not see
        nl = (narrow.get("locations") or {}).get(c, "*")
        if nl == "*" or not set(nl) <= set(wl):
            return False
    return True


def check_recipients(emails, sender, right=None):
    """The accounts behind the addresses, or ValueError naming the ones that may not receive the file: not an
    active Pulse account, without `right`, or with an access narrower than the sender's (the file shows what the
    sender sees)."""
    out, not_users, narrower = [], [], []
    for e in emails:
        u = recipient(e)
        if not u:
            not_users.append(e)
        elif (right and right not in (u.get("permissions") or [])) or not covers(u.get("scope") or ALL_SCOPE,
                                                                                  sender.get("scope") or ALL_SCOPE):
            narrower.append(e)
        else:
            out.append(u)
    msg = []
    if not_users:
        msg.append("Exports go only to active Pulse accounts; not one: " + ", ".join(not_users[:5]) + ".")
    if narrower:
        msg.append("These accounts may not see everything this file shows: " + ", ".join(narrower[:5]) + ".")
    if msg:
        raise ValueError(" ".join(msg))
    return out


def create_user(username, name, email, role, password, actor, ip=""):
    username = (username or "").strip().lower()
    if not username:
        return None, "A username is required."
    if not store.one("SELECT name FROM roles WHERE name=?", (role,)):
        return None, "Unknown role."
    problem = password_problem(password)
    if problem:
        return None, problem
    if find(username):
        return None, "That username already exists."
    salt, digest = hash_password(password)
    store.run("""INSERT INTO users(username,name,email,role,salt,hash,active,must_change,
                                   created_at,created_by,password_set_at)
                 VALUES(?,?,?,?,?,?,1,1,?,?,?)""",
              (username, (name or username).strip()[:80], (email or "").strip()[:120], role,
               salt, digest, store.now(), actor, store.now()))
    store.audit("user created", actor, username, {"role": role}, ip)
    return public(find(username)), None


def update_user(username, patch, actor, ip=""):
    row = find(username)
    if not row:
        return None, "No such user."
    sets, args = [], []

    if "role" in patch:
        if not store.one("SELECT name FROM roles WHERE name=?", (patch["role"],)):
            return None, "Unknown role."
        if row["role"] == "Administrator" and patch["role"] != "Administrator" \
                and _admin_count() <= 1:
            return None, "This is the last administrator; promote someone else first."
        sets.append("role=?"); args.append(patch["role"])
    if "name" in patch:
        sets.append("name=?"); args.append(str(patch["name"])[:80])
    if "email" in patch:
        sets.append("email=?"); args.append(str(patch["email"])[:120])
    if "active" in patch:
        if not patch["active"] and row["role"] == "Administrator" and _admin_count() <= 1:
            return None, "This is the last active administrator."
        sets.append("active=?"); args.append(1 if patch["active"] else 0)
        if patch["active"]:
            sets += ["failures=0", "locked_until=NULL"]
    if patch.get("password"):
        problem = password_problem(patch["password"])
        if problem:
            return None, problem
        salt, digest = hash_password(patch["password"])
        sets += ["salt=?", "hash=?", "must_change=1", "failures=0", "locked_until=NULL",
                 "password_set_at=?"]
        args += [salt, digest, store.now()]
    if patch.get("unlock"):
        sets += ["failures=0", "locked_until=NULL"]
    if "scope" in patch:
        try:
            sc = clean_scope(patch["scope"])
        except ValueError as exc:
            return None, str(exc)
        sets.append("scope=?"); args.append(None if sc == ALL_SCOPE else json.dumps(sc))

    if "screens" in patch:                              # control tabs of the account's own
        ov = controls.clean_overrides(patch["screens"])
        sets.append("screens=?"); args.append(json.dumps(ov) if ov["add"] or ov["remove"] else None)

    if not sets:
        return public(row), None
    sets += ["updated_at=?", "updated_by=?"]
    args += [store.now(), actor, row["username"]]
    store.run(f"UPDATE users SET {','.join(sets)} WHERE username=?", args)

    # A password change, a role change or a disable ends that user's sessions.
    if patch.get("password") or "role" in patch or patch.get("active") is False:
        store.run("DELETE FROM sessions WHERE username=?", (row["username"],))
    store.audit("user updated", actor, row["username"],
                {k: v for k, v in patch.items() if k != "password"} | (
                    {"password": "reset"} if patch.get("password") else {}), ip)
    return public(find(row["username"])), None


def delete_user(username, actor, ip=""):
    row = find(username)
    if not row:
        return False, "No such user."
    if row["role"] == "Administrator" and _admin_count() <= 1:
        return False, "This is the last administrator."
    store.run("DELETE FROM sessions WHERE username=?", (row["username"],))
    store.run("DELETE FROM users WHERE username=?", (row["username"],))
    store.audit("user deleted", actor, row["username"], {}, ip)
    return True, None


def _admin_count():
    r = store.one("SELECT COUNT(*) n FROM users WHERE role='Administrator' AND active=1")
    return r["n"] if r else 0


def list_users():
    return [public(r) for r in store.q("SELECT * FROM users ORDER BY username")]


# ---------------------------------------------------------------- sign in
def login(username, password, ip="", agent=""):
    username = (username or "").strip().lower()
    row = find(username)
    generic = "The username or password is incorrect."

    if not row:
        # Spend comparable time so a missing user is not obvious from timing.
        hash_password(password or "x")
        store.audit("login failed", username, username, {"reason": "no such user"}, ip)
        return None, None, generic
    if not row["active"]:
        store.audit("login failed", username, username, {"reason": "disabled"}, ip)
        return None, None, "This account is disabled."
    if row["locked_until"] and row["locked_until"] > time.time():
        mins = int((row["locked_until"] - time.time()) / 60) + 1
        return None, None, f"Too many failed attempts. Try again in {mins} minute{'s' if mins != 1 else ''}."

    if not verify_password(password or "", row["salt"], row["hash"]):
        failures = row["failures"] + 1
        locked = time.time() + config.LOCK_MINUTES * 60 if failures >= config.MAX_FAILURES else None
        store.run("UPDATE users SET failures=?, locked_until=? WHERE username=?",
                  (failures, locked, username))
        store.audit("login failed", username, username, {"failures": failures}, ip)
        if locked:
            return None, None, f"Too many failed attempts. Try again in {config.LOCK_MINUTES} minutes."
        left = config.MAX_FAILURES - failures
        return None, None, f"{generic} {left} attempt(s) left before the account locks."

    token, csrf = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
    store.run("""INSERT INTO sessions(token,username,csrf,created,last_seen,ip,user_agent)
                 VALUES(?,?,?,?,?,?,?)""",
              (token, username, csrf, time.time(), time.time(), ip, (agent or "")[:200]))
    store.run("UPDATE users SET failures=0, locked_until=NULL, last_login=? WHERE username=?",
              (store.now(), username))
    store.audit("login", username, username, {}, ip)
    return token, csrf, None


# A report session: the report sender (rhg-reporter) opens a screen as the person who receives it, so the email
# shows exactly what that person may see (their screens, companies and locations). It is made only on the service
# token, lives REPORT_MINUTES, reads only (no action, setting or Unicorn right) and is deleted when the run ends.
REPORT_AGENT = "pulse-report"
REPORT_MINUTES = 60                  # reporter.PENDING_WAIT is 15 minutes a screen; the lease is 60 (reports.py)
READ_ONLY_KEEP = {"layout.personal", "finance.export", "purchasing.export"}


def narrow(scope, company, codes):
    """The person's access cut to some locations of one company (a report of chosen locations); None when nothing of
    them is in the access."""
    comps = scope.get("companies", "*")
    if comps != "*" and company not in comps:
        return None
    have = (scope.get("locations") or {}).get(company, "*")
    keep = sorted(set(codes) if have == "*" else set(codes) & set(have))
    return {"companies": [company], "locations": {company: keep}} if keep else None


def report_session(username, cut=None):
    """cut: (company, [location codes]) to see only those locations of that company."""
    row = find(username)
    if not row or not row["active"]:
        return None
    sc = narrow(effective_scope(row), *cut) if cut else None
    if cut and not sc:
        return None
    token, csrf = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
    store.run("""INSERT INTO sessions(token,username,csrf,created,last_seen,ip,user_agent,scope)
                 VALUES(?,?,?,?,?,?,?,?)""", (token, row["username"], csrf, time.time(), time.time(), "reporter",
                                             REPORT_AGENT, json.dumps(sc) if sc else None))
    return token


def end_report_sessions(tokens):
    for t in tokens or []:
        store.run("DELETE FROM sessions WHERE token=? AND user_agent=?", (t, REPORT_AGENT))


def session(token):
    """Returns the signed-in user, or None. Enforces both time limits."""
    if not token:
        return None
    s = store.one("SELECT * FROM sessions WHERE token=?", (token,))
    if not s:
        return None
    report = s["user_agent"] == REPORT_AGENT
    if time.time() - s["created"] > (REPORT_MINUTES * 60 if report else config.SESSION_HOURS * 3600) \
            or time.time() - s["last_seen"] > config.IDLE_MINUTES * 60:
        store.run("DELETE FROM sessions WHERE token=?", (token,))
        return None
    row = find(s["username"])
    if not row or not row["active"]:
        store.run("DELETE FROM sessions WHERE token=?", (token,))
        return None
    store.run("UPDATE sessions SET last_seen=? WHERE token=?", (time.time(), token))
    u = public(row)
    u["csrf"] = s["csrf"]
    if report:
        u["permissions"] = [p for p in u["permissions"] if p not in permissions.ACTIONS or p in READ_ONLY_KEEP]
        u["report"] = True
        try:
            raw = s["scope"]
        except (IndexError, KeyError):
            raw = None
        if raw:
            # the report's chosen locations, always within what the person may see now: an access narrowed after
            # the report was claimed narrows the report too (audit R02)
            u["scope"] = intersect(u.get("scope") or dict(ALL_SCOPE), _stored_scope(raw, "a report session"))
    return u


def logout(token, actor="", ip=""):
    if token:
        store.run("DELETE FROM sessions WHERE token=?", (token,))
        store.audit("logout", actor, actor, {}, ip)


def change_password(username, current, new, ip=""):
    row = find(username)
    if not row or not verify_password(current or "", row["salt"], row["hash"]):
        return False, "The current password is wrong."
    problem = password_problem(new)
    if problem:
        return False, problem
    if verify_password(new, row["salt"], row["hash"]):
        return False, "The new password must differ from the current one."
    salt, digest = hash_password(new)
    store.run("""UPDATE users SET salt=?,hash=?,must_change=0,password_set_at=?
                 WHERE username=?""", (salt, digest, store.now(), row["username"]))
    store.audit("password changed", username, username, {}, ip)
    return True, None


def can(user, permission):
    return bool(user) and permission in (user.get("permissions") or [])


def bootstrap():
    """Creates the first administrator on an empty installation."""
    if store.one("SELECT username FROM users LIMIT 1"):
        return None
    pw = secrets.token_urlsafe(12)
    salt, digest = hash_password(pw)
    store.run("""INSERT INTO users(username,name,email,role,salt,hash,active,must_change,
                                   created_at,created_by,password_set_at)
                 VALUES('admin','Administrator','','Administrator',?,?,1,1,?,'system',?)""",
              (salt, digest, store.now(), store.now()))
    store.audit("bootstrap", "system", "admin", {}, "")
    return pw
