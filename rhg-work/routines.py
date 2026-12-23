"""Repeated work: opening, closing and follow-up checklists by location and shift; handovers; proofs.

A run is a task with run_key = routine : location : day : shift, UNIQUE in the database: however many times the
scheduler, a restart or two screens at once ask for it, there is one.
"""
import json
import os
import re
import secrets
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

import config
import db
import notify
import policy
import service
from errors import bad, missing

CATCH_UP = 2            # days back the scheduler fills in, so a stopped server does not hide a routine that was missed


def _utc(d, hhmm, tz):
    h, m = (int(x) for x in hhmm.split(":"))
    return datetime.combine(d, time(h, m), ZoneInfo(tz)).astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def works(r, unit, d):
    """Does the routine run on this local day: its weekdays, its dates, the closed days and the season of the place."""
    s = d.isoformat()
    if not r["active"] or str(d.isoweekday()) not in r["weekdays"] or s in json.loads(r["closed_days"]):
        return False
    return all((not lo or lo <= s) and (not hi or s <= hi) for lo, hi in ((r["starts_on"], r["ends_on"]), (unit["active_from"], unit["active_to"])))


def ensure(units=None, now=None):
    """Makes the runs due up to today (local day of each place). Returns how many were new."""
    now, made = now or datetime.now(timezone.utc), 0
    tree = policy.Tree()
    for r in db.q("SELECT * FROM routines WHERE active=1"):
        if units is not None and r["unit_id"] not in units:
            continue
        today = now.astimezone(ZoneInfo(r["timezone"])).date()
        for back in range(CATCH_UP, -1, -1):
            d = today - timedelta(days=back)
            if works(r, tree.units[r["unit_id"]], d):
                made += _make(r, d, tree)
    _expire(tree, now)
    return made


def _expire(tree, now):
    """A run nobody closed 36 hours after its time leaves the lists as not done (it still counts as missed). The problems
    marked in it are not lost: each opens its corrective action."""
    limit = (now - timedelta(hours=36)).strftime("%Y-%m-%dT%H:%M:%SZ")
    for t in db.q("SELECT * FROM tasks WHERE kind='routine' AND status IN ('new','doing') AND due_at<?", (limit,)):
        with db.tx():
            t = db.one("SELECT * FROM tasks WHERE id=?", (t["id"],))
            if t["status"] not in ("new", "doing"):
                continue
            _correct(tree, t, db.q("SELECT * FROM checklist WHERE task_id=? AND state='problem'", (t["id"],)), None, "system")
            service._save("system", t, "cancelled", {"status": "cancelled"}, "Rutina nuk u mbyll në kohë.", "system")


def _correct(tree, t, items, actor, via):
    """One corrective action for each line not done; a line that already has one is left alone."""
    lead = (policy.leaders(tree, t["context_id"], ("manager",)) or policy.leaders(tree, t["team_id"]) or [actor or t["requester"]])[0]
    due = (datetime.now(timezone.utc) + timedelta(hours=24)).strftime("%Y-%m-%dT%H:%M:%SZ")
    for c in items:
        if db.one("SELECT 1 FROM tasks WHERE parent_item=?", (c["id"],)):
            continue
        cid = service._insert(kind="corrective", title=c["text"], description=(c["note"] or "Nuk u krye në rutinë.") + f"\n{t['title']} · {t['run_day']}",
                              owner=lead, team_id=t["team_id"], context_id=t["context_id"], requester=actor or t["requester"], priority="high", due_at=due,
                              parent_id=t["id"], parent_item=c["id"], source=t["source"], source_url=t["source_url"], demo=t["demo"])
        service.audit(actor or "system", "created", "task", cid, cid, after={"owner": lead, "due_at": due}, note=f"{t['code']}: {c['text']}", via=via)
        notify.event("assigned", db.one("SELECT * FROM tasks WHERE id=?", (cid,)), [lead], actor, f"assigned:{cid}:1", tree)


