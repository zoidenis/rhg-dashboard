"""Rules beside the scenarios: lists against indicators, simultaneous changes, Pulse's answers, links, times."""
import json
import re
import threading
import unittest
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlencode

from base import Case, Person, auth, db, integrations, seed_demo

import config
import org
import policy
import routines
import service
from test_scenarios import hours

ALL = [p[0] for p in seed_demo.PEOPLE if p[0] != "demo.season"]


class Lists(Case):
    def test_every_indicator_opens_its_own_list(self):
        for u in ("demo.coo", "demo.salt.manager", "demo.maint.manager", "demo.fin.manager"):
            p = Person(u)
            s = self.ok(p.get("summary?days=7"))
            self.assertEqual(s["state"], "complete")
            pairs = [(t["value"], t["filter"]) for t in s["tiles"]] + [(x["open"], x["filter"]) for x in s["load"]] + [(s["routines"]["due"], s["routines"]["filter_all"])]
            pairs.append((s["routines"]["due"] - s["routines"]["ontime"], s["routines"]["filter"]))
            for value, f in pairs:
                self.assertEqual(self.ok(p.get("tasks?" + urlencode(f)))["total"], value, (u, f))

    def test_my_tasks_shows_each_open_task_once(self):
        for u in ALL:
            p = Person(u)
            m = self.ok(p.get("mine"))["buckets"]
            seen = [t["id"] for b in ("overdue", "today", "week", "waiting", "later") for t in m[b]["items"]]
            self.assertEqual(len(seen), len(set(seen)), u)
            self.assertEqual(sorted(seen), sorted(t["id"] for t in self.ok(p.get("tasks?owner=me&status=open"))["items"]), u)

    def test_partial_summary_says_so(self):
        real = service.filters
        def broken(a, f=None):
            if (f or {}).get("run"):
                raise RuntimeError("no")
            return real(a, f)
        service.filters = broken
        try:
            s = self.ok(Person("demo.coo").get("summary"))
        finally:
            service.filters = real
        self.assertEqual((s["state"], s["missing"], s["routines"]), ("partial", ["routines"], None))

    def test_search_without_accents_and_formulas_in_export(self):
        s = Person("demo.salt.manager")
        self.ok(s.post("tasks", {"title": "=HYPERLINK(1) Çmimet e kafesë", "team_id": self.unit("SALT"), "due_at": hours(3)}))
        self.assertEqual(self.ok(s.get("tasks?q=cmimet%20kafese"))["total"], 1)
        self.assertEqual(self.ok(s.get("tasks?q=%25"))["total"], 0)
        self.assertIn("'=HYPERLINK", s.get("export?q=cmimet")[1].decode())


