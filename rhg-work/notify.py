"""Notifications inside RHG Work, and the queue of what leaves for Teams.

One event = one line per person (UNIQUE username + dedupe), so a repeated action never notifies twice. A line keeps no
title: what it shows is read when it is opened, with the access the person has then.
"""
import json

import config
import db

TEAMS_KINDS = ("assigned", "approval", "escalation", "request")


def event(kind, task, people, actor, dedupe, tree=None):
    """Tells the people (never the one who did it) and queues the Teams message of the team, when it has a channel."""
    for u in sorted({p for p in people if p and p != actor}):
        db.run("INSERT OR IGNORE INTO notifications(username,task_id,kind,actor,dedupe,at) VALUES(?,?,?,?,?,?)",
               (u, task["id"], kind, actor, dedupe, db.now()))
    if kind in TEAMS_KINDS and tree and not _closed(task):
        code = channel(tree, task["team_id"])
        if code:
            enqueue("teams", code, f"teams:{dedupe}", {"kind": kind, "code": task["code"], "place": tree.name(task["context_id"]), "team": tree.name(task["team_id"]),
                                                       "priority": task["priority"], "url": f"{config.PUBLIC_URL}/#/task/{task['id']}"}, task["id"])


def _closed(task):
    """Restricted work never goes to a channel."""
    return task["restricted"] or bool(task["project_id"] and db.one("SELECT 1 FROM projects WHERE id=? AND restricted=1", (task["project_id"],)))


def channel(tree, uid):
    """The code of the nearest unit that has a Teams channel."""
    for x in tree.above(uid):
        if tree.units[x]["code"] in config.TEAMS_WEBHOOKS:
            return tree.units[x]["code"]
    return None


def enqueue(chan, destination, dedupe, payload, task_id=None):
    db.run("""INSERT OR IGNORE INTO outbox(channel,destination,dedupe,task_id,payload,next_at,created_at) VALUES(?,?,?,?,?,?,?)""",
           (chan, destination, dedupe, task_id, json.dumps(payload, ensure_ascii=False), db.now(), db.now()))


def listing(a, limit=50):
    """The person's notifications; the title only while they may still see the task."""
    sql, args = a.visible()
    rows = db.q(f"""SELECT n.id,n.kind,n.at,n.read_at,n.task_id,p.name actor,t.code,t.title FROM notifications n
                    LEFT JOIN people p ON p.username=n.actor LEFT JOIN tasks t ON t.id=n.task_id AND {sql}
                    WHERE n.username=? ORDER BY n.id DESC LIMIT ?""", (*args, a.me, limit))
    for r in rows:
        if not r["code"]:
            r.update(task_id=None, actor=None, hidden=True)
    return {"items": rows, "unread": db.one("SELECT COUNT(*) n FROM notifications WHERE username=? AND read_at IS NULL", (a.me,))["n"]}


def read(a, ids=None):
    if ids is None:
        db.run("UPDATE notifications SET read_at=? WHERE username=? AND read_at IS NULL", (db.now(), a.me))
    else:
        for i in list(ids)[:200]:
            db.run("UPDATE notifications SET read_at=? WHERE username=? AND id=? AND read_at IS NULL", (db.now(), a.me, int(i)))
