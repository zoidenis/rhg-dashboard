"""The work itself: tasks, requests, checklists, projects, handovers, summaries. The screens and MCP call these same
functions with the Access of the person asking, so there is one set of rules.

Every change runs in one transaction with its line in the audit trail and the notifications it causes.
"""
import json
import re
import unicodedata
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import config
import db
import notify
import policy
from errors import WorkError, bad, denied, missing

STATUSES = ("new", "doing", "waiting", "blocked", "review", "done", "cancelled")
OPEN = ("new", "doing", "waiting", "blocked", "review")
STUCK = ("waiting", "blocked")          # both keep the reason and who has to act
PRIORITIES = ("low", "normal", "high", "urgent")
KINDS = ("task", "request", "routine", "corrective", "incident")
# from → to. done and cancelled are left only by reopening, with a reason
MOVES = {"new": ("doing", "waiting", "blocked", "review", "done", "cancelled"), "doing": ("new", "waiting", "blocked", "review", "done", "cancelled"),
         "waiting": ("doing", "blocked", "review", "done", "cancelled"), "blocked": ("doing", "waiting", "review", "done", "cancelled"),
         "review": ("doing", "waiting", "blocked", "done", "cancelled"),
         "done": ("doing",), "cancelled": ("new",)}
EXTERNAL = ("zenput", "crunchtime")


# ---------------------------------------------------------------- small helpers
def fold(s):
    """Lower case without accents: 'Mirëmbajtje' is found by 'mirembajtje'."""
    return "".join(c for c in unicodedata.normalize("NFD", (s or "").lower()) if not unicodedata.combining(c))


def text(v, limit, code=None, message=None):
    v = str(v or "").strip()
    if code and not v:
        raise bad(code, message)
    if len(v) > limit:
        raise bad("too_long", f"Teksti kalon {limit} shkronja.")
    return v


def when(v):
    """A moment sent by a screen or a tool → UTC. A date alone means the end of that day in Tirana."""
    if v in (None, ""):
        return None
    v = str(v)
    try:
        if re.fullmatch(r"\d{4}-\d\d-\d\d", v):
            d = datetime.fromisoformat(v + "T23:59:00").replace(tzinfo=ZoneInfo(config.TZ))
        else:
            d = datetime.fromisoformat(v.replace("Z", "+00:00"))
            if d.tzinfo is None:
                d = d.replace(tzinfo=ZoneInfo(config.TZ))
    except ValueError:
        raise bad("bad_date", "Data nuk kuptohet.") from None
    return d.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def day(v):
    if v in (None, ""):
        return None
    try:
        return datetime.strptime(str(v), "%Y-%m-%d").date().isoformat()
    except ValueError:
        raise bad("bad_date", "Data nuk kuptohet.") from None


def whole(v, code="bad_value", message="Vlera nuk është e vlefshme."):
    try:
        return int(v)
    except (TypeError, ValueError):
        raise bad(code, message) from None


def pick(v, options, default=None):
    v = v or default
    if v not in options:
        raise bad("bad_value", "Vlera nuk është e vlefshme.", allowed=list(options))
    return v


def local_end(offset=0):
    """The end of today (+ offset days) in Tirana, as UTC."""
    z = ZoneInfo(config.TZ)
    d = (datetime.now(z) + timedelta(days=offset)).date()
    return when(d.isoformat())


def audit(a, action, obj, oid, task_id=None, before=None, after=None, note=None, via="web"):
    db.insert("audit", at=db.now(), actor=a if isinstance(a, str) else a.me, via=via, action=action, object=obj, object_id=oid,
              task_id=task_id, before=json.dumps(before, ensure_ascii=False) if before is not None else None,
              after=json.dumps(after, ensure_ascii=False) if after is not None else None, note=note)


def once(a, key, fingerprint, fn):
    """The change and its answer saved together: the same key again (a retry after a lost answer) gives the first answer
    and does nothing. The same key with other content is refused."""
    if not key:
        return fn()
    if not re.fullmatch(r"[\w.:-]{8,100}", key):
        raise bad("bad_key", "Çelësi i riprovimit nuk është i vlefshëm.")
    with db.tx():
        hit = db.one("SELECT * FROM idempotency WHERE username=? AND key=?", (a.me, key))
        if hit:
            if hit["fingerprint"] != fingerprint:
                raise WorkError(409, "key_reused", "I njëjti çelës riprovimi u përdor për një veprim tjetër.")
            return json.loads(hit["answer"])
        out = fn()
        db.insert("idempotency", username=a.me, key=key, fingerprint=fingerprint, answer=json.dumps(out, ensure_ascii=False), at=db.now())
        return out


# ---------------------------------------------------------------- reading
def raw(a, tid):
    """The task, when this person may see it; otherwise the same answer as if it did not exist."""
    sql, args = a.visible()
    t = db.one(f"SELECT t.* FROM tasks t WHERE t.id=? AND {sql}", (whole(tid, "not_found"), *args))
    if not t:
        raise missing()
    return t


def by_code(a, ref):
    """A task by its id or its code (RW-000123)."""
    m = re.fullmatch(r"(?:RW-)?0*(\d+)", str(ref or "").strip().upper())
    if not m:
        raise missing()
    return raw(a, int(m.group(1)))


def fresh(t, version):
    """Refuses a change made on an old copy, so nobody's change is overwritten unseen."""
    if version is not None and whole(version) != t["version"]:
        raise WorkError(409, "changed", "Dikush e ndryshoi ndërkohë. U rifreskua: shiko gjendjen e re dhe provo përsëri.", version=t["version"])


def _names():
    return {p["username"]: p["name"] for p in db.q("SELECT username,name FROM people")}


def is_overdue(t):
    return t["status"] in OPEN and bool(t["due_at"]) and t["due_at"] < db.now()


def actions(a, t):
    """What the person may do now: the screens draw their buttons from this, the functions below check it again."""
    out = {"comment"}
    work, manage, st = a.can_work(t), a.can_manage(t), t["status"]
    if t["kind"] == "request":
        if st == "new" and manage and not t["accepted_at"]:
            out.add("accept")
        if st in OPEN and work and t["accepted_at"]:
            out |= {"move", "edit_checklist", "proof"}
            if st != "review":
                out.add("resolve")
        if st == "review" and a.can_confirm(t):
            out |= {"confirm", "reopen"}
        if st == "done" and (a.can_confirm(t) or manage):
            out.add("reopen")
        if manage and st in OPEN:
            out |= {"assign", "reroute", "edit", "cancel"}
        if t["requester"] == a.me and st == "new":
            out.add("cancel")
    elif t["kind"] == "routine":
        if work and st in OPEN:
            out |= {"edit_checklist", "proof", "submit"}
        if manage and st in OPEN:
            out |= {"assign"}
        if a.can_approve(t) and st == "review":
            out |= {"approve", "return"}
    else:
        if work and st in OPEN:
            out |= {"move", "edit_checklist", "proof", "subtask"}
        if a.helps(t) and st in OPEN:
            out |= {"edit_checklist", "proof"}
        if manage and st in OPEN:
            out |= {"assign", "edit", "cancel"}
        if t["owner"] == a.me and t["delegated_by"] and st == "new" and not t["owner_accepted_at"]:
            out.add("ack")
        if t["needs_approval"] and st == "review" and a.can_approve(t):
            out |= {"approve", "return"}
        if manage and st in ("done", "cancelled") or t["owner"] == a.me and st == "done":
            out.add("reopen")
    if st in OPEN and t["owner"] not in (None, a.me) and (manage or t["delegated_by"] == a.me):
        out.add("nudge")
    if work or manage or a.helps(t):
        out.add("link")
    if manage:
        out.add("follow")
    return sorted(out)


def moves(a, t):
    """The statuses the person can choose in the status menu."""
    if "move" not in actions(a, t):
        return []
    out = [s for s in MOVES[t["status"]] if s != "cancelled" or a.can_manage(t)]
    if t["kind"] == "request":                      # solved with a solution, closed by the side that asked
        out = [s for s in out if s not in ("done", "review", "new")]
    elif t["needs_approval"]:
        out = [s for s in out if s != "done"]
    else:
        out = [s for s in out if s != "review" or t["status"] == "review"]
    return out


def show(a, t, names=None, counts=None):
    """One line of a list."""
    names = names or _names()
    c = counts if counts is not None else db.one(f"SELECT {COUNTS} FROM tasks t WHERE t.id=?", (t["id"],))
    pj, ph = _project_names(a)
    keep = ("id", "code", "kind", "title", "status", "priority", "due_at", "version", "owner", "requester", "team_id", "context_id",
            "project_id", "phase_id", "request_type", "respond_by", "accepted_at", "restricted", "needs_approval", "waiting_reason",
            "waiting_text", "waiting_since", "shift", "run_day", "starts_at", "completed_at", "created_at", "demo", "proof_required",
            "reopened", "source", "private", "start_on", "original_due", "due_changes", "delegated_by", "delegated_at", "owner_accepted_at",
            "update_asked_at", "subtask_of", "activity_at", "approved_at", "free_close", "resolution")
    d = {k: t[k] for k in keep}
    d.update(owner_name=names.get(t["owner"]), requester_name=names.get(t["requester"]), team=a.tree.name(t["team_id"]),
             context=a.tree.name(t["context_id"]), project=pj.get(t["project_id"]), phase=ph.get(t["phase_id"]), overdue=is_overdue(t),
             waiting_on=names.get(t["waiting_user"]) or a.tree.name(t["waiting_unit"]) or t["waiting_text"],
             late_answer=t["kind"] == "request" and not t["accepted_at"] and t["status"] == "new" and bool(t["respond_by"]) and t["respond_by"] < db.now(),
             checks=c["n"] or 0, checks_done=c["d"] or 0, subtasks=c["sn"] or 0, subtasks_done=c["sd"] or 0, comments_n=c["cn"] or 0, files_n=c["fn"] or 0,
             labels=sorted((c["lb"] or "").split("\x1f")) if c["lb"] else [], delegated_name=names.get(t["delegated_by"]),
             repeat=json.loads(t["repeat"]) if t["repeat"] else None, days_late=_days_late(t["due_at"], t), days_late_original=_days_late(t["original_due"], t), actions=actions(a, t), moves=moves(a, t))
    return d


