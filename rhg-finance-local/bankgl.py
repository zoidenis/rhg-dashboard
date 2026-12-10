"""Cash & bank by bank account: which bank accounts (cash boxes) of Business Central post to which G/L account,
and what each of them holds.

A G/L cash account can carry more than one bank account of BC (the Bank Account Posting Group decides): SALT's 513400
ARKA ALL holds A001 ARKA QENDRORE ALL and A005 Arka Green Coast ALL, so the account's balance is not the balance of
either cash box (Geri, 10 Dec 2026). BC publishes neither the bank account cards nor their posting groups, so the link
is read from the entries themselves: a bank ledger entry and the G/L entry of its bank account share the transaction
number and the amount in local currency, and the account most of a bank account's recent entries land on is its
account.

The bank ledger is read once in full and kept in the local file (posted entries never change); later only the newer
entry numbers are read. Its balances are summed by day, so a balance at any date costs nothing. All of it is done in
the background: the dashboard shows the split once the first read is done and never waits for it.
"""
import threading
import time
from collections import Counter, defaultdict
from datetime import date, timedelta

import config
import localdb

KIND = "bankbal"
FIELDS = ["Entry_No", "Transaction_No", "Bank_Account_No", "Bank_Account_Name", "Posting_Date", "Currency_Code",
          "Amount", "Amount_LCY"]
SUM_AGE = 300           # the sums are refreshed in the background after five minutes
MAP_AGE = 86400         # the link bank account → G/L account once a day (or when a new bank account appears)
RECENT = 4              # entries per bank account whose transaction is looked up
CASH_HINTS = ("arka", "arke", "cash", "petty", "kasa")
TRANSIT_HINTS = ("kalimtar", "transit", "xhirim", "delivery")

_lock = threading.Lock()
_state = {}             # company -> {"banks", "links", "at", "links_at", "loading", "error"}


def _f(v):
    try:
        return float(v or 0)
    except (TypeError, ValueError):
        return 0.0


def _top_up(client, company):
    """Reads the bank ledger entries newer than the ones held (all of them the first time), page by page."""
    after = localdb.max_entry(KIND, company)
    params = {"$select": ",".join(FIELDS)}
    if after is not None:
        params["$filter"] = f"Entry_No gt {after}"
    client._get_all(client._url(company, config.E_BANK), params, on_page=lambda rows: localdb.store(KIND, company, rows))


def summarise(rows):
    """{bank no: {"no", "name", "currency", "days": {date: [lcy, own currency]}, "recent": [(transaction, lcy)]}}"""
    banks = {}
    for r in rows:
        no = r.get("Bank_Account_No") or ""
        if not no:
            continue
        b = banks.get(no)
        if b is None:
            b = banks[no] = {"no": no, "name": "", "currency": "", "days": defaultdict(lambda: [0.0, 0.0]), "recent": []}
        b["name"] = r.get("Bank_Account_Name") or b["name"] or no
        b["currency"] = r.get("Currency_Code") or b["currency"]
        lcy = _f(r.get("Amount_LCY"))
        day = b["days"][str(r.get("Posting_Date") or "")[:10]]
        day[0] += lcy
        day[1] += _f(r.get("Amount"))
        if abs(lcy) >= 0.01 and r.get("Transaction_No"):
            b["recent"].append((int(r["Transaction_No"]), round(lcy, 2)))
            del b["recent"][:-RECENT]
    return banks


def link(banks, gl_rows):
    """{bank no: G/L account}: for each bank account, the account its recent entries' G/L entries (same transaction,
    same amount in local currency) land on most often."""
    by_tx = defaultdict(list)
    for g in gl_rows:
        by_tx[int(g.get("Transaction_No") or 0)].append(g)
    out = {}
    for no, b in banks.items():
        votes = Counter()
        for tx, lcy in b["recent"]:
            accs = {g.get("G_L_Account_No") for g in by_tx.get(tx, []) if abs(_f(g.get("Amount")) - lcy) < 0.01}
            accs.discard(None)
            for a in accs:
                votes[a] += 1 / len(accs)
        if votes:
            out[no] = votes.most_common(1)[0][0]
    return out