class Changes(Case):
    def test_old_copy_is_refused_and_ticks_do_not_collide(self):
        s, lead = Person("demo.salt.manager"), Person("demo.salt.lead")
        t = self.ok(s.post("tasks", {"title": "Dy veta", "team_id": self.unit("SALT"), "owner": "demo.salt.lead", "due_at": hours(3), "checklist": ["a", "b"]}))
        self.ok(s.post(f"tasks/{t['id']}/edit", {"priority": "high", "version": 1}))
        self.refused(lead.post(f"tasks/{t['id']}/edit", {"priority": "low", "version": 1}), 409, "changed")
        a, b = t["checklist"]
        res = []
        ts = [threading.Thread(target=lambda p=p, c=c: res.append(p.post(f"tasks/{t['id']}/checklist/{c['id']}", {"state": "done", "was": "open"})[0])) for p, c in ((s, a), (lead, b))]
        [x.start() for x in ts]; [x.join() for x in ts]
        self.assertEqual(res, [200, 200])
        self.refused(s.post(f"tasks/{t['id']}/checklist/{b['id']}", {"state": "problem", "note": "x", "was": "open"}), 409, "changed")

    def test_same_key_at_the_same_time_creates_one(self):
        s, res = Person("demo.salt.manager"), []
        b = {"title": "Një herë", "team_id": self.unit("SALT"), "due_at": hours(3)}
        ts = [threading.Thread(target=lambda: res.append(s.post("tasks", b, key="burst-0001")[1]["id"])) for _ in range(8)]
        [x.start() for x in ts]; [x.join() for x in ts]
        self.assertEqual(len(set(res)), 1)

    def test_approval_is_by_someone_else(self):
        m, st = Person("demo.purch.manager"), Person("demo.purch.staff")
        t = self.ok(m.post("tasks", {"title": "Me miratim", "team_id": self.unit("BLERJE"), "owner": "demo.purch.staff", "due_at": hours(3), "approver": "demo.purch.manager", "proof_required": True}))
        self.refused(st.post(f"tasks/{t['id']}/status", {"status": "done"}), 400, "bad_move")
        self.refused(st.post(f"tasks/{t['id']}/status", {"status": "review"}), 400, "proof_required")
        self.ok(st.post(f"tasks/{t['id']}/proofs", {"note": "Oferta te dosja"}))
        self.ok(st.post(f"tasks/{t['id']}/status", {"status": "review"}))
        self.refused(st.post(f"tasks/{t['id']}/approve"), 403)
        self.assertIn(t["id"], [x["id"] for x in self.ok(m.get("mine"))["buckets"]["approve"]["items"]])
        self.assertEqual(self.ok(m.post(f"tasks/{t['id']}/approve"))["status"], "done")

    def test_staff_do_not_give_work_and_audit_stays(self):
        st = Person("demo.salt.staff")
        self.refused(st.post("tasks", {"title": "x", "team_id": self.unit("SALT-KUZHINE"), "owner": "demo.salt.lead", "due_at": hours(1)}), 403)
        self.refused(st.post("tasks", {"title": "x", "team_id": self.unit("FIN"), "due_at": hours(1)}), 403)
        self.refused(st.get("summary"), 403)
        self.refused(st.get("admin"), 403)
        with self.assertRaises(Exception):
            db.run("DELETE FROM audit")

    def test_reroute_leaves_the_old_team(self):
        lift, maint = Person("demo.lift.manager"), Person("demo.maint.manager")
        t = self.ok(lift.post("requests", {"type": "maintenance", "place": self.unit("LIFT"), "title": "Ruteri nuk punon", "form": {"area": "bar", "impact": "slows"}}))
        self.assertEqual(self.ok(maint.post(f"tasks/{t['id']}/reroute", {"team_id": self.unit("IT"), "reason": "Është IT"}))["left"], True)
        self.refused(maint.get(f"tasks/{t['id']}"), 404)
        self.assertEqual(self.ok(lift.get(f"tasks/{t['id']}"))["team"], "IT")
        self.assertIn("accept", self.ok(Person("demo.admin").get(f"tasks/{t['id']}"))["actions"])

    def test_an_external_record_has_one_corrective(self):
        s = Person("demo.salt.manager")
        b = {"kind": "corrective", "title": "Temperatura 7 °C", "team_id": self.unit("SALT"), "due_at": hours(5), "source": "zenput", "source_ref": "form-991"}
        self.refused(s.post("tasks", b), 400, "source_link_required")
        b["source_url"] = "https://www.zenput.com/submission/991"
        t = self.ok(s.post("tasks", b))
        self.assertEqual(self.refused(s.post("tasks", b), 409, "source_exists")["task"]["id"], t["id"])


