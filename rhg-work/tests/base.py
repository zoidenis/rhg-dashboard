"""A real RHG Work server on a fresh demo database: the tests speak HTTP and MCP, as the phone and Unicorn do."""
import json
import os
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
os.environ.update(WORK_ENV="test", WORK_DATA_DIR=tempfile.mkdtemp(), WORK_SHAREPOINT_SITES="sites/RHG-Mirembajtje", WORK_TEAMS_DIGEST_AT="off",
                  WORK_TEAMS_WEBHOOKS='{"MIREMBAJTJE":"simulated://mirembajtje","SALT":"simulated://salt"}', WORK_MCP_WRITES="on")
os.environ.pop("IDENTITY_URL", None)
import auth  # noqa: E402
import db  # noqa: E402
import integrations  # noqa: E402
import seed_demo  # noqa: E402
import server  # noqa: E402

_srv = None


def start():
    global _srv
    if _srv is None:
        db.connect()
        seed_demo.load()
        _srv = server.ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        _srv.daemon_threads = True
        threading.Thread(target=_srv.serve_forever, daemon=True).start()
    return f"http://127.0.0.1:{_srv.server_port}"


class Person:
    def __init__(self, username):
        self.url, self.username = start(), username
        token = auth.test_login(username)
        self.cookie, self.csrf = f"rhg_work_test={token}", auth._test_sessions[token]["csrf"]
        self.key = None

    def _call(self, method, path, body=None, headers=None):
        req = urllib.request.Request(self.url + path, method=method, data=json.dumps(body).encode() if body is not None else None, headers=headers or {})
        try:
            with urllib.request.urlopen(req, timeout=20) as r:
                data, code = r.read(), r.status
        except urllib.error.HTTPError as exc:
            data, code = exc.read(), exc.code
        try:
            return code, json.loads(data)
        except ValueError:
            return code, data

    def get(self, path):
        return self._call("GET", "/api/" + path, headers={"Cookie": self.cookie})

    def post(self, path, body=None, key=None, csrf=None):
        h = {"Cookie": self.cookie, "X-CSRF-Token": csrf or self.csrf, "Content-Type": "application/json"}
        if key:
            h["Idempotency-Key"] = key
        return self._call("POST", "/api/" + path, body or {}, h)

    def mcp(self, tool, **args):
        if not self.key:
            self.key = auth.new_key(self.username, "test")["key"]
        code, out = self._call("POST", "/mcp", {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": tool, "arguments": args}},
                               {"Authorization": "Bearer " + self.key})
        if code != 200:
            return code, out
        return ("error" if out["result"]["isError"] else 200), out["result"]["structuredContent"]


class Case(unittest.TestCase):
    maxDiff = None

    @classmethod
    def setUpClass(cls):
        start()

    def setUp(self):
        integrations.sim["down"] = False
        auth._test_rights.clear()

    def ok(self, answer):
        code, out = answer
        self.assertEqual(code, 200, out)
        return out

    def refused(self, answer, code, why=None):
        self.assertEqual(answer[0], code, answer[1])
        if why:
            self.assertEqual(answer[1]["code"], why)
        return answer[1]

    def unit(self, code):
        return db.one("SELECT id FROM units WHERE code=?", (code,))["id"]
