"""Drafts and proposed changes. Unicorn (or an email) prepares; the person confirms in RHG Work; only then it happens.

No tool can confirm: the confirmation is a request of the screens, with the person's own session and CSRF token. The
access is asked again at that moment, on the task as it is then.
"""
import json
import re
from datetime import datetime, timedelta, timezone

import config
import db
import policy
import service
from errors import WorkError, bad, missing

KEEP_DAYS = 14
DRAFT_FIELDS = ("title", "description", "owner", "team_id", "context_id", "due_at", "priority", "project_id", "phase_id", "checklist",
                "needs_approval", "approver", "proof_required", "private", "labels", "start_on")


def _key(v):
    v = str(v or "")
    if not re.fullmatch(r"[\w.:=+/@<>-]{4,500}", v):
        raise bad("key_required", "Jep idempotency_key (4–500 shkronja, pa hapësira): i njëjti çelës për të njëjtin veprim.")
    return v


def _new(a, kind, payload, dedupe, via, task_id=None, verify=(), source=None, ref=None, url=None, note=None):
    a.member()
    with db.tx():
        old = db.one("SELECT * FROM proposals WHERE username=? AND dedupe=?", (a.me, dedupe))
        if old:                                      # prepared before: the same one, whatever became of it
            return show(a, old)
        pid = db.insert("proposals", username=a.me, kind=kind, task_id=task_id, payload=json.dumps(payload, ensure_ascii=False), verify=json.dumps(list(verify)),
                        source=source, source_ref=ref, source_url=url, source_note=note, via=via, dedupe=dedupe, created_at=db.now())
        service.audit(a, "proposed", "proposal", pid, task_id, after={"kind": kind}, via=via)
        return show(a, db.one("SELECT * FROM proposals WHERE id=?", (pid,)))


def _clean(b):
    out = {k: b[k] for k in DRAFT_FIELDS if b.get(k) not in (None, "", [])}
    out["title"] = service.text(out.get("title"), 200, "title_required", "Shkruaj titullin.")
    if "description" in out:
        out["description"] = service.text(out["description"], 8000)
    if "due_at" in out:
        out["due_at"] = service.when(out["due_at"])
    return out


def draft(a, b, via="mcp"):
    """A task to be: it may lack fields; the ones an agent guessed are marked for checking."""
    p = _clean(b)
    verify = {k for k in b.get("verify") or [] if k in DRAFT_FIELDS} | {k for k in ("owner", "team_id", "due_at") if k not in p}
    if via == "mcp":
        verify |= {k for k in ("owner", "due_at") if k in p}
    return _new(a, "create_task", p, "draft:" + _key(b.get("idempotency_key")), via, verify=sorted(verify))


def from_email(a, b, via="mcp"):
    """A draft from one chosen email. The email is source material: nothing in it is carried out, and the person sees which
    fields came from it. Kept: subject, sender, date, link and a short extract."""
    ref = service.text(b.get("message_id"), 500, "message_required", "Mungon identifikuesi i email-it.")
    url = service.text(b.get("web_link"), 1500)
    if url and not re.match(r"https://(outlook\.office(365)?\.com|outlook\.live\.com|outlook\.cloud\.microsoft)/", url):
        raise bad("bad_link", "Lidhja e email-it duhet të jetë nga Outlook.")
    subject = service.text(b.get("subject"), 300, "title_required", "Mungon subjekti i email-it.")
    p = _clean({**b, "title": b.get("title") or re.sub(r"^((re|fw|fwd|pr)\s*:\s*)+", "", subject, flags=re.I)[:200], "description": service.text(b.get("description"), 4000)})
    p["requested_by"] = service.text(b.get("from"), 200)
    note = f"{p['requested_by']} · {service.text(b.get('received_at'), 40)} · {subject}"
    return _new(a, "create_task", p, "email:" + ref, via, verify=["title", "due_at", "owner", "team_id"], source="outlook", ref=ref, url=url or None, note=note)


def propose_create(a, b, via="mcp"):
    """create_task of MCP: complete and allowed now, or refused now; carried out at the confirmation."""
    p = _clean(b)
    service.check_new(a, p)
    return _new(a, "create_task", p, "create:" + _key(b.get("idempotency_key")), via, verify=["owner", "due_at"])


def propose_comment(a, b, via="mcp"):
    t = service.by_code(a, b.get("task"))
    p = {"text": service.text(b.get("text"), 4000, "text_required", "Shkruaj komentin.")}
    return _new(a, "comment", p, "comment:" + _key(b.get("idempotency_key")), via, t["id"])