class Links(Case):
    def test_only_approved_sites(self):
        s = Person("demo.lift.manager")
        t = self.ok(s.post("tasks", {"title": "Me dokument", "team_id": self.unit("LIFT"), "due_at": hours(3)}))
        good = "https://revoal.sharepoint.com/:w:/r/sites/RHG-Mirembajtje/_layouts/15/Doc.aspx?sourcedoc=%7BABC-1%7D&action=edit"
        for bad, why in (("http://revoal.sharepoint.com/sites/RHG-Mirembajtje/a.docx", "bad_link"), ("https://evil.com/sites/RHG-Mirembajtje/a", "bad_link"),
                         ("https://revoal.sharepoint.com@evil.com/sites/RHG-Mirembajtje/a", "bad_link"), ("https://revoal.sharepoint.com/sites/RHG-HR-Payroll/a.xlsx", "site_not_allowed"),
                         ("https://revoal.sharepoint.com/sites/RHG-Mirembajtje/%2e%2e/RHG-HR/a", "bad_link"), ("javascript:alert(1)", "bad_link")):
            self.refused(s.post(f"tasks/{t['id']}/links", {"url": bad, "title": "x"}), 400, why)
        for _ in range(2):
            t = self.ok(s.post(f"tasks/{t['id']}/links", {"url": good, "title": "Udhëzimi"}))
        self.assertEqual([(x["title"], x["site"]) for x in t["links"]], [("Udhëzimi", "RHG-Mirembajtje")])


class Times(Case):
    def test_runs_follow_the_local_clock_and_the_season(self):
        self.assertEqual(routines._utc(datetime(2026, 7, 1).date(), "18:00", "Europe/Tirane"), "2026-07-01T16:00:00Z")
        self.assertEqual(routines._utc(datetime(2026, 12, 1).date(), "18:00", "Europe/Tirane"), "2026-12-01T17:00:00Z")
        r = {"active": 1, "weekdays": "12345", "closed_days": '["2026-12-25"]', "starts_on": "2026-06-01", "ends_on": None}
        u = {"active_from": "2026-05-15", "active_to": "2026-12-26"}
        day = lambda s: datetime.strptime(s, "%Y-%m-%d").date()                        # noqa: E731
        self.assertEqual([routines.works(r, u, day(d)) for d in ("2026-05-20", "2026-12-24", "2026-12-25", "2026-12-26", "2026-12-28")], [False, True, False, False, False])


    def test_a_run_nobody_closed_keeps_its_problem(self):
        t = db.one("SELECT * FROM tasks WHERE kind='routine' AND status='new' ORDER BY id DESC")
        c = db.one("SELECT * FROM checklist WHERE task_id=?", (t["id"],))
        db.run("UPDATE checklist SET state='problem',note='Rrjedh' WHERE id=?", (c["id"],))
        for _ in range(2):
            routines._expire(policy.Tree(), datetime.fromisoformat(t["due_at"].replace("Z", "+00:00")) + routines.timedelta(hours=40))
        self.assertEqual(db.one("SELECT status FROM tasks WHERE id=?", (t["id"],))["status"], "cancelled")
        self.assertEqual([x["title"] for x in db.q("SELECT title FROM tasks WHERE parent_id=?", (t["id"],))], [c["text"]])


class FakeIdentity(BaseHTTPRequestHandler):
    users, mode = {}, "ok"

    def log_message(self, *_):
        pass

    def do_POST(self):
        b = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        ok = self.headers.get("X-Service-Token") == "svc" and self.mode == "ok"
        out = {"user": self.users.get(b.get("token"))} if self.path.endswith("validate") else {"accounts": {e: self.users.get(e) for e in b.get("emails", [])}}
        self.send_response(200 if ok else 500)
        self.end_headers()
        self.wfile.write(json.dumps(out if ok else {}).encode())


