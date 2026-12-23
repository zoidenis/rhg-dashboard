"""What is one person's: My Day, their choices, and what they do with work they gave to others (reminders, bulk changes).

My Day is a layer: a line (person, day, task). Putting a task there copies nothing and changes no deadline. The day is the
one of the person's place; for people of a restaurant it starts at 05:00, so a shift that ends at 02:00 stays in one day.
"""
import json
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import config
import db
import notify
import policy
import routines
import service
from errors import WorkError, bad

DAY_STARTS = 5
SUGGEST_DAYS = 7


def clock(a, now=None):
    """(day, its first moment, its last moment) for the person."""
    place = next((x for x in sorted(a.work) if a.tree.units[x]["kind"] == "location"), None)
    z = ZoneInfo(a.tree.units[place]["timezone"] if place else config.TZ)
    start = DAY_STARTS if place else 0
    local = (now or datetime.now(timezone.utc)).astimezone(z)
    d = (local - timedelta(hours=start)).date()
    first = datetime(d.year, d.month, d.day, start, tzinfo=z)
    nxt = d + timedelta(days=1)
    last = datetime(nxt.year, nxt.month, nxt.day, start, tzinfo=z)
    utc = lambda x: x.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")                    # noqa: E731
    return d.isoformat(), utc(first), utc(last - timedelta(seconds=1))


def my_day(a, now=None):
    a.member()
    d, first, last = clock(a, now)
    nowz = (now or datetime.now(timezone.utc)).strftime("%Y-%m-%dT%H:%M:%SZ")
    layer = {r["task_id"]: r for r in db.q("SELECT * FROM my_day WHERE username=? AND day=?", (a.me, d))}
    names = service._names()
    rows = lambda cond, args: service._visible_rows(a, cond, args)                                 # noqa: E731
    counted = lambda ts: [_line(a, t, names, layer.get(t["id"])) for t in ts]                      # noqa: E731
    opened = service._OPEN
    added = [k for k, r in layer.items() if not r["hidden"]]
    marks = ",".join(map(str, added)) or "NULL"
    mine = f"t.owner=? AND {opened} AND t.kind<>'routine'"
    today = [t for t in rows(f"{opened} AND (t.id IN ({marks}) OR (t.owner=? AND t.kind<>'routine' AND t.due_at>=? AND t.due_at<=?))", (a.me, nowz, last)) if not (layer.get(t["id"]) or {}).get("hidden")]
    today.sort(key=lambda t: ((layer.get(t["id"]) or {}).get("pos") is None, (layer.get(t["id"]) or {}).get("pos") or 0, t["due_at"] or "9", t["id"]))
    seen = {t["id"] for t in today}
    late = [t for t in rows(f"{mine} AND t.due_at<?", (a.me, nowz)) if t["id"] not in seen]
    late.sort(key=lambda t: t["due_at"])
    seen |= {t["id"] for t in late}
    since = (datetime.fromisoformat(d) - timedelta(days=SUGGEST_DAYS)).date().isoformat()
    left = {r["task_id"]: r["day"] for r in db.q("SELECT task_id, MAX(day) day FROM my_day WHERE username=? AND day<? AND day>=? AND hidden=0 GROUP BY task_id", (a.me, d, since))}
    soon = (datetime.fromisoformat(last.replace("Z", "+00:00")) + timedelta(days=3)).strftime("%Y-%m-%dT%H:%M:%SZ")
    sugg = []
    for t in rows(f"({mine} AND (t.priority IN ('urgent','high') OR t.due_at<=?)) OR (t.id IN ({','.join(map(str, left)) or 'NULL'}) AND {opened})", (a.me, soon)):
        if t["id"] in seen:
            continue
        why = "left" if t["id"] in left else "soon" if t["due_at"] and t["due_at"] <= soon else "important"
        sugg.append({**_line(a, t, names, layer.get(t["id"])), "why": why})
    order = {"left": 0, "soon": 1, "important": 2}
    sugg.sort(key=lambda t: (order[t["why"]], t["due_at"] or "9", t["id"]))
    done = rows("t.owner=? AND t.status='done' AND t.completed_at>=? AND t.completed_at<=? AND t.kind<>'routine'", (a.me, first, last))
    shift = []
    if routines.places(a):
        s = routines.shift(a)
        shift = [{"place": s["place"], "id": r["id"], "title": r["title"], "shift": r["shift"], "due_at": r["due_at"], "checks": r["checks"], "checks_done": r["checks_done"], "status": r["status"], "overdue": r["overdue"]}
                 for r in s["routines"]]
    return {"day": d, "until": last, "today": counted(today), "overdue": counted(late), "suggestions": sugg[:20], "done": counted(done), "shift": shift, "as_of": db.now()}


def in_day(a, tid):
    r = db.one("SELECT hidden FROM my_day WHERE username=? AND day=? AND task_id=?", (a.me, clock(a)[0], tid))
    return bool(r and not r["hidden"])


def _line(a, t, names, r):
    return {**service.show(a, t, names), "in_day": bool(r and not r["hidden"])}