def _links(client, company, banks):
    txs = sorted({tx for b in banks.values() for tx, _ in b["recent"]})
    rows = []
    for i in range(0, len(txs), 25):
        chunk = txs[i:i + 25]
        rows += client._get_all(client._url(company, config.E_GL), {
            "$filter": " or ".join(f"Transaction_No eq {t}" for t in chunk),
            "$select": "Transaction_No,G_L_Account_No,Amount"})
    return link(banks, rows)


def _refresh(client, company):
    try:
        _top_up(client, company)
        banks = summarise(localdb.iter_rows(KIND, company, "0000-00-00", "9999-99-99"))
        with _lock:
            st = dict(_state.get(company) or {})
        links = st.get("links") or {}
        if not links or time.time() - st.get("links_at", 0) > MAP_AGE or set(banks) - set(links):
            links = _links(client, company, banks)
            st["links_at"] = time.time()
        st.update(banks=banks, links=links, at=time.time(), error="")
    except Exception as exc:                                     # noqa: BLE001  (shown on the screen, retried later)
        with _lock:
            st = dict(_state.get(company) or {})
        st.update(error=str(exc)[:300], at=time.time())
        print(f"Cash by bank account, {company}: {str(exc)[:200]}")
    st["loading"] = False
    with _lock:
        _state[company] = st


def get(client, company, wait=False):
    """What is held for the company (None before the first read), and a background refresh when it is old."""
    with _lock:
        st = _state.get(company)
        stale = not st or time.time() - st.get("at", 0) > SUM_AGE
        start = stale and not (st or {}).get("loading")
        if start:
            _state[company] = dict(st or {}, loading=True)
    if start:
        t = threading.Thread(target=_refresh, args=(client, company), daemon=True)
        t.start()
        if wait:
            t.join()
    with _lock:
        st = _state.get(company) or {}
    return st if st.get("banks") is not None else None


def _balance(b, as_of, since=None):
    lcy = own = 0.0
    for d, (x, y) in b["days"].items():
        if d <= as_of and (since is None or d >= since):
            lcy += x
            own += y
    return lcy, own


def open_since(b, as_of):
    """The day after the balance was last at zero (up to as_of): how long a transit account has held money."""
    run, since = 0.0, None
    for d in sorted(k for k in b["days"] if k <= as_of):
        run += b["days"][d][0]
        if abs(run) < 1:
            since = None
        elif since is None:
            since = d
    return since


