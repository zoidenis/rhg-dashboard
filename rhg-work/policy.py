"""Who sees and does what. Every way to the data goes through here: the screens, search, summaries, export,
notifications and MCP all read tasks with Access.visible(), and every change asks one of the can_* below.

A person needs, today: an active Pulse account with work.use, and at least one membership in force. A membership gives
a role on a unit and on everything under it:
  staff      what they own, asked for or follow; the routines and incidents of their team; the requests sent to it
  lead       (shift or team lead) all the work of the unit, and hands it out
  manager    the same, plus requests' confirmation, routines and handovers of the place
  executive  reads the unit and everything under it, and comments; opens projects and gives tasks there, and manages the
             ones they gave. The work that others gave stays with its leads
A restricted task or project is seen only by the people named on it: no role opens it, not even work.admin, which is
for the configuration.
"""
from datetime import datetime
from zoneinfo import ZoneInfo

import config
import db
from errors import WorkError, denied

READ_ROLES = ("lead", "manager", "executive")


def today(tz=None):
    return datetime.now(ZoneInfo(tz or config.TZ)).date().isoformat()


class Tree:
    """The organisation, read once per request."""

    def __init__(self):
        self.units = {u["id"]: u for u in db.q("SELECT * FROM units")}
        self.kids = {}
        for u in self.units.values():
            self.kids.setdefault(u["parent_id"], []).append(u["id"])

    def under(self, uid):
        out, todo = set(), [uid]
        while todo:
            x = todo.pop()
            if x not in out:
                out.add(x)
                todo += self.kids.get(x, [])
        return out

    def above(self, uid):
        """The unit and its parents, nearest first."""
        out = []
        while uid in self.units and uid not in out:
            out.append(uid)
            uid = self.units[uid]["parent_id"]
        return out

    def name(self, uid):
        u = self.units.get(uid)
        return u["name"] if u else None

    def place(self, uid):
        """The location or department a unit belongs to."""
        for x in self.above(uid):
            if self.units[x]["kind"] in ("location", "department"):
                return x
        return uid


def in_scope(unit, scope):
    """A Pulse account cut to some locations keeps that cut here, for every unit linked to Business Central."""
    if not unit["company"]:
        return True
    comps = (scope or {}).get("companies", "*")
    if comps != "*" and unit["company"] not in comps:
        return False
    codes = ((scope or {}).get("locations") or {}).get(unit["company"], "*")
    return codes == "*" or not unit["bc_code"] or unit["bc_code"] in codes


def members_on(day=None):
    d = day or today()
    return db.q("""SELECT m.*, p.name, p.email FROM memberships m JOIN people p USING(username)
                   WHERE p.active=1 AND (starts_on IS NULL OR starts_on<=?) AND (ends_on IS NULL OR ends_on>=?)""", (d, d))


