"""A Business Central OData V4 stand-in for the R05 test: server-driven paging (@odata.nextLink) over deterministic
purchase value entries and vendor ledger entries of a heavy year (2025-01-01 .. today), plus an identity stand-in that
signs every request in as a Purchasing user. Faults on request: a page that fails once, a page served twice.

  python3 mockbc.py --bc 9100 --id 9101 [--per-day 500] [--page 5000]
  GET /__stats        requests by entity, rows served, pages
  POST /__post        {"n": k}: k more entries posted today (a new posting in BC)
  POST /__fault       {"fail_page": n, "fail_times": k, "repeat_page": n, "entity": "ValueEntries"}  (n: the n-th request
                      from now; fail_times: that many requests in a row answer 500, default 1)
"""
import argparse
import json
import random
import threading
from datetime import date, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, quote, unquote, urlparse

START = date(2025, 1, 1)
LOCS = ["SALT-BLL", "SALT-TEG", "LIFT", "OPA-BLL", "OPA-TEG", "VESPER", "LE-DISTRICT", "MULLIXHI", "CK", "WH-MAIN",
        "WH-BEV", "SOGNI", "LA-GALERIE", "OPA-QTU", "SALT-DUR", "LIFT-PRZ", "OPA-PRZ", "BAKERY", "PASTRY", "EVENTS"]
VENDORS = [(f"V{i:04d}", f"Vendor {i}") for i in range(140)]
ITEMS = [(f"I{10000 + i}", f"Item {i} description") for i in range(3200)]
STATS = {"requests": {}, "rows": {}, "pages": 0}
FAULT = {}
LOCK = threading.Lock()


def day_rows(d, per_day):
    """The value entries of one day: documents of ~8 lines, receipts with expected cost, invoices that reverse it,
    credit memos with negative quantity and cost. Entry_No grows with the day, so a range is contiguous."""
    r = random.Random(d.toordinal())
    base = (d - START).days * 10_000
    out, i = [], 0
    while i < per_day:
        doc_kind = r.random()
        typ = "Purchase Receipt" if doc_kind < .45 else "Purchase Invoice" if doc_kind < .95 else "Purchase Credit Memo"
        vend = VENDORS[r.randrange(len(VENDORS))]
        loc = LOCS[r.randrange(len(LOCS))] if r.random() > .002 else ""
        prefix = {"Purchase Receipt": "PR", "Purchase Invoice": "PI", "Purchase Credit Memo": "PC"}[typ]
        doc = f"{prefix}{d:%y%m%d}-{i:04d}"
        # one invoice or credit memo in five is shared by two locations (a line at one or the other): the case where
        # a person limited to one location must get that location's lines but not the shared invoice's total. Drawn
        # from a generator of its own, so every other value is the same as without it
        rs = random.Random(d.toordinal() * 100_003 + i)
        loc2 = LOCS[rs.randrange(len(LOCS))] if typ != "Purchase Receipt" and rs.random() < .2 else None
        n = r.randint(3, 12)
        for _ in range(n):
            if i >= per_day:
                break
            item = ITEMS[int(r.paretovariate(1.2) * 37) % len(ITEMS)]
            q = round(r.uniform(1, 40), 2) * (-1 if typ == "Purchase Credit Memo" else 1)
            unit = 50 + (int(item[0][1:]) % 400) * 9.5 * (1 + (d.year - 2025) * .04)
            cost = round(q * unit, 2)
            row = {"@odata.etag": f'W/"JzQ0O{base + i}MDsn"', "Entry_No": base + i, "Item_No": item[0], "Item_Description": item[1],
                   "Posting_Date": d.isoformat(), "Location_Code": loc2 if (r.random() > .05) and loc2 and rs.random() < .4 else loc,
                   "Document_No": doc,
                   "Item_Ledger_Entry_Quantity": q,
                   "Cost_Amount_Actual": 0.0 if typ == "Purchase Receipt" else cost,
                   "Cost_Amount_Expected": cost if typ == "Purchase Receipt" else (-cost if typ == "Purchase Invoice" and r.random() < .7 else 0.0),
                   "Cost_per_Unit": unit, "Gen_Prod_Posting_Group": ["FOOD", "BEV", "PACK", "CLEAN"][int(item[0][1:]) % 4],
                   "Document_Type": typ, "Document_Date": (d - timedelta(days=r.randint(0, 9))).isoformat(),
                   "_vendor": vend}
            out.append(row)
            i += 1
    return out