# what a list shows of a task without opening it
COUNTS = """(SELECT COUNT(*) FROM checklist c WHERE c.task_id=t.id) n, (SELECT COUNT(*) FROM checklist c WHERE c.task_id=t.id AND c.state='done') d,
 (SELECT COUNT(*) FROM tasks s WHERE s.subtask_of=t.id AND s.status<>'cancelled') sn, (SELECT COUNT(*) FROM tasks s WHERE s.subtask_of=t.id AND s.status='done') sd,
 (SELECT COUNT(*) FROM comments m WHERE m.task_id=t.id) cn, (SELECT COUNT(*) FROM links l WHERE l.task_id=t.id)+(SELECT COUNT(*) FROM proofs f WHERE f.task_id=t.id) fn,
 (SELECT group_concat(label, char(31)) FROM task_labels b WHERE b.task_id=t.id) lb"""


def _project_names(a):
    if not hasattr(a, "_pj"):
        a._pj = ({p["id"]: p["name"] for p in db.q("SELECT id,name FROM projects")}, {p["id"]: p["name"] for p in db.q("SELECT id,name FROM phases")})
    return a._pj


def _days_late(due, t):
    """Whole days between a deadline and the end of the work (or now): 0 when in time, None without a deadline."""
    if not due:
        return None
    end = t["completed_at"] if t["status"] == "done" else None if t["status"] == "cancelled" else db.now()
    if not end or end <= due:
        return 0
    day_of = lambda x: datetime.fromisoformat(x.replace("Z", "+00:00")).astimezone(ZoneInfo(config.TZ)).date()         # noqa: E731
    return max(1, (day_of(end) - day_of(due)).days)


def detail_line(a, t, names=None):
    """A line of a list with its checklist (the shift screen)."""
    return {**show(a, t, names), "checklist": db.q("SELECT id,text,state,proof,note, EXISTS (SELECT 1 FROM proofs p WHERE p.item_id=checklist.id) has_proof "
                                                   "FROM checklist WHERE task_id=? ORDER BY pos,id", (t["id"],))}


def detail(a, tid):
    t = raw(a, tid)
    names = _names()
    d = show(a, t, names)
    can_see = lambda x: _short(a, x)                                                       # noqa: E731
    d.update(description=t["description"], form=json.loads(t["form"]), resolution=t["resolution"], resolved_at=t["resolved_at"],
             confirmed_at=t["confirmed_at"], confirmed_name=names.get(t["confirmed_by"]), accepted_name=names.get(t["accepted_by"]),
             approver=t["approver"], approver_name=names.get(t["approver"]), approved_name=names.get(t["approved_by"]),
             approved_at=t["approved_at"], source_ref=t["source_ref"], source_url=t["source_url"],
             checklist=[{**c, "by_name": names.get(c["by_user"])} for c in db.q("SELECT * FROM checklist WHERE task_id=? ORDER BY pos,id", (t["id"],))],
             comments=[{**c, "author_name": names.get(c["author"], c["author"])} for c in db.q("SELECT * FROM comments WHERE task_id=? ORDER BY id", (t["id"],))],
             links=db.q("SELECT id,kind,title,url,site,added_by,at FROM links WHERE task_id=? ORDER BY id", (t["id"],)),
             proofs=[{**{k: p[k] for k in ("id", "item_id", "kind", "note", "at")}, "by_name": names.get(p["by_user"])}
                     for p in db.q("SELECT * FROM proofs WHERE task_id=? ORDER BY id", (t["id"],))],
             followers=[{"username": p["username"], "name": names.get(p["username"]), "role": p["role"]}
                        for p in db.q("SELECT * FROM task_people WHERE task_id=? ORDER BY username", (t["id"],))],
             history=[_history(h, names, a.tree) for h in db.q("SELECT * FROM audit WHERE task_id=? ORDER BY id", (t["id"],))],
             parent=can_see(t["parent_id"]), subtask_parent=can_see(t["subtask_of"]),
             subtask_list=[show(a, x, names) for x in _visible_rows(a, "t.subtask_of=?", (t["id"],))],
             deadlines=[{"at": h["at"], "by": names.get(h["actor"], h["actor"]), "from": json.loads(h["before"]).get("due_at"), "to": json.loads(h["after"]).get("due_at")}
                        for h in db.q("SELECT * FROM audit WHERE task_id=? AND object='task' AND action='edited' ORDER BY id", (t["id"],)) if "due_at" in json.loads(h["after"] or "{}")],
             mentionable=mentionable(a, t),
             correctives=[x for x in (can_see(r["id"]) for r in db.q("SELECT id FROM tasks WHERE parent_id=? ORDER BY id", (t["id"],))) if x])
    if a.can_manage(t) or "accept" in d["actions"]:
        d["assignable"] = [{"username": u, "name": n} for u, n in sorted(policy.assignable(a.tree, t["team_id"]).items(), key=lambda x: x[1])]
    if t["request_type"]:
        rt = db.one("SELECT * FROM request_types WHERE key=?", (t["request_type"],))
        d["request_label"] = {"sq": rt["label_sq"], "en": rt["label_en"]}
        d["request_fields"] = json.loads(rt["fields"])
    return d


def _visible_rows(a, cond, args):
    sql, more = a.visible()
    return db.q(f"SELECT t.* FROM tasks t WHERE {cond} AND {sql} ORDER BY t.id", (*args, *more))


def mentionable(a, t):
    """The people a comment can name: the ones around the task, and (when it is not closed to them) its team and its place."""
    near = set(_around(t)) | {t["delegated_by"], t["approver"]}
    if not t["private"] and not t["restricted"]:
        near |= set(policy.assignable(a.tree, t["team_id"])) | set(policy.leaders(a.tree, t["context_id"]))
    names = {m["username"]: m["name"] for m in policy.members_on()}
    return [{"username": u, "name": names[u]} for u in sorted(near - {None, a.me}, key=lambda u: names.get(u, "")) if u in names]


def _short(a, tid):
    """Code and title of a related task, only when this person may see it."""
    if not tid:
        return None
    sql, args = a.visible()
    return db.one(f"SELECT t.id,t.code,t.title,t.status FROM tasks t WHERE t.id=? AND {sql}", (tid, *args))


def _history(h, names, tree):
    out = {"at": h["at"], "actor": names.get(h["actor"], h["actor"]), "via": h["via"], "action": h["action"], "note": h["note"]}
    for side in ("before", "after"):
        v = json.loads(h[side]) if h[side] else None
        if isinstance(v, dict):
            v = {k: names.get(x, x) if k in ("owner", "approver", "waiting_user", "follower") else tree.name(x) or x if k in ("team_id", "waiting_unit") else x
                 for k, x in v.items() if x is not None}
        out[side] = v
    return out


