"""Application-owned storage: actions, SLA settings and an audit trail.

Business Central stays strictly read-only. Everything the Purchasing Director
creates here (actions, comments, thresholds) lives in JSON files next to the app.
"""
import json
import re
import threading
import uuid
from datetime import datetime, timedelta, date
from pathlib import Path

import config

DATA_DIR = config.BASE_DIR / "data"
DATA_DIR.mkdir(exist_ok=True)
ACTIONS_FILE = DATA_DIR / "actions.json"
SETTINGS_FILE = DATA_DIR / "settings.json"
AUDIT_FILE = DATA_DIR / "audit.json"

_lock = threading.Lock()

STATUSES = ["New", "Acknowledged", "In progress", "Waiting for approval",
            "Waiting for supplier", "Resolved", "Dismissed", "Overdue"]
PRIORITIES = ["Critical", "High", "Medium", "Low"]

DEFAULT_SETTINGS = {
    "thresholds": {
        "receipt_to_invoice_hours": 48,
        "po_open_days": 7,
        "invoice_posting_late_days": 7,
        "price_review_pct": 5,
        "price_critical_pct": 10,
        "price_critical_impact": 20000,
        "exception_spend": 100000,
        "min_spend_for_mover": 5000,
        "location_spread_pct": 20,
        "supplier_concentration_pct": 35,
        "requisition_warning_hours": 24,
        "requisition_critical_hours": 48,
        "price_above_contract_pct": 2,
        # Negotiations: a contract line ending within this many days is flagged
        "contract_expiry_days": 30,
        # Purchase price changes (pricechg.py): a line when the price moved this much against the last purchase
        "price_change_pct": 2,
        "stock_cover_days": 45,
        "stock_dead_days": 90,
        "stock_value_floor": 10000,
        "adjustment_pct": 5,
    },
    "owners": {"default": "", "price": "", "invoices": "", "data_quality": "", "requisitions": ""},
    # the Exceptions register (exreg.py): the rules read every day at time, the owners' email (off until set)
    "exception_register": {"controls": True, "enabled": False, "time": "08:20", "escalate_days": "3",
                           "escalate_roles": "coo, cfo"},
    "budget": {"name": "", "cogs_accounts": "6051,60111"},
    # Business Central holds each company's amounts in that company's own currency,
    # so this map only decides the label; nothing is converted.
    "currencies": {"map": "SALT=ALL, TBM=ALL, RKS Revo Hospitality Group=EUR, Zoi Greece=EUR",
                   "default": "ALL"},
    # Purchase-type classification. These are application settings, not Business Central
    # data: BC has no purchase-type field. Anything not mapped stays Unclassified.
    "classification": {"group3": "", "group2": "", "item_categories": "", "service_accounts": "",
                       "capex_accounts": "", "service_prefix": "", "prepayment_prefix": "",
                       "goods_prefixes": ""},
    # Delivery rhythm per location: lead / cycle / safety, in days. "*" is every location
    # that is not named. MAGAZINE holds imported goods, so it carries a long lead time.
    "stock": {"cadence": "*=2/3/2, MAGAZINE=45/30/10",
              "owners": "Stock Manager=, Unit Manager=, Purchasing Coordinator=, Cost Controller="},
    # Live operations → Orders vs recommendation: the tolerance over the recommended quantity before an order line
    # counts as over (%), the yearly carrying cost of stock (%), the most days of use a fresh family may be bought for
    "poreco": {"tolerance_pct": "10", "carry_pct": "25", "fresh_days": "4"},
    # Daily email of invoices posted without a purchase order. Off until someone turns it on,
    # so a new install never mails anyone by surprise. Emails are comma separated.
    "notifications": {"enabled": False, "time": "08:00", "companies": "",
                      "coordinator": "", "manager": "", "cost_controller": "",
                      "lookback_days": 30, "working_days_only": False, "send_empty": False,
                      # Price savings report for the month before, on the first working day
                      "savings_monthly": False,
                      # Weekly purchasing report for the week before: on/off, the day (0 = Monday) at the
                      # same time, and addresses added to the Manager and Coordinator
                      "weekly_report": False, "weekly_day": "0", "weekly_to": "",
                      # Purchase price changes every Monday for the week before: to each purchaser (Settings →
                      # Purchasers) and to the Purchasing manager (Email recipients → Purchase price changes)
                      "price_changes": False, "price_changes_time": "08:30"},
    # Purchaser performance: who each Purchaser Code is (code=name, comma separated; the code is shown when
    # no name is given) and how long an order may stay at each step, in days, before it is flagged.
    "purchasers": {"names": "", "emails": "", "release_days": 2, "receive_days": 7, "invoice_days": 3},
    # Price savings: substitute items compared as one (one group a line: "Espresso coffee: A6731, A142")
    "savings": {"substitutes": ""},
    "exclude_weekends": True,
    "updated_at": None,
}