def vendor_rows(d, per_day):
    """One vendor ledger entry per invoice and credit memo of the day, with the document's total."""
    docs = {}
    for v in day_rows(d, per_day):
        if v["Document_Type"] == "Purchase Receipt":
            continue
        x = docs.setdefault(v["Document_No"], {"vend": v["_vendor"], "typ": v["Document_Type"], "amt": 0.0, "dd": v["Document_Date"]})
        x["amt"] += v["Cost_Amount_Actual"]
    base = (d - START).days * 10_000 + 5_000
    out = []
    for j, (no, x) in enumerate(sorted(docs.items())):
        inv = x["typ"] == "Purchase Invoice"
        amt = -round(x["amt"] * 1.2, 2)
        out.append({"@odata.etag": f'W/"JzQ0O{base + j}MDsn"', "Entry_No": base + j, "Vendor_No": x["vend"][0], "Vendor_Name": x["vend"][1],
                    "Posting_Date": d.isoformat(), "Document_Date": x["dd"], "Document_Type": "Invoice" if inv else "Credit Memo",
                    "Document_No": no, "Source_Code": "PURCHASES", "Amount_LCY": amt, "Due_Date": (d + timedelta(days=30)).isoformat(),
                    "Open": False, "Remaining_Amt_LCY": 0.0})
    return out


def parse_filter(flt):
    a = b = None
    after = -1
    for part in (flt or "").split(" and "):
        p = part.strip().split()
        if len(p) >= 3 and p[0] == "Posting_Date":
            if p[1] == "ge":
                a = date.fromisoformat(p[2])
            elif p[1] == "le":
                b = date.fromisoformat(p[2])
        if len(p) >= 3 and p[0] == "Entry_No" and p[1] == "gt":
            after = int(p[2])
    return a, b, after


POSTED = {"today": 0}          # entries posted today after the start (POST /__post {"n": k}): a new posting in BC


def rows_for(entity, flt, per_day):
    a, b, after = parse_filter(flt)
    a, b = max(a or START, START), min(b or date.today(), date.today())
    d = a
    while d <= b:
        n = per_day + (POSTED["today"] if d == date.today() else 0)
        for x in (day_rows(d, n) if entity == "ValueEntries" else vendor_rows(d, n)):
            if x["Entry_No"] > after:
                x = dict(x); x.pop("_vendor", None)
                yield x
        d += timedelta(days=1)


# ---- the other sources Supplier performance and Purchase streams read, at SALT's 2026 volumes (BC, 18 Dec 2026:
# 34,788 posted purchase invoices, 1,868 credit memos, 125,471 G/L entries with source code PURCHASES, to date)
HEADS_PER_DAY = {"PostedPurchaseInvoices": 100, "PostedPurchaseCrMemos": 5}
GL_PER_DAY = 200
ACCOUNTS = ([("6011", "Lende te para ushqimore")] + [(f"60{i:02d}", f"Materiale {i}") for i in range(12, 40)]
            + [(f"6{i:02d}", f"Sherbime {i}") for i in range(11, 70)] + [("2181", "Pajisje kuzhine"), ("2182", "Mobilje")])


