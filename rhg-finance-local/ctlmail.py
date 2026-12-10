"""Two daily control emails (Geri, 11 Dec 2026), sent through the Purchasing mail server (Outlook) to the roles of
Settings → Email recipients by company:

  * Cash & bank checks · daily (cash_daily): every company's cash and bank accounts and the checks of bankgl.py: a cash
    box or bank account below zero, transit accounts (card terminals, delivery platforms, internal transfers) not cleared,
    one G/L account holding several bank accounts, a G/L account that differs from its bank accounts. What is new since
    the last email is marked. To the chief accountant and finance, the CFO in Cc.
  * Fiscalization Simphony ↔ Billy · daily (billy_daily): from the control Simphony ↔ Billy (its read of the last days,
    fresh that morning): yesterday by restaurant, the checks not fiscalized, the invoices without a FIC, refused or
    fiscalized late, the checks open longer than four hours; the control's whole workbook attached. One email per
    company, and one per restaurant to its own people with that restaurant only.

Both read only (Business Central, Simphony, Billy) and keep their settings, schedule and log like the other daily
emails (sevenrooms_report.py): a time and days in Settings, three tries half an hour apart, a preview and a test.
"""
import html
import json
import threading
import time
import traceback
import uuid
from datetime import date, datetime, timedelta

import arap_notify
import config
import recipients
import store

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
DAYS = {"daily": (0, 1, 2, 3, 4, 5, 6), "mon_sat": (0, 1, 2, 3, 4, 5), "weekdays": (0, 1, 2, 3, 4)}
SEV = {"critical": ("#c0392b", "Critical"), "warning": ("#b26a00", "Warning"), "info": ("#5c7482", "Info")}
NAVY, PRIMARY, INK, MUTED, LINE, SKY = "#08303f", "#0c475e", "#0e2733", "#5c7482", "#d9dcdd", "#e4f3f9"
RED, AMBER, GREEN = "#c0392b", "#b26a00", "#0e8a57"
TH = f"text-align:left;padding:6px 8px;background:{SKY};color:{INK};font-size:11.5px;font-weight:600"
THN = TH.replace("text-align:left", "text-align:right")
TD = f"padding:5px 8px;border-bottom:1px solid #f0f1f2;font-size:12px;color:{INK};vertical-align:top"
TDN = TD + ";text-align:right;white-space:nowrap"
e = html.escape


def money(v, d=0):
    return "–" if v is None else f"{v:,.{d}f}"


def tile(label, value, sub="", color=INK):
    return (f"<td style='padding:10px 12px;background:#fff;border:1px solid {LINE};border-radius:10px;vertical-align:top'>"
            f"<div style='font-size:11.5px;color:{MUTED}'>{e(label)}</div>"
            f"<div style='font-size:19px;font-weight:700;color:{color};margin:3px 0'>{value}</div>"
            f"<div style='font-size:11px;color:{MUTED}'>{e(sub)}</div></td>")


def tiles(cells):
    return ("<table role='presentation' cellspacing='6' cellpadding='0' style='width:100%;margin:0 -6px'><tr>"
            + "".join(cells) + "</tr></table>")


def table(head, rows):
    return (f"<table role='presentation' cellspacing='0' cellpadding='0' style='width:100%;border-collapse:collapse;"
            f"border:1px solid {LINE};margin-top:6px'><tr>"
            + "".join(f"<th style='{THN if n else TH}'>{e(h)}</th>" for h, n in head) + f"</tr>{rows}</table>")


def h3(text, n=None, note=""):
    return (f"<h3 style='font-size:14px;color:{INK};margin:24px 0 2px'>{e(text)}"
            + (f" <span style='color:{MUTED};font-weight:400'>({n:,})</span>" if n is not None else "") + "</h3>"
            + (f"<div style='font-size:12px;color:{MUTED}'>{e(note)}</div>" if note else ""))


def more(n, shown):
    return (f"<div style='font-size:11.5px;color:{MUTED};margin-top:4px'>{n - shown:,} more lines in the Excel file.</div>"
            if shown < n else "")


def pill(sev):
    color, label = SEV.get(sev, SEV["info"])
    return f"<span style='color:{color};font-weight:700'>{e(label)}</span>"