def set_day(a, b):
    """on: put it in today; off: take it out (a task due today is only hidden from this list). order: the ids as arranged."""
    a.member()
    d = clock(a)[0]
    with db.tx():
        if "order" in b:
            for i, tid in enumerate(list(b["order"])[:200]):
                service.raw(a, tid)
                db.run("INSERT INTO my_day(username,day,task_id,pos) VALUES(?,?,?,?) ON CONFLICT(username,day,task_id) DO UPDATE SET pos=excluded.pos", (a.me, d, service.whole(tid), i))
        else:
            t = service.raw(a, b.get("task"))
            db.run("INSERT INTO my_day(username,day,task_id,hidden) VALUES(?,?,?,?) ON CONFLICT(username,day,task_id) DO UPDATE SET hidden=excluded.hidden",
                   (a.me, d, t["id"], 0 if b.get("on", True) else 1))
    return {"ok": True, "day": d}


# ---------------------------------------------------------------- the person's choices
PREFS = ("ui", "pins", "recent", "notify", "home")          # and grid.<list>, views.<list>


def prefs(a):
    out = {r["key"]: json.loads(r["value"]) for r in db.q("SELECT key,value FROM prefs WHERE username=?", (a.me,))}
    # a pinned or recent project shows only while the person may open it
    sql, args = a.project_visible()
    ok = {p["id"]: p["name"] for p in db.q(f"SELECT p.id,p.name FROM projects p WHERE p.status='active' AND {sql}", args)}
    for k in ("pins", "recent"):
        out[k] = [{"id": i, "name": ok[i]} for i in out.get(k, []) if i in ok]
    return out


def save_pref(a, b):
    k = str(b.get("key") or "")
    if k not in PREFS and not (k.startswith(("grid.", "views.")) and len(k) < 40):
        raise bad("bad_value", "Cilësim i panjohur.")
    v = b.get("value")
    if k in ("pins", "recent"):
        v = list(dict.fromkeys(service.whole(x) for x in (v or [])))[:30 if k == "pins" else 5]
    raw = json.dumps(v, ensure_ascii=False)
    if len(raw) > 20000:
        raise bad("too_long", "Cilësimi është shumë i gjatë.")
    db.run("INSERT INTO prefs VALUES(?,?,?) ON CONFLICT(username,key) DO UPDATE SET value=excluded.value", (a.me, k, raw))
    return prefs(a)


# ---------------------------------------------------------------- work given to others
def ack(a, tid):
    """The owner says: I have it."""
    with db.tx():
        t = service.raw(a, tid)
        if t["owner"] == a.me and t["owner_accepted_at"]:
            return service.detail(a, tid)
        a.need("ack" in service.actions(a, t))
        t = service._save(a, t, "acknowledged", {"owner_accepted_at": db.now()})
        notify.event("accepted", t, [t["delegated_by"]], a.me, f"ack:{t['id']}:{t['version']}", a.tree)
    return service.detail(a, tid)


NUDGE = {"update": "update_request", "reminder": "reminder", "escalate": "escalation"}