# ---------------------------------------------------------------- lists, search, export
def filters(a, f):
    """(SQL, arguments) of a list's filters. The summary counts with this same function, so an indicator and the list it
    opens can never disagree."""
    f = {k: v for k, v in (f or {}).items() if v not in (None, "", [])}
    sql, args = a.visible()
    w, now = [sql], db.now()
    known = {"q", "status", "owner", "team", "place", "project", "phase", "priority", "kind", "due", "bucket", "blocked", "work", "late_answer", "from", "to",
             "run", "requester", "side", "limit", "offset", "sort", "scope", "deleg", "parent", "top", "label", "source", "delegated_by", "due_from", "due_to", "created_by"}
    if set(f) - known:
        raise bad("bad_filter", "Filtër i panjohur: " + ", ".join(sorted(set(f) - known)))
    opened = "t.status IN ('new','doing','waiting','blocked','review')"
    many = lambda k, ok: [pick(x, ok) for x in (f[k] if isinstance(f[k], list) else str(f[k]).split(","))]       # noqa: E731
    if "q" in f:
        for word in fold(str(f["q"])[:100]).split()[:6]:
            w.append("t.search LIKE ? ESCAPE '\\'")
            args.append("%" + re.sub(r"([%_\\])", r"\\\1", word) + "%")
    if "status" in f:
        if f["status"] == "open":
            w.append(opened)
        else:
            v = many("status", STATUSES)
            w.append(f"t.status IN ({','.join('?' * len(v))})"); args += v
    for k, ok in (("priority", PRIORITIES), ("kind", KINDS)):
        if k in f:
            v = many(k, ok)
            w.append(f"t.{k} IN ({','.join('?' * len(v))})"); args += v
    if "owner" in f:
        if f["owner"] == "none":
            w.append("t.owner IS NULL")
        else:
            w.append("t.owner=?"); args.append(a.me if f["owner"] == "me" else str(f["owner"]))
    if "requester" in f:
        w.append("t.requester=?"); args.append(a.me if f["requester"] == "me" else str(f["requester"]))
    for k, col in (("team", "(t.team_id IN {0})"), ("place", "(t.team_id IN {0} OR t.context_id IN {0})")):
        if k in f:
            ids = "(" + ",".join(str(x) for x in sorted(a.tree.under(whole(f[k])))) + ")"
            w.append(col.format(ids))
    for k, col in (("project", "project_id"), ("phase", "phase_id")):
        if k in f:
            w.append(f"t.{col}=?"); args.append(whole(f[k]))
    if "due" in f:
        d = pick(f["due"], ("overdue", "today", "week", "none"))
        w.append(opened)
        if d == "none":
            w.append("t.due_at IS NULL")
        elif d == "overdue":
            w.append("t.due_at<?"); args.append(now)
        else:
            w.append("t.due_at>=? AND t.due_at<=?"); args += [now, local_end(0 if d == "today" else 7)]
    if f.get("blocked"):
        w.append("t.status IN ('waiting','blocked')")
    if f.get("work"):           # the team's work: no routines (they have their own screen and indicator), no private tasks, and a task
        # with its subtasks counted once
        w.append("t.kind<>'routine' AND t.private=0 AND t.subtask_of IS NULL")
    if f.get("top"):
        w.append("t.subtask_of IS NULL")
    for k, col in (("parent", "subtask_of"),):
        if k in f:
            w.append(f"t.{col}=?"); args.append(whole(f[k]))
    for k, col in (("delegated_by", "delegated_by"), ("created_by", "requester")):
        if k in f:
            w.append(f"t.{col}=?"); args.append(a.me if f[k] == "me" else str(f[k]))
    if "source" in f:
        w.append("t.source=?"); args.append(pick(f["source"], EXTERNAL + ("outlook", "teams", "sharepoint")))
    if "label" in f:
        w.append("EXISTS (SELECT 1 FROM task_labels b WHERE b.task_id=t.id AND b.label=?)"); args.append(str(f["label"]))
    if "due_from" in f:
        w.append("t.due_at>=?"); args.append(_day_start(f["due_from"]))
    if "due_to" in f:
        w.append("t.due_at<=?"); args.append(when(day(f["due_to"])))
    if "scope" in f:
        w.append(_scope(a, pick(f["scope"], SCOPES), args, now))
    if "deleg" in f:
        w.append(DELEG[pick(f["deleg"], tuple(DELEG))].replace("NOW", "'" + now + "'"))
    if f.get("late_answer"):
        w.append("t.kind='request' AND t.status='new' AND t.accepted_at IS NULL AND t.respond_by<?"); args.append(now)
    if "side" in f:            # requests: the ones my team handles, or the ones my place sent
        ids = "(" + (",".join(str(x) for x in sorted(a.units)) or "NULL") + ")"
        w.append("t.kind='request'")
        w.append({"in": f"t.team_id IN {ids}", "out": f"(t.requester=? OR t.context_id IN {ids})"}[pick(f["side"], ("in", "out"))])
        if f["side"] == "out":
            args.append(a.me)
    if "from" in f:
        w.append("COALESCE(t.run_day, substr(t.created_at,1,10))>=?"); args.append(day(f["from"]))
    if "to" in f:
        w.append("COALESCE(t.run_day, substr(t.created_at,1,10))<=?"); args.append(day(f["to"]))
    if "run" in f:             # routines whose time has passed
        w.append("t.kind='routine' AND t.due_at<?"); args.append(now)
        ok = "(t.status IN ('done','review') AND t.completed_at IS NOT NULL AND t.completed_at<=t.due_at)"
        r = pick(f["run"], ("due", "ontime", "missed"))
        if r != "due":
            w.append(ok if r == "ontime" else "NOT " + ok)
    if "bucket" in f:
        w.append(_bucket(a, pick(f["bucket"], BUCKETS), args, now))
    return " AND ".join(w), args


def _day_start(d):
    return (datetime.fromisoformat(day(d) + "T00:00:00").replace(tzinfo=ZoneInfo(config.TZ)).astimezone(timezone.utc)).strftime("%Y-%m-%dT%H:%M:%SZ")


# the lists of My tasks, and of what I gave to others
SCOPES = ("active", "private", "assigned", "delegated", "following", "email", "waiting", "overdue", "upcoming", "completed")
_OPEN = "t.status IN ('new','doing','waiting','blocked','review')"
DELEG = {"all": "1", "open": _OPEN, "awaiting": "t.status='new' AND t.owner_accepted_at IS NULL", "accepted": "t.status='new' AND t.owner_accepted_at IS NOT NULL",
         "doing": "t.status='doing'", "waiting": "t.status='waiting'", "blocked": "t.status='blocked'", "overdue": f"{_OPEN} AND t.due_at<NOW", "review": "t.status='review'",
         "done": "t.status='done'", "reopened": f"t.reopened>0 AND {_OPEN}", "noreply": f"{_OPEN} AND t.update_asked_at IS NOT NULL"}


def _scope(a, s, args, now):
    if s == "delegated":
        args.append(a.me)
        return "(t.delegated_by=? AND t.owner IS NOT NULL AND t.owner<>t.delegated_by AND t.kind<>'routine' AND t.status<>'cancelled')"
    if s == "following":
        args.append(a.me)
        return f"({_OPEN} AND EXISTS (SELECT 1 FROM task_people x WHERE x.task_id=t.id AND x.username=? AND x.role IN ('follower','collaborator')))"
    if s == "email":
        args += [a.me, a.me]
        return "(t.source='outlook' AND (t.owner=? OR t.requester=?))"
    args.append(a.me)
    more = {"active": _OPEN, "private": f"t.private=1 AND {_OPEN}", "assigned": f"t.delegated_by IS NOT NULL AND {_OPEN}", "waiting": "t.status IN ('waiting','blocked')",
            "completed": "t.status='done'"}.get(s)
    if s in ("overdue", "upcoming"):
        args.append(now)
        more = f"{_OPEN} AND t.due_at{'<' if s == 'overdue' else '>='}?"
    return f"(t.owner=? AND {more})"


# the columns a list can be ordered by; the first one is the group when the screen groups
SORTS = {"due": "t.due_at IS NULL, t.due_at", "priority": "CASE t.priority WHEN 'urgent' THEN 0 WHEN 'high' THEN 1 WHEN 'normal' THEN 2 ELSE 3 END",
         "status": "CASE t.status WHEN 'new' THEN 0 WHEN 'doing' THEN 1 WHEN 'waiting' THEN 2 WHEN 'blocked' THEN 3 WHEN 'review' THEN 4 WHEN 'done' THEN 5 ELSE 6 END",
         "title": "t.title COLLATE NOCASE", "owner": "t.owner IS NULL, (SELECT name FROM people p WHERE p.username=t.owner)", "project": "t.project_id IS NULL, (SELECT name FROM projects p WHERE p.id=t.project_id)",
         "place": "t.context_id IS NULL, (SELECT name FROM units u WHERE u.id=t.context_id)", "team": "t.team_id IS NULL, (SELECT name FROM units u WHERE u.id=t.team_id)",
         "phase": "t.phase_id IS NULL, (SELECT pos FROM phases h WHERE h.id=t.phase_id)", "source": "t.source IS NULL, t.source", "created": "t.created_at", "updated": "COALESCE(t.activity_at,t.updated_at)",
         "start": "t.start_on IS NULL, t.start_on", "original": "t.original_due IS NULL, t.original_due", "delegated": "t.delegated_at", "completed": "t.completed_at IS NULL, t.completed_at"}


def _order(sort):
    out = []
    for s in str(sort).split(",")[:4]:
        down, key = s.startswith("-"), s.lstrip("-")
        parts = SORTS[pick(key, tuple(SORTS))].split(", ")
        # empty values stay last whichever way it goes
        out += [p if p.endswith("IS NULL") else p + (" DESC" if down else "") for p in parts]
    return ", ".join(out + ["t.id"])


BUCKETS = ("overdue", "today", "week", "waiting", "approve", "later")


def _bucket(a, b, args, now):
    """My tasks: every open task of mine is in exactly one of these; approve holds what waits for my decision."""
    if b == "approve":
        mine = "(" + (",".join(str(x) for x in sorted(a.manager)) or "NULL") + ")"
        lead = "(" + (",".join(str(x) for x in sorted(a.lead)) or "NULL") + ")"
        args += [a.me, a.me, a.me]
        return (f"(t.status='review' AND ((t.kind='request' AND (t.requester=? OR t.context_id IN {lead})) OR (t.kind<>'request' AND "
                f"(t.approver=? OR (t.approver IS NULL AND t.team_id IN {mine} AND COALESCE(t.owner,'')<>?)))))")
    args.append(a.me)
    base = "t.owner=? AND "
    if b == "waiting":
        return base + "t.status IN ('waiting','blocked','review')"
    base += "t.status IN ('new','doing') AND "
    if b == "overdue":
        args.append(now)
        return base + "t.due_at<?"
    if b == "today":
        args += [now, local_end()]
        return base + "t.due_at>=? AND t.due_at<=?"
    if b == "week":
        args += [now, local_end(), local_end(7)]
        return base + "t.due_at>=? AND t.due_at>? AND t.due_at<=?"
    args.append(local_end(7))
    return base + "(t.due_at IS NULL OR t.due_at>?)"


ORDER = ("CASE WHEN t.status IN ('done','cancelled') THEN 1 ELSE 0 END, t.due_at IS NULL, t.due_at, "
         "CASE t.priority WHEN 'urgent' THEN 0 WHEN 'high' THEN 1 WHEN 'normal' THEN 2 ELSE 3 END, t.id")


