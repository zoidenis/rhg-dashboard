"""RHG Work: tasks, requests, routines and projects of Revo Hospitality Group. Standard library only, as the other services of
Pulse. Behind nginx it lives under /work/ (the prefix is removed before it gets here), so the pages use relative addresses.

    python server.py                 production (Pulse sessions)
    python server.py --demo          test environment on this computer: demo people and data, nothing leaves it
    python server.py --load-org F    adds or updates the organisation from a JSON file
"""
import os
import sys

if "--demo" in sys.argv:
    os.environ["WORK_ENV"] = "test"
    os.environ.setdefault("WORK_TEAMS_WEBHOOKS", '{"MIREMBAJTJE":"simulated://mirembajtje","SALT":"simulated://salt","BLERJE":"simulated://blerje"}')
    os.environ.setdefault("WORK_SHAREPOINT_SITES", "sites/RHG-Mirembajtje,sites/RHG-PROJEKTE,sites/RHG-SALT")

import base64
import binascii
import gzip
import hashlib
import json
import secrets
import sqlite3
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

import admin
import auth
import config
import db
import integrations
import mcp
import notify
import org
import personal
import policy
import proposals
import routines
import service
from errors import WorkError, bad, missing

STATIC = config.BASE_DIR / "static"
TYPES = {".html": "text/html; charset=utf-8", ".js": "application/javascript; charset=utf-8", ".css": "text/css; charset=utf-8", ".json": "application/json; charset=utf-8",
         ".svg": "image/svg+xml", ".webmanifest": "application/manifest+json"}
MAX_BODY = 3 * 1024 * 1024
CSP = ("default-src 'self'; style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; font-src https://fonts.gstatic.com; img-src 'self' data: blob:; "
       "object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'self'")


def me(a):
    t = a.tree
    unit = lambda x: {"id": x, "work": x in a.work | a.give, "channel": bool(notify.channel(t, x)), "name": t.name(x), "kind": t.units[x]["kind"], "place": t.name(t.place(x)), "place_id": t.place(x)}       # noqa: E731
    order = lambda s: sorted(s, key=lambda x: [t.name(y) for y in reversed(t.above(x))])                              # noqa: E731
    teams = [unit(x) for x in order(a.near) if t.units[x]["kind"] in ("department", "location", "team")]
    return {"username": a.me, "name": a.user["name"], "email": a.user.get("email"), "lang": a.user.get("lang") or "sq", "csrf": a.user.get("csrf"), "admin": a.admin, "test": config.TEST,
            "member": bool(a.memberships), "roles": [{"unit": t.name(m["unit_id"]), "role": m["role"], "ends_on": m["ends_on"]} for m in a.memberships],
            "teams": teams, "lead_of": sorted(a.give), "places": [x for x in teams if x["kind"] in ("location", "department")], "can_summary": bool(a.read), "can_create": bool(a.work | a.give), "unicorn": "unicorn.use" in (a.user.get("permissions") or []), "handles": bool(a.units & {r["team_id"] for r in db.q("SELECT team_id FROM request_routes")}), "can_shift": bool(routines.places(a)),
            "all_teams": [unit(x) for x in order(t.units) if t.units[x]["kind"] in ("department", "team", "location")],
            "types": service.request_types(), "mcp_writes": config.MCP_WRITES, "sharepoint": bool(config.SHAREPOINT_SITES), "tz": config.TZ}


