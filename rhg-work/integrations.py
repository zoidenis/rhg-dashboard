"""Microsoft 365: what leaves RHG Work, what may be linked, and the true state of each connection.

RHG Work stays the source of the work. When a connection fails the work goes on: the message waits in the outbox and is
tried again with a growing pause. A message whose answer was lost is marked "uncertain" and is not sent again by
itself, because it may have arrived (the same lesson as Pulse's emails, docs/m365-integrimi.md).

A connection counts as real only when it is configured with a real destination. In the test environment the
destinations are "simulated://…": they are shown as tried by simulation, never as active.
"""
import json
import re
import socket
import threading
import time
import traceback
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qs, unquote, urlparse
from zoneinfo import ZoneInfo

import config
import db
import notify
import policy
import service
from errors import WorkError, bad

MAX_ATTEMPTS = 8
# where a Teams channel's Workflows webhook may live
TEAMS_HOSTS = (".logic.azure.com", ".api.powerplatform.com", ".webhook.office.com")
sim = {"down": False, "sent": []}          # the simulated Teams of the test environment


# ---------------------------------------------------------------- state of a connection
def _ok(name):
    db.run("INSERT INTO integrations(name,last_ok) VALUES(?,?) ON CONFLICT(name) DO UPDATE SET last_ok=excluded.last_ok", (name, db.now()))


def _failed(name, error):
    db.run("INSERT INTO integrations(name,last_error,last_error_at) VALUES(?,?,?) ON CONFLICT(name) DO UPDATE SET last_error=excluded.last_error,"
           "last_error_at=excluded.last_error_at", (name, str(error)[:300], db.now()))


def states(a):
    """For every connection: is it configured, what it may reach, the last success and the last error (administrators)."""
    a.need(a.admin)
    rows = {r["name"]: r for r in db.q("SELECT * FROM integrations")}
    q = {r["status"]: r["n"] for r in db.q("SELECT status,COUNT(*) n FROM outbox WHERE channel='teams' GROUP BY status")}
    simulated = any(u.startswith("simulated://") for u in config.TEAMS_WEBHOOKS.values())
    tested = bool((rows.get("teams") or {}).get("last_ok")) and not simulated
    teams = "simulated" if simulated else "real" if tested else "configured" if config.TEAMS_WEBHOOKS else "required"
    out = [
        {"name": "entra", "title": "Microsoft Entra ID", "state": "required", "limits": "Hyrja bëhet me llogarinë e Pulse (rhg-identity).",
         "needs": "SSO me Entra ID në rhg-identity (llogaria lidhet me oid).", "who": "Fabian Kuka (admin i tenant-it)"},
        {"name": "sharepoint", "title": "SharePoint", "state": "links" if config.SHAREPOINT_SITES else "required",
         "limits": "Vetëm lidhje nga: " + (", ".join(config.SHAREPOINT_SITES) or "asnjë site i miratuar") + ". Skedari hapet me lejet e personit në SharePoint.",
         "needs": "" if config.SHAREPOINT_SITES else "WORK_SHAREPOINT_SITES me site-t e miratuara.", "who": "Geri Kuka, Fabian Kuka"},
        {"name": "outlook", "title": "Outlook", "state": "simulated" if config.TEST else "agent",
         "limits": "Email-in e lexon Unicorn me llogarinë e vetë personit dhe e sjell si draft. RHG Work nuk hyn në kuti postare.",
         "needs": "Për leximin e drejtpërdrejtë: Mail.Read vetëm për kutinë e miratuar (RBAC for Applications).", "who": "Fabian Kuka (Exchange)"},
        {"name": "teams", "title": "Microsoft Teams", "state": teams, "limits": "Kanalet: " + (", ".join(sorted(config.TEAMS_WEBHOOKS)) or "asnjë") +
         ". Mesazhi ka vetëm kodin, vendin dhe lidhjen; puna e kufizuar nuk dërgohet.",
         "needs": "" if config.TEAMS_WEBHOOKS else "Një webhook “Workflows” për çdo kanal, te WORK_TEAMS_WEBHOOKS.", "who": "Pronari i çdo ekipi në Teams"},
        {"name": "planner", "title": "Planner dhe To Do", "state": "later", "limits": "Pa sinkronizim në v1.",
         "needs": "Tasks.Read për të verifikuar përdorimin; vendim për pronësinë dhe përplasjet.", "who": "Geri Kuka"},
    ]
    for x in out:
        r = rows.get(x["name"]) or {}
        x.update(last_ok=r.get("last_ok"), last_error=r.get("last_error"), last_error_at=r.get("last_error_at"))
    out[3]["queue"] = {k: q.get(k, 0) for k in ("pending", "sending", "sent", "failed", "uncertain")}
    return {"items": out, "test": config.TEST, "sim_down": sim["down"] if config.TEST else None,
            "stuck": db.q("SELECT id,destination,status,attempts,error,next_at,task_id FROM outbox WHERE status IN ('failed','uncertain') OR (status='pending' AND attempts>0) ORDER BY id DESC LIMIT 30")}