def head_rows(entity, d):
    r = random.Random(d.toordinal() * 7 + len(entity))
    out = []
    for i in range(HEADS_PER_DAY[entity]):
        v = VENDORS[r.randrange(len(VENDORS))]
        amt = round(r.uniform(2_000, 400_000), 2)
        out.append({"@odata.etag": f'W/"JzQ{d.toordinal()}{i}MDsn"', "No": f"{'PI' if 'Inv' in entity else 'PC'}{d:%y%m%d}{i:04d}",
                    "Order_No": f"PO{d:%y%m%d}{i:03d}" if r.random() < .7 else "", "Vendor_Invoice_No": f"VI-{r.randrange(10**6)}",
                    "Buy_from_Vendor_No": v[0], "Buy_from_Vendor_Name": v[1], "Posting_Date": d.isoformat(),
                    "Document_Date": d.isoformat(), "Due_Date": (d + timedelta(days=30)).isoformat(), "Amount": amt,
                    "Amount_Including_VAT": round(amt * 1.2, 2), "Currency_Code": "", "Location_Code": LOCS[r.randrange(len(LOCS))],
                    "Shortcut_Dimension_1_Code": "", "Shortcut_Dimension_2_Code": "", "Purchaser_Code": f"P{r.randrange(9)}",
                    "Cancelled": False, "Corrective": False, "Closed": True})
    return out


def gl_rows(d):
    r = random.Random(d.toordinal() * 13)
    base = (d - START).days * 10_000 + 7_000
    out = []
    for i in range(GL_PER_DAY):
        no, name = ACCOUNTS[r.randrange(len(ACCOUNTS))]
        out.append({"@odata.etag": f'W/"JzG{base + i}MDsn"', "Entry_No": base + i, "G_L_Account_No": no, "G_L_Account_Name": name,
                    "Posting_Date": d.isoformat(), "Document_Date": d.isoformat(), "Document_No": f"PI{d:%y%m%d}{i % 100:04d}",
                    "Document_Type": "Invoice", "Source_Code": "PURCHASES", "Amount": round(r.uniform(500, 90_000), 2),
                    "Dimension_Set_ID": r.randrange(200)})
    return out


def other_rows(entity, flt):
    import re as _re
    a, b, _after = parse_filter(flt)
    if entity in ("Chart_of_Accounts",):
        return [{"No": no, "Name": n, "Income_Balance": "Balance Sheet" if no.startswith("2") else "Income Statement",
                 "Account_Category": "Assets" if no.startswith("2") else "Expense", "Account_Subcategory_Descript": "",
                 "Account_Type": "Posting"} for no, n in ACCOUNTS]
    a, b = max(a or START, START), min(b or date.today(), date.today())
    out, d = [], a
    want = set(_re.findall(r"G_L_Account_No eq '([^']+)'", flt or ""))
    while d <= b:
        if entity in HEADS_PER_DAY:
            out.extend(head_rows(entity, d))
        elif entity == "G_LEntries":
            out.extend(x for x in gl_rows(d) if not want or x["G_L_Account_No"] in want)
        d += timedelta(days=1)
    return out