def _make(r, d, tree):
    key = f"{r['id']}:{r['unit_id']}:{d.isoformat()}:{r['shift']}"
    if db.one("SELECT 1 FROM tasks WHERE run_key=?", (key,)):
        return 0
    start = _utc(d, r["start_time"], r["timezone"])
    due = _utc(d + timedelta(days=1 if r["due_time"] <= r["start_time"] else 0), r["due_time"], r["timezone"])
    lead = (policy.leaders(tree, r["team_id"]) or ["system"])[0]
    with db.tx():
        if db.one("SELECT 1 FROM tasks WHERE run_key=?", (key,)):
            return 0
        if lead == "system":
            return 0                               # a place nobody leads yet: nothing to run, shown in the configuration
        tid = service._insert(kind="routine", title=r["name"], team_id=r["team_id"], context_id=r["unit_id"], requester=lead, routine_id=r["id"],
                              run_day=d.isoformat(), shift=r["shift"], starts_at=start, due_at=due, run_key=key, proof_required=r["proof_required"],
                              source=r["external_system"], source_url=r["external_url"], demo=r["demo"])
        for i, x in enumerate(json.loads(r["items"])):
            db.insert("checklist", task_id=tid, pos=i, text=x["text"], proof=1 if x.get("proof") else 0)
        service.audit("system", "created", "task", tid, tid, after={"run_day": d.isoformat(), "shift": r["shift"]}, via="system")
    return 1


def submit(a, tid, b, via="web"):
    """Closes a run. Each line not done opens one corrective action (parent_item is UNIQUE, so a retry opens no second one)."""
    with db.tx():
        t = service.raw(a, tid)
        if t["kind"] != "routine":
            raise bad("bad_move", "Kjo nuk është rutinë.")
        if t["status"] in ("done", "review"):
            return service.detail(a, tid)                # the same submit again
        a.need("submit" in service.actions(a, t))
        items = db.q("SELECT * FROM checklist WHERE task_id=? ORDER BY pos", (t["id"],))
        for c in items:
            if c["state"] == "done" and c["proof"] and not db.one("SELECT 1 FROM proofs WHERE item_id=?", (c["id"],)):
                raise bad("proof_required", f"Shto provën te “{c['text']}”.", item=c["id"])
        service._finish_checks(t)
        left = [c for c in items if c["state"] != "done"]
        if left and not b.get("confirm_open"):
            raise bad("open_items", f"{len(left)} pika nuk janë kryer. Për secilën do të hapet një veprim korrigjues.", items=[c["id"] for c in left])
        _correct(a.tree, t, left, a.me, via)
        service._save(a, t, "submitted", {"status": "review" if t["needs_approval"] else "done", "completed_at": db.now(), "owner": t["owner"] or a.me},
                      f"{len(items) - len(left)}/{len(items)}", via)
    return service.detail(a, tid)


# ---------------------------------------------------------------- the shift screen
def places(a):
    return [{"id": x, "name": a.tree.name(x)} for x in sorted(a.work) if a.tree.units[x]["kind"] == "location"]


def shift(a, place=None):
    a.member()
    ps = places(a)
    if not ps:
        return {"places": [], "place": None}
    place = service.whole(place) if place else ps[0]["id"]
    if place not in {p["id"] for p in ps}:
        raise missing()
    ensure({place})
    since = (datetime.now(timezone.utc) - timedelta(hours=36)).strftime("%Y-%m-%dT%H:%M:%SZ")
    day = policy.today(a.tree.units[place]["timezone"])
    where, args = a.visible()
    names = service._names()
    get = lambda cond, extra: [service.detail_line(a, t, names) for t in db.q(f"SELECT t.* FROM tasks t WHERE t.context_id=? AND {where} AND {cond} ORDER BY t.starts_at, t.due_at, t.id", (place, *args, *extra))]     # noqa: E731
    hs = db.q("SELECT * FROM handovers WHERE unit_id=? ORDER BY id DESC LIMIT 5", (place,))
    for h in hs:
        h["author_name"], h["received_name"] = names.get(h["author"]), names.get(h["received_by"])
        h["open_tasks"] = [x for x in (service._short(a, i) for i in json.loads(h["open_tasks"])) if x]
        h["can_receive"] = not h["received_by"] and h["author"] != a.me
    return {"places": ps, "place": place, "day": day, "as_of": db.now(), 
            "teams": [{"id": x, "name": a.tree.name(x)} for x in sorted(a.tree.under(place)) if x in a.work],
            "routines": get("t.kind='routine' AND (t.run_day=? OR (t.status IN ('new','doing') AND t.starts_at>=?))", (day, since)),
            "incidents": get("t.kind='incident' AND t.status IN ('new','doing','waiting','blocked','review')", ()),
            "correctives": get("t.kind='corrective' AND t.status IN ('new','doing','waiting','blocked','review')", ()),
            "shifts": sorted({r["shift"] for r in db.q("SELECT shift FROM routines WHERE unit_id=? AND active=1", (place,))}) or ["Mëngjes", "Mbrëmje"],
            "handovers": hs}