class Pulse(Case):
    """Production sign-in, against a stand-in of rhg-identity that answers in its format."""

    def setUp(self):
        super().setUp()
        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), FakeIdentity)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.old = (config.TEST, config.IDENTITY_URL, config.SERVICE_TOKEN)
        config.TEST, config.IDENTITY_URL, config.SERVICE_TOKEN = False, f"http://127.0.0.1:{self.srv.server_port}", "svc"
        self.u = {"username": "ana", "name": "Ana", "email": "ana@rhg.al", "lang": "sq", "csrf": "c1", "permissions": ["work.use"], "scope": {"companies": "*", "locations": {}}}
        FakeIdentity.users, FakeIdentity.mode = {"tok": self.u, "ana": self.u, "rep": {**self.u, "report": True}}, "ok"
        auth.forget()

    def tearDown(self):
        config.TEST, config.IDENTITY_URL, config.SERVICE_TOKEN = self.old
        self.srv.shutdown()
        auth.forget()

    def test_sessions_keys_and_scope(self):
        self.assertIsNone(auth.by_session("other"))
        self.assertIsNone(auth.by_session("rep"))                         # a report session does not enter
        self.assertEqual(auth.by_session("tok")["username"], "ana")
        lift = self.unit("LIFT")
        db.insert("memberships", username="ana", unit_id=lift, role="manager", created_at=db.now(), created_by="t")
        db.run("UPDATE units SET company='SALT', bc_code='LIFT' WHERE id=?", (lift,))
        try:
            self.assertIn(lift, policy.Access(self.u).lead)
            cut = {**self.u, "scope": {"companies": ["SALT"], "locations": {"SALT": ["OPA1"]}}}
            self.assertEqual(policy.Access(cut).lead, set())              # Pulse's own restriction holds here
        finally:
            db.run("UPDATE units SET company=NULL, bc_code=NULL WHERE id=?", (lift,))
        k = auth.new_key("ana", "Unicorn")
        self.assertEqual(auth.by_key(k["key"])["username"], "ana")
        self.assertNotIn(k["key"], str(db.q("SELECT * FROM mcp_keys")))
        FakeIdentity.users = {}                                             # the account is disabled in Pulse
        auth.forget()
        self.assertIsNone(auth.by_key(k["key"]))
        self.assertIsNone(auth.by_session("tok"))
        FakeIdentity.users = {"ana": self.u}
        auth.forget()
        auth.revoke_key("ana", k["id"])
        self.assertIsNone(auth.by_key(k["key"]))

    def test_identity_down_refuses(self):
        FakeIdentity.mode = "down"
        with self.assertRaises(auth.IdentityDown):
            auth.by_session("tok")

    def test_simulated_channel_is_refused_in_production(self):
        with self.assertRaises(RuntimeError):
            integrations.send_teams("simulated://x", {"kind": "digest", "facts": [], "url": ""})
        with self.assertRaises(RuntimeError):
            integrations.send_teams("https://evil.com/hook", {"kind": "digest", "facts": [], "url": ""})


class Teams(Case):
    def test_lost_answer_is_not_sent_again_alone(self):
        real, calls = integrations.send_teams, []
        def lost(url, p):
            calls.append(1)
            raise integrations.Uncertain("timeout")
        db.run("UPDATE outbox SET status='sent' WHERE status='pending'")
        db.run("INSERT INTO outbox(channel,destination,dedupe,payload,next_at,created_at) VALUES('teams','SALT','lost-1','{}',?,?)", (db.now(), db.now()))
        integrations.send_teams = lost
        try:
            integrations.flush(); integrations.flush()
        finally:
            integrations.send_teams = real
        self.assertEqual((len(calls), db.one("SELECT status FROM outbox WHERE dedupe='lost-1'")["status"]), (1, "uncertain"))


class Files(unittest.TestCase):
    def test_org_file_loads(self):
        d = json.loads((config.BASE_DIR / "org_rhg.json").read_text(encoding="utf-8"))
        codes = re.findall(r'"code": "([^"]+)"', json.dumps(d))
        self.assertEqual(len(codes), len(set(codes)))
        self.assertTrue(all(r["team"] in codes for r in d["routes"]))
        self.assertTrue(callable(org.load))

    def test_words_in_both_languages(self):
        a, b = (json.loads((config.BASE_DIR / "static" / "i18n" / f"{x}.json").read_text(encoding="utf-8")) for x in ("sq", "en"))
        self.assertEqual(set(a), set(b))
        js = "".join(f.read_text(encoding="utf-8") for f in (config.BASE_DIR / "static").glob("*.js"))
        used = set(re.findall(r'\bt\("([\w.]+)"', js))
        self.assertEqual(sorted(k for k in used if k not in a and not (k.endswith(".") and any(x.startswith(k) for x in a))), [])


if __name__ == "__main__":
    unittest.main()