def frame(title, sub, body, foot, link_url="", link_text=""):
    link = (f"<p style='margin:20px 0 0'><a href='{e(link_url)}' style='background:{PRIMARY};color:#fff;text-decoration:none;"
            f"padding:10px 18px;border-radius:8px;font-size:13px;font-weight:600;display:inline-block'>{e(link_text)}</a></p>"
            if link_url else "")
    return f"""<!doctype html><html><head><meta charset="utf-8"></head><body style="margin:0;background:#ecebeb;font-family:Figtree,Segoe UI,Arial,sans-serif;color:{INK}">
<table role="presentation" width="100%" cellspacing="0" cellpadding="0" style="background:#ecebeb"><tr><td align="center" style="padding:24px 12px">
<table role="presentation" width="100%" cellspacing="0" cellpadding="0" style="max-width:960px">
<tr><td style="background:{NAVY};color:#fff;padding:18px 22px;border-radius:12px 12px 0 0">
<div style="font-size:11px;letter-spacing:.12em;color:#a0d8ea">REVO HOSPITALITY GROUP · RHG FINANCE</div>
<div style="font-size:20px;font-weight:700;margin-top:4px">{e(title)}</div>
<div style="font-size:12px;color:#cfe3ea;margin-top:4px">{e(sub)}</div></td></tr>
<tr><td style="background:#fff;padding:20px 22px;border-radius:0 0 12px 12px">
{body}
{link}
<p style="color:{MUTED};font-size:11px;margin:22px 0 0;border-top:1px solid {LINE};padding-top:12px">{e(foot)}</p>
</td></tr></table></td></tr></table></body></html>"""