def hand_over(a, b):
    a.member()
    place = service.whole(b.get("place"), "context_required", "Zgjidh lokacionin.")
    if place not in {p["id"] for p in places(a)}:
        raise missing()
    shift_name = service.text(b.get("shift"), 40, "shift_required", "Zgjidh turnin.")
    note = service.text(b.get("note"), 4000, "text_required", "Shkruaj çfarë duhet të dijë turni tjetër.")
    day = policy.today(a.tree.units[place]["timezone"])
    with db.tx():
        if db.one("SELECT 1 FROM handovers WHERE unit_id=? AND day=? AND shift=?", (place, day, shift_name)):
            raise bad("handed_over", "Ky turn është dorëzuar tashmë sot.")
        where, args = a.visible()
        opened = [r["id"] for r in db.q(f"SELECT t.id FROM tasks t WHERE t.context_id=? AND t.kind IN ('incident','corrective') AND t.restricted=0 "
                                        f"AND t.status IN ('new','doing','waiting','blocked','review') AND {where} ORDER BY t.id", (place, *args))]
        hid = db.insert("handovers", unit_id=place, day=day, shift=shift_name, note=note, open_tasks=json.dumps(opened), author=a.me, at=db.now())
        service.audit(a, "handed_over", "handover", hid, after={"place": a.tree.name(place), "day": day, "shift": shift_name})
    return shift(a, place)


def receive(a, hid):
    with db.tx():
        h = db.one("SELECT * FROM handovers WHERE id=?", (service.whole(hid),))
        if not h or h["unit_id"] not in {p["id"] for p in places(a)}:
            raise missing()
        if h["received_by"] != a.me:
            if h["received_by"]:
                raise bad("already_received", "Dorëzimi është pranuar tashmë.")
            if h["author"] == a.me:
                raise bad("own_handover", "Dorëzimin e pranon turni tjetër.")
            db.run("UPDATE handovers SET received_by=?,received_at=? WHERE id=?", (a.me, db.now(), h["id"]))
            service.audit(a, "received", "handover", h["id"])
    return shift(a, h["unit_id"])


# ---------------------------------------------------------------- proof: a photo made smaller by the phone, or a note
MAX_PHOTO = 2 * 1024 * 1024
MAGIC = {b"\xff\xd8\xff": ("image/jpeg", "jpg"), b"\x89PNG\r\n\x1a\n": ("image/png", "png")}


def add_proof(a, tid, b, data=None):
    note = service.text(b.get("note"), 1000)
    kind, name, mime = "note", None, None
    if data is not None:
        mime, ext = next((v for k, v in MAGIC.items() if data.startswith(k)), (None, None))
        if not mime or len(data) > MAX_PHOTO:
            raise bad("bad_photo", "Fotoja duhet të jetë JPG ose PNG, deri në 2 MB.")
        kind, name = "photo", f"{secrets.token_hex(16)}.{ext}"
    elif not note:
        raise bad("text_required", "Shto një foto ose një shënim.")
    path = config.PROOF_DIR / name if name else None
    if path:
        config.PROOF_DIR.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    try:
        with db.tx():
            t = service.raw(a, tid)
            a.need("proof" in service.actions(a, t))
            item = b.get("item_id") or None
            if item and not db.one("SELECT 1 FROM checklist WHERE id=? AND task_id=?", (service.whole(item), t["id"])):
                raise missing()
            pid = db.insert("proofs", task_id=t["id"], item_id=int(item) if item else None, kind=kind, file=name, mime=mime, note=note or None, by_user=a.me, at=db.now())
            service.audit(a, "proof_added", "proof", pid, t["id"], after={"kind": kind})
    except BaseException:
        if path:
            os.unlink(path)
        raise
    return service.detail(a, tid)