# ---------------------------------------------------------------- the routes: (access, query or body, ids) → answer
GET = {
    "me": lambda a, q, i: me(a),
    "mine": lambda a, q, i: service.mine(a.member()),
    "tasks": lambda a, q, i: service.listing(a.member(), {k: v for k, v in q.items() if k not in ("limit", "offset")}, q.get("limit", 200), q.get("offset", 0)),
    "tasks/#": lambda a, q, i: {**service.detail(a.member(), i[0]), "in_day": personal.in_day(a, i[0])},
    "people": lambda a, q, i: [{"username": u, "name": n} for u, n in sorted(policy.takes(a.member(), service._team(a, q.get("team"))).items(), key=lambda x: x[1])]
              if service._team(a, q.get("team")) in a.near or a.give else [],
    "members": lambda a, q, i: sorted({(m["username"], m["name"]) for m in policy.members_on()}, key=lambda x: x[1]) if a.member().give else [],
    "shift": lambda a, q, i: routines.shift(a, q.get("place")),
    "routines": lambda a, q, i: routines.models(a),
    "projects": lambda a, q, i: service.projects(a.member(), q.get("status") or "active"),
    "projects/#": lambda a, q, i: service.project(a.member(), i[0]),
    "summary": lambda a, q, i: service.summary(a, q.get("unit"), q.get("days") or 7),
    "notifications": lambda a, q, i: notify.listing(a, q),
    "count": lambda a, q, i: {**(personal.counts(a) if a.memberships else {"unread": 0}), "drafts": len(proposals.listing(a)["items"]) if a.memberships else 0},
    "myday": lambda a, q, i: personal.my_day(a),
    "prefs": lambda a, q, i: personal.prefs(a),
    "lookup": lambda a, q, i: personal.lookup(a, q.get("q")),
    "labels": lambda a, q, i: personal.labels(a),
    "colleagues": lambda a, q, i: personal.colleagues(a, q.get("project")),
    "drafts": lambda a, q, i: proposals.listing(a),
    "drafts/#": lambda a, q, i: proposals.get(a, i[0]),
    "mcp-keys": lambda a, q, i: auth.keys(a.me),
    "integrations": lambda a, q, i: integrations.states(a),
    "admin": lambda a, q, i: admin.view(a),
    "test/emails": lambda a, q, i: _emails(),
}
POST = {
    "tasks": lambda a, b, i: service.create(a, b),
    "tasks/#/status": lambda a, b, i: service.set_status(a, i[0], b),
    "tasks/#/edit": lambda a, b, i: service.edit(a, i[0], b),
    "tasks/#/reopen": lambda a, b, i: service.reopen(a, i[0], b),
    "tasks/#/approve": lambda a, b, i: service.approve(a, i[0], b, True),
    "tasks/#/return": lambda a, b, i: service.approve(a, i[0], b, False),
    "tasks/#/comments": lambda a, b, i: service.comment(a, i[0], b),
    "tasks/#/checklist": lambda a, b, i: service.add_check(a, i[0], b),
    "tasks/#/checklist/#": lambda a, b, i: service.set_check(a, i[0], i[1], b),
    "tasks/#/people": lambda a, b, i: service.follow(a, i[0], b),
    "tasks/#/links": lambda a, b, i: integrations.add_link(a, i[0], b),
    "tasks/#/links/#/remove": lambda a, b, i: integrations.remove_link(a, i[0], i[1]),
    "tasks/#/proofs": lambda a, b, i: routines.add_proof(a, i[0], b, _photo(b)),
    "tasks/#/submit": lambda a, b, i: routines.submit(a, i[0], b),
    "tasks/#/accept": lambda a, b, i: service.accept(a, i[0], b),
    "tasks/#/resolve": lambda a, b, i: service.resolve(a, i[0], b),
    "tasks/#/confirm": lambda a, b, i: service.confirm(a, i[0], b),
    "tasks/#/reroute": lambda a, b, i: service.reroute(a, i[0], b),
    "requests": lambda a, b, i: service.open_request(a, b),
    "handovers": lambda a, b, i: routines.hand_over(a, b),
    "handovers/#/receive": lambda a, b, i: routines.receive(a, i[0]),
    "routines": lambda a, b, i: routines.save_model(a, b),
    "routines/#": lambda a, b, i: routines.save_model(a, b, i[0]),
    "projects": lambda a, b, i: service.save_project(a, b),
    "projects/#": lambda a, b, i: service.save_project(a, b, i[0]),
    "notifications": lambda a, b, i: notify.mark(a, b),
    "myday": lambda a, b, i: personal.set_day(a, b),
    "prefs": lambda a, b, i: personal.save_pref(a, b),
    "bulk": lambda a, b, i: personal.bulk(a.member(), b),
    "tasks/#/ack": lambda a, b, i: personal.ack(a, i[0]),
    "tasks/#/nudge": lambda a, b, i: personal.nudge(a, i[0], b),
    "tasks/#/checklist/#/promote": lambda a, b, i: personal.promote(a, i[0], i[1]),
    "drafts": lambda a, b, i: proposals.draft(a, service_draft(b), via="web"),
    "drafts/#/confirm": lambda a, b, i: proposals.confirm(a, i[0], b),
    "drafts/#/reject": lambda a, b, i: proposals.reject(a, i[0]),
    "mcp-keys": lambda a, b, i: auth.new_key(a.member().me, b.get("label"), b.get("days") or 90),
    "mcp-keys/#/revoke": lambda a, b, i: auth.revoke_key(a.me, i[0]) or {"ok": True},
    "integrations/retry/#": lambda a, b, i: integrations.retry(a, i[0]),
    "admin/people": lambda a, b, i: admin.add_person(a, b),
    "admin/memberships": lambda a, b, i: admin.add_membership(a, b),
    "admin/memberships/#/end": lambda a, b, i: admin.end_membership(a, i[0], b),
    "admin/units": lambda a, b, i: admin.save_unit(a, b),
    "admin/routes": lambda a, b, i: admin.save_route(a, b),
    "test/teams": lambda a, b, i: _sim(b),
    "test/email-draft": lambda a, b, i: _email_draft(a, b),
}
# a new key's secret is shown once and never kept, so its answer is not stored for retries
NOT_KEPT = {"mcp-keys"}