def listing(a, f=None, limit=200, offset=0):
    where, args = filters(a, f)
    limit, offset = max(1, min(whole(limit), 500)), max(0, whole(offset))
    total = db.one(f"SELECT COUNT(*) n FROM tasks t WHERE {where}", args)["n"]
    f = f or {}
    order = _order(f["sort"]) if f.get("sort") else "t.completed_at DESC, t.id DESC" if f.get("status") == "done" or f.get("scope") == "completed" else ORDER
    rows = db.q(f"""SELECT t.*, {COUNTS} FROM tasks t WHERE {where} ORDER BY {order} LIMIT ? OFFSET ?""", (*args, limit, offset))
    names = _names()
    return {"items": [show(a, t, names, t) for t in rows], "total": total, "as_of": db.now()}


def mine(a):
    out = {b: listing(a, {"bucket": b}, 100) for b in BUCKETS}
    ids = [t["id"] for b in out.values() for t in b["items"] if t["checks"]]
    checks = {}
    for c in db.q(f"SELECT id,task_id,text,state,proof FROM checklist WHERE task_id IN ({','.join('?' * len(ids))}) ORDER BY pos,id", ids) if ids else []:
        checks.setdefault(c["task_id"], []).append(c)
    for b in out.values():
        for t in b["items"]:
            t["checklist"] = checks.get(t["id"], [])
    return {"buckets": out, "as_of": db.now()}


def export_csv(a, f):
    """The list with its filters as CSV (what the person sees, never more). Cells that a spreadsheet would run as a formula
    are written as text."""
    import csv
    import io
    buf = io.StringIO()
    w = csv.writer(buf, delimiter=";")
    w.writerow(["Kodi", "Lloji", "Titulli", "Statusi", "Prioriteti", "Pronari", "Ekipi", "Lokacioni / departamenti", "Projekti", "Afati (UTC)", "Në pritje të"])
    off = 0
    while True:
        page = listing(a, f, 500, off)
        for t in page["items"]:
            row = [t["code"], t["kind"], t["title"], t["status"], t["priority"], t["owner_name"], t["team"], t["context"], t["project"], t["due_at"], t["waiting_on"]]
            w.writerow(["'" + x if isinstance(x, str) and x[:1] in "=+-@\t\r" else x if x is not None else "" for x in row])
        off += 500
        if off >= page["total"]:
            break
    audit(a, "export", "list", None, after={"filters": f, "rows": page["total"]})
    return "\ufeff" + buf.getvalue()


# ---------------------------------------------------------------- creating
def _insert(**v):
    now = db.now()
    v.setdefault("created_at", now)
    v.setdefault("original_due", v.get("due_at"))
    v.setdefault("activity_at", now)
    v["updated_at"] = v["created_at"]
    tid = db.insert("tasks", **v)
    code = f"RW-{tid:06d}"
    db.run("UPDATE tasks SET code=?, search=? WHERE id=?", (code, fold(f"{code} {v['title']} {v.get('description', '')}"), tid))
    return tid


def _owner_ok(a, team_id, username, code="owner"):
    if username not in policy.assignable(a.tree, team_id):
        raise bad("owner_not_in_team", "Personi nuk ka anëtarësi aktive në këtë ekip.", field=code)
    return username


def _team(a, v):
    tid = whole(v, "team_required", "Zgjidh ekipin.")
    if tid not in a.tree.units or a.tree.units[tid]["kind"] in ("group", "brand"):
        raise bad("team_required", "Zgjidh ekipin.")
    return tid


def _source(b):
    s = b.get("source")
    if not s:
        return {}
    pick(s, EXTERNAL + ("outlook", "teams", "sharepoint"))
    url = text(b.get("source_url"), 1500)
    if url and not re.match(r"https://[^\s/]+", url):
        raise bad("bad_link", "Lidhja duhet të fillojë me https://")
    if s in EXTERNAL and not url:
        raise bad("source_link_required", "Vendos lidhjen me regjistrin burimor.")
    return {"source": s, "source_ref": text(b.get("source_ref"), 500) or None, "source_url": url or None}


def check_new(a, b):
    """The fields of a new task, checked and completed: used before a preview, and again when it is created."""
    a.member()
    kind = pick(b.get("kind"), ("task", "corrective", "incident"), "task")
    title = text(b.get("title"), 200, "title_required", "Shkruaj titullin.")
    project = None
    if b.get("project_id"):
        sql, args = a.project_visible()
        project = db.one(f"SELECT p.* FROM projects p WHERE p.id=? AND {sql}", (whole(b["project_id"]), *args))
        if not project:
            raise missing()
        if project["status"] != "active":
            raise bad("project_closed", "Projekti është i mbyllur.")
    parent = None
    if b.get("subtask_of"):
        parent = raw(a, b["subtask_of"])
        a.need("subtask" in actions(a, parent))
        if parent["subtask_of"]:
            raise bad("subtask_depth", "Një nëndetyrë nuk ka nëndetyra të veta.")
        b = {**b, "team_id": parent["team_id"], "context_id": parent["context_id"], "project_id": parent["project_id"], "phase_id": parent["phase_id"],
             "private": parent["private"], "restricted": parent["restricted"], "due_at": b.get("due_at") or parent["due_at"]}
        if parent["project_id"]:
            project = db.one("SELECT * FROM projects WHERE id=?", (parent["project_id"],))
    if b.get("private"):
        return {**_private(a, b, title), "subtask_of": parent["id"] if parent else None}
    team = _team(a, b.get("team_id"))
    if not (parent or team in a.work or a.runs_project(b.get("project_id"))):
        raise denied("Mund të krijosh detyra vetëm për ekipet e tua. Për një ekip tjetër hap një kërkesë.")
    context = whole(b.get("context_id") or a.tree.place(team))
    if context not in a.tree.units or a.tree.units[context]["kind"] not in ("location", "department"):
        raise bad("context_required", "Zgjidh lokacionin ose departamentin.")
    if not parent and context not in a.near and not a.runs_project(b.get("project_id")):
        raise denied()
    owner = b.get("owner") or a.me
    if owner != a.me and not (parent and a.can_manage(parent) or team in a.lead or a.runs_project(b.get("project_id"))) and kind != "incident":
        raise denied("Vetëm drejtuesi i ekipit ia cakton detyrën dikujt tjetër.")
    if kind == "incident" and not b.get("owner"):
        owner = next(iter(policy.leaders(a.tree, team)), a.me)
    _owner_ok(a, team, owner)
    due = when(b.get("due_at"))
    if not due:
        if kind == "incident":
            due = local_end()
        elif owner != a.me or kind == "corrective":
            raise bad("due_required", "Cakto afatin: kush merr një detyrë duhet të dijë deri kur.")
    phase = b.get("phase_id") or None
    if phase and (not project or not db.one("SELECT 1 FROM phases WHERE id=? AND project_id=?", (whole(phase), project["id"]))):
        raise bad("bad_phase", "Faza nuk i përket projektit.")
    approver = b.get("approver") or None
    if approver:
        if approver == owner:
            raise bad("approver_is_owner", "Miratuesi duhet të jetë person tjetër nga pronari.")
        if approver not in policy.assignable(a.tree, team) and approver not in policy.assignable(a.tree, context):
            raise bad("owner_not_in_team", "Miratuesi nuk ka anëtarësi aktive këtu.", field="approver")
    checks = [text(x, 300) for x in (b.get("checklist") or [])][:50]
    people = sorted(set(b.get("participants") or []))
    if people and not b.get("restricted"):
        raise bad("bad_value", "Pjesëmarrësit caktohen vetëm për një detyrë të kufizuar.")
    known = {m["username"] for m in policy.members_on()}
    if not set(people) <= known:
        raise bad("owner_not_in_team", "Një pjesëmarrës nuk ka anëtarësi aktive.")
    return {"kind": kind, "title": title, "description": text(b.get("description"), 8000), "owner": owner, "team_id": team,
            "context_id": context, "due_at": due, "priority": pick(b.get("priority"), PRIORITIES, "high" if kind == "incident" else "normal"),
            "project_id": project["id"] if project else None, "phase_id": whole(phase) if phase else None,
            "needs_approval": 1 if b.get("needs_approval") or approver else 0, "approver": approver,
            "proof_required": 1 if b.get("proof_required") else 0, "restricted": 1 if b.get("restricted") else 0,
            "checklist": [x for x in checks if x], "participants": people, "start_on": _start(b.get("start_on"), due), "labels": _labels(b.get("labels")),
            "repeat": _repeat(b.get("repeat"), due), "subtask_of": parent["id"] if parent else None, "private": 0, **_source(b)}


def _private(a, b, title):
    """A person's own task: a title is enough. It belongs to no team and no list but theirs, until they name someone on it."""
    if b.get("owner") not in (None, "", a.me) or b.get("approver") or b.get("needs_approval"):
        raise bad("private_owner", "Një detyrë private është e jotja. Për ta dhënë, zgjidh ekipin.")
    due = when(b.get("due_at"))
    return {"kind": "task", "title": title, "description": text(b.get("description"), 8000), "owner": a.me, "team_id": None, "context_id": None, "due_at": due,
            "priority": pick(b.get("priority"), PRIORITIES, "normal"), "project_id": None, "phase_id": None, "needs_approval": 0, "approver": None,
            "proof_required": 0, "restricted": 0, "private": 1, "checklist": [x for x in (text(x, 300) for x in (b.get("checklist") or [])[:50]) if x], "participants": [],
            "start_on": _start(b.get("start_on"), due), "labels": _labels(b.get("labels")), "repeat": _repeat(b.get("repeat"), due), **_source(b)}


def _start(v, due):
    v = day(v)
    if v and due and v > due[:10]:
        raise bad("start_after_due", "Fillimi është pas afatit.")
    return v


def _labels(v):
    out = sorted({text(x, 30) for x in (v or [])} - {""})
    if len(out) > 10:
        raise bad("too_many", "Deri në 10 etiketa.")
    return out