def _read(path, fallback):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return fallback


def _write(path, payload):
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, indent=1, default=str), encoding="utf-8")
    tmp.replace(path)


def _now():
    return datetime.now().isoformat(timespec="seconds")


# ---- settings ----

def get_settings():
    with _lock:
        s = _read(SETTINGS_FILE, {})
    merged = json.loads(json.dumps(DEFAULT_SETTINGS))
    merged["thresholds"].update(s.get("thresholds", {}))
    merged["owners"].update(s.get("owners", {}))
    merged["budget"].update(s.get("budget", {}))
    merged["classification"].update(s.get("classification", {}))
    merged["currencies"].update(s.get("currencies", {}))
    merged["stock"].update(s.get("stock", {}))
    merged["notifications"].update(s.get("notifications", {}))
    merged["purchasers"].update(s.get("purchasers", {}))
    merged["exception_register"].update(s.get("exception_register", {}))
    merged["savings"].update(s.get("savings", {}))
    merged["poreco"].update(s.get("poreco", {}))       # saved since Nov 2026 but never read back (fixed 22 Dec 2026)
    for k in ("exclude_weekends", "updated_at"):
        if k in s:
            merged[k] = s[k]
    return merged


def save_settings(patch, actor="director"):
    with _lock:
        current = _read(SETTINGS_FILE, json.loads(json.dumps(DEFAULT_SETTINGS)))
        before = json.loads(json.dumps(current))
        th = current.setdefault("thresholds", {})
        for k, v in (patch.get("thresholds") or {}).items():
            if k in DEFAULT_SETTINGS["thresholds"]:
                try:
                    th[k] = float(v)
                except (TypeError, ValueError):
                    continue
        for k, v in (patch.get("owners") or {}).items():
            current.setdefault("owners", {})[k] = str(v)[:80]
        for k, v in (patch.get("budget") or {}).items():
            if k in DEFAULT_SETTINGS["budget"]:
                current.setdefault("budget", {})[k] = str(v)[:200]
        for k, v in (patch.get("classification") or {}).items():
            if k in DEFAULT_SETTINGS["classification"]:
                current.setdefault("classification", {})[k] = str(v)[:4000]
        for k, v in (patch.get("currencies") or {}).items():
            if k in DEFAULT_SETTINGS["currencies"]:
                current.setdefault("currencies", {})[k] = str(v)[:400]
        for k, v in (patch.get("poreco") or {}).items():
            if k in DEFAULT_SETTINGS["poreco"]:
                current.setdefault("poreco", {})[k] = str(v)[:20]
        for k, v in (patch.get("savings") or {}).items():
            if k in DEFAULT_SETTINGS["savings"]:
                current.setdefault("savings", {})[k] = str(v)[:4000]
        for k, v in (patch.get("stock") or {}).items():
            if k in DEFAULT_SETTINGS["stock"]:
                current.setdefault("stock", {})[k] = str(v)[:600]
        for k, v in (patch.get("notifications") or {}).items():
            if k not in DEFAULT_SETTINGS["notifications"]:
                continue
            default = DEFAULT_SETTINGS["notifications"][k]
            if isinstance(default, bool):
                v = bool(v)
            elif isinstance(default, int):
                try:
                    v = max(1, min(120, int(float(v))))
                except (TypeError, ValueError):
                    continue
            elif k in ("time", "price_changes_time"):
                v = str(v).strip()[:5]
                if not re.match(r"^([01]?\d|2[0-3]):[0-5]\d$", v):
                    continue
            else:
                v = str(v)[:600]
            current.setdefault("notifications", {})[k] = v
        for k, v in (patch.get("purchasers") or {}).items():
            if k not in DEFAULT_SETTINGS["purchasers"]:
                continue
            if isinstance(DEFAULT_SETTINGS["purchasers"][k], int):
                try:
                    v = max(0, min(365, int(float(v))))
                except (TypeError, ValueError):
                    continue
            else:
                v = str(v)[:2000]
            current.setdefault("purchasers", {})[k] = v
        for k, v in (patch.get("exception_register") or {}).items():
            if k in DEFAULT_SETTINGS["exception_register"]:
                if isinstance(DEFAULT_SETTINGS["exception_register"][k], bool):
                    v = bool(v)
                elif k == "time":
                    v = str(v)[:5] if re.match(r"^([01]\d|2[0-3]):[0-5]\d$", str(v)) else "08:20"
                elif k == "escalate_days":
                    try:
                        v = str(max(0, min(60, int(float(v)))))
                    except (TypeError, ValueError):
                        v = "3"
                else:
                    v = ", ".join(r for r in re.split(r"[,;\s]+", str(v)[:200]) if r)
                current.setdefault("exception_register", {})[k] = v
        if "exclude_weekends" in patch:
            current["exclude_weekends"] = bool(patch["exclude_weekends"])
        current["updated_at"] = _now()
        _write(SETTINGS_FILE, current)
        if set(patch) - {"notifications"}:
            _audit_unlocked("settings", "thresholds", actor, before.get("thresholds"), current.get("thresholds"))
        if patch.get("notifications"):
            _audit_unlocked("settings", "notifications", actor, before.get("notifications"),
                            current.get("notifications"))
    return get_settings()


