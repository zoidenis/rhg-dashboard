"""The organisation from a JSON file (org_rhg.json, or the demo one): added or updated by code, never deleted.

    python server.py --load-org org_rhg.json
"""
import json
from pathlib import Path

import db


def load(path, demo=False):
    d = json.loads(Path(path).read_text(encoding="utf-8")) if not isinstance(path, dict) else path
    with db.tx():
        def put(u, parent):
            old = db.one("SELECT id FROM units WHERE code=?", (u["code"],))
            v = {"parent_id": parent, "kind": u["kind"], "code": u["code"], "name": u["name"], "company": u.get("company"), "bc_code": u.get("bc"),
                 "timezone": u.get("timezone", "Europe/Tirane"), "seasonal": 1 if u.get("seasonal") else 0, "active_from": u.get("from"), "active_to": u.get("to"),
                 "verified": 1 if u.get("verified") else 0, "demo": 1 if demo else 0}
            if old:
                db.run(f"UPDATE units SET {','.join(k + '=?' for k in v)} WHERE id=?", (*v.values(), old["id"]))
                uid = old["id"]
            else:
                uid = db.insert("units", **v)
            for k in u.get("units", []):
                put(k, uid)
        put(d["group"], None)
        ids = {u["code"]: u["id"] for u in db.q("SELECT id,code FROM units")}
        for r in d.get("routes", []):
            unit = ids[r["unit"]] if r.get("unit") else None
            db.run("DELETE FROM request_routes WHERE type_key=? AND unit_id IS ?", (r["type"], unit))
            db.insert("request_routes", type_key=r["type"], unit_id=unit, team_id=ids[r["team"]], respond_hours=r.get("hours", 24))
    return len(ids)