EVERY = ("day", "weekday", "week", "month", "quarter", "year")


def _repeat(v, due):
    if not v:
        return None
    every, n = pick((v or {}).get("every"), EVERY), whole((v or {}).get("n") or 1)
    if not 1 <= n <= 52:
        raise bad("bad_value", "Vlera nuk është e vlefshme.")
    if not due:
        raise bad("due_required", "Një detyrë që përsëritet ka nevojë për afatin e parë.")
    local = datetime.fromisoformat(due.replace("Z", "+00:00")).astimezone(ZoneInfo(config.TZ))
    return json.dumps({"every": every, "n": n, "day": local.day})


def next_due(due, rule, now=None):
    """The next deadline of a series: the same local time, after now, whole steps from the last one. The 31st becomes the last
    day of a shorter month and comes back to the 31st after it."""
    import calendar
    z = ZoneInfo(config.TZ)
    d = datetime.fromisoformat(due.replace("Z", "+00:00")).astimezone(z).replace(tzinfo=None)
    now = (now or datetime.now(timezone.utc)).astimezone(z).replace(tzinfo=None)
    every, n = rule["every"], rule["n"]
    while True:
        if every in ("day", "weekday"):
            d += timedelta(days=n if every == "day" else 1)
            while every == "weekday" and d.isoweekday() > 5:
                d += timedelta(days=1)
        elif every == "week":
            d += timedelta(weeks=n)
        else:
            m = d.month - 1 + n * {"month": 1, "quarter": 3, "year": 12}[every]
            y, m = d.year + m // 12, m % 12 + 1
            d = d.replace(year=y, month=m, day=min(rule.get("day", d.day), calendar.monthrange(y, m)[1]))
        if d > now:
            return d.replace(tzinfo=z).astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _repeat_next(a, t, via):
    """The next task of a series, when this one is done. repeat_of is UNIQUE: closing, reopening and closing again makes one."""
    if not t["repeat"] or not t["due_at"] or db.one("SELECT 1 FROM tasks WHERE repeat_of=?", (t["id"],)):
        return
    keep = ("kind", "title", "description", "owner", "team_id", "context_id", "requester", "project_id", "phase_id", "priority", "needs_approval", "approver", "proof_required",
            "restricted", "private", "free_close", "repeat", "delegated_by", "demo")
    due, now = next_due(t["due_at"], json.loads(t["repeat"])), db.now()
    tid = _insert(**{k: t[k] for k in keep}, due_at=due, repeat_of=t["id"], delegated_at=now if t["delegated_by"] else None)
    db.run("INSERT INTO checklist(task_id,pos,text,proof) SELECT ?,pos,text,proof FROM checklist WHERE task_id=?", (tid, t["id"]))
    db.run("INSERT INTO task_people SELECT ?,username,role FROM task_people WHERE task_id=?", (tid, t["id"]))
    db.run("INSERT INTO task_labels SELECT ?,label FROM task_labels WHERE task_id=?", (tid, t["id"]))
    audit("system", "created", "task", tid, tid, after={"owner": t["owner"], "due_at": due}, note=f"Përsëritet pas {t['code']}", via="system")


def create(a, b, via="web"):
    v = check_new(a, b)
    checks, people, labels = v.pop("checklist"), v.pop("participants"), v.pop("labels")
    given = v["owner"] != a.me
    with db.tx():
        if v.get("source") in EXTERNAL and v.get("source_ref"):
            old = db.one("SELECT id FROM tasks WHERE source=? AND source_ref=? AND status<>'cancelled'", (v["source"], v["source_ref"]))
            if old:                               # the record already has its corrective action
                seen = _short(a, old["id"])
                raise WorkError(409, "source_exists", "Ky regjistër ka tashmë një veprim në RHG Work.", task=seen)
        tid = _insert(requester=a.me, demo=1 if config.TEST else 0, delegated_by=a.me if given else None, delegated_at=db.now() if given else None, **v)
        for x in labels:
            db.insert("task_labels", task_id=tid, label=x)
        if v.get("subtask_of"):                   # who was named on a closed parent sees its parts too
            db.run("INSERT OR IGNORE INTO task_people SELECT ?,username,role FROM task_people WHERE task_id=?", (tid, v["subtask_of"]))
            db.run("UPDATE tasks SET activity_at=? WHERE id=?", (db.now(), v["subtask_of"]))
        for i, x in enumerate(checks):
            db.insert("checklist", task_id=tid, pos=i, text=x)
        if v["restricted"]:
            for p in sorted({a.me, v["owner"], *people} | ({v["approver"]} if v["approver"] else set())):
                db.insert("task_people", task_id=tid, username=p, role="participant")
        if v.get("source_url"):
            db.insert("links", task_id=tid, kind="source", title={"outlook": "Email burimor", "zenput": "Zenput", "crunchtime": "CrunchTime"}
                      .get(v["source"], "Burimi"), url=v["source_url"], external_id=v.get("source_ref"), added_by=a.me, at=db.now())
        audit(a, "created", "task", tid, tid, after={"title": v["title"], "owner": v["owner"], "team_id": v["team_id"], "due_at": v["due_at"]}, via=via)
        t = db.one("SELECT * FROM tasks WHERE id=?", (tid,))
        notify.event("assigned", t, [v["owner"]], a.me, f"assigned:{tid}:1", a.tree)
    return detail(a, tid)


# ---------------------------------------------------------------- changing
def _save(a, t, action, changes, note=None, via="web"):
    """Writes the changes of a task with its new version and the audit line of what changed."""
    diff = {k: v for k, v in changes.items() if t.get(k) != v}
    if diff:
        if t["owner"] == a_name(a):                # the owner acted: accepted, and an update asked for is answered
            if t["delegated_by"] and not t["owner_accepted_at"] and "owner" not in diff:
                diff["owner_accepted_at"] = db.now()
            if t["update_asked_at"]:
                diff["update_asked_at"] = None
        n = db.run(f"UPDATE tasks SET {','.join(k + '=?' for k in diff)}, version=version+1, updated_at=?, activity_at=? WHERE id=? AND version=?",
                   (*diff.values(), db.now(), db.now(), t["id"], t["version"])).rowcount
        if not n:
            raise WorkError(409, "changed", "Dikush e ndryshoi ndërkohë. Provo përsëri.")
    skip = {"search", "completed_at", "waiting_since", "owner_accepted_at", "update_asked_at", "delegated_at", "due_changes", "original_due"}
    audit(a, action, "task", t["id"], t["id"], {k: t.get(k) for k in diff if k not in skip}, {k: v for k, v in diff.items() if k not in skip}, note, via)
    return db.one("SELECT * FROM tasks WHERE id=?", (t["id"],))


def a_name(a):
    return a if isinstance(a, str) else a.me


NOT_WAITING = {"waiting_reason": None, "waiting_user": None, "waiting_unit": None, "waiting_text": None, "waiting_since": None}


def _finish_checks(t):
    if t["proof_required"] and not db.one("SELECT 1 FROM proofs WHERE task_id=?", (t["id"],)):
        raise bad("proof_required", "Kjo punë kërkon një provë (foto ose shënim) para mbylljes.")
    if not t["free_close"]:
        left = db.one(f"SELECT COUNT(*) n FROM tasks t WHERE t.subtask_of=? AND {_OPEN}", (t["id"],))["n"]
        if left:
            raise bad("open_subtasks", f"{left} nëndetyra janë ende të hapura.", left=left)


def set_status(a, tid, b, via="web"):
    to = pick(b.get("status"), STATUSES)
    reason = text(b.get("reason"), 1000)
    with db.tx():
        t = raw(a, tid)
        if t["status"] == to and to not in STUCK:
            return detail(a, tid)                 # already there: a repeated tap changes nothing
        fresh(t, b.get("version"))
        if to == "cancelled":
            a.need("cancel" in actions(a, t))
            if not reason:
                raise bad("reason_required", "Shkruaj arsyen e anulimit.")
            t = _save(a, t, "cancelled", {"status": to, "completed_at": db.now(), **NOT_WAITING}, reason, via)
            notify.event("status", t, _around(t), a.me, f"status:{t['id']}:{t['version']}", a.tree)
            return detail(a, tid)
        if t["status"] in ("done", "cancelled"):
            return reopen(a, tid, b, via)
        a.need("move" in actions(a, t))
        if to not in moves(a, t) and not (to in STUCK and t["status"] == to):
            raise bad("bad_move", "Ky kalim nuk lejohet këtu.", allowed=moves(a, t))
        ch = {"status": to, **NOT_WAITING}
        if to in STUCK:
            if not reason:
                raise bad("reason_required", "Shkruaj arsyen e pritjes.")
            user, unit, other = b.get("waiting_user") or None, b.get("waiting_unit") or None, text(b.get("waiting_text"), 120) or None
            if user and user not in {m["username"] for m in policy.members_on()}:
                raise bad("owner_not_in_team", "Personi nuk ka anëtarësi aktive.")
            if unit and whole(unit) not in a.tree.units:
                raise bad("bad_value", "Ekipi nuk u gjet.")
            if to == "waiting" and not (user or unit or other):
                raise bad("waiting_on_required", "Zgjidh nga kush pritet veprimi.")
            ch.update(waiting_reason=reason, waiting_user=user, waiting_unit=whole(unit) if unit else None, waiting_text=other, waiting_since=db.now())
        if to == "review":
            _finish_checks(t)
        if to == "done":
            _finish_checks(t)
            ch["completed_at"] = db.now()
        t = _save(a, t, "status", ch, reason or None, via)
        if to == "done":
            _repeat_next(a, t, via)
        if to == "review":
            notify.event("approval", t, [t["approver"]] if t["approver"] else policy.leaders(a.tree, t["team_id"], ("manager",)), a.me,
                         f"approval:{t['id']}:{t['version']}", a.tree)
        elif to in STUCK and t["waiting_user"] and not t["restricted"] and not t["private"]:
            notify.event("waiting", t, [t["waiting_user"]], a.me, f"waiting:{t['id']}:{t['version']}", a.tree)
        else:
            notify.event("status", t, _around(t), a.me, f"status:{t['id']}:{t['version']}", a.tree)
    return detail(a, tid)