def service_draft(b):
    return {**b, "idempotency_key": b.get("idempotency_key") or secrets.token_hex(8)}


def _test_only():
    if not config.TEST:
        raise missing()


def _emails():
    _test_only()
    import seed_demo
    return seed_demo.EMAILS


def _email_draft(a, b):
    """The simulated mailbox: the person picks an email and gets a draft."""
    m = next((x for x in _emails() if x["message_id"] == b.get("message_id")), None)
    if not m:
        raise missing()
    return proposals.from_email(a, {k: m[k] for k in ("message_id", "from", "received_at", "subject", "web_link")} |
                                {"description": m["body"], "due_at": service.local_end(m["days"])}, via="web")


def _sim(b):
    _test_only()
    integrations.sim["down"] = bool(b.get("down"))
    return {"down": integrations.sim["down"], "sent": len(integrations.sim["sent"])}


def _photo(b):
    if not b.get("photo"):
        return None
    try:
        return base64.b64decode(str(b["photo"]).split(",", 1)[-1], validate=True)
    except (binascii.Error, ValueError):
        raise bad("bad_photo", "Fotoja nuk u lexua.") from None


def find(table, path):
    parts = path.split("/")
    ids = [p for p in parts if p.isdigit()]
    return table.get("/".join("#" if p.isdigit() else p for p in parts)), ids


