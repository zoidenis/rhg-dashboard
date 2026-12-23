"""The acceptance tests of 1.1 in a real browser. Needs Playwright with Chromium (pip install playwright); skipped without it.
WORK_SHOTS=folder also saves the pictures of the screens."""
import os
import re
import unittest
from datetime import datetime, timedelta, timezone

from base import Case, Person, auth, db, start

try:
    from playwright.sync_api import expect, sync_playwright
except ImportError:
    sync_playwright = None

SHOTS = os.environ.get("WORK_SHOTS")
NOISE = re.compile(r"fonts\.g|\b40[0149]\b|ERR_|Failed to load resource")


def hours(h):
    return (datetime.now(timezone.utc) + timedelta(hours=h)).strftime("%Y-%m-%dT%H:%M:%SZ")


@unittest.skipUnless(sync_playwright, "Playwright is not installed")
class Screens(Case):
    @classmethod
    def setUpClass(cls):
        cls.url = start()
        cls.p = sync_playwright().start()
        cls.b = cls.p.chromium.launch()

    @classmethod
    def tearDownClass(cls):
        cls.b.close(); cls.p.stop()

    def setUp(self):
        super().setUp()
        self.ctx, self.errors = [], []
        self.boss, self.staff = Person("demo.salt.manager"), Person("demo.salt.staff")

    def tearDown(self):
        for c in self.ctx:
            c.close()
        self.assertEqual(self.errors, [])

    def page(self, who, view="today", w=1440, h=900):
        m = w < 821
        c = self.b.new_context(viewport={"width": w, "height": h}, has_touch=m, is_mobile=m)
        self.ctx.append(c)
        c.route("**/fonts.googleapis.com/**", lambda r: r.abort())
        name, value = who.cookie.split("=", 1)
        c.add_cookies([{"name": name, "value": value, "url": self.url}])
        c.add_init_script("localStorage.setItem('work.lang','en')")
        g = c.new_page()
        g.on("pageerror", lambda e: self.errors.append(str(e)))
        g.on("console", lambda x: self.errors.append(x.text) if x.type == "error" and not NOISE.search(x.text) else None)
        self.go(g, view)
        return g

    def go(self, g, view):
        g.goto(f"{self.url}/#/{view}")
        g.wait_for_selector("main .head, main .empty", state="attached")

    def shot(self, g, name):
        if SHOTS:
            g.wait_for_timeout(500); g.screenshot(path=f"{SHOTS}/{name}.png")

    def give(self, title, h=30, **k):
        return self.ok(self.boss.post("tasks", {"title": title, "team_id": self.unit("SALT-KUZHINE"), "owner": "demo.salt.staff", "due_at": hours(h), **k}))

    def test_a01_a02_private_and_five_in_a_row(self):
        g = self.page(self.staff, "mine")
        i = g.locator("[data-qa] input")
        i.click()
        for n in range(5):
            g.keyboard.type(f"Tastierë {n}"); g.keyboard.press("Enter")
        for n in range(5):
            expect(g.locator(".grid .tt", has_text=f"Tastierë {n}")).to_have_count(1)
        expect(i).to_be_focused()
        rows = db.q("SELECT private, team_id FROM tasks WHERE title LIKE 'Tastierë %'")
        self.assertEqual([(r["private"], r["team_id"]) for r in rows], [(1, None)] * 5)
        g.keyboard.type("jo"); g.keyboard.press("Escape")
        expect(i).to_have_value("")
        self.shot(g, "01-my-tasks")

    def test_a03_a04_a05_delegate_from_the_line(self):
        g = self.page(self.boss, "assigned")
        g.select_option('[data-q="where"]', str(self.unit("SALT-KUZHINE")))
        g.select_option('[data-q="owner"]', "demo.salt.staff")
        g.click("[data-act=qdue]"); g.click(".pop .pq >> nth=1")
        g.fill("[data-qa] input", "Detyrë e dhënë"); g.keyboard.press("Enter")
        expect(g.locator(".grid .tt", has_text="Detyrë e dhënë")).to_have_count(1)
        s = self.page(self.staff, "mine")
        s.click(".grid .tt:text('Detyrë e dhënë')")
        s.click(".drawer [data-act=do][data-v=ack]")
        expect(s.locator(".drawer")).to_contain_text("accepted")
        self.go(g, "assigned?deleg=accepted")
        expect(g.locator(".grid .tt", has_text="Detyrë e dhënë")).to_have_count(1)

    def test_assign_by_name_and_say_why_not(self):
        g = self.page(self.boss, "projects")
        g.click(".side .mk"); g.fill('dialog [name="title"]', "Me emër")
        g.keyboard.press("Tab"); g.keyboard.type("sar"); expect(g.locator("#asb button")).to_have_count(1)
        self.shot(g, "07-assign"); g.keyboard.press("Enter")
        expect(g.locator('dialog [name="team_id"]')).to_have_value(str(self.unit("SALT-KUZHINE")))
        self.assertTrue(g.input_value('dialog [name="due_at"]'))
        g.click("dialog .fa .pri"); expect(g.locator("dialog")).to_have_count(0)
        r = db.one("SELECT * FROM tasks WHERE title='Me emër'")
        self.assertEqual((r["owner"], r["delegated_by"], r["private"]), ("demo.salt.staff", "demo.salt.manager", 0))
        g.click(".side .mk"); g.fill('dialog [name="title"]', "E gabuar"); g.fill('dialog [name="assign"]', "Askush"); g.click("dialog .fa .pri")
        expect(g.locator("dialog .ferr")).to_contain_text("from the list")                      # a wrong name never becomes a private task
        g.fill('dialog [name="assign"]', ""); g.click('dialog [name="title"]'); g.click("dialog .fa .pri"); expect(g.locator("dialog")).to_have_count(0)
        self.assertEqual(db.one("SELECT private FROM tasks WHERE title='E gabuar'")["private"], 1)
        c = self.page(Person("demo.coo"), "projects")
        c.click("[data-act=new-project]"); expect(c.locator('dialog [name="unit_id"] option').first).to_be_attached(); c.keyboard.press("Escape")
        c.click(".side .mk"); c.fill('dialog [name="title"]', "Nga lart"); c.fill('dialog [name="assign"]', "Sara"); c.keyboard.press("Enter"); c.click("dialog .fa .pri")
        c.click('.side a[href="#/assigned"]'); expect(c.locator(".grid .tt", has_text="Nga lart")).to_have_count(1)
        db.insert("people", username="demo.only", name="Vetëm Punon", demo=1)
        db.insert("memberships", username="demo.only", unit_id=self.unit("IT"), role="staff", created_at=db.now(), created_by="t")
        auth._test_rights["demo.only"] = ["work.use", "work.admin"]
        c = self.page(Person("demo.only"), "projects")
        expect(c.locator("main")).to_contain_text("without such a role"); self.shot(c, "08-no-role")
        c.click(".side .mk"); expect(c.locator("dialog [data-note]")).to_contain_text("Staff create tasks only for themselves")
        c.click("dialog [data-note] a"); expect(c.locator("main")).to_contain_text("Memberships")

    def test_a06_my_day(self):
        t = self.give("Shto në ditë", 80, priority="high")
        g = self.page(self.staff, "today")
        line = g.locator(f'.row[data-row="{t["id"]}"]')
        line.locator("[data-act=day]").click()
        expect(line.locator("[data-act=day]")).to_have_count(0)
        expect(line).to_have_count(1)
        self.shot(g, "02-my-day")

    def test_a07_a08_edit_in_the_grid_shows_everywhere(self):
        t = self.give("Ndrysho në tabelë")
        g = self.page(self.boss, "assigned")
        cell = lambda c: g.locator(f'.grid [data-row="{t["id"]}"] [data-c="{c}"]')                  # noqa: E731
        cell("status").click(); g.click(".pop button:has-text('In progress')")
        expect(cell("status")).to_contain_text("In progress")
        cell("due").click(); g.click(".pop .pq >> nth=2")
        expect(cell("changes")).to_have_text("1")
        self.assertEqual(db.one("SELECT original_due FROM tasks WHERE id=?", (t["id"],))["original_due"], t["due_at"])
        cell("title").focus(); g.keyboard.press("F2"); g.keyboard.type("Titull i ri"); g.keyboard.press("Enter")
        expect(cell("title")).to_contain_text("Titull i ri")
        g.locator(f'.grid [data-row="{t["id"]}"] .tt').click()
        expect(g.locator(".drawer .ttl")).to_have_value("Titull i ri")
        expect(g.locator(".drawer")).to_contain_text("moved 1×")
        self.shot(g, "03-assigned-panel")
        g.keyboard.press("Escape")
        g.click("[data-act=gmode][data-v=board]")
        card = g.locator(f'.bcol[data-col="doing"] [data-card="{t["id"]}"]')
        expect(card).to_have_count(1)
        card.scroll_into_view_if_needed()
        card.drag_to(g.locator('.bcol[data-col="new"]'), target_position={"x": 60, "y": 40})            # a tall column: its middle may be off the screen
        expect(g.locator(f'.bcol[data-col="new"] [data-card="{t["id"]}"]')).to_have_count(1)
        self.shot(g, "04-board")
        g.click("[data-act=gmode][data-v=list]")
        expect(cell("status")).to_contain_text("Not started"); g.wait_for_timeout(800)

    def test_a09_closing_a_task_keeps_filters_scroll_and_selection(self):
        for n in range(30):
            self.give(f"Listë e gjatë {n}", 200 + n)
        g = self.page(self.boss, "assigned?priority=normal", h=600)
        w = g.locator(".gw")
        g.locator(".grid [data-sel]").first.check()
        w.evaluate("e => { e.scrollTop = 500; e.scrollLeft = 120; }")
        g.evaluate("[...document.querySelectorAll('.grid [data-row] .tt')].find(x => { const r = x.getBoundingClientRect(), w = document.querySelector('.gw').getBoundingClientRect(); return r.top > w.top + 60 && r.bottom < w.bottom }).click()")
        g.wait_for_selector(".drawer .ttl")
        g.locator(".drawer [data-act=close]").click()
        expect(g.locator(".drawer")).to_have_count(0)
        self.assertEqual(w.evaluate("e => [e.scrollTop, e.scrollLeft]"), [500, 120])
        self.assertIn("priority=normal", g.url)
        expect(g.locator(".bulk")).to_contain_text("1 selected")
        g.reload(); g.wait_for_selector(".grid")
        self.assertIn("priority=normal", g.url)
        db.run("DELETE FROM notifications WHERE task_id IN (SELECT id FROM tasks WHERE title LIKE 'Listë e gjatë%')")
        db.run("UPDATE tasks SET status='cancelled' WHERE title LIKE 'Listë e gjatë%'")

    def test_a10_subtasks_and_promotion(self):
        t = self.give("Me pjesë", checklist=["Pika"])
        g = self.page(self.boss, f"assigned?task={t['id']}")
        for n in ("Pjesa A", "Pjesa B"):
            g.fill("[data-subtask] input", n); g.keyboard.press("Enter")
            expect(g.locator(".drawer .row", has_text=n)).to_have_count(1)
        g.locator(".drawer .row", has_text="Pjesa A").locator(".cir").click()
        expect(g.locator(".drawer h2", has_text="Subtasks")).to_contain_text("1/2")
        g.click(".drawer [data-act=promote]")
        expect(g.locator(".drawer h2", has_text="Subtasks")).to_contain_text("1/3")
        g.locator(".drawer [data-act=close]").click()
        g.locator(f'[data-row="{t["id"]}"] [data-act=expand]').click()
        expect(g.locator(".grid .tt", has_text="Pjesa B")).to_have_count(1)

    def test_a11_review(self):
        t = self.give("Për miratim", approver="demo.salt.manager")
        s = self.page(self.staff, f"mine?task={t['id']}")
        s.click(".drawer .dh .btn.pri")
        expect(s.locator(".drawer")).to_contain_text("In review")
        g = self.page(self.boss, f"assigned?deleg=review&task={t['id']}")
        g.click(".drawer [data-act=approve]")
        expect(g.locator(".drawer")).to_contain_text("Approved by")

    def test_a13_email_draft_once(self):
        db.run("DELETE FROM proposals WHERE username='demo.salt.manager'")
        g = self.page(self.boss, "drafts")
        for _ in range(2):
            self.go(g, "drafts"); g.locator("[data-act=email]").first.click(); g.wait_for_timeout(300)
        self.assertEqual(db.one("SELECT COUNT(*) n FROM proposals WHERE username=? AND status='open'", ("demo.salt.manager",))["n"], 1)

    def test_a14_phone_complete_with_proof(self):
        t = self.give("Me provë në telefon", 3, proof_required=True)
        for w, h in ((360, 740), (390, 844), (430, 932)):
            g = self.page(self.staff, "today", w, h)
            for v in ("today", "mine", "inbox", "calendar", "requests", "projects", f"mine?task={t['id']}"):
                self.go(g, v); g.wait_for_timeout(250)
                self.assertLessEqual(g.evaluate("document.documentElement.scrollWidth"), w, (w, v))
                small = g.evaluate("""[...document.querySelectorAll('main button,main select,.tabs a,.tabs button,.drawer button')].filter(b => b.offsetParent && !b.disabled && !b.matches('.tt,.lb,.up')).map(b => [b.outerHTML.slice(0, 90), Math.round(b.getBoundingClientRect().height)]).filter(x => x[1] < 36)""")
                self.assertEqual(small, [], (w, v))
        g.click(".drawer .dh .btn.pri")
        expect(g.locator("#toast")).to_contain_text("proof")
        g.click(".drawer [data-act=proof-note]"); g.fill("dialog textarea", "U krye, foto në grup"); g.click("dialog .pri")
        expect(g.locator(".drawer")).to_contain_text("U krye, foto")
        self.shot(g, "05-phone-task")
        g.click(".drawer .dh .btn.pri")
        expect(g.locator(".drawer .fls")).to_contain_text("Completed")
        self.assertEqual(db.one("SELECT status FROM tasks WHERE id=?", (t["id"],))["status"], "done")

    def test_a15_a_failed_save_comes_back(self):
        t = self.give("Lidhja bie")
        g = self.page(self.boss, f"assigned?task={t['id']}")
        g.route("**/api/tasks/*/edit", lambda r: r.abort())
        g.click(".drawer [data-act=edit-desc]"); g.keyboard.type("Tekst i vlefshëm"); g.locator(".drawer .ttl").click()
        expect(g.locator("#ss")).to_contain_text("Not saved")
        g.reload(); g.wait_for_selector(".drawer [data-text=description]")
        expect(g.locator(".drawer [data-text=description]")).to_have_value("Tekst i vlefshëm")
        g.unroute("**/api/tasks/*/edit")
        g.click("[data-act=resave]")
        expect(g.locator("#ss")).to_contain_text("Saved")
        self.assertEqual(db.one("SELECT description FROM tasks WHERE id=?", (t["id"],))["description"], "Tekst i vlefshëm")
        # and the line that adds a task
        self.go(g, "mine")
        g.route("**/api/tasks", lambda r: r.abort() if r.request.method == "POST" else r.continue_())
        g.fill("[data-qa] input", "Pa rrjet"); g.keyboard.press("Enter")
        expect(g.locator(".qf")).to_contain_text("Pa rrjet")
        g.unroute("**/api/tasks")
        g.click("[data-act=qretry]")
        expect(g.locator(".grid .tt", has_text="Pa rrjet")).to_have_count(1)
        expect(g.locator(".qf")).to_have_count(0)

    def test_a16_two_editors_choose(self):
        t = self.give("Dy vetë")
        g = self.page(self.boss, f"assigned?task={t['id']}")
        g.wait_for_selector(".drawer .ttl")
        self.ok(self.boss.post(f"tasks/{t['id']}/edit", {"priority": "urgent", "version": t["version"]}))       # another field: both are kept
        g.fill(".drawer .ttl", "Dy vetë, unë"); g.keyboard.press("Enter")
        expect(g.locator("#ss")).to_contain_text("Saved")
        r = db.one("SELECT title,priority,version FROM tasks WHERE id=?", (t["id"],))
        self.assertEqual((r["title"], r["priority"]), ("Dy vetë, unë", "urgent"))
        self.ok(self.boss.post(f"tasks/{t['id']}/edit", {"title": "Dy vetë, tjetri", "version": r["version"]}))   # the same field: the person chooses
        g.fill(".drawer .ttl", "Dy vetë, prapë unë"); g.keyboard.press("Enter")
        expect(g.locator(".drawer [data-act=cf-mine]")).to_have_count(1)
        self.assertEqual(db.one("SELECT title FROM tasks WHERE id=?", (t["id"],))["title"], "Dy vetë, tjetri")
        g.click("[data-act=cf-mine]")
        expect(g.locator(".drawer [data-act=cf-mine]")).to_have_count(0)
        expect(g.locator(".drawer .ttl")).to_have_value("Dy vetë, prapë unë")
        self.assertEqual(db.one("SELECT title FROM tasks WHERE id=?", (t["id"],))["title"], "Dy vetë, prapë unë")

    def test_a19_every_entry_of_the_menu_opens(self):
        for who in ("demo.salt.manager", "demo.salt.staff", "demo.coo", "demo.admin", "demo.season"):
            g = self.page(Person(who), "today")
            for h in g.eval_on_selector_all('.side a[href^="#/"]', "l => l.map(a => a.getAttribute('href'))"):
                g.click(f'.side a[href="{h}"]'); g.wait_for_timeout(120); expect(g.locator("main [aria-busy]")).to_have_count(0)
                expect(g.locator("main [role=alert]")).to_have_count(0)
                self.assertGreater(len(g.locator("main").inner_text()), 5, (who, h))

    def test_grid_choices_stay(self):
        g = self.page(self.boss, "team")
        g.click("[data-act=dens]"); expect(g.locator(".gw.compact")).to_have_count(1)
        self.assertLessEqual(g.locator(".grid [data-row]").first.bounding_box()["height"], 38)
        g.click("[data-act=gcols]"); g.click('.pop [data-cc=labels] input'); expect(g.locator('th[data-col1="labels"]')).to_have_count(1)
        g.wait_for_timeout(150); g.keyboard.press("Escape")
        g.click('th[data-col1="priority"] button'); expect(g.locator('th[data-col1="priority"]')).to_have_attribute("aria-sort", "ascending")
        h = g.locator('[data-rz="owner"]').bounding_box(); w0 = g.locator('th[data-col1="owner"]').bounding_box()["width"]
        g.mouse.move(h["x"] + 3, h["y"] + 9); g.mouse.down(); g.mouse.move(h["x"] + 63, h["y"] + 9); g.mouse.up()
        g.click("[data-act=gviews]"); g.click(".pop button:has-text('Save this view')"); g.fill("dialog input", "Imja"); g.click("dialog .pri")
        g.reload(); g.wait_for_selector(".grid")              # at once: what is not yet sent goes with the page
        expect(g.locator(".gw.compact")).to_have_count(1); expect(g.locator('th[data-col1="labels"]')).to_have_count(1)
        self.assertAlmostEqual(g.locator('th[data-col1="owner"]').bounding_box()["width"], w0 + 60, delta=3)
        expect(g.locator("[data-act=gviews]")).to_contain_text("(1)")

    def test_grid_by_keyboard_and_bulk(self):
        a, b = self.give("Shumë 1", 500), self.give("Shumë 2", 501)
        g = self.page(self.boss, "assigned?q=Shumë")
        g.locator(f'[data-row="{a["id"]}"] [data-c="title"]').focus()
        g.keyboard.press("Space"); g.keyboard.press("ArrowDown"); g.keyboard.press("Space")
        expect(g.locator(".bulk")).to_contain_text("2 selected")
        g.click(".bulk [data-v=priority]"); g.click(".pop button:has-text('Urgent')")
        expect(g.locator(".grid .prio.urgent")).to_have_count(2)
        self.assertEqual({r["priority"] for r in db.q("SELECT priority FROM tasks WHERE id IN (?,?)", (a["id"], b["id"]))}, {"urgent"})
        g.locator(f'[data-row="{a["id"]}"] [data-c="title"]').focus()
        g.keyboard.press("ArrowRight"); g.keyboard.press("Enter")
        expect(g.locator(".pop [role=menu]")).to_have_count(1)
        g.keyboard.press("Escape")
        expect(g.locator(".pop")).to_have_count(0)

    def test_mention_search_and_inbox(self):
        t = self.give("Me bisedë")
        s = self.page(self.staff, f"mine?task={t['id']}")
        s.click(".drawer [data-mention]"); s.keyboard.type("@Eli"); s.keyboard.press("Enter"); s.keyboard.type("shiko")
        s.click(".cf .btn"); expect(s.locator(".mn")).to_have_text("@Elira Demo")
        g = self.page(self.boss, "inbox?cat=mentions")
        g.locator(".inm", has_text="Me bisedë").click()
        expect(g.locator(".drawer")).to_contain_text("shiko")
        g.locator(".drawer [data-act=close]").click()
        g.fill("[data-find] input", "Me bised"); expect(g.locator("#found a", has_text="Me bisedë")).to_have_count(1)
        self.shot(g, "06-inbox-search")

    def test_z_pictures(self):
        if not SHOTS:
            self.skipTest("WORK_SHOTS is not set")
        for v, n in (("today", "10-today"), ("mine", "11-mine"), ("assigned", "12-assigned"), ("calendar", "13-calendar"), ("team", "14-team"), ("projects/1", "15-project"), ("inbox", "16-inbox"), ("places", "17-places")):
            self.shot(self.page(self.boss, v), n)
        for v, n in (("today", "20-m-today"), ("mine", "21-m-mine"), ("inbox", "22-m-inbox")):
            self.shot(self.page(self.staff, v, 390, 844), n)


if __name__ == "__main__":
    unittest.main()