# ---------------------------------------------------------------- the schedule, the log, the sending (shared)
class DailyMail:
    REPORT = ""            # the key of Email recipients by company
    KEY = ""               # the settings key, and data/<KEY>.json for the log
    NAME = ""
    DEFAULT_TIME = "08:00"
    DEFAULT_DAYS = "daily"
    SOURCE = "Finance"

    def __init__(self):
        self._jobs, self._jobs_lock = {}, threading.Lock()
        self._state_lock, self._run_lock = threading.Lock(), threading.Lock()

    # ---- state
    @property
    def state_file(self):
        return store.DATA_DIR / f"{self.KEY}.json"

    def _read_state(self):
        try:
            return json.loads(self.state_file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    def _write_state(self, s):
        tmp = self.state_file.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(s, indent=1, default=str), encoding="utf-8")
        tmp.replace(self.state_file)

    def recent_runs(self, limit=15):
        with self._state_lock:
            return list(reversed(self._read_state().get("runs", [])))[:limit]

    def _log(self, entry):
        with self._state_lock:
            s = self._read_state()
            s["runs"] = (s.get("runs", []) + [entry])[-100:]
            self._write_state(s)

    # ---- settings
    def settings(self):
        s = dict(store.get_settings().get(self.KEY) or {})
        s.setdefault("time", self.DEFAULT_TIME)
        s.setdefault("days", self.DEFAULT_DAYS)
        return s

    def all_companies(self):
        return []

    def companies(self, s=None):
        s = s or self.settings()
        named = [c.strip() for c in (s.get("companies") or "").split(",") if c.strip()]
        if named:
            return named
        try:
            return self.all_companies()
        except Exception:                                          # noqa: BLE001
            traceback.print_exc()
            return []

    def recipients(self, s=None):
        s = s or self.settings()
        to, bad = arap_notify.parse_emails(s.get("to"))
        cc, bad2 = arap_notify.parse_emails(s.get("cc"))
        return {"to": to, "cc": [c for c in cc if c not in to], "invalid": bad + bad2}

    def lines(self):
        try:
            return int(float(self.settings().get("email_lines") or 0))
        except (TypeError, ValueError):
            return 50

    # ---- what each report does
    def build(self, company):
        raise NotImplementedError

    def view(self, data, company, location=None):
        """→ payload p for render/subject, or None when there is nothing for it."""
        raise NotImplementedError

    def render(self, p, max_lines):
        raise NotImplementedError

    def subject(self, p, test=False):
        raise NotImplementedError

    def attachment(self, data, p):
        return None

    def detail(self, p):
        return ""

    def sent(self, company, p):
        """After a send to the company (not a test): what to remember for the next one."""

    def locations(self, company):
        return []

    # ---- sending
    def send(self, company, data=None, only_to=None, actor="scheduler", test=False, location=None, to=None, cc=None):
        entry = {"ts": datetime.now().isoformat(timespec="seconds"), "company": f"{company} · {location}" if location else company,
                 "actor": actor, "test": test}
        try:
            if only_to:
                rec = {"to": only_to, "cc": []}
            elif location:
                rec = {"to": to or [], "cc": cc or []}
            else:
                g = self.recipients()
                rec = recipients.resolve(self.REPORT, [company], g["to"], g["cc"])
            if not rec["to"]:
                raise RuntimeError(f"No recipient is set: Settings → Email recipients by company ({self.NAME}) or the "
                                   "addresses of its card in Finance → Settings.")
            data = data if data is not None else self.build(company)
            p = self.view(data, company, location)
            if p is None:
                entry.update(status="skipped", detail="Nothing to report for it.")
                self._log(entry)
                return entry
            body, text = self.render(p, self.lines())
            att = self.attachment(data, p)
            arap_notify.send_mail(rec["to"], rec["cc"], self.subject(p, test), body, text, [att] if att else [],
                                  source=f"Finance · {self.NAME}")
            entry.update(status="sent", to=rec["to"], cc=rec["cc"], detail=self.detail(p))
            if not test and not location:
                self.sent(company, p)
        except Exception as exc:                                   # noqa: BLE001
            traceback.print_exc()
            entry.update(status="failed", detail=str(exc)[:300])
        self._log(entry)
        store.audit("email", f"{self.KEY} · {entry['company']}", actor, {},
                    {k: entry.get(k) for k in ("status", "to", "cc", "test")}, entry.get("detail", ""))
        return entry

    # ---- preview and test in the background
    def start_job(self, company, actor, only_to=None):
        with self._jobs_lock:
            for j in self._jobs.values():
                if j["actor"] == actor and j["status"] == "running":
                    return {k: v for k, v in j.items() if k != "html"}
            self._jobs = {k: v for k, v in list(self._jobs.items())[-20:]}
            job = {"id": uuid.uuid4().hex, "actor": actor, "company": company, "to": only_to or [], "status": "running",
                   "detail": "", "html": None, "started": datetime.now().isoformat(timespec="seconds")}
            self._jobs[job["id"]] = job

        def go():
            try:
                data = self.build(company)
                p = self.view(data, company)
                if p is None:
                    raise RuntimeError(f"Nothing to report for {company}.")
                job["html"] = self.render(p, self.lines())[0]
                if only_to:
                    res = self.send(company, data, only_to, actor, test=True)
                    if res["status"] != "sent":
                        raise RuntimeError(res.get("detail") or "not sent")
                    job["detail"] = "Sent to " + ", ".join(only_to)
                else:
                    job["detail"] = self.detail(p)
                job["status"] = "done"
            except Exception as exc:                               # noqa: BLE001
                traceback.print_exc()
                job.update(status="failed", detail=str(exc)[:300])
        threading.Thread(target=go, daemon=True, name=f"{self.KEY}-job").start()
        return {k: v for k, v in job.items() if k != "html"}

    def job(self, job_id, actor):
        with self._jobs_lock:
            j = self._jobs.get(job_id)
            return j if j and j["actor"] == actor else None

    # ---- the schedule
    def _when(self, s):
        hh, _, mm = (s.get("time") or self.DEFAULT_TIME).partition(":")
        return DAYS.get(s.get("days") or self.DEFAULT_DAYS, DAYS["daily"]), int(hh or 8), int(mm or 0)

    def next_run(self, now=None):
        s = self.settings()
        if not s.get("enabled"):
            return None
        now = now or datetime.now()
        days, hh, mm = self._when(s)
        with self._state_lock:
            done = self._read_state().get("done")
        for k in range(8):
            d = now.date() + timedelta(days=k)
            if d.weekday() not in days:
                continue
            t = datetime(d.year, d.month, d.day, hh, mm)
            if t + timedelta(hours=6) >= now and done != d.isoformat():
                return t.isoformat(timespec="minutes")
        return None

    def due(self, now):
        """The day to send, when it is time: from the time set until six hours later, once a day, three tries at
        most half an hour apart."""
        s = self.settings()
        if not s.get("enabled"):
            return None
        days, hh, mm = self._when(s)
        if now.weekday() not in days:
            return None
        start = datetime(now.year, now.month, now.day, hh, mm)
        if not (start <= now <= start + timedelta(hours=6)):
            return None
        day = now.date().isoformat()
        with self._state_lock:
            st = self._read_state()
        if st.get("done") == day:
            return None
        tries = st.get("tries", {})
        if tries.get("day") == day and (tries.get("count", 0) >= 3 or time.time() - tries.get("at", 0) < 1800):
            return None
        return day

    def run(self, day):
        with self._run_lock:
            results = []
            for c in self.companies():
                data = None
                try:
                    data = self.build(c)
                except Exception:                                  # noqa: BLE001
                    traceback.print_exc()
                results.append(self.send(c, data))
                for loc, to, cc in (self.locations(c) if data is not None else []):
                    results.append(self.send(c, data, location=loc, to=to, cc=cc))
            with self._state_lock:
                st = self._read_state()
                if all(x["status"] in ("sent", "skipped") for x in results):
                    st["done"] = day
                    st.pop("tries", None)
                else:
                    t = st.get("tries", {})
                    count = t.get("count", 0) + 1 if t.get("day") == day else 1
                    st["tries"] = {"day": day, "count": count, "at": time.time()}
                    if count >= 3:
                        st["done"] = day
                self._write_state(st)
            return results

    def loop(self):
        while True:
            try:
                day = self.due(datetime.now())
                if day:
                    self.run(day)
            except Exception:                                      # noqa: BLE001
                traceback.print_exc()
            time.sleep(60)

    def start(self):
        threading.Thread(target=self.loop, daemon=True, name=self.KEY).start()

    def status(self):
        return {"settings": self.settings(), "companies": self.companies(), "recipients": self.recipients(),
                "next_run": self.next_run(), "runs": self.recent_runs(), "mail": arap_notify.mail_status()}