# ---- audit ----

def _audit_unlocked(kind, target, actor, before, after, comment=""):
    log = _read(AUDIT_FILE, [])
    log.append({"ts": _now(), "kind": kind, "target": target, "actor": actor,
                "before": before, "after": after, "comment": comment})
    _write(AUDIT_FILE, log[-2000:])


def audit(kind, target, actor, before, after, comment=""):
    with _lock:
        _audit_unlocked(kind, target, actor, before, after, comment)


def get_audit(limit=200):
    with _lock:
        return list(reversed(_read(AUDIT_FILE, [])))[:limit]


# ---- actions ----

def _all_actions():
    return _read(ACTIONS_FILE, [])


def _refresh_overdue(actions):
    today = date.today().isoformat()
    for a in actions:
        if a["status"] in ("Resolved", "Dismissed"):
            continue
        if a.get("due_date") and a["due_date"] < today and a["status"] != "Overdue":
            a["status"] = "Overdue"
    return actions


def list_actions():
    with _lock:
        actions = _refresh_overdue(_all_actions())
        _write(ACTIONS_FILE, actions)
    return sorted(actions, key=lambda a: (PRIORITIES.index(a.get("priority", "Medium"))
                                          if a.get("priority") in PRIORITIES else 9,
                                          a.get("due_date") or "9999"))


def create_action(payload, actor="director"):
    due_default = (date.today() + timedelta(days=3)).isoformat()
    action = {
        "id": uuid.uuid4().hex[:10],
        "title": (payload.get("title") or "Untitled action")[:160],
        "description": payload.get("description", "")[:2000],
        "source_exception": payload.get("source_exception", ""),
        "bc_document": payload.get("bc_document", ""),
        "document_type": payload.get("document_type", ""),
        "company": payload.get("company", ""),
        "location": payload.get("location", ""),
        "supplier": payload.get("supplier", ""),
        "impact": float(payload.get("impact") or 0),
        "priority": payload.get("priority") if payload.get("priority") in PRIORITIES else "Medium",
        "owner": payload.get("owner", ""),
        "created_at": _now(),
        "created_by": actor,
        "due_date": payload.get("due_date") or due_default,
        "status": "New",
        "management_comment": payload.get("management_comment", ""),
        "resolution_comment": "",
        "evidence": payload.get("evidence") or [],
        "confidence": payload.get("confidence", "medium"),
        "history": [{"ts": _now(), "actor": actor, "from": "", "to": "New", "comment": "Created"}],
    }
    with _lock:
        actions = _all_actions()
        actions.append(action)
        _write(ACTIONS_FILE, actions)
        _audit_unlocked("action", action["id"], actor, None, {"status": "New", "title": action["title"]})
    return action


def update_action(action_id, patch, actor="director"):
    with _lock:
        actions = _all_actions()
        for a in actions:
            if a["id"] != action_id:
                continue
            before = {k: a.get(k) for k in ("status", "owner", "due_date", "priority")}
            comment = patch.get("comment", "")
            if patch.get("status") in STATUSES and patch["status"] != a["status"]:
                a["history"].append({"ts": _now(), "actor": actor, "from": a["status"],
                                     "to": patch["status"], "comment": comment})
                a["status"] = patch["status"]
            for field in ("owner", "due_date", "management_comment", "resolution_comment"):
                if field in patch:
                    a[field] = str(patch[field])[:2000]
            if patch.get("priority") in PRIORITIES:
                a["priority"] = patch["priority"]
            if comment and not patch.get("status"):
                a["history"].append({"ts": _now(), "actor": actor, "from": a["status"],
                                     "to": a["status"], "comment": comment})
            _write(ACTIONS_FILE, actions)
            _audit_unlocked("action", action_id, actor, before,
                            {k: a.get(k) for k in ("status", "owner", "due_date", "priority")}, comment)
            return a
    return None


def open_keys():
    """Source-exception keys that already have a live action, so the UI doesn't offer duplicates."""
    return {a["source_exception"] for a in list_actions()
            if a["source_exception"] and a["status"] not in ("Resolved", "Dismissed")}