def _around(t):
    return [t["owner"], t["requester"], t["delegated_by"]] + [p["username"] for p in db.q("SELECT username FROM task_people WHERE task_id=?", (t["id"],))]


def reopen(a, tid, b, via="web"):
    with db.tx():
        t = raw(a, tid)
        own = t["owner"] == a.me and t["requester"] == a.me and not t["needs_approval"]        # nobody else waits for the reason
        reason = text(b.get("reason"), 1000) or None if own else text(b.get("reason"), 1000, "reason_required", "Shkruaj arsyen e rihapjes.")
        fresh(t, b.get("version"))
        a.need("reopen" in actions(a, t))
        to = "new" if t["status"] == "cancelled" else "doing"
        t = _save(a, t, "reopened", {"status": to, "completed_at": None, "confirmed_at": None, "confirmed_by": None, "resolved_at": None,
                                     "approved_at": None, "approved_by": None, "reopened": t["reopened"] + 1}, reason, via)
        notify.event("reopened", t, _around(t), a.me, f"reopened:{t['id']}:{t['version']}", a.tree)
    return detail(a, tid)


def approve(a, tid, b, ok, via="web"):
    with db.tx():
        t = raw(a, tid)
        if ok and t["status"] == "done" and t["approved_by"] == a.me:
            return detail(a, tid)
        fresh(t, b.get("version"))
        a.need(("approve" if ok else "return") in actions(a, t))
        if ok:
            t = _save(a, t, "approved", {"status": "done", "approved_by": a.me, "approved_at": db.now(),
                                         "completed_at": t["completed_at"] or db.now()}, text(b.get("reason"), 1000) or None, via)
            _repeat_next(a, t, via)
        else:
            reason = text(b.get("reason"), 1000, "reason_required", "Shkruaj çfarë duhet rregulluar.")
            t = _save(a, t, "returned", {"status": "doing", "completed_at": None}, reason, via)
        notify.event("status", t, _around(t), a.me, f"status:{t['id']}:{t['version']}", a.tree)
    return detail(a, tid)


def edit(a, tid, b, via="web"):
    """Owner, deadline, priority, title, description, approver, phase. Only the fields sent are changed."""
    with db.tx():
        t = raw(a, tid)
        fresh(t, b.get("version"))
        allowed, ch = actions(a, t), {}
        fields = set(b) & {"owner", "due_at", "priority", "title", "description", "phase_id", "start_on", "labels", "repeat", "free_close", "proof_required", "approver", "project_id"}
        if not fields:
            raise bad("nothing", "Asgjë për të ndryshuar.")
        if "owner" in fields:
            a.need("assign" in allowed)
            if t["kind"] == "request" and not t["accepted_at"]:
                raise bad("accept_first", "Prano kërkesën para se të caktosh pronarin.")
            if t["private"]:
                raise bad("private_owner", "Një detyrë private është e jotja. Për ta dhënë, zgjidh ekipin.")
            ch["owner"] = _owner_ok(a, t["team_id"], b["owner"])
            if ch["owner"] != t["owner"]:
                if not (b.get("due_at") or t["due_at"]) and ch["owner"] != a.me:
                    raise bad("due_required", "Cakto afatin para se ta japësh detyrën.")
                mine_ = ch["owner"] == a.me
                ch.update(delegated_by=None if mine_ else a.me, delegated_at=None if mine_ else db.now(), owner_accepted_at=None, update_asked_at=None)
            if t["approver"] == ch["owner"]:
                raise bad("approver_is_owner", "Miratuesi duhet të jetë person tjetër nga pronari.")
        if fields - {"owner"}:
            a.need("edit" in allowed)
        if "due_at" in fields:
            ch["due_at"] = when(b["due_at"])
            if not ch["due_at"] and (t["delegated_by"] or t["kind"] != "task" or t["repeat"]):
                raise bad("due_required", "Kjo detyrë ka nevojë për afat.")
            if t["due_at"] and ch["due_at"] != t["due_at"]:
                ch["due_changes"] = t["due_changes"] + 1
            if not t["original_due"]:
                ch["original_due"] = ch["due_at"]
        due = ch.get("due_at", t["due_at"])
        if "start_on" in fields:
            ch["start_on"] = _start(b["start_on"], due)
        if "repeat" in fields:
            ch["repeat"] = _repeat(b["repeat"], due)
        for k in ("free_close", "proof_required"):
            if k in fields:
                ch[k] = 1 if b[k] else 0
        if "approver" in fields:
            who = b["approver"] or None
            if t["kind"] == "request" or t["private"]:
                raise bad("bad_value", "Këtu nuk ka miratues.")
            if who and (who == ch.get("owner", t["owner"]) or who not in {**policy.assignable(a.tree, t["team_id"]), **policy.assignable(a.tree, t["context_id"])}):
                raise bad("owner_not_in_team", "Miratuesi duhet të jetë person tjetër, me anëtarësi aktive këtu.", field="approver")
            ch.update(approver=who, needs_approval=1 if who else 0)
        if "project_id" in fields:
            ch.update(project_id=_project(a, b["project_id"])["id"] if b["project_id"] else None, phase_id=None)
            if t["private"] and ch["project_id"]:
                raise bad("private_owner", "Një detyrë private nuk hyn në projekt.")
        if "priority" in fields:
            ch["priority"] = pick(b["priority"], PRIORITIES)
        if "title" in fields:
            ch["title"] = text(b["title"], 200, "title_required", "Shkruaj titullin.")
        if "description" in fields:
            ch["description"] = text(b["description"], 8000)
        if "phase_id" in fields:
            ch["phase_id"] = whole(b["phase_id"]) if b["phase_id"] else None
            if ch["phase_id"] and not db.one("SELECT 1 FROM phases WHERE id=? AND project_id=?", (ch["phase_id"], ch.get("project_id", t["project_id"]))):
                raise bad("bad_phase", "Faza nuk i përket projektit.")
        if "title" in ch or "description" in ch:
            ch["search"] = fold(f"{t['code']} {ch.get('title', t['title'])} {ch.get('description', t['description'])}")
        old = t["owner"]
        if "labels" in fields:
            new, had = _labels(b["labels"]), sorted(r["label"] for r in db.q("SELECT label FROM task_labels WHERE task_id=?", (t["id"],)))
            if new != had:
                db.run("DELETE FROM task_labels WHERE task_id=?", (t["id"],))
                for x in new:
                    db.insert("task_labels", task_id=t["id"], label=x)
                audit(a, "labels", "task", t["id"], t["id"], {"labels": had}, {"labels": new}, via=via)
            if fields == {"labels"}:
                return detail(a, tid)
        t = _save(a, t, "reassigned" if "owner" in ch and ch["owner"] != old else "edited", ch, text(b.get("reason"), 1000) or None, via)
        if t["owner"] != old:
            if t["restricted"]:
                db.run("INSERT OR IGNORE INTO task_people VALUES (?,?,'participant')", (t["id"], t["owner"]))
            notify.event("assigned", t, [t["owner"]], a.me, f"assigned:{t['id']}:{t['version']}", a.tree)
        elif "due_changes" in ch:
            notify.event("deadline", t, _around(t), a.me, f"deadline:{t['id']}:{t['version']}", a.tree)
    return detail(a, tid)


def comment(a, tid, b, via="web"):
    body = text(b.get("text"), 4000, "text_required", "Shkruaj komentin.")
    with db.tx():
        t = raw(a, tid)
        named = sorted(set(b.get("mentions") or []))
        if not set(named) <= {p["username"] for p in mentionable(a, t)}:
            raise bad("mention_unseen", "Një person i përmendur nuk e sheh këtë detyrë.")
        reply = b.get("reply_to") or None
        if reply and not db.one("SELECT 1 FROM comments WHERE id=? AND task_id=?", (whole(reply), t["id"])):
            raise missing()
        cid = db.insert("comments", task_id=t["id"], author=a.me, at=db.now(), text=body, via=via, reply_to=whole(reply) if reply else None, mentions=json.dumps(named))
        audit(a, "commented", "comment", cid, t["id"], via=via)
        db.run("UPDATE tasks SET activity_at=?, update_asked_at=CASE WHEN owner=? THEN NULL ELSE update_asked_at END WHERE id=?", (db.now(), a.me, t["id"]))
        notify.event("mention", t, named, a.me, f"mention:{cid}", a.tree)
        notify.event("comment", t, set(_around(t)) - set(named), a.me, f"comment:{cid}", a.tree)
    return detail(a, tid)