def retry(a, oid):
    """A person sends a stopped message again."""
    a.need(a.admin)
    with db.tx():
        if not db.run("UPDATE outbox SET status='pending',attempts=0,next_at=? WHERE id=? AND status IN ('failed','uncertain','pending')", (db.now(), service.whole(oid))).rowcount:
            raise bad("bad_value", "Mesazhi nuk pret riprovim.")
        service.audit(a, "retried", "outbox", int(oid))
    return states(a)


# ---------------------------------------------------------------- Teams
class Uncertain(Exception):
    pass


WORDS = {"assigned": "Detyrë e caktuar", "approval": "Kërkohet miratim", "escalation": "Eskalim: afati i përgjigjes kaloi", "request": "Kërkesë e re", "digest": "Përmbledhja e ditës"}


def card(p):
    """The message of a channel: everyone in the channel reads it, so it holds no title and no text of the task."""
    facts = [{"title": k, "value": str(v)} for k, v in p.get("facts") or [("Kodi", p.get("code")), ("Vendi", p.get("place")), ("Ekipi", p.get("team"))]]
    return {"type": "message", "attachments": [{"contentType": "application/vnd.microsoft.card.adaptive", "contentUrl": None, "content": {
        "$schema": "http://adaptivecards.io/schemas/adaptive-card.json", "type": "AdaptiveCard", "version": "1.4",
        "body": [{"type": "TextBlock", "text": "RHG Work · " + WORDS[p["kind"]], "weight": "Bolder", "wrap": True}, {"type": "FactSet", "facts": facts}],
        "actions": [{"type": "Action.OpenUrl", "title": "Hape në RHG Work", "url": p["url"]}]}}]}


