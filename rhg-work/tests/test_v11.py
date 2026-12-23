"""RHG Work 1.1: the shared task model, private work, delegation, My Day, bulk changes, the inbox and the migration of 1.0 data.
The numbers in the names are the acceptance tests of the specification that need no screen (test_screens.py has the others)."""
import json
import sqlite3
import tempfile
import threading
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from base import HERE, Case, Person, db

import personal
import service


def hours(h):
    return (datetime.now(timezone.utc) + timedelta(hours=h)).strftime("%Y-%m-%dT%H:%M:%SZ")


class V11(Case):
    def setUp(self):
        super().setUp()
        self.boss, self.staff, self.other, self.coo = Person("demo.salt.manager"), Person("demo.salt.staff"), Person("demo.opa.manager"), Person("demo.coo")

    def give(self, title, h=30, **k):
        return self.ok(self.boss.post("tasks", {"title": title, "team_id": self.unit("SALT-KUZHINE"), "owner": "demo.salt.staff", "due_at": hours(h), **k}))

    def ids(self, who, query):
        return [x["id"] for x in self.ok(who.get("tasks?" + query))["items"]]

    def test_01_private_task_with_only_a_title(self):
        t = self.ok(self.staff.post("tasks", {"title": "Telefono dentistin", "private": True}))
        self.assertEqual((t["private"], t["owner"], t["team"], t["due_at"]), (1, "demo.salt.staff", None, None))
        self.assertIn(t["id"], self.ids(self.staff, "scope=private"))
        self.refused(self.staff.post("tasks", {"private": True}), 400)                                        # not even a title

    def test_02_five_in_a_row_and_a_retry_makes_no_sixth(self):
        for i in range(5):
            for _ in range(2):                                    # every answer is lost once and the browser tries again
                self.ok(self.staff.post("tasks", {"title": f"Radhë {i}", "private": True}, key=f"row-00000{i}"))
        self.assertEqual(db.one("SELECT COUNT(*) n FROM tasks WHERE title LIKE 'Radhë %'")["n"], 5)

    def test_03_to_05_delegation_shows_on_both_sides(self):
        t = self.give("Pastro filtrat")
        self.assertIn(t["id"], self.ids(self.staff, "scope=active"))
        self.assertIn(t["id"], self.ids(self.staff, "scope=assigned"))
        self.assertIn(t["id"], self.ids(self.boss, "scope=delegated&deleg=awaiting"))
        self.refused(self.boss.post(f"tasks/{t['id']}/ack"), 403)                                             # only the owner accepts
        x = self.ok(self.staff.post(f"tasks/{t['id']}/ack"))
        self.assertTrue(x["owner_accepted_at"])
        self.assertIn(t["id"], self.ids(self.boss, "scope=delegated&deleg=accepted"))
        self.refused(self.boss.post("tasks", {"title": "Pa afat", "team_id": self.unit("SALT-KUZHINE"), "owner": "demo.salt.staff"}), 400, "due_required")

    def test_06_my_day_is_a_layer(self):
        t = self.give("Për nesër", 60)
        n = db.one("SELECT COUNT(*) n FROM tasks")["n"]
        for _ in range(2):
            self.ok(self.staff.post("myday", {"task": t["id"], "on": True}))
        d = self.ok(self.staff.get("myday"))
        self.assertEqual([x["id"] for x in d["today"]].count(t["id"]), 1)
        self.assertEqual(db.one("SELECT COUNT(*) n FROM tasks")["n"], n)
        self.assertEqual(self.ok(self.staff.get(f"tasks/{t['id']}"))["due_at"], t["due_at"])
        self.assertNotIn(t["id"], [x["id"] for x in self.ok(self.boss.get("myday"))["today"]])                 # the day of the person, not of the task
        self.ok(self.staff.post("myday", {"task": t["id"], "on": False}))
        self.assertNotIn(t["id"], [x["id"] for x in self.ok(self.staff.get("myday"))["today"]])

    def test_06b_the_day_ends_at_five_in_a_restaurant_and_what_was_left_is_suggested(self):
        night = datetime(2027, 3, 10, 1, 30, tzinfo=timezone.utc)                                             # 02:30 in Tirana
        a, office = service_access("demo.salt.staff"), service_access("demo.fin.manager")
        self.assertEqual(personal.clock(a, night)[0], "2027-03-09")
        self.assertEqual(personal.clock(office, night)[0], "2027-03-10")
        t = self.give("E mbetur nga dje", 24 * 40)
        d = datetime.fromisoformat(personal.clock(a)[0])
        db.insert("my_day", username="demo.salt.staff", day=(d - timedelta(days=1)).date().isoformat(), task_id=t["id"])
        s = next(x for x in self.ok(self.staff.get("myday"))["suggestions"] if x["id"] == t["id"])
        self.assertEqual(s["why"], "left")

    def test_07_deadline_keeps_its_history(self):
        t = self.give("Afati lëviz", 2)
        db.run("UPDATE tasks SET due_at=?, original_due=? WHERE id=?", (hours(-49), hours(-49), t["id"]))      # two days late
        first = db.one("SELECT original_due FROM tasks WHERE id=?", (t["id"],))["original_due"]
        x = self.ok(self.boss.post(f"tasks/{t['id']}/edit", {"due_at": hours(48), "version": t["version"]}))
        self.assertEqual((x["original_due"], x["due_changes"], x["days_late"]), (first, 1, 0))
        self.assertGreaterEqual(x["days_late_original"], 2)                                                   # the new date does not erase the lateness
        self.assertEqual(len(x["deadlines"]), 1)
        self.assertEqual(x["deadlines"][0]["from"], first)

    def test_10_subtasks_move_the_parent(self):
        t = self.give("Përgatit banaket", checklist=["Lista"])
        s = [self.ok(self.staff.post("tasks", {"title": f"Pjesa {i}", "subtask_of": t["id"]})) for i in range(2)]
        self.refused(self.staff.post("tasks", {"title": "Shumë thellë", "subtask_of": s[0]["id"]}), 400, "subtask_depth")
        self.refused(self.staff.post(f"tasks/{t['id']}/status", {"status": "done"}), 400, "open_subtasks")
        self.ok(self.staff.post(f"tasks/{s[0]['id']}/status", {"status": "done"}))
        x = self.ok(self.staff.get(f"tasks/{t['id']}"))
        self.assertEqual((x["subtasks"], x["subtasks_done"]), (2, 1))
        x = self.ok(self.staff.post(f"tasks/{t['id']}/checklist/{x['checklist'][0]['id']}/promote"))
        self.assertEqual((x["subtasks"], x["checks"]), (3, 0))
        self.ok(self.boss.post(f"tasks/{t['id']}/edit", {"free_close": True, "version": x["version"]}))
        self.ok(self.staff.post(f"tasks/{t['id']}/status", {"status": "done"}))                                # the rule is the manager's to loosen

    def test_11_review_reaches_the_approver(self):
        t = self.give("Me miratim", approver="demo.salt.manager")
        self.refused(self.staff.post(f"tasks/{t['id']}/status", {"status": "done"}), 400, "bad_move")
        self.ok(self.staff.post(f"tasks/{t['id']}/status", {"status": "review"}))
        x = self.ok(self.boss.get(f"tasks/{t['id']}"))
        self.assertIn("approve", x["actions"])
        self.assertIn(t["id"], self.ids(self.boss, "scope=delegated&deleg=review"))
        self.assertEqual(self.ok(self.boss.post(f"tasks/{t['id']}/approve", {"version": x["version"]}))["status"], "done")

    def test_12_private_is_private_everywhere(self):
        t = self.ok(self.staff.post("tasks", {"title": "Zzprivatezz rroga", "private": True, "labels": ["zzlabelzz"]}))
        for who in (self.boss, self.coo, Person("demo.admin")):
            self.refused(who.get(f"tasks/{t['id']}"), 404)
            self.assertEqual(self.ids(who, "q=Zzprivatezz"), [])
            self.assertEqual(self.ok(who.get("lookup?q=Zzprivatezz"))["tasks"], [])
            self.assertNotIn("zzlabelzz", self.ok(who.get("labels")))
            self.assertNotIn("Zzprivatezz", json.dumps(who.mcp("search_tasks", query="Zzprivatezz")))
            self.assertNotIn(b"Zzprivatezz", who.get("export")[1])
            self.refused(who.post(f"tasks/{t['id']}/comments", {"text": "x"}), 404)
        before = self.ok(self.boss.get(f"summary?unit={self.unit('SALT')}"))["tiles"]
        self.ok(self.staff.post("tasks", {"title": "Tjetër private", "private": True}))
        self.assertEqual(self.ok(self.boss.get(f"summary?unit={self.unit('SALT')}"))["tiles"], before)
        self.refused(self.staff.post(f"tasks/{t['id']}/edit", {"owner": "demo.salt.manager", "version": t["version"]}), 400)
        self.ok(self.staff.post(f"tasks/{t['id']}/people", {"username": "demo.salt.manager", "on": True}))        # shared by its owner, with one person
        self.ok(self.boss.get(f"tasks/{t['id']}"))
        self.refused(self.coo.get(f"tasks/{t['id']}"), 404)
        self.ok(self.staff.post(f"tasks/{t['id']}/people", {"username": "demo.salt.manager", "on": False}))
        self.refused(self.boss.get(f"tasks/{t['id']}"), 404)

    def test_16_two_editors(self):
        t = self.give("Dy redaktorë")
        self.ok(self.boss.post(f"tasks/{t['id']}/edit", {"title": "Dy redaktorë (A)", "version": t["version"]}))
        e = self.refused(self.boss.post(f"tasks/{t['id']}/edit", {"title": "Dy redaktorë (B)", "version": t["version"]}), 409, "changed")
        self.assertTrue(e)
        self.assertEqual(self.ok(self.boss.get(f"tasks/{t['id']}"))["title"], "Dy redaktorë (A)")

    def test_bulk_saves_what_it_can_and_lists_the_rest(self):
        a, b, c = self.give("Grup 1"), self.give("Grup 2"), self.ok(self.staff.post("tasks", {"title": "Imja", "private": True}))
        r = self.ok(self.boss.post("bulk", {"items": [{"id": a["id"], "version": a["version"]}, {"id": b["id"], "version": b["version"] + 5}, {"id": c["id"], "version": 1}],
                                            "change": {"priority": "urgent"}}))
        self.assertEqual(r["done"], [a["id"]])
        self.assertEqual([x["code"] for x in r["refused"]], ["changed", "not_found"])
        self.assertEqual(self.ok(self.boss.get(f"tasks/{b['id']}"))["priority"], "normal")
        self.refused(self.boss.post("bulk", {"items": [{"id": a["id"]}], "change": {"title": "x"}}), 400)

    def test_nudge_once_an_hour_and_the_answer_clears_it(self):
        t = self.give("Kërko përditësim")
        self.refused(self.staff.post(f"tasks/{t['id']}/nudge", {"kind": "update"}), 403)
        self.ok(self.boss.post(f"tasks/{t['id']}/nudge", {"kind": "update"}))
        self.refused(self.boss.post(f"tasks/{t['id']}/nudge", {"kind": "update"}), 409, "nudged")
        self.assertIn("update_request", [n["kind"] for n in self.ok(self.staff.get("notifications"))["items"] if n["task_id"] == t["id"]])
        self.assertIn(t["id"], self.ids(self.boss, "scope=delegated&deleg=noreply"))
        self.ok(self.staff.post(f"tasks/{t['id']}/comments", {"text": "Nesër në mëngjes"}))
        self.assertNotIn(t["id"], self.ids(self.boss, "scope=delegated&deleg=noreply"))
        self.refused(self.boss.post(f"tasks/{t['id']}/nudge", {"kind": "escalate"}), 400, "reason_required")

    def test_repeat_makes_one_next(self):
        t = self.ok(self.staff.post("tasks", {"title": "Çdo javë", "private": True, "due_at": hours(5), "repeat": {"every": "week"}}))
        self.ok(self.staff.post(f"tasks/{t['id']}/status", {"status": "done"}))
        self.ok(self.staff.post(f"tasks/{t['id']}/status", {"status": "doing"}))
        self.ok(self.staff.post(f"tasks/{t['id']}/status", {"status": "done"}))
        nxt = db.q("SELECT * FROM tasks WHERE repeat_of=?", (t["id"],))
        self.assertEqual(len(nxt), 1)
        self.assertEqual((nxt[0]["private"], nxt[0]["owner"], nxt[0]["status"]), (1, "demo.salt.staff", "new"))
        n = service.next_due
        at = datetime(2027, 1, 31, 20, tzinfo=timezone.utc)
        feb = n("2027-01-31T16:00:00Z", {"every": "month", "n": 1, "day": 31}, at)
        self.assertEqual(feb, "2027-02-28T16:00:00Z")
        self.assertEqual(n(feb, {"every": "month", "n": 1, "day": 31}, datetime(2027, 3, 1, tzinfo=timezone.utc)), "2027-03-31T15:00:00Z")    # 31 again; summer time, same clock
        self.assertEqual(n("2027-01-29T16:00:00Z", {"every": "weekday", "n": 1}, datetime(2027, 1, 29, 17, tzinfo=timezone.utc)), "2027-02-01T16:00:00Z")

    def test_blocked_needs_a_reason_and_waiting_a_name(self):
        t = self.give("E bllokuar")
        self.refused(self.staff.post(f"tasks/{t['id']}/status", {"status": "blocked"}), 400, "reason_required")
        x = self.ok(self.staff.post(f"tasks/{t['id']}/status", {"status": "blocked", "reason": "S'ka energji"}))
        self.assertEqual((x["status"], x["waiting_reason"]), ("blocked", "S'ka energji"))
        self.assertIn(t["id"], self.ids(self.staff, "scope=waiting"))
        self.assertIn(t["id"], self.ids(self.boss, "scope=delegated&deleg=blocked"))

    def test_mentions_replies_and_the_inbox(self):
        t = self.give("Me përmendje")
        self.refused(self.staff.post(f"tasks/{t['id']}/comments", {"text": "@Ilir", "mentions": ["demo.opa.manager"]}), 400, "mention_unseen")
        c = self.ok(self.staff.post(f"tasks/{t['id']}/comments", {"text": "@Elira shiko", "mentions": ["demo.salt.manager"]}))
        cid = c["comments"][-1]["id"]
        self.ok(self.boss.post(f"tasks/{t['id']}/comments", {"text": "Po", "reply_to": cid}))
        box = self.ok(self.boss.get("notifications?cat=mentions"))["items"]
        n = next(x for x in box if x["task_id"] == t["id"])
        self.ok(self.boss.post("notifications", {"do": "snooze", "ids": n["ids"], "until": hours(3)}))
        self.assertNotIn(n["id"], [x["id"] for x in self.ok(self.boss.get("notifications"))["items"]])
        self.ok(self.boss.post("notifications", {"do": "archive", "ids": n["ids"]}))
        self.assertIn(n["id"], [x["id"] for x in self.ok(self.boss.get("notifications?archived=1"))["items"]])
        self.ok(self.other.post("notifications", {"do": "restore", "ids": n["ids"]}))                          # someone else's: nothing happens
        self.assertIn(n["id"], [x["id"] for x in self.ok(self.boss.get("notifications?archived=1"))["items"]])
        self.ok(self.boss.post("prefs", {"key": "notify", "value": {"comment": False, "assigned": False}}))
        self.ok(self.staff.post(f"tasks/{t['id']}/comments", {"text": "pa njoftim"}))
        self.assertEqual([x for x in self.ok(self.boss.get("notifications?cat=comments"))["items"] if x["task_id"] == t["id"]], [])
        self.ok(self.boss.post("prefs", {"key": "notify", "value": {}}))

    def test_prefs_pins_only_what_opens(self):
        ps = self.ok(Person("demo.mkt.manager").get("projects"))
        hidden = db.one("SELECT id FROM projects WHERE restricted=1")["id"]
        self.ok(self.boss.post("prefs", {"key": "pins", "value": [ps[0]["id"], hidden]}))
        self.assertEqual([p["id"] for p in self.ok(self.boss.get("prefs"))["pins"]], [ps[0]["id"]])
        self.refused(self.boss.post("prefs", {"key": "evil", "value": 1}), 400)

    def test_sort_and_filters(self):
        got = self.ok(self.boss.get("tasks?status=open&sort=-priority,title&limit=100"))["items"]
        rank = {"urgent": 0, "high": 1, "normal": 2, "low": 3}
        self.assertEqual([rank[x["priority"]] for x in got], sorted((rank[x["priority"]] for x in got), reverse=True))
        self.refused(self.boss.get("tasks?sort=title;drop"), 400)
        self.refused(self.boss.get("tasks?scope=everything"), 400)

    def test_20_mcp_sees_what_the_person_sees(self):
        t = self.give("Për Unicorn")
        day = self.staff.mcp("get_my_day")[1]
        self.assertIn(t["code"], [x["code"] for k in ("today", "suggestions") for x in day[k]])
        mine = self.boss.mcp("list_delegated_tasks", state="open")
        self.assertEqual(mine[0], 200, mine[1])
        self.assertIn(t["code"], [x["code"] for x in mine[1]["tasks"]])
        self.assertNotIn(t["code"], [x["code"] for x in self.other.mcp("list_delegated_tasks")[1]["tasks"]])
        self.assertEqual(self.other.mcp("get_task", task=t["code"])[0], "error")
        for tool in ("list_waiting_for", "get_pending_approvals"):
            self.assertEqual(self.boss.mcp(tool)[0], 200)

    def test_colleagues_are_the_ones_a_task_can_be_given_to(self):
        l = self.ok(self.boss.get("colleagues"))
        sara = next(p for p in l if p["username"] == "demo.salt.staff")
        self.assertEqual(sara["teams"][0], self.unit("SALT-KUZHINE"))
        for p in l:                                                                # every pair offered is accepted
            self.ok(self.boss.post("tasks", {"title": "Çift", "team_id": p["teams"][0], "owner": p["username"], "due_at": hours(9)}))
        self.assertNotIn("demo.opa.manager", [p["username"] for p in l])
        self.assertEqual(self.ok(self.staff.get("colleagues")), [])
        pj = db.one("SELECT id FROM projects WHERE restricted=0")["id"]
        self.assertIn("demo.purch.staff", [p["username"] for p in self.ok(Person("demo.mkt.manager").get(f"colleagues?project={pj}"))])
        self.refused(self.staff.get(f"colleagues?project={db.one('SELECT id FROM projects WHERE restricted=1')['id']}"), 404)

    def test_an_executive_gives_work_and_opens_projects_but_does_not_run_what_others_gave(self):
        c = self.coo
        self.assertIn("demo.salt.staff", [p["username"] for p in self.ok(c.get("colleagues"))])
        t = self.ok(c.post("tasks", {"title": "Nga drejtimi", "team_id": self.unit("SALT-KUZHINE"), "owner": "demo.salt.staff", "due_at": hours(30), "approver": "demo.coo"}))
        self.assertIn(t["id"], self.ids(c, "scope=delegated"))
        t = self.ok(c.post(f"tasks/{t['id']}/edit", {"due_at": hours(50), "version": t["version"]}))
        self.ok(c.post(f"tasks/{t['id']}/nudge", {"kind": "update"}))
        self.ok(self.staff.post(f"tasks/{t['id']}/status", {"status": "review"}))
        self.assertEqual(self.ok(c.post(f"tasks/{t['id']}/approve", {}))["status"], "done")
        own = self.ok(c.post("tasks", {"title": "E drejtimit", "team_id": self.unit("SALT")}))
        self.assertEqual(own["owner"], "demo.coo")
        p = self.ok(c.post("projects", {"name": "Hapja", "unit_id": self.unit("SALT"), "phases": [{"name": "Para"}]}))
        self.ok(c.post("tasks", {"title": "Lista e hapjes", "team_id": self.unit("SALT"), "project_id": p["id"], "owner": "demo.salt.lead", "due_at": hours(30)}))
        x = self.give("E menaxherit")                                               # work someone else gave: read and comment
        self.assertFalse({"edit", "assign", "cancel", "move", "approve"} & set(self.ok(c.get(f"tasks/{x['id']}"))["actions"]))
        self.refused(c.post(f"tasks/{x['id']}/edit", {"priority": "low", "version": x["version"]}), 403)
        self.ok(c.post(f"tasks/{x['id']}/comments", {"text": "Mirë"}))
        db.run("UPDATE memberships SET unit_id=? WHERE username='demo.coo'", (self.unit("OPA"),))         # only the units they hold
        try:
            self.refused(c.post("tasks", {"title": "Jashtë", "team_id": self.unit("SALT"), "owner": "demo.salt.lead", "due_at": hours(9)}), 403)
            self.refused(c.post("projects", {"name": "Jashtë", "unit_id": self.unit("SALT")}), 403)
        finally:
            db.run("UPDATE memberships SET unit_id=? WHERE username='demo.coo'", (self.unit("RHG"),))

    def test_two_people_at_once(self):
        t = self.give("Njëkohësisht")
        out = []
        go = lambda p: out.append(self.boss.post(f"tasks/{t['id']}/edit", {"priority": p, "version": t["version"]})[0])       # noqa: E731
        ts = [threading.Thread(target=go, args=(p,)) for p in ("urgent", "low", "high")]
        [x.start() for x in ts]; [x.join() for x in ts]
        self.assertEqual(sorted(out), [200, 409, 409])