# ---------------------------------------------------------------- Cash & bank checks · daily
class CashMail(DailyMail):
    REPORT = "cash_daily"
    KEY = "cash_report"
    NAME = "Cash & bank checks · daily"
    DEFAULT_TIME = "07:45"
    DEFAULT_DAYS = "weekdays"

    def __init__(self, client, dashboard_fn, bankgl):
        super().__init__()
        self.client, self.dashboard_fn, self.bankgl = client, dashboard_fn, bankgl

    def all_companies(self):
        return list(self.client.companies())

    def build(self, company):
        self.bankgl.get(self.client, company, wait=True)          # the bank accounts behind each account, read now
        data = self.dashboard_fn(company)
        return {"company": company, "cash": data.get("cash") or {}, "meta": data.get("meta") or {}}

    def view(self, data, company, location=None):
        c = data["cash"]
        if not c.get("accounts"):
            return None
        with self._state_lock:
            st = self._read_state()
        seen = set((st.get("seen") or {}).get(company) or [])
        first = company not in (st.get("seen") or {})          # the first email: nothing is "new" yet
        checks = [dict(k, new=k["code"] not in seen) for k in c.get("checks") or []]
        return {"company": company, "currency": data["meta"].get("currency") or "", "checked_at": data["meta"].get("checked_at") or "",
                "as_of": (data["meta"].get("current") or ["", ""])[1], "total": c.get("total") or 0, "accounts": c["accounts"],
                "checks": checks, "by_bank": c.get("by_bank") or {}, "first": first}

    def subject(self, p, test=False):
        n = {s: sum(1 for k in p["checks"] if k["severity"] == s) for s in ("critical", "warning")}
        new = sum(1 for k in p["checks"] if k["new"])
        what = (f"{n['critical']} critical, {n['warning']} {'warning' if n['warning'] == 1 else 'warnings'}"
                + (f" ({new} new)" if new and not p["first"] else "")) if p["checks"] else "no check open"
        return (("[Test] " if test else "") + f"[RHG Finance] {p['company']} · Cash & bank checks "
                f"{datetime.now():%d %b %Y} · {what}")

    def detail(self, p):
        return f"{len(p['checks'])} checks · cash and bank {p['total']:,.0f} {p['currency']}"

    def sent(self, company, p):
        with self._state_lock:
            s = self._read_state()
            s.setdefault("seen", {})[company] = [k["code"] for k in p["checks"]]
            self._write_state(s)

    def render(self, p, max_lines=50):
        C = p["currency"]
        K = p["checks"]
        lim = (lambda xs: xs[:max_lines]) if max_lines else (lambda xs: xs)
        n = {s: sum(1 for k in K if k["severity"] == s) for s in ("critical", "warning")}
        new = [k for k in K if k["new"]]
        top = tiles([tile("Cash and bank", money(p["total"]), f"{C} · {len(p['accounts'])} accounts"),
                     tile("Critical", f"{n['critical']:,}", "cash boxes below zero", RED if n["critical"] else GREEN),
                     tile("Warnings", f"{n['warning']:,}", "banks below zero, transit, shared accounts", AMBER if n["warning"] else GREEN),
                     tile("New since the last email", "–" if p["first"] else f"{len(new):,}", "", AMBER if new and not p["first"] else INK)])
        ks = lim(K)
        if K:
            checks = h3("The checks", len(K), "Most serious first; NEW: not in the last email.") + table(
                [("Severity", 0), ("Check", 0), ("What it found", 0), ("What to do", 0)],
                "".join(f"<tr><td style='{TD}'>{pill(k['severity'])}"
                        + (f" <span style='background:#fdf3e2;color:{AMBER};font-size:10.5px;padding:1px 5px;border-radius:5px'>NEW</span>"
                           if k["new"] and not p["first"] else "")
                        + f"</td><td style='{TD}'>{e(k['rule'])}</td><td style='{TD}'><b>{e(k['title'])}</b>"
                        f"<div style='color:{MUTED}'>{e(k['detail'])}</div></td><td style='{TD};color:{MUTED}'>{e(k['next_action'])}</td></tr>"
                        for k in ks)) + more(len(K), len(ks))
        else:
            checks = (h3("The checks") + f"<p style='font-size:12px;color:{GREEN};margin:6px 0 0'>Every cash account matches its "
                      "bank accounts: none holds more than one, none is below zero, no transit account is left open.</p>")
        rows = []
        for a in p["accounts"]:
            B = a.get("banks") or []
            many = len(B) > 1 or (B and a.get("direct"))
            rows.append(f"<tr><td style='{TD}'><b>{e(a['account'])}</b> {e(a['name'])}</td>"
                        f"<td style='{TD};color:{MUTED}'>{e(B[0]['no'] + ' ' + B[0]['name']) if len(B) == 1 and not many else (f'{len(B)} bank accounts' if B else '–')}</td>"
                        f"<td style='{TDN};color:{RED if a['balance'] < 0 else INK}'><b>{money(a['balance'])}</b></td>"
                        f"<td style='{TDN}'>{money(a.get('movement'))}</td></tr>")
            if many:
                for b in B:
                    own = f" ({money(b['balance_own'], 2)} {b['currency']})" if b.get("currency") else ""
                    rows.append(f"<tr><td style='{TD}'></td><td style='{TD}'>{e(b['no'])} {e(b['name'])}{e(own)}</td>"
                                f"<td style='{TDN};color:{RED if b['balance'] < 0 else INK}'>{money(b['balance'])}</td>"
                                f"<td style='{TDN}'>{money(b.get('movement'))}</td></tr>")
                if a.get("direct"):
                    rows.append(f"<tr><td style='{TD}'></td><td style='{TD}'><i>posted on the account directly</i></td>"
                                f"<td style='{TDN}'>{money(a['direct'])}</td><td style='{TDN}'></td></tr>")
        accounts = h3("The accounts", len(p["accounts"]), f"Balances at {p['as_of']}; movement of the month to date.") + table(
            [("Account", 0), ("Bank accounts in Business Central", 0), (f"Balance {C}", 1), ("Movement", 1)], "".join(rows))
        note = "" if (p["by_bank"] or {}).get("ready", True) else (
            f"<div style='background:#fdf3e2;color:{AMBER};padding:7px 11px;border-radius:8px;font-size:12px'>{e(p['by_bank'].get('note') or '')}</div>")
        body = note + h3("Today") + top + checks + accounts
        base = (config.PUBLIC_URL or "").rstrip("/")
        html_ = frame("Cash & bank checks", f"{p['company']} · {datetime.now():%A %d %b %Y} · read "
                      f"{str(p['checked_at'])[:16].replace('T', ' ')}", body,
                      "Sent by RHG Control Towers from Business Central (chart of accounts and bank ledger), read only. "
                      "Recipients: Settings → Email recipients by company (Cash & bank checks · daily); the time in "
                      "Finance → Settings.", f"{base}/finance/#cash" if base else "", "Open Finance · Cash & bank")
        text = (f"RHG Finance · Cash & bank checks · {p['company']}\nCash and bank {p['total']:,.0f} {C}; "
                f"{n['critical']} critical, {n['warning']} warnings.\n"
                + "\n".join(f"- [{k['severity']}]{' NEW' if k['new'] and not p['first'] else ''} {k['title']}: {k['next_action']}" for k in K))
        return html_, text

    def attachment(self, data, p):
        import xlsxtable
        rows = []
        for a in p["accounts"]:
            B = a.get("banks") or []
            if not B:
                rows.append([a["account"], a["name"], "", "", "", a["balance"], None, a.get("movement")])
            for b in B:
                rows.append([a["account"], a["name"], b["no"], b["name"], b.get("currency") or "", b["balance"],
                             b.get("balance_own") if b.get("currency") else None, b.get("movement")])
            if a.get("direct"):
                rows.append([a["account"], a["name"], "", "posted on the account directly", "", a["direct"], None, None])
        sheets = [{"title": "Checks", "header": ["Severity", "Check", "What it found", "Detail", "What to do", "Account", "Impact", "New"],
                   "formats": ["text", "text", "text", "text", "text", "text", "num", "text"],
                   "rows": [[k["severity"], k["rule"], k["title"], k["detail"], k["next_action"], k.get("account") or "",
                             k.get("impact"), "yes" if k["new"] and not p["first"] else ""] for k in p["checks"]]},
                  {"title": "Accounts and bank accounts", "header": ["Account", "Name", "Bank account", "Bank account name",
                                                                     "Currency", f"Balance {p['currency']}", "Balance in its currency", "Movement"],
                   "formats": ["text", "text", "text", "text", "text", "num", "num", "num"], "rows": rows}]
        data_ = xlsxtable.render(sheets, [f"Cash & bank checks · {p['company']} · {p['as_of']}; Business Central, read only."])
        return (f"RHG_{p['company'].replace(' ', '_')}_cash_bank_checks_{date.today().isoformat()}.xlsx", XLSX, data_)