def send_teams(url, payload):
    if url.startswith("simulated://"):
        if not config.TEST:
            raise RuntimeError("Destinacioni i simuluar lejohet vetëm në mjedisin e testimit.")
        if sim["down"]:
            raise RuntimeError("Teams (simulim) nuk përgjigjet.")
        sim["sent"].append({"to": url, "card": card(payload)})
        return
    u = urlparse(url)
    if u.scheme != "https" or not (u.hostname or "").endswith(TEAMS_HOSTS):
        raise RuntimeError("Adresa e webhook-ut nuk është e Microsoft.")
    req = urllib.request.Request(url, data=json.dumps(card(payload)).encode(), headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            r.read(1000)
    except urllib.error.HTTPError as exc:                     # Teams answered: it did not take the message
        if exc.code >= 500 and exc.code != 503:
            raise Uncertain(f"HTTP {exc.code}") from None
        raise RuntimeError(f"HTTP {exc.code}") from None      # never the address: it holds a secret
    except (TimeoutError, socket.timeout, ConnectionResetError) as exc:
        raise Uncertain(type(exc).__name__) from None
    except urllib.error.URLError as exc:
        if isinstance(exc.reason, (TimeoutError, socket.timeout)):
            raise Uncertain("timeout") from None
        raise RuntimeError("Teams nuk u arrit.") from None    # refused before anything was sent


def flush():
    """Sends what waits. Each message is claimed first, so two workers never send the same one."""
    n = 0
    for m in db.q("SELECT * FROM outbox WHERE status='pending' AND next_at<=? ORDER BY id LIMIT 50", (db.now(),)):
        if not db.run("UPDATE outbox SET status='sending',attempts=attempts+1 WHERE id=? AND status='pending'", (m["id"],)).rowcount:
            continue
        url = config.TEAMS_WEBHOOKS.get(m["destination"])
        try:
            if not url:
                raise RuntimeError(f"Kanali {m['destination']} nuk është më i konfiguruar.")
            t = db.one("SELECT * FROM tasks WHERE id=?", (m["task_id"],)) if m["task_id"] else None
            if t and notify._closed(t):               # it became restricted while the message waited
                db.run("UPDATE outbox SET status='failed',error='Puna u bë e kufizuar.' WHERE id=?", (m["id"],))
                continue
            send_teams(url, json.loads(m["payload"]))
        except Uncertain as exc:
            db.run("UPDATE outbox SET status='uncertain',error=? WHERE id=?", (str(exc)[:200], m["id"]))
            _failed("teams", f"Pa përgjigje të qartë: {exc}")
        except Exception as exc:                              # noqa: BLE001
            tries = m["attempts"] + 1
            wait = datetime.now(timezone.utc) + timedelta(seconds=min(3600, 30 * 2 ** tries))
            db.run("UPDATE outbox SET status=?,error=?,next_at=? WHERE id=?", ("failed" if tries >= MAX_ATTEMPTS else "pending", str(exc)[:200],
                                                                              wait.strftime("%Y-%m-%dT%H:%M:%SZ"), m["id"]))
            _failed("teams", exc)
        else:
            db.run("UPDATE outbox SET status='sent',sent_at=?,error=NULL,simulated=? WHERE id=?", (db.now(), 1 if url.startswith("simulated://") else 0, m["id"]))
            _ok("teams")
            n += 1
    return n


def escalate(now=None):
    """A request nobody answered in time: its team's managers hear once, and the channel of the team."""
    tree = policy.Tree()
    for t in db.q("SELECT * FROM tasks WHERE kind='request' AND status='new' AND accepted_at IS NULL AND respond_by<?", (now or db.now(),)):
        notify.event("escalation", t, policy.leaders(tree, t["team_id"], ("manager",)), None, f"escalation:{t['id']}:{t['respond_by']}", tree)


def digest(now=None):
    """Once a day, to every channel: how many tasks are open, late and blocked (numbers only). WORK_TEAMS_DIGEST_AT=off stops it."""
    z = (now or datetime.now(timezone.utc)).astimezone(ZoneInfo(config.TZ))
    if not re.fullmatch(r"\d\d:\d\d", config.TEAMS_DIGEST_AT) or z.strftime("%H:%M") < config.TEAMS_DIGEST_AT:
        return
    tree = policy.Tree()
    by_code = {u["code"]: u["id"] for u in tree.units.values()}
    for code in config.TEAMS_WEBHOOKS:
        if code not in by_code:
            continue
        ids = ",".join(map(str, sorted(tree.under(by_code[code]))))
        c = db.one(f"""SELECT COUNT(*) n, COALESCE(SUM(due_at<?),0) late, COALESCE(SUM(status IN ('waiting','blocked')),0) blocked FROM tasks t WHERE team_id IN ({ids}) AND restricted=0 AND subtask_of IS NULL
                       AND status IN ('new','doing','waiting','blocked','review') AND NOT EXISTS (SELECT 1 FROM projects p WHERE p.id=t.project_id AND p.restricted=1)""", (db.now(),))
        notify.enqueue("teams", code, f"digest:{code}:{z.date()}", {"kind": "digest", "url": f"{config.PUBLIC_URL}/#/team?place={by_code[code]}",
                       "facts": [["Ekipi", tree.name(by_code[code])], ["Të hapura", c["n"]], ["Të vonuara", c["late"]], ["Në pritje", c["blocked"]]]})


# ---------------------------------------------------------------- SharePoint: links to documents
def sharepoint_link(url):
    """An address of a document in an approved site → (clean address, site, identifier). Nothing is read from SharePoint: the
    file opens in the browser, where SharePoint checks the person."""
    if not config.SHAREPOINT_SITES:
        raise WorkError(400, "content_required", "SharePoint: site-t e miratuara nuk janë konfiguruar ende.")
    u = urlparse(str(url or "").strip())
    if u.scheme != "https" or (u.hostname or "").lower() != config.SHAREPOINT_HOST or u.username or u.port:
        raise bad("bad_link", f"Vendos një lidhje nga {config.SHAREPOINT_HOST}.")
    # sharing links (/:w:/s/Site/…, /:w:/r/sites/Site/…) and plain ones (/sites/Site/…)
    path = unquote(u.path)
    if ".." in path or "\\" in path:
        raise bad("bad_link", "Lidhja nuk është e vlefshme.")
    m = re.match(r"^/(?::\w:/)?(?:r/)?(?:sites|s)/([^/]+)(?:/|$)", path)
    site = m.group(1).lower() if m else None
    if not site or site not in [s.split("/")[-1] for s in config.SHAREPOINT_SITES]:
        raise bad("site_not_allowed", "Ky site nuk është në listën e miratuar.", allowed=config.SHAREPOINT_SITES)
    q = parse_qs(u.query)
    ident = (q.get("sourcedoc") or q.get("d") or [""])[0].strip("{}") or path
    return u._replace(fragment="").geturl(), m.group(1), ident[:500]


def add_link(a, tid, b):
    url, site, ident = sharepoint_link(b.get("url"))
    title = service.text(b.get("title"), 200, "title_required", "Shkruaj emrin e dokumentit.")
    with db.tx():
        t = service.raw(a, tid)
        a.need("link" in service.actions(a, t))
        if not db.one("SELECT 1 FROM links WHERE task_id=? AND (url=? OR external_id=?)", (t["id"], url, ident)):
            lid = db.insert("links", task_id=t["id"], kind="document", title=title, url=url, site=site, external_id=ident, added_by=a.me, at=db.now())
            service.audit(a, "linked", "link", lid, t["id"], note=title)
    return service.detail(a, tid)


def remove_link(a, tid, lid):
    with db.tx():
        t = service.raw(a, tid)
        a.need("link" in service.actions(a, t))
        k = db.one("SELECT * FROM links WHERE id=? AND task_id=? AND kind='document'", (service.whole(lid), t["id"]))
        if k:
            db.run("DELETE FROM links WHERE id=?", (k["id"],))
            service.audit(a, "unlinked", "link", k["id"], t["id"], note=k["title"])
    return service.detail(a, tid)


# ---------------------------------------------------------------- the clock
def clean():
    """Retry answers are kept 3 days: a retry comes within minutes."""
    db.run("DELETE FROM idempotency WHERE at<?", ((datetime.now(timezone.utc) - timedelta(days=3)).strftime("%Y-%m-%dT%H:%M:%SZ"),))


def tick():
    import routines
    for fn in (routines.ensure, escalate, digest, flush, clean):
        try:
            fn()
        except Exception:                                     # noqa: BLE001  one job never stops the others
            traceback.print_exc()


def start():
    # a message claimed when the server stopped may have left: a person decides
    db.run("UPDATE outbox SET status='uncertain',error='Serveri u ndal gjatë dërgimit.' WHERE status='sending'")

    def loop():
        while True:
            tick()
            time.sleep(5 if config.TEST else 30)
    threading.Thread(target=loop, daemon=True, name="work-clock").start()