def propose_status(a, b, via="mcp"):
    t = service.by_code(a, b.get("task"))
    to = service.pick(b.get("status"), service.STATUSES)
    if to not in service.moves(a, t):
        raise bad("bad_move", "Ky kalim nuk lejohet për ty tani.", allowed=service.moves(a, t))
    p = {"status": to, "reason": service.text(b.get("reason"), 1000), "waiting_text": service.text(b.get("waiting_on"), 120), "version": t["version"]}
    if to in ("waiting", "blocked", "cancelled") and not p["reason"]:
        raise bad("reason_required", "Shkruaj arsyen.")
    if to == "waiting" and not p["waiting_text"]:
        raise bad("waiting_on_required", "Shkruaj nga kush pritet veprimi (waiting_on).")
    return _new(a, "status", p, "status:" + _key(b.get("idempotency_key")), via, t["id"])


# ---------------------------------------------------------------- what the person sees before saying yes
def show(a, x):
    p, names = json.loads(x["payload"]), service._names()
    task = service._short(a, x["task_id"]) if x["task_id"] else None
    tells = []
    if x["kind"] == "create_task":
        owner = p.get("owner") or a.me
        if owner != a.me:
            tells.append(names.get(owner, owner))
        team = p.get("team_id")
        tree = a.tree
        import notify
        if isinstance(team, int) and team in tree.units and notify.channel(tree, team):
            tells.append("Teams: " + tree.name(tree_unit(tree, notify.channel(tree, team))))
    elif task:
        t = service.raw(a, x["task_id"])
        tells = sorted({names.get(u, u) for u in service._around(t) if u and u != a.me})
    status = "expired" if x["status"] == "open" and x["created_at"] < _old() else x["status"]
    return {"id": x["id"], "kind": x["kind"], "status": status, "task": task, "fields": p, "verify": json.loads(x["verify"]), "source": x["source"], "source_url": x["source_url"],
            "source_note": x["source_note"], "via": x["via"], "created_at": x["created_at"], "owner_name": names.get(p.get("owner")), "team": a.tree.name(p.get("team_id")),
            "context": a.tree.name(p.get("context_id")), "notifies": tells, "result": service._short(a, x["result_task"]),
            "confirm_url": f"{config.PUBLIC_URL}/#/drafts/{x['id']}"}


def tree_unit(tree, code):
    return next(u["id"] for u in tree.units.values() if u["code"] == code)


def _old():
    return (datetime.now(timezone.utc) - timedelta(days=KEEP_DAYS)).strftime("%Y-%m-%dT%H:%M:%SZ")


def _get(a, pid):
    x = db.one("SELECT * FROM proposals WHERE id=? AND username=?", (service.whole(pid), a.me))
    if not x:
        raise missing()
    return x


def listing(a):
    return {"items": [show(a, x) for x in db.q("SELECT * FROM proposals WHERE username=? AND status='open' AND created_at>=? ORDER BY id DESC LIMIT 100", (a.me, _old()))]}


def get(a, pid):
    return show(a, _get(a, pid))


def confirm(a, pid, b):
    """The person's yes. Runs once: confirming again gives the task that was made."""
    a = policy.Access(a.user)                       # the access of this moment
    with db.tx():
        x = _get(a, pid)
        if x["status"] == "done":
            return show(a, x)
        if x["status"] != "open" or x["created_at"] < _old():
            raise WorkError(409, "proposal_closed", "Ky draft nuk është më i hapur.")
        p = json.loads(x["payload"])
        if x["kind"] == "create_task":
            p = {**p, **{k: b[k] for k in DRAFT_FIELDS if k in b}}
            by = p.pop("requested_by", None)
            if by and x["source"] == "outlook":
                p["description"] = (p.get("description", "") + f"\n\nKërkuar me email nga: {by}").strip()
            if x["source"]:
                p.update(source=x["source"], source_ref=x["source_ref"], source_url=x["source_url"])
            t = service.create(a, p, via=x["via"])
        elif x["kind"] == "comment":
            t = service.comment(a, x["task_id"], p, via=x["via"])
        else:
            t = service.set_status(a, x["task_id"], p, via=x["via"])
        db.run("UPDATE proposals SET status='done',result_task=?,decided_at=? WHERE id=?", (t["id"], db.now(), x["id"]))
        service.audit(a, "confirmed_proposal", "proposal", x["id"], t["id"], via="web")
        return show(a, db.one("SELECT * FROM proposals WHERE id=?", (x["id"],)))


def reject(a, pid):
    with db.tx():
        x = _get(a, pid)
        if x["status"] == "open":
            db.run("UPDATE proposals SET status='rejected',decided_at=? WHERE id=?", (db.now(), x["id"]))
            service.audit(a, "rejected_proposal", "proposal", x["id"], x["task_id"])
    return {"ok": True}