class Handler(BaseHTTPRequestHandler):
    server_version = "RHG-Work"
    sys_version = ""

    def log_message(self, *_a):
        pass

    def _send(self, status, body, ctype="application/json; charset=utf-8", extra=()):
        data = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False).encode()
        zipped = len(data) > 4096 and "gzip" in (self.headers.get("Accept-Encoding") or "") and not ctype.startswith("image/")
        if zipped:
            data = gzip.compress(data, 5)
        self.send_response(status)
        for k, v in (("Content-Type", ctype), ("Content-Length", str(len(data))), ("X-Content-Type-Options", "nosniff"), ("Referrer-Policy", "same-origin"),
                     ("Content-Security-Policy", CSP), *([("Content-Encoding", "gzip"), ("Vary", "Accept-Encoding")] if zipped else []), *extra):
            self.send_header(k, v)
        if not any(k == "Cache-Control" for k, _ in extra):
            self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def _cookie(self):
        name = "rhg_work_test" if config.TEST else config.COOKIE_NAME
        for part in (self.headers.get("Cookie") or "").split(";"):
            k, _, v = part.strip().partition("=")
            if k == name:
                return v
        return None

    def _body(self):
        try:
            n = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            raise bad("bad_body", "Kërkesa nuk u lexua.") from None
        if not 0 <= n <= MAX_BODY:
            self.close_connection = True
            raise WorkError(413, "too_long", "Kërkesa është shumë e madhe.")
        raw = self.rfile.read(n)
        try:
            v = json.loads(raw or b"{}")
        except ValueError:
            raise bad("bad_body", "Kërkesa nuk u lexua.") from None
        if not isinstance(v, (dict, list)):
            raise bad("bad_body", "Kërkesa nuk u lexua.")
        return v, raw

    def _run(self, fn):
        try:
            fn()
        except WorkError as exc:
            self._send(exc.status, {"error": exc.message, "code": exc.code, **exc.extra})
        except sqlite3.OperationalError as exc:
            print(f"[db] {exc!r}", file=sys.stderr)
            self._send(503, {"error": "Të dhënat nuk janë të disponueshme tani. Provo përsëri.", "code": "busy"})
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception:                                     # noqa: BLE001
            traceback.print_exc()                             # the detail stays in the log
            self._send(500, {"error": "Diçka nuk shkoi. Provo përsëri.", "code": "server"})

    # ------------------------------------------------------------ GET
    def do_GET(self):
        self._run(self._get)

    def _get(self):
        u = urlparse(self.path)
        if u.path == "/health":
            db.one("SELECT 1")
            self._send(200, {"ok": True})
            return
        if u.path == "/mcp":
            self._send(405, {"error": "POST"}, extra=[("Allow", "POST")])
            return
        if not u.path.startswith("/api/"):
            self._static(u.path)
            return
        path = u.path[5:]
        if path == "test/people":
            _test_only()
            t = policy.Tree()
            ms = policy.members_on()
            self._send(200, [{"username": p["username"], "name": p["name"], "roles": [{"unit": t.name(m["unit_id"]), "role": m["role"]} for m in ms if m["username"] == p["username"]]}
                             for p in db.q("SELECT * FROM people WHERE demo=1 AND active=1 ORDER BY rowid")])
            return
        a = policy.Access(auth.by_session(self._cookie()))
        q = {k: v[0] for k, v in parse_qs(u.query).items()}
        if path == "export":
            self._send(200, service.export_csv(a.member(), q).encode(), "text/csv; charset=utf-8", [("Content-Disposition", 'attachment; filename="rhg-work.csv"')])
            return
        fn, ids = find(GET, path)
        if path.startswith("proofs/") and ids:
            mime, data = routines.read_proof(a, ids[0])
            self._send(200, data, mime, [("Cache-Control", "private, no-store")])
            return
        if not fn:
            raise missing()
        self._send(200, fn(a, q, ids))

    def _static(self, path):
        rel = path.lstrip("/") or "index.html"
        f = (STATIC / rel).resolve()
        if not f.is_relative_to(STATIC.resolve()) or not f.is_file() or f.suffix not in TYPES:
            raise missing()
        data = f.read_bytes()
        tag = f'"{hashlib.sha256(data).hexdigest()[:16]}"'
        if self.headers.get("If-None-Match") == tag:
            self.send_response(304)
            self.send_header("ETag", tag)
            self.end_headers()
            return
        self._send(200, data, TYPES[f.suffix], [("ETag", tag), ("Cache-Control", "no-cache")])

    # ------------------------------------------------------------ POST
    def do_POST(self):
        self._run(self._post)

    def _post(self):
        path = urlparse(self.path).path
        b, raw = self._body()
        if path == "/mcp":
            self._mcp(b)
            return
        if not isinstance(b, dict) or not path.startswith("/api/"):
            raise missing()
        path = path[5:]
        if path == "test/login":
            _test_only()
            token = auth.test_login(str(b.get("username")))
            self._send(200, {"ok": True}, extra=[("Set-Cookie", f"rhg_work_test={token}; Path=/; HttpOnly; SameSite=Lax")])
            return
        user = auth.by_session(self._cookie())
        a = policy.Access(user)
        if not secrets.compare_digest(self.headers.get("X-CSRF-Token") or "", user.get("csrf") or secrets.token_hex(8)):
            raise WorkError(403, "csrf", "Rifresko faqen dhe provo përsëri.")
        fn, ids = find(POST, path)
        if not fn:
            raise missing()
        key = None if path in NOT_KEPT else self.headers.get("Idempotency-Key")
        self._send(200, service.once(a, key, hashlib.sha256(path.encode() + b"\n" + raw).hexdigest(), lambda: fn(a, b, ids)))

    def _mcp(self, msg):
        """A person's key, or (from Pulse, with the service token) the session of the person who is asking. The browser's
        cookie is not accepted here."""
        h = self.headers
        if h.get("Origin") and urlparse(h["Origin"]).netloc != urlparse(config.PUBLIC_URL).netloc:
            raise WorkError(403, "origin", "Origjina nuk lejohet.")
        scheme, _, key = (h.get("Authorization") or "").partition(" ")
        if scheme.lower() == "bearer":
            user = auth.by_key(key.strip())
        elif config.SERVICE_TOKEN and secrets.compare_digest(h.get("X-Service-Token") or "", config.SERVICE_TOKEN):
            user = auth.by_session(h.get("X-Session-Token"))
        else:
            user = None
        if not user:
            self._send(401, {"error": "Çelësi mungon, ka skaduar ose është hequr.", "code": "signed_out"}, extra=[("WWW-Authenticate", "Bearer")])
            return
        out = mcp.handle(user, msg)
        if out is None:
            self._send(202, b"")
        else:
            self._send(200, out)


def main():
    if config.TEST:
        if os.environ.get("IDENTITY_URL") or config.APP_HOST not in ("127.0.0.1", "localhost") and not os.environ.get("WORK_TEST_HOST_OK"):
            sys.exit("Mjedisi i testimit nuk ka fjalëkalim: nuk niset i lidhur me Pulse ose i hapur në rrjet.")
    elif not config.SERVICE_TOKEN and "--load-org" not in sys.argv:
        sys.exit("Mungon SERVICE_TOKEN: RHG Work nuk mund t'i verifikojë sesionet e Pulse.")
    db.connect()
    if "--load-org" in sys.argv:
        print("Njësi në strukturë:", org.load(sys.argv[sys.argv.index("--load-org") + 1]))
        return
    if config.TEST:
        import seed_demo
        seed_demo.load()
    integrations.start()
    srv = ThreadingHTTPServer((config.APP_HOST, config.APP_PORT), Handler)
    srv.daemon_threads = True
    print(f"RHG Work ({config.ENV}) http://{config.APP_HOST}:{config.APP_PORT}", flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