class Migration(unittest.TestCase):
    def test_18_a_1_0_database_keeps_every_row(self):
        c = sqlite3.connect(":memory:", isolation_level=None)
        c.row_factory = sqlite3.Row
        old = lambda g: [f for f in sorted((HERE / "migrations").glob("[0-9]*.sql")) if f.name < "003"]       # noqa: E731
        with mock.patch.object(db.config, "BASE_DIR") as d:
            d.__truediv__.return_value.glob = old
            db.migrate(c)
        c.executescript("""
          INSERT INTO people(username,name) VALUES('a','A'),('b','B');
          INSERT INTO units(id,kind,code,name) VALUES(1,'group','G','G'),(2,'department','D','D');
          INSERT INTO tasks(id,code,kind,title,team_id,context_id,requester,owner,status,due_at,created_at,updated_at,search) VALUES
            (1,'T-1','task','Një',2,2,'a','b','waiting','2027-01-05T10:00:00Z','2026-12-01T10:00:00Z','2026-12-02T10:00:00Z','nje');
          INSERT INTO comments(task_id,author,at,text) VALUES(1,'b','2026-12-02T10:00:00Z','x');
          INSERT INTO task_people VALUES(1,'a','follower');
          INSERT INTO audit(at,actor,via,action,object,object_id,task_id,before,after) VALUES('2026-12-02T10:00:00Z','a','web','edited','task',1,1,'{"due_at":"2027-01-01T10:00:00Z"}','{"due_at":"2027-01-05T10:00:00Z"}');
        """)
        self.assertEqual(db.migrate(c), ["003_work_v11.sql"])
        t = dict(c.execute("SELECT * FROM tasks").fetchone())
        self.assertEqual((t["status"], t["original_due"], t["due_changes"], t["private"], t["delegated_by"]), ("waiting", "2027-01-01T10:00:00Z", 1, 0, "a"))
        self.assertEqual(c.execute("SELECT COUNT(*) FROM comments").fetchone()[0] + c.execute("SELECT COUNT(*) FROM task_people").fetchone()[0], 2)
        self.assertEqual(c.execute("PRAGMA foreign_key_check").fetchall(), [])
        self.assertEqual(db.migrate(c), [])

    def test_a_copy_is_kept_before_a_migration(self):
        f = Path(tempfile.mkdtemp()) / "work.db"
        c = sqlite3.connect(f, isolation_level=None)
        db.migrate(c)
        self.assertEqual(list(f.parent.glob("*.before-*")), [])                    # a new database has nothing to keep
        c.execute("DELETE FROM schema_migrations WHERE name>='003'"); c.execute("INSERT INTO people(username,name) VALUES('a','A')")
        with self.assertRaises(sqlite3.OperationalError):                          # it fails half way: the copy is there all the same
            db.migrate(c)
        k = sqlite3.connect(f.parent / "work.db.before-003")
        self.assertEqual(k.execute("SELECT name FROM people").fetchall(), [("A",)])


def service_access(username):
    import seed_demo
    return seed_demo.who(username)


if __name__ == "__main__":
    unittest.main()