def set_check(a, tid, item, b, via="web"):
    """One line of the checklist. Two people ticking different lines never collide; on the same line the second one is told."""
    to = pick(b.get("state"), ("open", "done", "problem"))
    note = text(b.get("note"), 500)
    with db.tx():
        t = raw(a, tid)
        a.need("edit_checklist" in actions(a, t))
        c = db.one("SELECT * FROM checklist WHERE id=? AND task_id=?", (whole(item), t["id"]))
        if not c:
            raise missing()
        if c["state"] == to and (c["note"] or "") == note:
            return detail(a, tid)
        if b.get("was") and b["was"] != c["state"]:
            raise WorkError(409, "changed", "Dikush e ndryshoi këtë pikë ndërkohë.", version=t["version"])
        if to == "problem" and not note:
            raise bad("reason_required", "Shkruaj çfarë nuk shkon.")
        db.run("UPDATE checklist SET state=?,note=?,by_user=?,at=? WHERE id=?", (to, note or None, a.me, db.now(), c["id"]))
        audit(a, "checklist", "checklist", c["id"], t["id"], {"state": c["state"]}, {"state": to}, f"{c['text']}" + (f": {note}" if note else ""), via)
        if t["status"] == "new" and t["kind"] == "routine":
            _save(a, t, "status", {"status": "doing"}, via=via)
    return detail(a, tid)


def add_check(a, tid, b):
    body = text(b.get("text"), 300, "text_required", "Shkruaj pikën.")
    with db.tx():
        t = raw(a, tid)
        a.need("edit_checklist" in actions(a, t) and t["kind"] != "routine")
        n = db.one("SELECT COALESCE(MAX(pos),-1)+1 n FROM checklist WHERE task_id=?", (t["id"],))["n"]
        cid = db.insert("checklist", task_id=t["id"], pos=n, text=body)
        audit(a, "checklist_added", "checklist", cid, t["id"], note=body)
    return detail(a, tid)


def follow(a, tid, b):
    """Adds or removes a follower (on a restricted task: a participant, which is what lets the person see it)."""
    who, on = b.get("username") or a.me, b.get("on", True)
    with db.tx():
        t = raw(a, tid)
        a.need(who == a.me or a.can_manage(t) or (t["restricted"] and t["requester"] == a.me))
        role = "participant" if t["restricted"] else "collaborator" if t["private"] else pick(b.get("role"), ("follower", "collaborator"), "follower")
        if role == "collaborator" and on:
            a.need(a.can_manage(t) or t["owner"] == a.me)
        if on:
            if who not in {m["username"] for m in policy.members_on()}:
                raise bad("owner_not_in_team", "Personi nuk ka anëtarësi aktive.")
            n = db.run("INSERT OR IGNORE INTO task_people VALUES (?,?,?)", (t["id"], who, role)).rowcount
        else:
            if role == "participant" and who in (t["owner"], t["requester"]):
                raise bad("bad_value", "Pronari dhe kërkuesi mbeten pjesëmarrës.")
            n = db.run("DELETE FROM task_people WHERE task_id=? AND username=? AND role=?", (t["id"], who, role)).rowcount
        if n and (t["private"] or t["restricted"]):       # its parts follow it
            for s in db.q("SELECT id FROM tasks WHERE subtask_of=?", (t["id"],)):
                db.run("INSERT OR IGNORE INTO task_people VALUES (?,?,?)" if on else "DELETE FROM task_people WHERE task_id=? AND username=? AND role=?", (s["id"], who, role))
        if n and on and who != a.me:
            notify.event("assigned" if role == "collaborator" else "status", t, [who], a.me, f"named:{t['id']}:{who}:{db.now()}", None)
        if n:
            audit(a, role + ("_added" if on else "_removed"), "task", t["id"], t["id"], after={"follower": who})
    return {"ok": True} if who == a.me and not on and (t["restricted"] or t["private"] and t["owner"] != a.me) else detail(a, tid)


# ---------------------------------------------------------------- requests
def request_types():
    return [{"key": r["key"], "sq": r["label_sq"], "en": r["label_en"], "fields": json.loads(r["fields"])} for r in db.q("SELECT * FROM request_types ORDER BY rowid")]


def route(tree, type_key, place):
    """The team that answers a type of request for a place: the line of the place, of its brand, or the general one."""
    for uid in tree.above(place) + [None]:
        r = db.one("SELECT * FROM request_routes WHERE type_key=? AND unit_id IS ?", (type_key, uid))
        if r:
            return r
    raise bad("no_route", "Nuk është caktuar ende ekipi për këtë lloj kërkese. Njofto administratorin e RHG Work.")