def split(cash, held, as_of, period_rows, materiality):
    """Adds to cash["accounts"] the bank accounts each G/L account holds, and cash["checks"]: one G/L account holding
    several bank accounts, a bank account or cash box below zero, a G/L account that differs from its bank accounts
    (posted on it directly), a transit account with a balance. held = get(); None while the first read runs."""
    cash["checks"] = []
    if not held:
        cash["by_bank"] = {"ready": False, "note": "The bank accounts behind each cash account are being read from "
                                                   "Business Central; they show on the next refresh."}
        return cash
    moved = defaultdict(float)
    for r in period_rows or []:
        moved[r.get("Bank_Account_No")] += _f(r.get("Amount_LCY"))
    of_acc = defaultdict(list)
    for no, acc in (held.get("links") or {}).items():
        b = held["banks"].get(no)
        if not b:
            continue
        lcy, own = _balance(b, as_of)
        if abs(lcy) < 0.5 and abs(own) < 0.005 and abs(moved.get(no, 0)) < 0.5:
            continue                                             # closed and quiet: not listed
        of_acc[acc].append({"no": no, "name": b["name"], "currency": b["currency"], "balance": round(lcy, 2),
                            "balance_own": round(own, 2), "movement": round(moved.get(no, 0), 2),
                            "open_since": open_since(b, as_of)})
    checks = []
    for a in cash["accounts"]:
        banks = sorted(of_acc.get(a["account"], []), key=lambda x: -abs(x["balance"]))
        a["banks"] = banks
        gap = round(a["balance"] - sum(x["balance"] for x in banks), 2) if banks else 0.0
        a["direct"] = gap if abs(gap) >= 1 else 0.0
        label = f"{a['account']} {a['name']}"
        if len([x for x in banks if abs(x["balance"]) >= 1]) > 1:
            checks.append({"code": f"cash-shared-{a['account']}", "severity": "warning", "account": a["account"],
                           "rule": "One G/L account holds several bank accounts",
                           "title": f"{label} holds {len(banks)} bank accounts of Business Central",
                           "detail": "; ".join(f"{x['no']} {x['name']} {x['balance']:,.2f}" for x in banks)
                                     + ". The account's balance is the sum of them, so it matches none of the cards.",
                           "impact": sum(abs(x["balance"]) for x in banks[1:]),
                           "next_action": "Give each bank account a posting group of its own (its own G/L account), "
                                          "or close the one no longer used."})
        if a["direct"]:
            checks.append({"code": f"cash-direct-{a['account']}", "severity": "warning", "account": a["account"],
                           "rule": "G/L account differs from its bank accounts",
                           "title": f"{label}: {a['direct']:+,.2f} not on any bank account",
                           "detail": f"The account is {a['balance']:,.2f}; its bank accounts sum to "
                                     f"{a['balance'] - a['direct']:,.2f}. The difference was posted on the G/L "
                                     "account directly, so no bank statement reconciles it.",
                           "impact": abs(a["direct"]),
                           "next_action": "Find the direct postings on the account and move them to the bank account."})
        for x in banks:
            if x["balance_own"] < -1:
                box = any(h in x["name"].lower() for h in CASH_HINTS)
                ccy = x["currency"] or "local currency"
                checks.append({"code": f"cash-negative-{x['no']}", "severity": "critical" if box else "warning",
                               "account": a["account"],
                               "rule": "Cash box below zero" if box else "Bank account below zero",
                               "title": f"{x['no']} {x['name']} is {x['balance_own']:,.2f} {ccy}",
                               "detail": ("A cash box cannot hold less than nothing: receipts not posted, or payments "
                                          "posted on the wrong box." if box else
                                          "An overdraft, or receipts not yet posted.") + f" On {label}.",
                               "impact": abs(x["balance"]),
                               "next_action": "Reconcile it with the count of the box." if box else
                                              "Reconcile it with the bank statement."})
        for x in banks:
            if abs(x["balance"]) >= materiality and any(h in f"{x['name']} {a['name']}".lower() for h in TRANSIT_HINTS):
                checks.append({"code": f"cash-transit-{x['no']}", "severity": "warning", "account": a["account"],
                               "rule": "Transit account not cleared",
                               "title": f"{x['no']} {x['name']} holds {x['balance']:,.2f}"
                                        + (f", not at zero since {x['open_since']}" if x["open_since"] else ""),
                               "detail": "Money on its way (card terminal, delivery platform) comes back to zero once "
                                         "the bank or the platform pays it out; what it still holds is a settlement "
                                         f"not posted yet, or posted elsewhere. On {label}.",
                               "impact": abs(x["balance"]),
                               "next_action": "Post the settlements from the bank statement against it."})
        if not banks and abs(a["balance"]) >= materiality and \
                any(h in (a["name"] or "").lower() for h in TRANSIT_HINTS):
            checks.append({"code": f"cash-transit-{a['account']}", "severity": "warning", "account": a["account"],
                           "rule": "Transit account not cleared",
                           "title": f"{label} holds {a['balance']:,.2f}",
                           "detail": "An account for money on its way between two accounts should come back to "
                                     "zero once both sides are posted; what it still holds is a transfer whose "
                                     "other side is missing or posted elsewhere.",
                           "impact": abs(a["balance"]),
                           "next_action": "Match its entries in pairs and clear the ones left."})
    rank = {"critical": 0, "warning": 1, "info": 2}
    cash["checks"] = sorted(checks, key=lambda c: (rank[c["severity"]], -c["impact"]))
    cash["by_bank"] = {"ready": True, "as_of": as_of, "error": held.get("error") or "",
                       "note": "The bank accounts of Business Central behind each G/L account, linked through "
                               "their entries (same transaction, same amount). Balances at the end of the period."}
    return cash