def read_proof(a, pid):
    p = db.one("SELECT * FROM proofs WHERE id=? AND kind='photo'", (service.whole(pid),))
    if not p:
        raise missing()
    service.raw(a, p["task_id"])
    f = config.PROOF_DIR / p["file"]
    if not f.exists():
        raise missing()
    return p["mime"], f.read_bytes()


# ---------------------------------------------------------------- the models (managers of the place, administrators)
def models(a):
    out = []
    for r in db.q("SELECT * FROM routines ORDER BY unit_id,start_time"):
        if r["unit_id"] in a.lead or a.admin:
            out.append({**r, "items": json.loads(r["items"]), "closed_days": json.loads(r["closed_days"]), "unit": a.tree.name(r["unit_id"]),
                        "team": a.tree.name(r["team_id"]), "can_edit": r["unit_id"] in a.manager or a.admin})
    return out


def save_model(a, b, rid=None):
    old = db.one("SELECT * FROM routines WHERE id=?", (service.whole(rid),)) if rid else None
    if rid and not old:
        raise missing()
    unit = service.whole(b.get("unit_id") or (old or {}).get("unit_id"), "context_required", "Zgjidh lokacionin.")
    if unit not in a.tree.units or a.tree.units[unit]["kind"] not in ("location", "department"):
        raise bad("context_required", "Zgjidh lokacionin.")
    for u in {unit} | ({old["unit_id"]} if old else set()):
        a.need(u in a.manager or a.admin)
    g = lambda k, d=None: b[k] if k in b else (old[k] if old else d)                        # noqa: E731
    team = service.whole(g("team_id") or unit)
    if team not in a.tree.under(unit):
        raise bad("team_required", "Ekipi duhet t'i përkasë lokacionit.")
    for k in ("start_time", "due_time"):
        if not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", str(g(k) or "")):
            raise bad("bad_time", "Ora duhet të jetë si 22:30.")
    items = b.get("items") if "items" in b else json.loads(old["items"]) if old else []
    items = [{"text": service.text(x.get("text"), 300, "text_required", "Shkruaj pikën."), "proof": bool(x.get("proof"))} for x in items][:60]
    if not items:
        raise bad("items_required", "Shto të paktën një pikë.")
    days = "".join(sorted(set(str(g("weekdays", "1234567"))) & set("1234567")))
    if not days:
        raise bad("days_required", "Zgjidh të paktën një ditë.")
    closed = b.get("closed_days") if "closed_days" in b else json.loads(old["closed_days"]) if old else []
    system, url = g("external_system") or None, g("external_url") or None
    if system:
        service.pick(system, service.EXTERNAL)
        if not str(url or "").startswith("https://"):
            raise bad("source_link_required", "Vendos lidhjen me regjistrin burimor.")
    v = {"name": service.text(g("name"), 160, "title_required", "Shkruaj emrin."), "kind": service.pick(g("kind"), ("opening", "closing", "followup")), "unit_id": unit,
         "team_id": team, "shift": service.text(g("shift"), 40, "shift_required", "Shkruaj turnin."), "weekdays": days,
         "closed_days": json.dumps(sorted({service.day(x) for x in closed if x})), "start_time": g("start_time"), "due_time": g("due_time"),
         "timezone": a.tree.units[unit]["timezone"], "items": json.dumps(items, ensure_ascii=False), "proof_required": 1 if g("proof_required") else 0,
         "external_system": system, "external_url": url if system else None, "starts_on": service.day(g("starts_on")) or date.today().isoformat(),
         "ends_on": service.day(g("ends_on")), "active": 1 if g("active", 1) else 0}
    with db.tx():
        if old:
            db.run(f"UPDATE routines SET {','.join(k + '=?' for k in v)} WHERE id=?", (*v.values(), old["id"]))
        else:
            rid = db.insert("routines", demo=1 if config.TEST else 0, **v)
        service.audit(a, "routine_saved", "routine", int(rid), before={k: old[k] for k in v} if old else None, after=v)
    return models(a)