def open_request(a, b, via="web"):
    a.member()
    rt = db.one("SELECT * FROM request_types WHERE key=?", (b.get("type"),))
    if not rt:
        raise bad("type_required", "Zgjidh llojin e kërkesës.")
    place = whole(b.get("place"), "context_required", "Zgjidh lokacionin.")
    if place not in a.near or a.tree.units[place]["kind"] not in ("location", "department"):
        raise denied("Mund të hapësh kërkesa vetëm për vendet ku punon.")
    form = {}
    for f in json.loads(rt["fields"]):
        v = text((b.get("form") or {}).get(f["key"]), 1000)
        if f.get("required") and not v:
            raise bad("field_required", f"Plotëso: {f['sq']}", field=f["key"])
        if v and f["type"] == "select" and v not in [o["key"] for o in f["options"]]:
            raise bad("bad_value", f"Vlera e “{f['sq']}” nuk është e vlefshme.", field=f["key"])
        if v and f["type"] == "number" and not re.fullmatch(r"\d+([.,]\d+)?", v):
            raise bad("bad_value", f"“{f['sq']}” duhet të jetë numër.", field=f["key"])
        if v:
            form[f["key"]] = v
    r = route(a.tree, rt["key"], place)
    prio = pick(b.get("priority"), PRIORITIES, "normal")
    hours = max(1, r["respond_hours"] // 4) if prio == "urgent" else r["respond_hours"]
    by = (datetime.now(timezone.utc) + timedelta(hours=hours)).strftime("%Y-%m-%dT%H:%M:%SZ")
    with db.tx():
        tid = _insert(kind="request", title=text(b.get("title"), 200, "title_required", "Shkruaj shkurt çfarë duhet."), description=text(b.get("description"), 8000),
                      team_id=r["team_id"], context_id=place, requester=a.me, priority=prio, request_type=rt["key"], form=json.dumps(form, ensure_ascii=False),
                      respond_by=by, demo=1 if config.TEST else 0)
        audit(a, "created", "task", tid, tid, after={"team_id": r["team_id"], "respond_by": by}, via=via)
        t = db.one("SELECT * FROM tasks WHERE id=?", (tid,))
        notify.event("request", t, policy.leaders(a.tree, r["team_id"]), a.me, f"request:{tid}:1", a.tree)
    return detail(a, tid)


def accept(a, tid, b, via="web"):
    """The team takes the request: its owner and its deadline are set here."""
    with db.tx():
        t = raw(a, tid)
        if t["accepted_at"] and t["accepted_by"] == a.me and t["owner"] == b.get("owner"):
            return detail(a, tid)
        fresh(t, b.get("version"))
        a.need("accept" in actions(a, t))
        owner = _owner_ok(a, t["team_id"], b.get("owner") or a.me)
        due = when(b.get("due_at"))
        if not due:
            raise bad("due_required", "Cakto afatin.")
        t = _save(a, t, "accepted", {"accepted_at": db.now(), "accepted_by": a.me, "owner": owner, "due_at": due, "status": "doing",
                                     "original_due": t["original_due"] or due, "delegated_by": a.me if owner != a.me else None, "delegated_at": db.now() if owner != a.me else None, "owner_accepted_at": None,
                                     "priority": pick(b.get("priority"), PRIORITIES, t["priority"])}, via=via)
        notify.event("assigned", t, [owner], a.me, f"assigned:{t['id']}:{t['version']}", a.tree)
        notify.event("accepted", t, [t["requester"]], a.me, f"accepted:{t['id']}:{t['version']}", a.tree)
    return detail(a, tid)


def resolve(a, tid, b, via="web"):
    with db.tx():
        t = raw(a, tid)
        if t["status"] == "review" and t["kind"] == "request":
            return detail(a, tid)
        fresh(t, b.get("version"))
        a.need("resolve" in actions(a, t))
        _finish_checks(t)
        t = _save(a, t, "resolved", {"status": "review", "resolution": text(b.get("resolution"), 4000, "resolution_required", "Shkruaj çfarë u bë."),
                                     "resolved_at": db.now(), **NOT_WAITING}, via=via)
        notify.event("resolved", t, [t["requester"]], a.me, f"resolved:{t['id']}:{t['version']}", a.tree)
    return detail(a, tid)


def confirm(a, tid, b, via="web"):
    with db.tx():
        t = raw(a, tid)
        if t["status"] == "done" and t["confirmed_by"] == a.me:
            return detail(a, tid)
        fresh(t, b.get("version"))
        a.need("confirm" in actions(a, t))
        t = _save(a, t, "confirmed", {"status": "done", "confirmed_at": db.now(), "confirmed_by": a.me, "completed_at": db.now()}, via=via)
        notify.event("status", t, _around(t), a.me, f"status:{t['id']}:{t['version']}", a.tree)
    return detail(a, tid)


def reroute(a, tid, b, via="web"):
    """Another team takes the request: it is accepted again there."""
    reason = text(b.get("reason"), 1000, "reason_required", "Shkruaj arsyen e ricaktimit.")
    with db.tx():
        t = raw(a, tid)
        fresh(t, b.get("version"))
        a.need("reroute" in actions(a, t))
        team = _team(a, b.get("team_id"))
        if team == t["team_id"]:
            raise bad("same_team", "Kërkesa është tashmë te ky ekip.")
        hours = db.one("SELECT MIN(respond_hours) h FROM request_routes WHERE team_id=?", (team,))["h"] or 24
        by = (datetime.now(timezone.utc) + timedelta(hours=hours)).strftime("%Y-%m-%dT%H:%M:%SZ")
        t = _save(a, t, "rerouted", {"team_id": team, "delegated_by": None, "delegated_at": None, "owner": None, "accepted_at": None, "accepted_by": None, "status": "new", "due_at": None,
                                     "respond_by": by, "resolution": None, "resolved_at": None, **NOT_WAITING}, reason, via)
        notify.event("request", t, policy.leaders(a.tree, team), a.me, f"request:{t['id']}:{t['version']}", a.tree)
    sql, args = a.visible()                      # it may have left the view of who sent it on
    return detail(a, tid) if db.one(f"SELECT 1 FROM tasks t WHERE t.id=? AND {sql}", (t["id"], *args)) else {"ok": True, "left": True, "code": t["code"]}


# ---------------------------------------------------------------- projects
def projects(a, status="active"):
    sql, args = a.project_visible()
    names, out = _names(), []
    for p in db.q(f"SELECT p.* FROM projects p WHERE p.status=? AND {sql} ORDER BY p.due_on IS NULL, p.due_on, p.id", (pick(status, ("active", "done", "cancelled")), *args)):
        out.append(_project_line(a, p, names))
    return out


def _project_line(a, p, names):
    where, args = a.visible()
    c = db.one(f"""SELECT COUNT(*) n, SUM(status='done') done, SUM(status IN ('waiting','blocked')) blocked,
                   SUM(status IN ('new','doing','waiting','blocked','review') AND due_at<?) late FROM tasks t WHERE project_id=? AND status<>'cancelled' AND subtask_of IS NULL AND {where}""",
               (db.now(), p["id"], *args))
    return {**{k: p[k] for k in ("id", "code", "name", "status", "due_on", "restricted", "version", "owner")}, "owner_name": names.get(p["owner"]),
            "unit": a.tree.name(p["unit_id"]), "tasks": c["n"], "done": c["done"] or 0, "blocked": c["blocked"] or 0, "late": c["late"] or 0}


def _project(a, pid):
    sql, args = a.project_visible()
    p = db.one(f"SELECT p.* FROM projects p WHERE p.id=? AND {sql}", (whole(pid, "not_found"), *args))
    if not p:
        raise missing()
    return p


def project(a, pid):
    p, names = _project(a, pid), _names()
    full = a.runs_project(p["id"]) or p["unit_id"] in a.read
    total = db.one("SELECT COUNT(*) n FROM tasks WHERE project_id=? AND status<>'cancelled' AND subtask_of IS NULL", (p["id"],))["n"]
    line = _project_line(a, p, names)
    return {**line, "description": p["description"], "phases": db.q("SELECT id,pos,name,due_on FROM phases WHERE project_id=? ORDER BY pos", (p["id"],)),
            "units": [{"id": u["unit_id"], "name": a.tree.name(u["unit_id"])} for u in db.q("SELECT unit_id FROM project_units WHERE project_id=?", (p["id"],))],
            "people": [{"username": x["username"], "name": names.get(x["username"]), "role": x["role"]} for x in db.q("SELECT * FROM project_people WHERE project_id=? ORDER BY role DESC, username", (p["id"],))],
            "can_manage": a.runs_project(p["id"]), "partial": total > line["tasks"] and not full,
            "teams": [{"id": x, "name": a.tree.name(x)} for x in sorted({x["unit_id"] for x in db.q("SELECT unit_id FROM project_units WHERE project_id=?", (p["id"],))} | {p["unit_id"]})]}


def save_project(a, b, pid=None):
    a.member()
    with db.tx():
        p = _project(a, pid) if pid else None
        if p:
            a.need(a.runs_project(p["id"]))
            fresh(p, b.get("version"))
        unit = whole(b.get("unit_id") or (p or {}).get("unit_id"), "team_required", "Zgjidh departamentin ose lokacionin.")
        if not p:
            a.need(unit in a.lead)
        name = text(b.get("name", (p or {}).get("name")), 160, "title_required", "Shkruaj emrin e projektit.")
        owner = b.get("owner") or (p or {}).get("owner") or a.me
        known = {m["username"] for m in policy.members_on()}
        if owner not in known:
            raise bad("owner_not_in_team", "Pronari nuk ka anëtarësi aktive.")
        v = {"name": name, "description": text(b.get("description", (p or {}).get("description")), 8000), "owner": owner, "unit_id": unit,
             "due_on": day(b.get("due_on", (p or {}).get("due_on"))), "restricted": 1 if b.get("restricted", (p or {}).get("restricted")) else 0,
             "status": pick(b.get("status") or (p or {}).get("status"), ("active", "done", "cancelled"), "active")}
        if p:
            if v["restricted"] < p["restricted"]:
                raise bad("bad_value", "Një projekt i kufizuar nuk hapet; krijo një të ri.")
            a._runs.clear()
            db.run(f"UPDATE projects SET {','.join(k + '=?' for k in v)}, version=version+1 WHERE id=?", (*v.values(), p["id"]))
            pid = p["id"]
        else:
            pid = db.insert("projects", created_at=db.now(), created_by=a.me, demo=1 if config.TEST else 0, **v)
            db.run("UPDATE projects SET code=? WHERE id=?", (f"PR-{pid:04d}", pid))
        if "units" in b:
            db.run("DELETE FROM project_units WHERE project_id=?", (pid,))
            for u in {whole(x) for x in b["units"]}:
                db.insert("project_units", project_id=pid, unit_id=_team(a, u))
        if "people" in b:
            if not {x["username"] for x in b["people"]} <= known:
                raise bad("owner_not_in_team", "Një anëtar nuk ka anëtarësi aktive.")
            db.run("DELETE FROM project_people WHERE project_id=?", (pid,))
            for x in {x["username"]: x for x in b["people"]}.values():
                db.insert("project_people", project_id=pid, username=x["username"], role=pick(x.get("role"), ("member", "manager"), "member"))
        if "phases" in b:
            keep = []
            for i, x in enumerate(b["phases"][:20]):
                n, d = text(x.get("name"), 80, "title_required", "Shkruaj emrin e fazës."), day(x.get("due_on"))
                if x.get("id") and db.run("UPDATE phases SET pos=?,name=?,due_on=? WHERE id=? AND project_id=?", (i, n, d, whole(x["id"]), pid)).rowcount:
                    keep.append(whole(x["id"]))
                else:
                    keep.append(db.insert("phases", project_id=pid, pos=i, name=n, due_on=d))
            marks = ",".join(map(str, keep)) or "NULL"
            db.run(f"UPDATE tasks SET phase_id=NULL WHERE project_id=? AND phase_id NOT IN ({marks})", (pid,))
            db.run(f"DELETE FROM phases WHERE project_id=? AND id NOT IN ({marks})", (pid,))
        audit(a, "project_saved" if p else "project_created", "project", pid, before={k: p[k] for k in v} if p else None, after=v)
    return project(a, pid)


# ---------------------------------------------------------------- the managers' summary
def summary(a, unit=None, days=7):
    """Indicators, each with the filter of the list behind it. A part that cannot be read is reported as missing, not as 0."""
    a.member()
    if not a.read:
        raise denied("Përmbledhja është për drejtuesit.")
    days = whole(days)
    if days not in (1, 7, 30, 90):
        raise bad("bad_value", "Periudha nuk është e vlefshme.")
    base = {}
    if unit:
        if whole(unit) not in a.read:
            raise missing()
        base["place"] = whole(unit)
    end = policy.today()
    start = (datetime.fromisoformat(end) - timedelta(days=days - 1)).date().isoformat()
    period = {"from": start, "to": end}

    def n(f):
        where, args = filters(a, {**base, **f})
        return db.one(f"SELECT COUNT(*) n FROM tasks t WHERE {where}", args)["n"]

    def tile(key, f):
        f = {**base, "work": 1, **f}
        return {"key": key, "value": n(f), "filter": f}

    def routines():
        due, ok = n({"run": "due", **period}), n({"run": "ontime", **period})
        return {"due": due, "ontime": ok, "rate": round(100 * ok / due) if due else None, "filter": {**base, "run": "missed", **period},
                "filter_all": {**base, "run": "due", **period}}

    def load():
        where, args = filters(a, {**base, "work": 1, "status": "open"})
        rows = db.q(f"""SELECT t.team_id, COUNT(*) n, SUM(t.due_at<?) late, SUM(t.status IN ('waiting','blocked')) blocked, SUM(t.owner IS NULL) free
                        FROM tasks t WHERE {where} GROUP BY t.team_id ORDER BY n DESC""", (db.now(), *args))
        # the list opened by a team holds everything under it, so a team is counted the same way
        out = []
        for r in rows:
            f = {**base, "work": 1, "team": r["team_id"], "status": "open"}
            out.append({"team": a.tree.name(r["team_id"]), "place": a.tree.name(a.tree.place(r["team_id"])), "open": n(f), "late": n({**f, "due": "overdue"}),
                        "blocked": n({**f, "blocked": 1}), "free": n({**f, "owner": "none"}), "filter": f})
        return out

    parts, failed = {}, []
    for key, fn in (("tiles", lambda: [tile("overdue", {"due": "overdue"}), tile("blocked", {"blocked": 1}), tile("late_answer", {"late_answer": 1}),
                                       tile("open", {"status": "open"})]), ("routines", routines), ("load", load)):
        try:
            parts[key] = fn()
        except WorkError:
            raise
        except Exception as exc:                                    # noqa: BLE001
            print(f"[summary] {key}: {exc!r}")
            parts[key] = None
            failed.append(key)
    return {**parts, "state": "partial" if failed else "complete", "missing": failed, "as_of": db.now(), "period": {**period, "days": days},
            "unit": base.get("place"), "units": [{"id": x, "name": a.tree.name(x), "kind": a.tree.units[x]["kind"]} for x in sorted(a.read) if a.tree.units[x]["kind"] != "team"]}