def nudge(a, tid, b, via="web"):
    """Asks for an update, reminds, or raises it to the people above the owner. The same thing at most once an hour."""
    what, note = service.pick(b.get("kind"), tuple(NUDGE)), service.text(b.get("note"), 1000)
    with db.tx():
        t = service.raw(a, tid)
        a.need("nudge" in service.actions(a, t))
        hour = (datetime.now(timezone.utc) - timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%SZ")
        if db.one("SELECT 1 FROM audit WHERE task_id=? AND actor=? AND action=? AND at>?", (t["id"], a.me, "nudge_" + what, hour)):
            raise WorkError(409, "nudged", "E dërgove tashmë brenda orës së fundit.")
        people = [t["owner"]]
        if what == "escalate":
            if not note:
                raise bad("reason_required", "Shkruaj arsyen e eskalimit.")
            lead = [u for u in policy.leaders(a.tree, t["team_id"], ("manager",)) if u not in (a.me, t["owner"])]
            for up in a.tree.above(t["team_id"]):               # nobody left at that level: the next one up
                lead = lead or [m["username"] for m in policy.members_on() if m["unit_id"] == up and m["role"] in ("manager", "executive") and m["username"] not in (a.me, t["owner"])]
            if not lead:
                raise bad("nobody_above", "Nuk ka drejtues tjetër mbi këtë ekip.")
            people = sorted(set(lead)) + [t["owner"]]
        if note:
            cid = db.insert("comments", task_id=t["id"], author=a.me, at=db.now(), text=note, via=via)
            service.audit(a, "commented", "comment", cid, t["id"], via=via)
        service.audit(a, "nudge_" + what, "task", t["id"], t["id"], after={"to": people}, note=note or None, via=via)
        db.run("UPDATE tasks SET activity_at=?, update_asked_at=CASE WHEN ?='update' THEN ? ELSE update_asked_at END WHERE id=?", (db.now(), what, db.now(), t["id"]))
        notify.event(NUDGE[what], t, people, a.me, f"nudge:{what}:{t['id']}:{db.now()}", a.tree)
    return service.detail(a, tid)


BULK = ("owner", "due_at", "priority", "status", "project_id")


def bulk(a, b):
    """One change on many tasks. Each task keeps its own rules: the ones that refuse it are listed, the others are saved."""
    items, ch = b.get("items") or [], b.get("change") or {}
    if not 1 <= len(items) <= 200 or len(ch) != 1 or next(iter(ch)) not in BULK:
        raise bad("bad_value", "Zgjidh detyrat dhe një ndryshim.")
    done, refused = [], []
    with db.tx():
        for x in items:
            try:
                fn = service.set_status if "status" in ch else service.edit
                done.append(fn(a, x.get("id"), {**ch, "reason": b.get("reason"), "waiting_text": b.get("waiting_text"), "version": x.get("version")})["id"])
            except WorkError as exc:
                refused.append({"id": x.get("id"), "code": exc.code, "error": exc.message})
    return {"done": done, "refused": refused}


def promote(a, tid, item):
    """A checklist line becomes a subtask with its own owner, dates and comments; the line leaves the checklist."""
    with db.tx():
        t = service.raw(a, tid)
        a.need("subtask" in service.actions(a, t))
        c = db.one("SELECT * FROM checklist WHERE id=? AND task_id=?", (service.whole(item), t["id"]))
        if not c or db.one("SELECT 1 FROM proofs WHERE item_id=?", (c["id"],)) or db.one("SELECT 1 FROM tasks WHERE parent_item=?", (c["id"],)):
            raise bad("bad_value", "Kjo pikë nuk mund të bëhet nëndetyrë.")
        s = service.create(a, {"title": c["text"], "subtask_of": t["id"], "description": c["note"] or ""})
        if c["state"] == "done":
            service.set_status(a, s["id"], {"status": "done"})
        db.run("DELETE FROM checklist WHERE id=?", (c["id"],))
        service.audit(a, "promoted", "checklist", c["id"], t["id"], note=c["text"])
    return service.detail(a, tid)


def colleagues(a, project=None):
    """Everyone this person may give a task to, with the teams it can go to: the one they work in comes first. The rule is the
    one service.create checks again."""
    a.member()
    t, teams = a.tree, {x for x in a.lead if a.tree.units[x]["kind"] in ("department", "location", "team")}
    if project:
        p = service.project(a, project)
        ids = {x["id"] for x in p["teams"]}
        mine = {x for x in t.units if t.units[x]["kind"] in ("department", "location", "team") and (x in ids or t.place(x) in ids)}
        teams = mine if p["can_manage"] else teams & mine
    out = {}
    for x in sorted(teams, key=lambda x: [t.name(y) for y in reversed(t.above(x))]):
        for u, n in policy.assignable(t, x).items():
            out.setdefault(u, {"username": u, "name": n, "teams": []})["teams"].append(x)
    works = {}
    for m in policy.members_on():
        works.setdefault(m["username"], set()).add(m["unit_id"])
    for p in out.values():
        p["teams"].sort(key=lambda x: x not in works[p["username"]])
    return sorted((p for p in out.values() if p["username"] != a.me), key=lambda p: p["name"].lower())


def lookup(a, q):
    """The search box while typing: a few tasks and projects the person may open."""
    q = str(q or "").strip()
    if len(q) < 2:
        return {"tasks": [], "projects": []}
    sql, args = a.project_visible()
    ps = [p for p in db.q(f"SELECT p.id,p.name,p.code FROM projects p WHERE {sql} ORDER BY p.status, p.id DESC", args) if all(w in service.fold(p["name"] + " " + (p["code"] or "")) for w in service.fold(q).split())]
    ts = service.listing(a, {"q": q}, 8)["items"]
    return {"tasks": [{k: t[k] for k in ("id", "code", "title", "status", "context", "private")} for t in ts], "projects": ps[:5]}


def labels(a):
    sql, args = a.visible()
    return [r["label"] for r in db.q(f"SELECT b.label, COUNT(*) n FROM task_labels b JOIN tasks t ON t.id=b.task_id WHERE {sql} GROUP BY b.label ORDER BY n DESC LIMIT 100", args)]


def counts(a):
    """The numbers beside the menu and the tabs, in one reading. Only what this person may open is counted."""
    a.member()
    now, (sql, args), out = db.now(), a.visible(), {}
    cols, more = [], []
    for s in service.SCOPES:
        cols.append(f"SUM({service._scope(a, s, more, now)}) AS s_{s}")
    given = "(t.delegated_by=? AND t.owner IS NOT NULL AND t.owner<>t.delegated_by AND t.kind<>'routine' AND t.status<>'cancelled')"
    for k, cond in service.DELEG.items():
        cols.append(f"SUM({given} AND {cond.replace('NOW', '?')}) AS d_{k}")
        more += [a.me] + [now] * cond.count("NOW")
    r = db.one(f"SELECT {', '.join(cols)} FROM tasks t WHERE t.kind<>'routine' AND {sql}", (*more, *args)) or {}
    for k, v in r.items():
        out.setdefault({"s": "scope", "d": "deleg"}[k[0]], {})[k[2:]] = v or 0
    return {**out, "unread": notify.unread(a)}