class Access:
    def __init__(self, user):
        if not user:
            raise WorkError(401, "signed_out", "Hyr në Pulse për të vazhduar.")
        perms = user.get("permissions") or []
        if "work.use" not in perms:
            raise WorkError(403, "no_work", "Llogaria jote nuk ka RHG Work. Kërkoja administratorit të Pulse.")
        self.user, self.me = user, user["username"]
        self.admin = "work.admin" in perms
        self.tree = Tree()
        self.memberships = []
        self._runs, self._helps = {}, None
        self.staff, self.read, self.lead, self.manager, self.give = set(), set(), set(), set(), set()     # give: may give work there
        for m in members_on():
            if m["username"] != self.me or not in_scope(self.tree.units[m["unit_id"]], user.get("scope")):
                continue
            under = {x for x in self.tree.under(m["unit_id"]) if in_scope(self.tree.units[x], user.get("scope"))}
            self.memberships.append(m)
            if m["role"] == "staff":
                self.staff |= under
            else:
                self.read |= under
                self.give |= under
                if m["role"] != "executive":
                    self.lead |= under
                if m["role"] == "manager":
                    self.manager |= under
        self.units = self.staff | self.read
        # the place a team belongs to counts as near: a cook may own a task given to the whole restaurant
        # places where the person works (executives only read theirs): tasks, shifts and handovers happen there
        self.work = set(self.staff | self.lead)
        self.near = set(self.units)
        for m in self.memberships:
            self.near |= {x for x in self.tree.above(m["unit_id"]) if self.tree.units[x]["kind"] in ("location", "department")}
            if m["role"] != "executive":
                self.work |= {x for x in self.tree.above(m["unit_id"]) if self.tree.units[x]["kind"] in ("location", "department")}

    def member(self):
        """A person without a membership in force sees no work at all."""
        if not self.memberships:
            raise WorkError(403, "no_membership", "Nuk ke një anëtarësi aktive në asnjë ekip. Kërkoja administratorit të RHG Work.")
        return self

    # ------------------------------------------------------------ reading
    def visible(self, t="t"):
        """(SQL condition, arguments) for the tasks this person may see."""
        if not self.memberships:
            return "0", []
        ids = lambda s: "(" + (",".join(str(int(x)) for x in sorted(s)) or "NULL") + ")"      # noqa: E731
        shared = f"EXISTS (SELECT 1 FROM task_people x WHERE x.task_id={t}.id AND x.username=?)"
        named = f"EXISTS (SELECT 1 FROM task_people x WHERE x.task_id={t}.id AND x.username=? AND x.role='participant')"
        in_project = f"EXISTS (SELECT 1 FROM project_people x WHERE x.project_id={t}.project_id AND x.username=?)"
        runs_project = (f"EXISTS (SELECT 1 FROM projects p WHERE p.id={t}.project_id AND (p.owner=? OR EXISTS (SELECT 1 FROM "
                        f"project_people x WHERE x.project_id=p.id AND x.username=? AND x.role='manager')))")
        closed_project = f"EXISTS (SELECT 1 FROM projects p WHERE p.id={t}.project_id AND p.restricted=1)"
        follows = f"EXISTS (SELECT 1 FROM task_people x WHERE x.task_id={t}.id AND x.username=?)"
        near = f"({t}.team_id IN {ids(self.near)} OR {t}.context_id IN {ids(self.near)})"
        sql = f"""(CASE
          WHEN {t}.private=1 THEN ({t}.owner=? OR {shared})
          WHEN {t}.restricted=1 THEN {named}
          WHEN {closed_project} THEN ({in_project} OR {runs_project})
          ELSE ({t}.team_id IN {ids(self.read)} OR {t}.context_id IN {ids(self.read)}
             OR ({t}.kind IN ('routine','request') AND {t}.team_id IN {ids(self.staff)})
             OR ({t}.kind='incident' AND {t}.context_id IN {ids(self.near)})
             OR ({near} AND ({t}.owner=? OR {t}.requester=? OR {t}.approver=? OR {t}.delegated_by=? OR {follows}))
             OR {runs_project}) END)"""
        m = self.me
        return sql, [m] * sql.count("?")

    def project_visible(self, p="p"):
        ids = "(" + (",".join(str(int(x)) for x in sorted(self.units)) or "NULL") + ")"
        read = "(" + (",".join(str(int(x)) for x in sorted(self.read)) or "NULL") + ")"
        if not self.memberships:
            return "0", []
        named = f"EXISTS (SELECT 1 FROM project_people x WHERE x.project_id={p}.id AND x.username=?)"
        return (f"({p}.owner=? OR {named} OR ({p}.restricted=0 AND ({p}.unit_id IN {read} OR EXISTS (SELECT 1 FROM project_units y "
                f"WHERE y.project_id={p}.id AND y.unit_id IN {ids}))))"), [self.me, self.me]

    # ------------------------------------------------------------ changing (always after the task was read as visible)
    def runs_project(self, pid):
        if not pid:
            return False
        if pid not in self._runs:
            self._runs[pid] = self._runs_project(pid)
        return self._runs[pid]

    def _runs_project(self, pid):
        return bool(db.one("""SELECT 1 FROM projects p WHERE p.id=? AND (p.owner=? OR EXISTS (SELECT 1 FROM
            project_people x WHERE x.project_id=p.id AND x.username=? AND x.role='manager'))""", (pid, self.me, self.me)))

    def can_manage(self, t):
        """Give it to someone, change its deadline, priority and description, cancel it."""
        if t["private"]:
            return t["owner"] == self.me
        if t["owner"] == self.me and t["requester"] == self.me and not t["delegated_by"] and t["kind"] in ("task", "incident"):
            return True                              # what a person gave to themselves is theirs to change
        return t["team_id"] in self.lead or (t["delegated_by"] == self.me and t["team_id"] in self.give) or self.runs_project(t["project_id"])

    def helps(self, t):
        """A collaborator ticks the checklist and adds proof; the status stays with the owner."""
        if self._helps is None:
            self._helps = {r["task_id"] for r in db.q("SELECT task_id FROM task_people WHERE username=? AND role='collaborator'", (self.me,))}
        return t["id"] in self._helps

    def can_work(self, t):
        """Move its status, tick its checklist, add proof."""
        return t["owner"] == self.me or self.can_manage(t) or (t["kind"] == "routine" and t["team_id"] in self.staff)

    def can_confirm(self, t):
        """A request's solution is confirmed by the side that asked."""
        return t["kind"] == "request" and (t["requester"] == self.me or t["context_id"] in self.lead)

    def can_approve(self, t):
        if t["approver"]:
            return t["approver"] == self.me
        return t["team_id"] in self.manager and t["owner"] != self.me

    def need(self, ok):
        if not ok:
            raise denied()


def assignable(tree, team_id):
    """{username: name} of the people in force who work in a team: members of it, of what it belongs to (its location or
    department) or of what is under it. Executives read, so they are not given work."""
    near = tree.under(team_id) | {x for x in tree.above(team_id) if tree.units[x]["kind"] != "group"}
    return {m["username"]: m["name"] for m in members_on() if m["unit_id"] in near and m["role"] != "executive"}


def takes(a, team_id):
    """The same, for this person: an executive takes on, or approves, what they themselves set up in the units they read."""
    return {**assignable(a.tree, team_id), **({a.me: a.user["name"]} if team_id in a.give else {})}


def leaders(tree, uid, roles=("lead", "manager")):
    """The people who lead a unit, nearest level first; falls back upwards when a level has none."""
    ms = members_on()
    for x in tree.above(uid):
        got = sorted({m["username"] for m in ms if m["unit_id"] == x and m["role"] in roles})
        if got:
            return got
    return []