class BC(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _json(self, code, body):
        b = json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def do_POST(self):
        u = urlparse(self.path)
        n = int(self.headers.get("Content-Length") or 0)
        body = json.loads(self.rfile.read(n) or b"{}")
        if u.path == "/__fault":
            with LOCK:
                FAULT.clear(); FAULT.update(body); FAULT["seen"] = 0
            return self._json(200, {"ok": True})
        if u.path == "/__post":
            with LOCK:
                POSTED["today"] += int(body.get("n") or 0)
            return self._json(200, dict(POSTED))
        if u.path == "/internal/validate":          # identity: everyone is a Purchasing user of every company
            return self._json(200, {"user": {"username": "r05", "name": "R05 test", "role": "CFO", "email": "r05@rhg.al",
                                             "permissions": ["purchasing.view", "purchasing.export", "purchasing.spend.view",
                                                             "purchasing.s.suppliers.suppliers", "purchasing.s.suppliers.suploc",
                                                             "purchasing.s.suppliers.supco"],
                                             "scope": json.loads(body.get("token", "")[6:] or '{"companies": "*"}')
                                             if str(body.get("token", "")).startswith("scope:") else {"companies": "*"}}})
        return self._json(404, {})

    def do_GET(self):
        u = urlparse(self.path)
        if u.path == "/__stats":
            return self._json(200, STATS)
        if u.path == "/__reset":
            with LOCK:
                STATS.update({"requests": {}, "rows": {}, "pages": 0})
            return self._json(200, {"ok": True})
        q = {k: v[0] for k, v in parse_qs(u.query, keep_blank_values=True).items()}
        entity = unquote(u.path.rstrip("/").split("/")[-1])
        with LOCK:
            STATS["requests"][entity] = STATS["requests"].get(entity, 0) + 1
        if entity in ("ValueEntries", "VendorLedgerEntries"):
            if "$count" in q:
                return self._json(200, {"@odata.count": sum(1 for _ in rows_for(entity, q.get("$filter"), ARGS.per_day)), "value": []})
            # the skip token is the last Entry_No served: the next page starts after it (as BC's own tokens do)
            tok = int(q.get("$skiptoken") or -1)
            with LOCK:
                if FAULT and FAULT.get("entity", entity) == entity:
                    FAULT["seen"] += 1
                    k = FAULT["seen"]
                    fp = FAULT.get("fail_page")
                    if fp is not None and fp <= k < fp + int(FAULT.get("fail_times", 1)):
                        return self._json(500, {"error": {"message": "injected failure"}})
                    if FAULT.get("repeat_page") == k and "prev" in FAULT:
                        tok, nxt_override = FAULT["prev"], tok      # the page before, served again; then on as before
                    else:
                        nxt_override = None
                    FAULT["prev"] = tok
                else:
                    nxt_override = None
            a, b, after = parse_filter(q.get("$filter"))
            if tok >= 0:
                start = START + timedelta(days=tok // 10_000)
                a = max(a or START, start)
                after = max(after, tok)
            flt = " and ".join(x for x in (f"Posting_Date ge {a.isoformat()}" if a else "", f"Posting_Date le {b.isoformat()}" if b else "",
                                           f"Entry_No gt {after}") if x)
            page = []
            for x in rows_for(entity, flt, ARGS.per_day):
                page.append(x)
                if len(page) >= ARGS.page:
                    break
            body = {"value": page}
            if len(page) == ARGS.page or nxt_override is not None:
                qq = dict(q); qq["$skiptoken"] = str(nxt_override if nxt_override is not None else page[-1]["Entry_No"])
                body["@odata.nextLink"] = f"http://127.0.0.1:{ARGS.bc}{u.path}?" + "&".join(f"{k}={quote(v, safe='')}" for k, v in qq.items())
            with LOCK:
                STATS["pages"] += 1
                STATS["rows"][entity] = STATS["rows"].get(entity, 0) + len(page)
            return self._json(200, body)
        if entity in HEADS_PER_DAY or entity in ("G_LEntries", "Chart_of_Accounts"):
            if "$count" in q:
                return self._json(200, {"@odata.count": len(other_rows(entity, q.get("$filter"))), "value": []})
            rows = other_rows(entity, q.get("$filter"))
            at = int(q.get("$skiptoken") or 0)
            page = rows[at:at + ARGS.page]
            body = {"value": page}
            if at + ARGS.page < len(rows):
                qq = dict(q); qq["$skiptoken"] = str(at + ARGS.page)
                body["@odata.nextLink"] = f"http://127.0.0.1:{ARGS.bc}{u.path}?" + "&".join(f"{k}={quote(v, safe='')}" for k, v in qq.items())
            with LOCK:
                STATS["pages"] += 1
                STATS["rows"][entity] = STATS["rows"].get(entity, 0) + len(page)
            return self._json(200, body)
        if entity == "Companies" or u.path.endswith("/Company"):
            return self._json(200, {"value": [{"Name": "SALT"}, {"Name": "LIFT"}]})
        return self._json(200, {"value": []})            # every other entity: empty (published, nothing in it)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--bc", type=int, default=9100)
    ap.add_argument("--per-day", type=int, default=500)
    ap.add_argument("--page", type=int, default=5000)
    ARGS = ap.parse_args()
    srv = ThreadingHTTPServer(("127.0.0.1", ARGS.bc), BC)
    print(f"mock BC + identity on {ARGS.bc}, {ARGS.per_day} value entries a day, pages of {ARGS.page}", flush=True)
    srv.serve_forever()
