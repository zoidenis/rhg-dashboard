"""Notifications inside RHG Work, and the queue of what leaves for Teams.

One event = one line per person (UNIQUE username + dedupe), so a repeated action never notifies twice. A line keeps no
title: what it shows is read when it is opened, with the access the person has then.
"""
import json

import config
import db
from errors import bad

TEAMS_KINDS = ("assigned", "approval", "escalation", "request")


def event(kind, task, people, actor, dedupe, tree=None):
    """Tells the people (never the one who did it) and queues the Teams message of the team, when it has a channel."""
    for u in sorted({p for p in people if p and p != actor}):
        if _muted(u, kind):
            continue
        db.run("INSERT OR IGNORE INTO notifications(username,task_id,kind,actor,dedupe,at) VALUES(?,?,?,?,?,?)",
               (u, task["id"], kind, actor, dedupe, db.now()))
    if kind in TEAMS_KINDS and tree and not _closed(task):
        code = channel(tree, task["team_id"])
        if code:
            enqueue("teams", code, f"teams:{dedupe}", {"kind": kind, "code": task["code"], "place": tree.name(task["context_id"]), "team": tree.name(task["team_id"]),
                                                       "priority": task["priority"], "url": f"{config.PUBLIC_URL}/#/task/{task['id']}"}, task["id"])


def _closed(task):
    """Restricted work never goes to a channel."""
    return task["restricted"] or task["private"] or bool(task["project_id"] and db.one("SELECT 1 FROM projects WHERE id=? AND restricted=1", (task["project_id"],)))


def channel(tree, uid):
    """The code of the nearest unit that has a Teams channel."""
    for x in tree.above(uid):
        if tree.units[x]["code"] in config.TEAMS_WEBHOOKS:
            return tree.units[x]["code"]
    return None


def enqueue(chan, destination, dedupe, payload, task_id=None):
    db.run("""INSERT OR IGNORE INTO outbox(channel,destination,dedupe,task_id,payload,next_at,created_at) VALUES(?,?,?,?,?,?,?)""",
           (chan, destination, dedupe, task_id, json.dumps(payload, ensure_ascii=False), db.now(), db.now()))


CATEGORIES = {"assigned": ("assigned", "request"), "mentions": ("mention",), "comments": ("comment",), "updates": ("status", "accepted", "resolved", "reopened", "waiting"),
              "deadlines": ("deadline",), "approvals": ("approval",), "reminders": ("reminder", "update_request"), "escalations": ("escalation",)}
# what a person may switch off; work given to them, approvals, reminders and escalations always arrive
MUTABLE = ("comment", "status", "accepted", "resolved", "reopened", "deadline", "waiting")


def _muted(username, kind):
    if kind not in MUTABLE:
        return False
    r = db.one("SELECT value FROM prefs WHERE username=? AND key='notify'", (username,))
    return bool(r) and (json.loads(r["value"]) or {}).get(kind) is False


def _live():
    return "n.archived_at IS NULL AND (n.snoozed_until IS NULL OR n.snoozed_until<=?)"


def listing(a, f=None):
    """The inbox. The title of a task is read now, with the access the person has now. Several updates of one kind on one task
    come as one line (n = how many)."""
    f = f or {}
    sql, args = a.visible()
    w, more = ["n.username=?"], [a.me]
    now = db.now()
    if f.get("archived"):
        w.append("n.archived_at IS NOT NULL")
    else:
        w.append(_live()); more.append(now)
    if f.get("unread"):
        w.append("n.read_at IS NULL")
    if f.get("cat") in CATEGORIES:
        ks = CATEGORIES[f["cat"]]
        w.append(f"n.kind IN ({','.join('?' * len(ks))})"); more += ks
    rows = db.q(f"""SELECT n.id,n.kind,n.at,n.read_at,n.task_id,p.name actor,t.code,t.title,t.status FROM notifications n
                    LEFT JOIN people p ON p.username=n.actor LEFT JOIN tasks t ON t.id=n.task_id AND {sql}
                    WHERE {' AND '.join(w)} ORDER BY n.id DESC LIMIT 300""", (*args, *more))
    out, seen = [], {}
    for r in rows:
        if not r["code"]:
            r.update(task_id=None, actor=None, hidden=True)
        key = (r["task_id"], r["kind"], bool(r["read_at"])) if r["task_id"] else None
        if key in seen:
            seen[key]["ids"].append(r["id"])
            continue
        r["ids"] = [r["id"]]
        out.append(r)
        if key:
            seen[key] = r
    live = {k: 0 for k in CATEGORIES}
    for r in db.q(f"SELECT n.kind, COUNT(*) c FROM notifications n WHERE n.username=? AND n.read_at IS NULL AND {_live()} GROUP BY n.kind", (a.me, now)):
        for c, ks in CATEGORIES.items():
            if r["kind"] in ks:
                live[c] += r["c"]
    return {"items": out[:100], "unread": unread(a), "by": live, "mutable": MUTABLE}


def unread(a):
    return db.one(f"SELECT COUNT(*) n FROM notifications n WHERE n.username=? AND n.read_at IS NULL AND {_live()}", (a.me, db.now()))["n"]


def mark(a, b):
    """read, unread, archive, restore or snooze (until a moment); without ids: everything that is live."""
    what = b.get("do") or "read"
    if what not in ("read", "unread", "archive", "restore", "snooze"):
        raise bad("bad_value", "Veprim i panjohur.")
    until = None
    if what == "snooze":
        import service
        until = service.when(b.get("until"))
        if not until or until <= db.now():
            raise bad("bad_date", "Zgjidh një kohë në të ardhmen.")
    now = db.now()
    sets = {"read": ("read_at=COALESCE(read_at,?)", [now]), "unread": ("read_at=NULL", []), "archive": ("archived_at=?, read_at=COALESCE(read_at,?)", [now, now]),
            "restore": ("archived_at=NULL", []), "snooze": ("snoozed_until=?, read_at=NULL", [until])}[what]
    ids = b.get("ids")
    if ids is None:
        db.run(f"UPDATE notifications SET {sets[0]} WHERE username=? AND archived_at IS NULL AND (snoozed_until IS NULL OR snoozed_until<=?)", (*sets[1], a.me, now))
    else:
        ids = [int(i) for i in ids if str(i).isdigit()][:500]
        db.run(f"UPDATE notifications SET {sets[0]} WHERE username=? AND id IN ({','.join('?' * len(ids)) or 'NULL'})", (*sets[1], a.me, *ids))
    return {"unread": unread(a)}