# ---------------------------------------------------------------- Fiscalization Simphony ↔ Billy · daily
class BillyMail(DailyMail):
    REPORT = "billy_daily"
    KEY = "billy_report"
    NAME = "Fiscalization Simphony ↔ Billy · daily"
    DEFAULT_TIME = "08:30"
    DEFAULT_DAYS = "daily"
    WAIT = 45 * 60

    def __init__(self, billyrec, latest_fn):
        super().__init__()
        self.billyrec, self.latest_fn = billyrec, latest_fn

    def all_companies(self):
        return list(self.billyrec.companies())

    def build(self, company, now=None):
        """The control's read of the company, made after yesterday's business day closed (05:00 today; the daily read
        at 07:30 usually is): asked for and waited. Before 05:00 yesterday is still open (a test at 00:28 on 11 Dec read
        an unfinished 10 Dec: SALT 102 checks against 250 invoices), so nothing is built."""
        br = self.billyrec
        now = now or datetime.now()
        closed_at = datetime(now.year, now.month, now.day, br.DAY_START)
        if now < closed_at:
            raise RuntimeError(f"The business day of {now.date() - timedelta(days=1):%d %b} is still open until "
                               f"{br.DAY_START:02d}:00; this email reads it after then.")
        r = br.held(company)
        if not r or str(r.get("checked_at") or "") < closed_at.isoformat(timespec="seconds"):
            br.request(company, self.latest_fn, refresh=True)
            end = time.time() + self.WAIT
            while time.time() < end:
                time.sleep(20)
                x = br.request(company, self.latest_fn)
                if not x.get("reading") and not x.get("pending"):
                    break
            r = br.held(company)
        if not r or "gen" not in r:
            raise RuntimeError(f"The control Simphony ↔ Billy has no read of {company}.")
        return r

    def locations(self, company):
        return recipients.location_targets(self.REPORT, company)

    def view(self, r, company, location=None):
        br = self.billyrec
        keep = None
        if location:
            keep = {x for x in r.get("refs") or [] if x.upper() == location.upper()}
            if not keep:
                return None
        y = r["range"]["to"]
        names = {L["ref"]: L["name"] for L in r["locations"]}
        locs = [L for L in r["locations"] if keep is None or L["ref"] in keep]
        missing = sorted(br.iter_rows(r, "checks", keep, st="missing"), key=lambda c: (c["day"], c["clsd"] or ""), reverse=True)
        bad = [b for b in br.iter_rows(r, "book", keep) if b.get("fstatus") in ("late", "refused", "no_fic", "waiting")]
        bad.sort(key=lambda b: b.get("issue") or "", reverse=True)
        long_open = [c for c in br.iter_rows(r, "checks", keep, st="all")
                     if c["day"] == y and c["status"] != "zero" and (c.get("open_h") or 0) > br.LONG_OPEN]
        long_open.sort(key=lambda c: -(c.get("open_h") or 0))
        by_loc = []
        for L in locs:
            cell = L["cells"].get(y) or {}
            b_y = [b for b in bad if b.get("ref") == L["ref"] and (b.get("bday") or (b.get("issue") or "")[:10]) == y]
            by_loc.append({"ref": L["ref"], "name": L["name"], "checks": cell.get("checks", 0), "sim": cell.get("sim", 0),
                           "fisc": cell.get("fisc", 0), "missing": cell.get("missing", 0), "missing_value": cell.get("missing_value", 0),
                           "late": sum(1 for b in b_y if b["fstatus"] == "late"),
                           "no_fic": sum(1 for b in b_y if b["fstatus"] != "late"),
                           "long": sum(1 for c in long_open if c["ref"] == L["ref"])})
        if not by_loc and not missing and not bad:
            return None
        still = [f"{L['name']} ({(L['cells'].get(y) or {}).get('pending', 0)} checks)" for L in locs
                 if (L["cells"].get(y) or {}).get("pending")]
        return {"company": company, "label": f"{company} · {names.get(next(iter(keep)), location)}" if keep else company,
                "keep": keep, "y": y, "range": r["range"], "checked_at": r.get("checked_at") or "", "by_loc": by_loc,
                "missing": missing, "bad": bad, "long": long_open, "names": names,
                "fisc_late": (r.get("settings") or {}).get("fisc_late", 30),
                "errors": (r.get("errors") or []) + ([f"Still open in Simphony when the control read it: {', '.join(still)}. "
                                                       "Their checks and invoices of that day may be incomplete."] if still else [])}

    def subject(self, p, test=False):
        y_missing = sum(x["missing"] for x in p["by_loc"])
        y_bad = sum(x["late"] + x["no_fic"] for x in p["by_loc"])
        y_long = len(p["long"])
        return (("[Test] " if test else "") + f"[RHG Finance] {p['label']} · Fiscalization Simphony ↔ Billy "
                f"{date.fromisoformat(p['y']):%d %b %Y} · {y_missing} {'check' if y_missing == 1 else 'checks'} not fiscalized, "
                f"{y_bad} {'invoice' if y_bad == 1 else 'invoices'} late or without FIC, {y_long} open > 4 h")

    def detail(self, p):
        return (f"{sum(x['missing'] for x in p['by_loc'])} not fiscalized · {sum(x['late'] + x['no_fic'] for x in p['by_loc'])} "
                f"late or without FIC · {len(p['long'])} open > 4 h")

    def render(self, p, max_lines=50):
        br = self.billyrec
        lim = (lambda xs: xs[:max_lines]) if max_lines else (lambda xs: xs)
        y, names = p["y"], p["names"]
        T = {k: sum(x[k] for x in p["by_loc"]) for k in ("checks", "sim", "fisc", "missing", "missing_value", "late", "no_fic", "long")}
        top = tiles([tile("Checks", f"{T['checks']:,}", f"Simphony {money(T['sim'])}"),
                     tile("Fiscalized", money(T["fisc"]), "with a FIC in Billy"),
                     tile("Checks not fiscalized", f"{T['missing']:,}", money(T["missing_value"]), RED if T["missing"] else GREEN),
                     tile("Invoices late or without FIC", f"{T['late'] + T['no_fic']:,}",
                          f"{T['late']:,} fiscalized after {p['fisc_late']:g} min · {T['no_fic']:,} without FIC",
                          AMBER if T["late"] + T["no_fic"] else GREEN),
                     tile("Checks open > 4 h", f"{T['long']:,}", "opened one day, closed the next", AMBER if T["long"] else GREEN)])
        locs = h3("By restaurant", None, f"Business day {date.fromisoformat(y):%A %d %b}.") + table(
            [("Restaurant", 0), ("Checks", 1), ("Simphony", 1), ("Fiscalized", 1), ("Not fiscalized", 1), ("Value", 1),
             ("Late invoices", 1), ("Without FIC", 1), ("Open > 4 h", 1)],
            "".join(f"<tr><td style='{TD}'><b>{e(x['name'])}</b> <span style='color:{MUTED}'>{e(x['ref'])}</span></td>"
                    f"<td style='{TDN}'>{x['checks']:,}</td><td style='{TDN}'>{money(x['sim'])}</td><td style='{TDN}'>{money(x['fisc'])}</td>"
                    f"<td style='{TDN};color:{RED if x['missing'] else INK}'>{x['missing']:,}</td><td style='{TDN}'>{money(x['missing_value'])}</td>"
                    f"<td style='{TDN};color:{AMBER if x['late'] else INK}'>{x['late']:,}</td>"
                    f"<td style='{TDN};color:{RED if x['no_fic'] else INK}'>{x['no_fic']:,}</td>"
                    f"<td style='{TDN};color:{AMBER if x['long'] else INK}'>{x['long']:,}</td></tr>" for x in p["by_loc"]))
        M = lim(p["missing"])
        miss = h3("Checks not fiscalized", len(p["missing"]), f"The last days read ({p['range']['from']} to {y}), newest first.")
        miss += table([("Restaurant", 0), ("Business day", 0), ("Check", 0), ("Closed", 0), ("Total", 1), ("Employee", 0), ("Why", 0)],
                      "".join(f"<tr><td style='{TD}'>{e(names.get(c['ref'], c['ref']))}</td><td style='{TD}'>{e(c['day'])}</td>"
                              f"<td style='{TD}'>{e(str(c['num']))}</td><td style='{TD}'>{e((c['clsd'] or '').replace('T', ' ')[:16])}</td>"
                              f"<td style='{TDN}'><b>{money(c['total'])}</b></td>"
                              f"<td style='{TD}'>{e(' '.join(x for x in (str(c['emp'] or ''), br.employee_of(c['ref'], c['emp'])[0]) if x))}</td>"
                              f"<td style='{TD};color:{MUTED}'>{e(c.get('why') or '')}</td></tr>" for c in M)) + more(len(p["missing"]), len(M)) \
            if p["missing"] else f"<p style='font-size:12px;color:{GREEN};margin:6px 0 0'>Every check of the days read has its invoice.</p>"
        B = lim(p["bad"])
        bad = h3("Invoices late, refused or without FIC", len(p["bad"]),
                 f"Fiscalized more than {p['fisc_late']:g} minutes after they were issued, or without a FIC; newest first.")
        bad += table([("Restaurant", 0), ("Invoice", 0), ("Issued", 0), ("Fiscalized", 0), ("Delay (h)", 1), ("Total", 1),
                      ("Status", 0), ("Check", 0)],
                     "".join(f"<tr><td style='{TD}'>{e(names.get(b.get('ref'), b.get('ref') or ''))}</td><td style='{TD}'>{e(b.get('num') or '')}</td>"
                             f"<td style='{TD}'>{e((b.get('issue') or '').replace('T', ' ')[:16])}</td>"
                             f"<td style='{TD}'>{e((b.get('fisc') or '').replace('T', ' ')[:16])}</td>"
                             f"<td style='{TDN}'>{money((b['fisc_delay'] or 0) / 60, 1) if b.get('fisc_delay') is not None else '–'}</td>"
                             f"<td style='{TDN}'><b>{money(b.get('total'))}</b></td>"
                             f"<td style='{TD};color:{AMBER if b['fstatus'] == 'late' else RED}'>{e(br.FSTATUS.get(b['fstatus'], ''))}</td>"
                             f"<td style='{TD};color:{MUTED}'>{e(str(b.get('chk_num') or ''))}</td></tr>" for b in B)) + more(len(p["bad"]), len(B)) \
            if p["bad"] else f"<p style='font-size:12px;color:{GREEN};margin:6px 0 0'>Every invoice of the days read was fiscalized within {p['fisc_late']:g} minutes.</p>"
        L = lim(p["long"])
        long_ = ""
        if p["long"]:
            long_ = h3("Checks open longer than 4 hours", len(p["long"]), "Yesterday's checks opened one day and closed much later: "
                       "they count as the sales of the day they close.") + table(
                [("Restaurant", 0), ("Check", 0), ("Opened", 0), ("Closed", 0), ("Hours", 1), ("Total", 1), ("Employee", 0)],
                "".join(f"<tr><td style='{TD}'>{e(names.get(c['ref'], c['ref']))}</td><td style='{TD}'>{e(str(c['num']))}</td>"
                        f"<td style='{TD}'>{e((c.get('opn') or '').replace('T', ' ')[:16])}</td><td style='{TD}'>{e((c['clsd'] or '').replace('T', ' ')[:16])}</td>"
                        f"<td style='{TDN}'><b>{money(c.get('open_h'), 1)}</b></td><td style='{TDN}'>{money(c['total'])}</td>"
                        f"<td style='{TD}'>{e(' '.join(x for x in (str(c['emp'] or ''), br.employee_of(c['ref'], c['emp'])[0]) if x))}</td></tr>"
                        for c in L)) + more(len(p["long"]), len(L))
        errs = "".join(f"<div style='background:#fdf3e2;color:{AMBER};padding:7px 11px;border-radius:8px;font-size:12px;margin-bottom:8px'>"
                       f"{e(x)}</div>" for x in p["errors"][:5])
        base = (config.PUBLIC_URL or "").rstrip("/")
        body = errs + h3("Yesterday") + top + locs + miss + bad + long_ + (
            f"<p style='color:{MUTED};font-size:12px;margin:20px 0 0'><b>The attached Excel file is the control's workbook</b>: "
            "the sales book with the fiscalization time of each invoice and its Simphony check, the sheet Fatura failed - vonuar, "
            "the checks not fiscalized, the tills and the notes on what Billy does not give.</p>")
        html_ = frame("Fiscalization Simphony ↔ Billy", f"{p['label']} · {date.fromisoformat(y):%A %d %b %Y} · read "
                      f"{str(p['checked_at'])[:16].replace('T', ' ')}", body,
                      "Sent by RHG Control Towers from Simphony and Billy, read only; nothing was fiscalized or changed. "
                      "Recipients: Settings → Email recipients by company (Fiscalization Simphony ↔ Billy · daily); the time in "
                      "Finance → Settings.", f"{base}/finance/#billyrec" if base else "", "Open Control · Simphony ↔ Billy")
        text = (f"RHG Finance · Fiscalization Simphony ↔ Billy · {p['label']} · {y}\n{T['missing']} checks not fiscalized "
                f"({T['missing_value']:,.0f}), {T['late']} invoices late, {T['no_fic']} without FIC, {T['long']} checks open > 4 h.\n"
                + "\n".join(f"- {names.get(c['ref'], c['ref'])} {c['day']} check {c['num']} {c['total']:,.0f}: not fiscalized" for c in p["missing"][:200])
                + "\n\nThe attached Excel file holds every line.")
        return html_, text

    def attachment(self, r, p):
        return (f"RHG_{p['label'].replace(' · ', '_').replace(' ', '_')}_simphony_billy_{p['y']}.xlsx", XLSX,
                self.billyrec.render_xlsx(r, p["keep"]))
