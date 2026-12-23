"""RHG Work in production mode beside the real rhg-identity of this repo: sign-in, the session, the right work.use, a person
taken away, and Unicorn's tools (rhg-identity/work_mcp.py). Two processes, nothing simulated but the data."""
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent.parent
PW = "Prove-2026-Work"


def port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def http(method, url, body=None, headers=None):
    req = urllib.request.Request(url, method=method, data=json.dumps(body).encode() if body is not None else None, headers=headers or {})
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            return r.status, json.loads(r.read() or b"{}"), r.headers
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}"), e.headers


@unittest.skipUnless((REPO / "rhg-identity" / "server.py").exists(), "rhg-identity is not here")
class WithPulse(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp())
        shutil.copytree(REPO / "rhg-identity", cls.tmp / "id", ignore=shutil.ignore_patterns("data", ".env", "__pycache__", "tests"))
        ip, wp = port(), port()
        cls.id, cls.work = f"http://127.0.0.1:{ip}", f"http://127.0.0.1:{wp}"
        env = {k: v for k, v in os.environ.items() if not k.startswith(("WORK_", "ANTHROPIC"))} | {"SERVICE_TOKEN": "svc-test", "PYTHONUNBUFFERED": "1"}
        cls.env = env | {"WORK_ENV": "production", "WORK_DATA_DIR": str(cls.tmp / "w"), "IDENTITY_URL": cls.id, "APP_PORT": str(wp), "WORK_PUBLIC_URL": cls.work}
        work = str(REPO / "rhg-work" / "server.py")
        subprocess.run([sys.executable, work, "--load-org", str(REPO / "rhg-work" / "org_rhg.json")], env=cls.env, check=True, capture_output=True)
        cls.log = open(cls.tmp / "id.log", "w+")
        cls.ps = [subprocess.Popen([sys.executable, "server.py", "--no-browser"], cwd=cls.tmp / "id", env=env | {"APP_PORT": str(ip), "COOKIE_SECURE": "false", "WORK_URL": cls.work}, stdout=cls.log, stderr=cls.log),
                  subprocess.Popen([sys.executable, work], env=cls.env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)]
        for u in (cls.id + "/api/session", cls.work + "/health"):
            for _ in range(100):
                try:
                    http("GET", u); break
                except OSError:
                    time.sleep(.1)
        first = re.search(r"password: (\S+)", (cls.tmp / "id.log").read_text()).group(1)
        cls.admin = cls.sign_in("admin", first, PW)
        cls.role("Work person", ["work.use"])
        for u in ("ana", "ben", "eva"):
            cls.idp("/api/users", {"username": u, "name": u.title(), "email": u + "@rhg.al", "role": "Work person" if u != "eva" else "Viewer", "password": "Fillimi-2026-" + u})
        cls.ana, cls.ben, cls.eva = (cls.sign_in(u, "Fillimi-2026-" + u, PW) for u in ("ana", "ben", "eva"))

    @classmethod
    def tearDownClass(cls):
        for p in cls.ps:
            p.terminate(); p.wait()
        cls.log.close()
        shutil.rmtree(cls.tmp, ignore_errors=True)

    @classmethod
    def sign_in(cls, user, pw, new):
        def login(p):
            _c, b, h = http("POST", cls.id + "/api/login", {"username": user, "password": p}, {"Content-Type": "application/json"})
            return {"Cookie": h["Set-Cookie"].split(";")[0], "X-CSRF-Token": b["csrf"], "Content-Type": "application/json"}
        h = login(pw)
        http("POST", cls.id + "/api/password", {"current": pw, "new": new}, h)
        return login(new)

    @classmethod
    def idp(cls, path, body):
        code, out, _ = http("POST", cls.id + path, body, cls.admin)
        assert code == 200, out
        return out

    @classmethod
    def role(cls, name, perms):
        cls.idp("/api/roles", {"name": name, "permissions": perms, "department": "Other"})

    def w(self, who, path, body=None):
        code, out, _ = http("GET" if body is None else "POST", self.work + "/api/" + path, body, who)
        return code, out

    def test_pulse_session_opens_work(self):
        self.assertEqual(self.w({}, "me")[0], 401)
        self.assertEqual(self.w(self.eva, "me")[1]["code"], "no_work")                       # a Pulse account without the right
        self.assertEqual(self.w(self.ana, "mine")[1]["code"], "no_membership")
        for path in ("test/people", "test/emails"):                                            # the test doors do not exist here
            self.assertEqual(self.w(self.ana, path)[0], 404)
        self.assertEqual(self.w(self.admin, "test/login", {"username": "admin"})[0], 404)
        for u in ("ana", "ben"):
            self.assertEqual(self.w(self.admin, "admin/people", {"username": u + "@rhg.al" if u == "ben" else u})[0], 200)
        units = {u["code"]: u["id"] for u in self.w(self.admin, "admin")[1]["units"]}
        for u, unit in (("ana", "L-LIFT"), ("ben", "MIREMBAJTJE")):
            self.assertEqual(self.w(self.admin, "admin/memberships", {"username": u, "unit_id": units[unit], "role": "manager"})[0], 200)
        self.assertEqual(self.w(self.ben, "admin")[0], 403)
        code, t = self.w(self.ana, "requests", {"type": "maintenance", "place": units["L-LIFT"], "title": "Prova me Pulse", "form": {"area": "bar", "impact": "no"}})
        self.assertEqual((code, t.get("team")), (200, "Mirëmbajtja"), t)
        code, t = self.w(self.ben, f"tasks/{t['id']}/accept", {"owner": "ben", "due_at": "2030-01-01T12:00"})
        self.assertEqual((code, t["due_at"]), (200, "2030-01-01T11:00:00Z"))
        self.assertEqual(self.w(self.admin, f"tasks/{t['id']}")[1]["code"], "no_membership")  # configuring is not seeing
        self.unicorn(t)
        self.idp("/api/users/ben", {"active": False})
        time.sleep(21)                                                                       # the 20 s a session is remembered
        self.assertEqual(self.w(self.ben, "me")[0], 401)

    def unicorn(self, t):
        code = ("import json,sys,work_mcp;s,c=sys.argv[1:3];u={'permissions':['work.use']};names=[x['name'] for x in work_mcp.specs(u,s)];"
                "print(json.dumps([names,work_mcp.call(s,'work_get_task',{'task':c}),work_mcp.call(s,'work_draft_task',{'title':'Nga Unicorn','idempotency_key':'k-0001'}),"
                "work_mcp.call(s,'work_create_task',{'title':'x'}),work_mcp.specs({'permissions':[]},s)]))")
        env = self.env | {"WORK_URL": self.work}
        run = lambda who: json.loads(subprocess.run([sys.executable, "-c", code, who["Cookie"].split("=", 1)[1], t["code"]], cwd=self.tmp / "id", env=env, capture_output=True, text=True, check=True).stdout)   # noqa: E731
        names, task, draft, create, none = run(self.ana)
        self.assertIn("work_draft_task", names)
        self.assertNotIn("work_create_task", names)                                           # off until WORK_MCP_WRITES=on
        self.assertEqual(task["title"], "Prova me Pulse")
        self.assertEqual((draft["executed"], create["available"], none), (False, False, []))
        self.assertEqual([x["fields"]["title"] for x in self.w(self.ana, "drafts")[1]["items"]], ["Nga Unicorn"])
        self.assertEqual(run(self.admin)[1]["code"], "no_membership")                          # Unicorn sees what the person sees
        c, _o, _h = http("POST", self.work + "/mcp", {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}, self.ana)
        self.assertEqual(c, 401)                                                              # a browser's cookie is not a key


if __name__ == "__main__":
    unittest.main()
