"""The configuration: units, people's memberships, where requests go. For work.admin. It opens no work: an administrator
sees tasks only through memberships of their own, and restricted work only when named on it."""
import re

import auth
import db
import policy
import service
from errors import bad, missing


def view(a):
    a.need(a.admin)
    names = service._names()
    td = policy.today()
    return {"units": [{**u, "parent": a.tree.name(u["parent_id"])} for u in sorted(a.tree.units.values(), key=lambda u: [a.tree.name(x) for x in reversed(a.tree.above(u["id"]))])],
            "memberships": [{**m, "name": names.get(m["username"]), "unit": a.tree.name(m["unit_id"]), "place": a.tree.name(a.tree.place(m["unit_id"])),
                             "in_force": (not m["starts_on"] or m["starts_on"] <= td) and (not m["ends_on"] or m["ends_on"] >= td)}
                            for m in db.q("SELECT * FROM memberships ORDER BY username,id")],
            "people": db.q("SELECT username,name,email FROM people WHERE active=1 ORDER BY name"),
            "routes": [{**r, "unit": a.tree.name(r["unit_id"]), "team": a.tree.name(r["team_id"])} for r in db.q("SELECT * FROM request_routes ORDER BY type_key,unit_id")],
            "unled": [a.tree.name(u) for u in {r["unit_id"] for r in db.q("SELECT unit_id FROM routines WHERE active=1")} if not policy.leaders(a.tree, u)]}


def add_person(a, b):
    """Brings an active Pulse account here, by username or email. Accounts are made in Pulse only."""
    a.need(a.admin)
    u = auth.account(service.text(b.get("username"), 120, "text_required", "Shkruaj username ose email-in.").lower())
    if not u:
        raise bad("no_account", "Nuk ka llogari aktive në Pulse me këtë emër.")
    return view(a)


def add_membership(a, b):
    a.need(a.admin)
    who, unit = b.get("username"), service.whole(b.get("unit_id"), "team_required", "Zgjidh njësinë.")
    if not db.one("SELECT 1 FROM people WHERE username=? AND active=1", (who,)) or unit not in a.tree.units:
        raise missing()
    role = service.pick(b.get("role"), ("staff", "lead", "manager", "executive"))
    lo, hi = service.day(b.get("starts_on")), service.day(b.get("ends_on"))
    if lo and hi and hi < lo:
        raise bad("bad_date", "Data e mbarimit është para fillimit.")
    with db.tx():
        if db.one("SELECT 1 FROM memberships WHERE username=? AND unit_id=? AND role=? AND (ends_on IS NULL OR ends_on>=?)", (who, unit, role, lo or policy.today())):
            raise bad("exists", "Kjo anëtarësi ekziston.")
        mid = db.insert("memberships", username=who, unit_id=unit, role=role, starts_on=lo, ends_on=hi, created_at=db.now(), created_by=a.me)
        service.audit(a, "membership_added", "membership", mid, after={"username": who, "unit": a.tree.name(unit), "role": role, "starts_on": lo, "ends_on": hi})
    return view(a)


def end_membership(a, mid, b):
    """Ends it: from yesterday (so it stops now), or on the date given."""
    from datetime import date, timedelta
    a.need(a.admin)
    m = db.one("SELECT * FROM memberships WHERE id=?", (service.whole(mid),))
    if not m:
        raise missing()
    end = service.day(b.get("ends_on")) or (date.fromisoformat(policy.today()) - timedelta(days=1)).isoformat()
    with db.tx():
        db.run("UPDATE memberships SET ends_on=? WHERE id=?", (end, m["id"]))
        service.audit(a, "membership_ended", "membership", m["id"], before={"ends_on": m["ends_on"]}, after={"username": m["username"], "role": m["role"], "ends_on": end})
    return view(policy.Access(a.user))


def save_unit(a, b):
    a.need(a.admin)
    old = a.tree.units.get(service.whole(b["id"])) if b.get("id") else None
    if b.get("id") and not old:
        raise missing()
    kind = old["kind"] if old else service.pick(b.get("kind"), ("department", "brand", "location", "team"))
    parent = old["parent_id"] if old else service.whole(b.get("parent_id"), "team_required", "Zgjidh ku bën pjesë.")
    fits = {"department": ("group",), "brand": ("group",), "location": ("brand",), "team": ("department", "location")}
    if not old and (parent not in a.tree.units or a.tree.units[parent]["kind"] not in fits[kind]):
        raise bad("bad_parent", "Kjo njësi nuk vendoset këtu.")
    code = old["code"] if old else str(b.get("code") or "").strip().upper()
    if not re.fullmatch(r"[A-Z0-9][A-Z0-9-]{1,30}", code):
        raise bad("bad_code", "Kodi: shkronja të mëdha, numra dhe vizë.")
    g = lambda k: b[k] if k in b else (old or {}).get(k)                                       # noqa: E731
    v = {"name": service.text(g("name"), 80, "title_required", "Shkruaj emrin."), "seasonal": 1 if g("seasonal") else 0, "active_from": service.day(g("active_from")),
         "active_to": service.day(g("active_to")), "company": service.text(g("company"), 80) or None, "bc_code": service.text(g("bc_code"), 40) or None, "verified": 1 if g("verified") else 0}
    with db.tx():
        if old:
            db.run(f"UPDATE units SET {','.join(k + '=?' for k in v)} WHERE id=?", (*v.values(), old["id"]))
            uid = old["id"]
        else:
            if db.one("SELECT 1 FROM units WHERE code=?", (code,)):
                raise bad("exists", "Ky kod ekziston.")
            uid = db.insert("units", parent_id=parent, kind=kind, code=code, **v)
        service.audit(a, "unit_saved", "unit", uid, before={k: old[k] for k in v} if old else None, after={**v, "code": code})
    return view(policy.Access(a.user))


def save_route(a, b):
    a.need(a.admin)
    typ, unit = service.pick(b.get("type"), [r["key"] for r in service.request_types()]), service.whole(b["unit_id"]) if b.get("unit_id") else None
    team, hours = service._team(a, b.get("team_id")), service.whole(b.get("respond_hours") or 24)
    if unit and unit not in a.tree.units or not 1 <= hours <= 720:
        raise bad("bad_value", "Vlera nuk është e vlefshme.")
    with db.tx():
        old = db.one("SELECT * FROM request_routes WHERE type_key=? AND unit_id IS ?", (typ, unit))
        db.run("DELETE FROM request_routes WHERE type_key=? AND unit_id IS ?", (typ, unit))
        rid = db.insert("request_routes", type_key=typ, unit_id=unit, team_id=team, respond_hours=hours)
        service.audit(a, "route_saved", "route", rid, before=old, after={"type": typ, "team_id": team, "respond_hours": hours})
    return view(a)
