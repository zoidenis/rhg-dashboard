"""The seven scenarios of the brief, from the first tap to the end."""
import threading
import unittest
from datetime import datetime, timedelta, timezone

from base import Case, Person, auth, db, integrations

import routines


def hours(h):
    return (datetime.now(timezone.utc) + timedelta(hours=h)).strftime("%Y-%m-%dT%H:%M:%SZ")


class Scenarios(Case):
    def test_1_maintenance_request_from_phone_to_confirmation(self):
        lift, maint, tech = Person("demo.lift.manager"), Person("demo.maint.manager"), Person("demo.maint.tech")
        body = {"type": "maintenance", "place": self.unit("LIFT"), "title": "Dera e frigoriferit nuk mbyllet", "form": {"area": "kitchen", "impact": "stops"}, "priority": "urgent"}
        t = self.ok(lift.post("requests", body, key="phone-0001"))
        self.assertEqual((t["status"], t["team"], t["owner"]), ("new", "Mirëmbajtja", None))
        again = self.ok(lift.post("requests", body, key="phone-0001"))                 # the answer was lost; the phone tries again
        self.assertEqual(again["id"], t["id"])
        self.assertEqual(db.one("SELECT COUNT(*) n FROM tasks WHERE title=?", (body["title"],))["n"], 1)
        self.refused(lift.post("requests", {**body, "title": "Tjetër"}, key="phone-0001"), 409, "key_reused")
        self.assertIn(t["id"], [x["id"] for x in self.ok(maint.get("tasks?side=in&status=open"))["items"]])
        self.refused(tech.post(f"tasks/{t['id']}/accept", {"owner": "demo.maint.tech", "due_at": hours(5)}), 403)     # the team lead accepts
        self.refused(maint.post(f"tasks/{t['id']}/accept", {"owner": "demo.fin.manager", "due_at": hours(5)}), 400, "owner_not_in_team")
        t = self.ok(maint.post(f"tasks/{t['id']}/accept", {"owner": "demo.maint.tech", "due_at": hours(5), "version": t["version"]}))
        self.assertEqual((t["owner"], t["status"]), ("demo.maint.tech", "doing"))
        seen = self.ok(lift.get(f"tasks/{t['id']}"))
        self.assertEqual((seen["owner_name"], seen["status"], bool(seen["due_at"])), ("Luan Demo", "doing", True))
        self.refused(lift.post(f"tasks/{t['id']}/resolve", {"resolution": "x"}), 403)
        self.refused(tech.post(f"tasks/{t['id']}/status", {"status": "waiting"}), 400, "reason_required")
        self.refused(tech.post(f"tasks/{t['id']}/status", {"status": "waiting", "reason": "Pritet pjesa"}), 400, "waiting_on_required")
        self.ok(tech.post(f"tasks/{t['id']}/status", {"status": "waiting", "reason": "Pritet pjesa", "waiting_unit": self.unit("BLERJE")}))
        self.assertEqual(self.ok(lift.get(f"tasks/{t['id']}"))["waiting_on"], "Blerjet")
        self.ok(tech.post(f"tasks/{t['id']}/status", {"status": "doing"}))
        self.refused(tech.post(f"tasks/{t['id']}/status", {"status": "done"}), 400, "bad_move")                       # only the place closes it
        self.ok(tech.post(f"tasks/{t['id']}/resolve", {"resolution": "U ndërrua guarnicioni."}))
        self.refused(tech.post(f"tasks/{t['id']}/confirm"), 403)
        t = self.ok(lift.post(f"tasks/{t['id']}/reopen", {"reason": "Ende nuk mbyllet mirë"}))
        self.assertEqual((t["status"], t["reopened"]), ("doing", 1))
        self.ok(tech.post(f"tasks/{t['id']}/resolve", {"resolution": "U rregullua edhe mentesha."}))
        t = self.ok(lift.post(f"tasks/{t['id']}/confirm"))
        self.assertEqual((t["status"], t["confirmed_name"]), ("done", "Drita Demo"))
        self.assertEqual([h["action"] for h in t["history"]], ["created", "accepted", "status", "status", "resolved", "reopened", "resolved", "confirmed"])
        kinds = {n["kind"] for n in self.ok(lift.get("notifications"))["items"] if n["task_id"] == t["id"]}
        self.assertTrue({"accepted", "resolved"} <= kinds)

    def test_2_closing_routine_opens_one_corrective(self):
        lead, staff = Person("demo.salt.lead"), Person("demo.salt.staff")
        salt = self.unit("SALT")
        ts = [threading.Thread(target=routines.ensure) for _ in range(6)]
        [x.start() for x in ts]; [x.join() for x in ts]
        self.assertEqual(db.q("SELECT run_key,COUNT(*) n FROM tasks WHERE kind='routine' GROUP BY routine_id,context_id,run_day,shift HAVING n>1"), [])
        run = next(r for r in self.ok(lead.get(f"shift?place={salt}"))["routines"] if r["title"] == "Mbyllja e turnit")
        d = self.ok(lead.get(f"tasks/{run['id']}"))
        photo = next(c for c in d["checklist"] if c["proof"])
        bad = d["checklist"][0]
        for c in d["checklist"][1:]:
            self.ok(lead.post(f"tasks/{d['id']}/checklist/{c['id']}", {"state": "done"}))
        self.refused(lead.post(f"tasks/{d['id']}/checklist/{bad['id']}", {"state": "problem"}), 400, "reason_required")
        self.ok(lead.post(f"tasks/{d['id']}/checklist/{bad['id']}", {"state": "problem", "note": "Termometri nuk punon"}))
        self.refused(lead.post(f"tasks/{d['id']}/submit", {"confirm_open": True}), 400, "proof_required")
        jpg = "data:image/jpeg;base64,/9j/4AAQSkZJRg=="
        self.refused(lead.post(f"tasks/{d['id']}/proofs", {"photo": "data:image/jpeg;base64,PGh0bWw+", "item_id": photo["id"]}), 400, "bad_photo")
        pr = self.ok(lead.post(f"tasks/{d['id']}/proofs", {"photo": jpg, "item_id": photo["id"]}))["proofs"][0]
        self.assertEqual(lead.get(f"proofs/{pr['id']}")[0], 200)
        self.assertEqual(Person("demo.opa.manager").get(f"proofs/{pr['id']}")[0], 404)
        self.refused(lead.post(f"tasks/{d['id']}/submit"), 400, "open_items")
        res = []
        ts = [threading.Thread(target=lambda: res.append(lead.post(f"tasks/{d['id']}/submit", {"confirm_open": True}))) for _ in range(5)]
        [x.start() for x in ts]; [x.join() for x in ts]
        self.assertEqual([r[0] for r in res], [200] * 5)
        got = db.q("SELECT * FROM tasks WHERE parent_id=?", (d["id"],))
        self.assertEqual([(g["title"], g["owner"], g["kind"]) for g in got], [(bad["text"], "demo.salt.manager", "corrective")])
        self.assertIn(d["code"], [h["note"] or "" for h in self.ok(Person("demo.salt.manager").get(f"tasks/{got[0]['id']}"))["history"]][0])
        # handover: signed by its author, received by someone else
        s = self.ok(lead.post("handovers", {"place": salt, "shift": "Mbrëmje", "note": "Termometri për t'u ndërruar"}))
        h = s["handovers"][0]
        self.refused(lead.post(f"handovers/{h['id']}/receive"), 400, "own_handover")
        self.refused(lead.post("handovers", {"place": salt, "shift": "Mbrëmje", "note": "përsëri"}), 400, "handed_over")
        h = self.ok(staff.post(f"handovers/{h['id']}/receive"))["handovers"][0]
        self.assertEqual((h["author_name"], h["received_name"]), ("Gent Demo", "Sara Demo"))

    def test_3_menu_project_each_sees_their_part(self):
        mkt, purch, salt, staff, opa = (Person(x) for x in ("demo.mkt.manager", "demo.purch.staff", "demo.salt.manager", "demo.salt.staff", "demo.opa.manager"))
        p = next(x for x in self.ok(mkt.get("projects")) if x["name"].startswith("Menuja e re"))
        teams = lambda who: sorted({t["team"] for t in self.ok(who.get(f"tasks?project={p['id']}"))["items"]})      # noqa: E731
        self.assertEqual(teams(mkt), ["Blerjet", "Kuzhina", "Marketingu"])
        self.assertEqual(teams(purch), ["Blerjet"])
        self.assertEqual(teams(salt), ["Kuzhina"])
        v = self.ok(purch.get(f"projects/{p['id']}"))
        self.assertEqual((v["tasks"], v["partial"]), (1, True))                      # told that the view is partial, not how much is missing
        self.assertEqual(teams(staff), [])
        self.refused(opa.get(f"projects/{p['id']}"), 404)

    def test_4_email_draft_confirm_teams(self):
        s = Person("demo.salt.manager")
        n0, sent0 = db.one("SELECT COUNT(*) n FROM tasks")["n"], len(integrations.sim["sent"])
        d = self.ok(s.post("test/email-draft", {"message_id": "demo-mail-1"}))
        self.assertEqual(d["title"] if "title" in d else d["fields"]["title"], "Oferta për karriget e tarracës")
        self.assertTrue({"owner", "team_id", "due_at"} <= set(d["verify"]))
        self.assertIn("oferta@demo.invalid", d["source_note"])
        self.assertEqual(db.one("SELECT COUNT(*) n FROM tasks")["n"], n0)               # nothing yet
        self.assertEqual(self.ok(s.post("test/email-draft", {"message_id": "demo-mail-1"}))["id"], d["id"])
        self.refused(Person("demo.lift.manager").post(f"drafts/{d['id']}/confirm", {}), 404)
        r = self.ok(s.post(f"drafts/{d['id']}/confirm", {"team_id": self.unit("SALT"), "owner": "demo.salt.lead"}))
        self.assertEqual(self.ok(s.post(f"drafts/{d['id']}/confirm", {"team_id": self.unit("SALT")}))["result"]["id"], r["result"]["id"])
        self.assertEqual(db.one("SELECT COUNT(*) n FROM tasks")["n"], n0 + 1)
        t = self.ok(s.get(f"tasks/{r['result']['id']}"))
        self.assertEqual((t["source"], [x["url"] for x in t["links"]]), ("outlook", ["https://outlook.office.com/mail/demo-1"]))
        integrations.flush(); integrations.flush()
        new = [c for c in integrations.sim["sent"][sent0:] if t["code"] in str(c)]
        self.assertEqual(len(new), 1)
        self.assertNotIn(t["title"], str(new))                                          # a channel gets the code and the link only

    def test_5_restricted_task_is_closed_on_every_way(self):
        fin, salt, lift, coo, adm = (Person(x) for x in ("demo.fin.manager", "demo.salt.manager", "demo.lift.manager", "demo.coo", "demo.admin"))
        word = "zanzibar"
        t = self.ok(fin.post("tasks", {"title": f"Rast i ndjeshëm {word}", "team_id": self.unit("FIN"), "due_at": hours(-1), "restricted": True, "participants": ["demo.opa.manager"]}))
        self.assertEqual(self.ok(Person("demo.opa.manager").get(f"tasks/{t['id']}"))["id"], t["id"])       # named on it
        for p in (salt, lift, coo, adm):
            with self.subTest(p.username):
                self.refused(p.get(f"tasks/{t['id']}"), 404)
                self.refused(p.post(f"tasks/{t['id']}/comments", {"text": "x"}), 404)
                self.refused(p.post(f"tasks/{t['id']}/people", {"username": p.username}), 404)
                self.assertEqual(self.ok(p.get(f"tasks?q={word}"))["total"], 0)
                self.assertNotIn(word, p.get("export")[1].decode())
                self.assertEqual(p.mcp("get_task", task=t["code"])[1]["code"], "not_found")
                self.assertNotIn(t["code"], str(p.mcp("get_overdue_and_blocked_work")))
                self.assertEqual(p.mcp("list_team_tasks", q=word)[1]["total"], 0)
                self.assertNotIn(t["code"], str(p.get("notifications")))
        a, b = self.ok(coo.get(f"summary?unit={self.unit('FIN')}")), self.ok(fin.get(f"summary?unit={self.unit('FIN')}"))
        tile = lambda s: next(x["value"] for x in s["tiles"] if x["key"] == "overdue")     # noqa: E731
        self.assertEqual(tile(a), tile(b) - 1)
        self.assertNotIn(t["code"], str(db.q("SELECT * FROM outbox")))
        self.refused(lift.get(f"tasks?team={self.unit('FIN')}&bogus=1"), 400, "bad_filter")

    def test_6_access_removed_and_teams_down(self):
        s, lead = Person("demo.lift.manager"), Person("demo.salt.lead")
        lift = self.unit("LIFT-SALLE")
        m = db.one("SELECT id FROM memberships WHERE username='demo.salt.lead' AND unit_id=?", (lift,))["id"]
        t = self.ok(s.post("tasks", {"title": "Provë e lejes", "team_id": lift, "owner": "demo.salt.lead", "due_at": hours(9)}))
        self.ok(lead.get(f"tasks/{t['id']}"))
        key = lead.mcp("get_task", task=t["code"])
        self.assertEqual(key[0], 200)
        self.ok(Person("demo.admin").post(f"admin/memberships/{m}/end"))
        self.refused(lead.get(f"tasks/{t['id']}"), 404)
        self.assertEqual(lead.mcp("get_task", task=t["code"])[1]["code"], "not_found")
        n = [x for x in self.ok(lead.get("notifications"))["items"] if x.get("hidden")]
        self.assertTrue(n and all(x["title"] is None for x in n))
        auth.test_rights("demo.lift.manager", [])                                            # Pulse takes work.use away
        self.refused(s.get("mine"), 403, "no_work")
        self.assertEqual(s.mcp("list_my_tasks")[1]["code"], "no_work")
        auth._test_rights.clear()
        self.refused(Person("demo.season").get("mine"), 403, "no_membership")                # the season is over
        # Teams down: the work goes on, the message waits and arrives once
        integrations.sim["down"] = True
        sent0 = len(integrations.sim["sent"])
        r = self.ok(s.post("requests", {"type": "maintenance", "place": self.unit("LIFT"), "title": "Llamba te hyrja", "form": {"area": "outside", "impact": "no"}}))
        integrations.flush()
        st = self.ok(Person("demo.admin").get("integrations"))
        teams = next(x for x in st["items"] if x["name"] == "teams")
        self.assertEqual(teams["state"], "simulated")
        self.assertIn("nuk përgjigjet", teams["last_error"])
        self.assertGreater(teams["queue"]["pending"], 0)
        integrations.sim["down"] = False
        for _ in range(3):
            db.run("UPDATE outbox SET next_at=? WHERE status='pending'", (db.now(),))
            integrations.flush()
        self.assertEqual(len([c for c in integrations.sim["sent"][sent0:] if r["code"] in str(c)]), 1)
        self.assertEqual(db.one("SELECT COUNT(*) n FROM tasks WHERE title='Llamba te hyrja'")["n"], 1)

    def test_7_unicorn_blocked_work_and_draft(self):
        s = Person("demo.salt.manager")
        got = s.mcp("get_overdue_and_blocked_work", place="SALT Tirana")[1]
        self.assertIn(("Presim ofertën e dytë", "Blerjet"), [(t["waiting_reason"], t.get("waiting_on")) for t in got["blocked"]["tasks"]])
        summ = s.mcp("get_location_work_summary", place="SALT Tirana")[1]
        self.assertEqual(summ["indicators"]["blocked"], got["blocked"]["total"])
        self.assertEqual(s.mcp("get_location_work_summary", place="LIFT Steak & Rooftop")[1]["code"], "place_unclear")
        n0 = db.one("SELECT COUNT(*) n FROM tasks")["n"]
        d = s.mcp("draft_task", title="Telefono Blerjet për perdet", team="SALT Tirana", due_at="2030-01-10", idempotency_key="uni-0001")[1]
        self.assertEqual((d["executed"], d["status"]), (False, "waiting_for_confirmation"))
        self.assertIn("due_at", d["check_these_fields"])
        c = s.mcp("create_task", title="Kontrollo perdet", team="SALT Tirana", owner="demo.salt.lead", due_at="2030-01-11", idempotency_key="uni-0002")[1]
        self.assertEqual((c["owner"], c["notifies"]), ("Gent Demo", ["Gent Demo", "Teams: SALT Tirana"]))
        self.assertEqual(db.one("SELECT COUNT(*) n FROM tasks")["n"], n0)
        self.refused(s._call("POST", f"/api/drafts/{c['proposal']}/confirm", {}, {"Authorization": "Bearer " + s.key}), 401)   # the key cannot confirm
        self.refused(s.post(f"drafts/{c['proposal']}/confirm", {}, csrf="x"), 403, "csrf")
        r = self.ok(s.post(f"drafts/{c['proposal']}/confirm", {}))
        self.assertEqual(db.one("SELECT COUNT(*) n FROM tasks")["n"], n0 + 1)
        again = s.mcp("create_task", title="Kontrollo perdet", team="SALT Tirana", owner="demo.salt.lead", due_at="2030-01-11", idempotency_key="uni-0002")[1]
        self.assertEqual((again["executed"], again["result"]["id"]), (True, r["result"]["id"]))
        # the right is asked again when confirming
        x = s.mcp("update_task_status", task=r["result"]["code"], status="cancelled", reason="Nuk duhet", idempotency_key="uni-0003")[1]
        db.run("UPDATE memberships SET role='staff' WHERE username='demo.salt.manager'")
        try:
            self.refused(s.post(f"drafts/{x['proposal']}/confirm", {}), 403, "forbidden")
        finally:
            db.run("UPDATE memberships SET role='manager' WHERE username='demo.salt.manager'")
        self.assertEqual(self.ok(s.get(f"tasks/{r['result']['id']}"))["status"], "new")


if __name__ == "__main__":
    unittest.main()
