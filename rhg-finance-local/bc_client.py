"""Read-only Business Central access for the finance application.

The general ledger holds tens of thousands of entries a day, so nothing here
scans it. Period figures come from the Chart of Accounts flow fields, which BC
calculates server side when a date range (and optionally a dimension) is passed
as a filter. Ledger entries are read only where the volume is manageable:
open vendor and customer entries, bank entries of the period, and material
journal entries above the configured threshold.
"""
import re
import threading
import time
from datetime import date, timedelta
from urllib.parse import quote

import requests

import config
import localdb

ACCOUNT_FIELDS = ["No", "Name", "Income_Balance", "Account_Category", "Account_Subcategory_Descript",
                  "Account_Type", "Direct_Posting", "Net_Change", "Balance_at_Date", "Debit_Amount",
                  "Credit_Amount"]
VENDOR_FIELDS = ["Entry_No", "Vendor_No", "Vendor_Name", "Posting_Date", "Due_Date", "Document_Date",
                 "Document_Type", "Document_No", "Currency_Code", "Amount_LCY", "Remaining_Amt_LCY",
                 "Original_Amt_LCY", "Open", "Source_Code", "Dimension_Set_ID"]
CUSTOMER_FIELDS = ["Entry_No", "Customer_No", "Customer_Name", "Posting_Date", "Due_Date", "Document_Date",
                   "Document_Type", "Document_No", "Currency_Code", "Amount_LCY", "Remaining_Amt_LCY",
                   "Original_Amt_LCY", "Open", "Source_Code", "Dimension_Set_ID"]
BANK_FIELDS = ["Entry_No", "Bank_Account_No", "Bank_Account_Name", "Posting_Date", "Document_Type",
               "Document_No", "Currency_Code", "Amount", "Amount_LCY", "Remaining_Amount", "Open",
               "Source_Code"]
GL_FIELDS = ["Entry_No", "G_L_Account_No", "G_L_Account_Name", "Posting_Date", "Document_Date",
             "Document_Type", "Document_No", "Source_Code", "Reason_Code", "Amount", "Debit_Amount",
             "Credit_Amount", "Dimension_Set_ID", "Business_Unit_Code"]



def dimension_filter(dimension):
    """The department filter of the flow fields: "SALT,LIFT" (several chosen) becomes SALT|LIFT, which BC reads
    as one or the other. Only letters, digits, spaces and . _ - / are kept in a code."""
    codes = [re.sub(r"[^A-Za-z0-9 ._/-]", "", c).strip() for c in str(dimension or "").split(",")]
    return "|".join(dict.fromkeys(c for c in codes if c))

class BCError(Exception):
    pass


def _session(username=None, password=None, auth=None, verify=None):
    """A session for one Business Central server: the main one (config.BC_*) unless another's login is given."""
    username = config.BC_USERNAME if username is None else username
    password = config.BC_PASSWORD if password is None else password
    auth = config.BC_AUTH_MODE if auth is None else auth
    s = requests.Session()
    if auth == "ntlm":
        try:
            from requests_ntlm import HttpNtlmAuth
        except ImportError as exc:
            raise BCError("BC_AUTH_MODE=ntlm needs the requests_ntlm package.") from exc
        s.auth = HttpNtlmAuth(username, password)
    elif username:
        s.auth = (username, password)
    s.headers["Accept"] = "application/json"
    s.verify = config.BC_VERIFY_SSL if verify is None else verify
    return s


class BCClient:
    def __init__(self):
        self.session = _session()
        self._cache = {}
        self._lock = threading.Lock()
        # the other Business Central servers (config.BC_SERVERS): their session, companies and renamed services
        self.servers = [dict(s, session=_session(s["username"], s["password"], s["auth"], s["verify"]))
                        for s in getattr(config, "BC_SERVERS", [])]
        self._where = {}                 # company -> server (None = the main one), learnt from companies()
        self.server_errors = {}

    # ---- plumbing ----
    def _server(self, company):
        """The server a company is read from: None for the main one."""
        if company in self._where:
            return self._where[company]
        if self.servers and not self._where:
            try:
                self.companies()                 # learns which server holds which company
            except BCError:
                pass
            if company in self._where:
                return self._where[company]
        for s in self.servers:
            if company in s["companies"]:
                return s
        return None

    def _canon(self, company):
        """The company as Business Central spells it: its OData address is case-sensitive ("ZOI Greece" answers 404,
        "Zoi Greece" exists) and some callers (Unicorn's facts and tools) pass the name in capitals."""
        if not company or company in self._where:
            return company
        try:
            names = self.companies()
        except Exception:                                # noqa: BLE001  (the name as given; BC says if it is wrong)
            return company
        up = company.upper()
        return next((n for n in names if n and n.upper() == up), company)

    def _url(self, company, entity):
        company = self._canon(company)
        srv = self._server(company)
        if srv is None:
            return f"{config.BC_BASE_URL}/Company('{quote(company, safe='')}')/{entity}"
        return f"{srv['url']}/Company('{quote(company, safe='')}')/{srv['entities'].get(entity, entity)}"

    def _session_for(self, url):
        for s in self.servers:
            if str(url).startswith(s["url"] + "/"):
                return s["session"], s["url"]
        return self.session, config.BC_BASE_URL

    MISSING_FIELD = re.compile(r"Could not find a property named '([^']+)'")

    def _get_all(self, url, params=None, limit=None, _dropped=None, on_page=None, page_size=None, progress=None):
        """Reads every page. If a company publishes a page without one of the selected
        columns, BC answers 400 naming that column; the field is dropped and the call is
        retried, so one missing column never takes the whole screen down.

        page_size asks BC for smaller pages (Prefer: odata.maxpagesize): a page of entries with
        calculated fields (cost amounts) is summed row by row on the server, and 20,000 of them can
        outlast the timeout when BC is busy. A page that times out or loses the connection is asked
        again twice (a read changes nothing). progress(rows so far) is called after each page."""
        rows, next_url, next_params, got = [], url, params, 0
        headers = {"Prefer": f"odata.maxpagesize={int(page_size)}"} if page_size else None
        session, base = self._session_for(url)
        while next_url:
            for attempt in range(3):
                try:
                    resp = session.get(next_url, params=next_params, timeout=config.BC_TIMEOUT, headers=headers)
                    break
                except (requests.Timeout, requests.ConnectionError) as exc:
                    if attempt == 2:
                        raise BCError(f"Could not reach Business Central at {base} (tried 3 times): "
                                      f"{exc}") from exc
                    print(f"Business Central did not answer ({str(exc)[:120]}); asking again.")
                    time.sleep(10 * (attempt + 1))
                except requests.RequestException as exc:
                    raise BCError(f"Could not reach Business Central at {base}: {exc}") from exc
            if resp.status_code == 401:
                raise BCError(f"Business Central rejected the login (HTTP 401) at {base}. Check the credentials in .env.")
            if resp.status_code == 400 and params and params.get("$select"):
                missing = self.MISSING_FIELD.search(resp.text or "")
                if missing:
                    field = missing.group(1)
                    kept = [f for f in params["$select"].split(",") if f != field]
                    if kept and len(kept) < len(params["$select"].split(",")):
                        retry = dict(params, **{"$select": ",".join(kept)})
                        dropped = (_dropped or []) + [field]
                        print(f"Business Central does not publish '{field}' on this page; continuing without it.")
                        return self._get_all(url, retry, limit, dropped, on_page, page_size, progress)
            if resp.status_code >= 400:
                raise BCError(f"Business Central returned HTTP {resp.status_code}: {resp.text[:300]}")
            data = resp.json()
            got += len(data.get("value", []))
            if on_page is not None:
                on_page(data.get("value", []))      # handed on and not kept: long ledgers
            else:
                rows.extend(data.get("value", []))
            if progress:
                progress(got)
            if limit and len(rows) >= limit:
                return rows[:limit]
            next_url, next_params = data.get("@odata.nextLink"), None
        return rows

    def _cached_immutable(self, kind, company, date_from, date_to, producer):
        """For entries that cannot change once posted: memory, then the local file, then BC.

        Backdated postings do arrive, so a period already held is still topped up with
        anything newer than the highest entry number it holds.
        """
        key = (kind, company, date_from, date_to)
        with self._lock:
            hit = self._cache.get(key)
            if hit and time.time() - hit[0] < 300:
                return hit[1]
        stored = localdb.rows(kind, company, date_from, date_to)
        marker = localdb.period_loaded(kind, company, date_from, date_to)
        if stored and marker:
            highest = max((r.get("Entry_No") or 0 for r in stored), default=0)
            failed = False
            try:
                newer = [r for r in producer(highest) if (r.get("Entry_No") or 0) > highest]
            except BCError:
                newer, failed = [], True
            if newer:
                localdb.store(kind, company, newer)
                stored.extend(newer)
            if failed:
                # the entries held are served, but the period is not marked as read now and is asked again within a
                # minute; it was marked read, so a failed top-up looked like a complete one (audit R06, 17 Dec 2026)
                with self._lock:
                    self._cache[key] = (time.time() - 240, stored)
                return stored
            localdb.mark_period(kind, company, date_from, date_to, len(stored))
            rows = stored
        else:
            rows = producer(None)
            localdb.store(kind, company, rows)
            localdb.mark_period(kind, company, date_from, date_to, len(rows))
        with self._lock:
            self._cache[key] = (time.time(), rows)
        return rows

    def _cached(self, key, max_age, producer):
        with self._lock:
            hit = self._cache.get(key)
            if hit and time.time() - hit[0] < max_age:
                return hit[1]
        value = producer()
        with self._lock:
            self._cache[key] = (time.time(), value)
            # a month of ledger entries is tens of megabytes in memory, so the ceiling is
            # low on purpose; the immutable reads are also on disk and cheap to redo
            if len(self._cache) > 24:
                for k, _ in sorted(self._cache.items(), key=lambda kv: kv[1][0])[:8]:
                    self._cache.pop(k, None)
        return value

    # ---- master data ----
    def companies(self):
        """The companies of the main server, then those of the other servers (config.BC_SERVERS). A server that
        cannot be read leaves its companies out and says why (server_errors); the main one still raises."""
        def go():
            names = [r.get("Name") for r in self._get_all(f"{config.BC_BASE_URL}/Company")]
            where = {n: None for n in names}
            for s in self.servers:
                try:
                    theirs = [r.get("Name") for r in self._get_all(f"{s['url']}/Company")]
                    self.server_errors.pop(s["name"], None)
                except BCError as exc:
                    theirs = []
                    self.server_errors[s["name"]] = str(exc)[:300]
                    print(f"Business Central server {s['name']}: {str(exc)[:200]}")
                for n in theirs:
                    if n and n not in where and (not s["companies"] or n in s["companies"]):
                        where[n] = s
                        names.append(n)
            self._where.update(where)
            return names
        return self._cached(("companies",), 3600, go)

    def exchange_rates(self, company, max_age=3600):
        """Currency Exchange Rates of a company (page 483), every row as published; fx.py reads the columns."""
        return self._cached(("fx", company), max_age, lambda: self._get_all(self._url(company, config.E_FX)))

    def dimension_values(self, company, code="DEPARTMENT"):
        def go():
            rows = self._get_all(self._url(company, config.E_DIMSET),
                                 {"$select": "Dimension_Code,Dimension_Value_Code,Dimension_Value_Name"})
            seen = {}
            for r in rows:
                if (r.get("Dimension_Code") or "").upper() == code.upper() and r.get("Dimension_Value_Code"):
                    seen[r["Dimension_Value_Code"]] = r.get("Dimension_Value_Name") or r["Dimension_Value_Code"]
            return sorted(seen.items())
        return self._cached(("dims", company, code), 3600, go)

    # ---- period figures, calculated by BC ----
    def accounts(self, company, date_from, date_to, dimension=None, max_age=300):
        """Chart of accounts with Net_Change and Balance_at_Date for the period.
        BC evaluates the flow fields; nothing is aggregated here."""
        def go():
            flt = f"Date_Filter eq '{date_from}..{date_to}'"
            if dimension:
                flt += f" and Global_Dimension_1_Filter eq '{dimension_filter(dimension)}'"
            return self._get_all(self._url(company, config.E_ACCOUNTS),
                                 {"$filter": flt, "$select": ",".join(ACCOUNT_FIELDS)})
        return self._cached(("acc", company, date_from, date_to, dimension or ""), max_age, go)

    def budget(self, company, date_from, date_to, budget_name="", max_age=900):
        def go():
            flt = f"Date ge {date_from} and Date le {date_to}"
            if budget_name:
                flt += f" and Budget_Name eq '{budget_name}'"
            return self._get_all(self._url(company, config.E_BUDGET),
                                 {"$filter": flt, "$select": "Entry_No,Budget_Name,G_L_Account_No,Date,Amount"})
        return self._cached(("bud", company, date_from, date_to, budget_name), max_age, go)

    # ---- executive dashboard: the caller keeps its own cache on disk ----
    def net_change(self, company, date_from, date_to, dimension=None, first="6", last="8"):
        """Net change of the income-statement posting accounts for a period, one
        department or the whole company. Only Net_Change is selected: every flow field
        asked for is another calculation BC runs over the ledger."""
        flt = (f"Date_Filter eq '{date_from}..{date_to}' and No ge '{first}' and No lt '{last}'"
               f" and Account_Type eq 'Posting'")
        if dimension:
            flt += f" and Global_Dimension_1_Filter eq '{dimension}'"
        return self._get_all(self._url(company, config.E_ACCOUNTS),
                             {"$filter": flt, "$select": "No,Name,Account_Category,Net_Change"})

    def budget_entries(self, company, date_from, date_to, budget_name):
        flt = f"Date ge {date_from} and Date le {date_to} and Budget_Name eq '{budget_name}'"
        return self._get_all(self._url(company, config.E_BUDGET),
                             {"$filter": flt, "$select": "G_L_Account_No,Date,Amount,Dimension_Set_ID"})

    def dimension_sets(self, company, code="DEPARTMENT"):
        """{dimension set id: value code} for one dimension."""
        rows = self._get_all(self._url(company, config.E_DIMSET),
                             {"$filter": f"Dimension_Code eq '{code}'",
                              "$select": "Dimension_Set_ID,Dimension_Value_Code"})
        return {int(r["Dimension_Set_ID"]): r.get("Dimension_Value_Code") or "" for r in rows
                if r.get("Dimension_Set_ID") is not None}

    # ---- ledgers ----
    def open_vendor_entries(self, company, max_age=300):
        return self._cached(("ap", company), max_age, lambda: self._get_all(
            self._url(company, config.E_VENDOR),
            {"$filter": "Open eq true", "$select": ",".join(VENDOR_FIELDS)}, page_size=5000))

    def open_customer_entries(self, company, max_age=300):
        return self._cached(("ar", company), max_age, lambda: self._get_all(
            self._url(company, config.E_CUSTOMER),
            {"$filter": "Open eq true", "$select": ",".join(CUSTOMER_FIELDS)}))

    def vendor_entries(self, company, date_from, date_to, max_age=300):
        return self._cached(("apmov", company, date_from, date_to), max_age, lambda: self._get_all(
            self._url(company, config.E_VENDOR),
            {"$filter": f"Posting_Date ge {date_from} and Posting_Date le {date_to}",
             "$select": ",".join(VENDOR_FIELDS)}))

    def customer_entries(self, company, date_from, date_to, max_age=300):
        return self._cached(("armov", company, date_from, date_to), max_age, lambda: self._get_all(
            self._url(company, config.E_CUSTOMER),
            {"$filter": f"Posting_Date ge {date_from} and Posting_Date le {date_to}",
             "$select": ",".join(CUSTOMER_FIELDS)}))

    def bank_entries(self, company, date_from, date_to, max_age=300):
        """Bank movements. Posted entries never change, so they are kept in the local file
        and only newer entry numbers are fetched."""
        def go(after):
            flt = f"Posting_Date ge {date_from} and Posting_Date le {date_to}"
            if after:
                flt += f" and Entry_No gt {after}"
            return self._get_all(self._url(company, config.E_BANK),
                                 {"$filter": flt, "$select": ",".join(BANK_FIELDS)})
        return self._cached_immutable("bank", company, date_from, date_to, go)

    def bank_entries_dim(self, company, date_from, date_to):
        """Bank and cash-box movements with their dimension set and debit/credit, for Cash & bank →
        Location intelligence (the restaurant's receipts are posted on its department)."""
        fields = BANK_FIELDS + ["Dimension_Set_ID", "Debit_Amount_LCY", "Credit_Amount_LCY"]

        def go(after):
            flt = f"Posting_Date ge {date_from} and Posting_Date le {date_to}"
            if after:
                flt += f" and Entry_No gt {after}"
            return self._get_all(self._url(company, config.E_BANK), {"$filter": flt, "$select": ",".join(fields)})
        return self._cached_immutable("bankdim", company, date_from, date_to, go)

    def material_gl_entries(self, company, date_from, date_to, threshold, limit=400, max_age=300):
        """Only entries at or above the materiality threshold: the ledger itself is far too
        large to read in full (tens of thousands of entries a day)."""
        def go():
            flt = (f"Posting_Date ge {date_from} and Posting_Date le {date_to} "
                   f"and (Amount ge {threshold} or Amount le -{threshold})")
            return self._get_all(self._url(company, config.E_GL),
                                 {"$filter": flt, "$select": ",".join(GL_FIELDS), "$top": str(limit)},
                                 limit=limit)
        return self._cached(("gl", company, date_from, date_to, threshold), max_age, go)

    def last_gl_entry_no(self, company):
        """The number of the last G/L entry. G_LEntries is a query and takes no $orderby, but a filter on the entry
        number is quick (it is the key): the first entry at or above n tells whether any exists there, so the
        last one is found by doubling and halving (about 50 reads of one row)."""
        url = self._url(company, config.E_GL)

        def at_or_above(n):
            rows = self._get_all(url, {"$filter": f"Entry_No ge {n}", "$select": "Entry_No", "$top": "1"}, limit=1)
            return int(rows[0]["Entry_No"]) if rows else None
        first = at_or_above(1)
        if first is None:
            return 0
        lo, hi = first, max(first * 2, 1024)
        while at_or_above(hi) is not None:
            lo, hi = hi, hi * 2
        while hi - lo > 1:
            mid = (lo + hi) // 2
            got = at_or_above(mid)
            if got is None:
                hi = mid
            else:
                lo = got
                if got >= hi:
                    break
        return lo

    def gl_after(self, company, entry_no, account, date_to, limit=300):
        """The entries of one account numbered above entry_no with a posting date up to date_to: postings made
        after a month was frozen that change it."""
        flt = (f"Entry_No gt {int(entry_no)} and G_L_Account_No eq '{account}' and Posting_Date le {date_to}")
        return self._get_all(self._url(company, config.E_GL),
                             {"$filter": flt, "$select": ",".join(GL_FIELDS), "$top": str(limit)}, limit=limit)

    def gl_for_account(self, company, account, date_from, date_to, limit=300):
        flt = (f"G_L_Account_No eq '{account}' and Posting_Date ge {date_from} "
               f"and Posting_Date le {date_to}")
        return self._get_all(self._url(company, config.E_GL),
                             {"$filter": flt, "$select": ",".join(GL_FIELDS), "$top": str(limit)},
                             limit=limit)

    FA_FIELDS = ["Entry_No", "FA_No", "FA_Description", "FA_Class_Code", "FA_Subclass_Code",
                 "FA_Posting_Type", "FA_Posting_Date", "FA_Location_Code", "Location_Code",
                 "Depreciation_Book_Code", "Posting_Date", "Document_No", "Document_Type",
                 "Source_Code", "Amount_LCY"]

    def item_ledger(self, company, date_from, date_to):
        """Posted stock movements of a period. Entries never change once posted, so they
        are kept in the local file and only newer entry numbers are fetched."""
        def go(after=None):
            flt = f"Posting_Date ge {date_from} and Posting_Date le {date_to}"
            if after:
                flt += f" and Entry_No gt {after}"
            return self._get_all(self._url(company, config.E_ILE),
                                 {"$filter": flt,
                                  "$select": "Entry_No,Entry_Type,Item_No,Location_Code,Posting_Date,"
                                             "Quantity,Cost_Amount_Actual,Item_Category_Code,"
                                             "Unit_of_Measure_Code"})
        return self._cached_immutable("ile", company, date_from, date_to, go)

    ILE_SELECT = ("Entry_No,Entry_Type,Item_No,Location_Code,Posting_Date,Quantity,"
                  "Cost_Amount_Actual,Item_Category_Code,Unit_of_Measure_Code")

    def hold_item_ledger(self, company, date_from, date_to, location=None, top_up_after=600):
        """Makes sure the local file holds every stock movement of the window, and returns
        the store kind to read them from. Nothing is kept in memory.

        The ledger is read by calendar month, so a past month is read from BC once and
        then only topped up with newer entry numbers (backdated postings), and a window
        that moves by one day each day no longer reads the whole 90 days again. Each page
        goes straight to the file, so even a month of several hundred thousand entries
        never sits in memory as a whole. A location narrows the read in BC itself."""
        kind = f"ile@{location}" if location else "ile"
        cursor = date.fromisoformat(date_from).replace(day=1)
        end = date.fromisoformat(date_to)
        while cursor <= end:
            nxt = (cursor.replace(day=28) + timedelta(days=4)).replace(day=1)
            m_from, m_to = cursor.isoformat(), (nxt - timedelta(days=1)).isoformat()
            flt = f"Posting_Date ge {m_from} and Posting_Date le {m_to}"
            if location:
                flt += f" and Location_Code eq '{location.replace(chr(39), chr(39) * 2)}'"
            marker = localdb.period_loaded(kind, company, m_from, m_to)
            # a month long closed only gains the odd backdated posting: check it now and then
            wait = top_up_after if nxt > date.today() - timedelta(days=35) else max(top_up_after, 6 * 3600)
            if marker and time.time() - marker["loaded_at"] < wait:
                cursor = nxt
                continue
            if marker:
                highest = localdb.max_entry(kind, company, m_from, m_to) or 0
                flt += f" and Entry_No gt {highest}"
            added = [0]

            def keep(page, k=kind, c=company):
                added[0] += localdb.store(k, c, page)
            self._get_all(self._url(company, config.E_ILE), {"$filter": flt, "$select": self.ILE_SELECT},
                          on_page=keep)
            localdb.mark_period(kind, company, m_from, m_to,
                                (marker["rows"] if marker else 0) + added[0])
            cursor = nxt
        return kind

    def fa_entries(self, company, date_from, date_to, max_age=900):
        """Fixed-asset movements of the period only: the FA ledger holds hundreds of
        thousands of entries across the years."""
        def go(after=None):
            flt = f"Posting_Date ge {date_from} and Posting_Date le {date_to}"
            if after:
                flt += f" and Entry_No gt {after}"
            return self._get_all(self._url(company, config.E_FA),
                                 {"$filter": flt, "$select": ",".join(self.FA_FIELDS)})
        return self._cached_immutable("fa", company, date_from, date_to, go)

    def open_item_entries(self, company, max_age=1800, progress=None):
        """Item ledger entries still holding stock (Open, Remaining Quantity above zero): what is on hand,
        entry by entry, with the receipt or transfer that brought it in. Read 2,000 at a time: each entry's
        cost is calculated by BC from its value entries."""
        def go():
            return self._get_all(self._url(company, config.E_ILE), page_size=2000, progress=progress, params=
                                 {"$filter": "Open eq true and Remaining_Quantity gt 0",
                                  "$select": "Entry_No,Entry_Type,Item_No,Item_Description,Item_Category_Code,"
                                             "Location_Code,Posting_Date,Document_No,Document_Type,Quantity,"
                                             "Remaining_Quantity,Cost_Amount_Actual,Cost_Amount_Expected,"
                                             "Unit_of_Measure_Code"})
        return self._cached(("openile", company), max_age, go)

    def hold_purchase_invoice_values(self, company, date_from, date_to, top_up_after=900, progress=None):
        """Makes sure the local file holds the value entries of purchase invoices of the window (the item
        ledger entry each invoice line valued), month by month as hold_item_ledger does; returns the store
        kind to read them from with localdb.iter_rows. Nothing is kept in memory."""
        kind = "pve"
        self.pve_errors = []
        cursor = date.fromisoformat(date_from).replace(day=1)
        end = date.fromisoformat(date_to)
        while cursor <= end:
            nxt = (cursor.replace(day=28) + timedelta(days=4)).replace(day=1)
            m_from, m_to = cursor.isoformat(), (nxt - timedelta(days=1)).isoformat()
            flt = (f"Item_Ledger_Entry_Type eq 'Purchase' and Document_Type eq 'Purchase Invoice' "
                   f"and Posting_Date ge {m_from} and Posting_Date le {m_to}")
            marker = localdb.period_loaded(kind, company, m_from, m_to)
            wait = top_up_after if nxt > date.today() - timedelta(days=35) else 24 * 3600
            if marker and time.time() - marker["loaded_at"] < wait:
                cursor = nxt
                continue
            if marker:
                flt += f" and Entry_No gt {localdb.max_entry(kind, company, m_from, m_to) or 0}"
            elif progress:
                progress(cursor.strftime("%B %Y"))
            added = [0]

            def keep(page, k=kind, c=company):
                added[0] += localdb.store(k, c, page)
            try:
                self._get_all(self._url(company, config.E_VALUE),
                              {"$filter": flt, "$select": "Entry_No,Item_Ledger_Entry_No,Item_No,Document_No,"
                                                          "Posting_Date,Cost_Amount_Actual,Invoiced_Quantity"},
                              on_page=keep, page_size=5000)
            except BCError as exc:
                # a month that cannot be read now: what is held is used, and it is not marked as read, so the
                # next read asks again (from the highest entry held when part of it arrived)
                self.pve_errors.append(f"{cursor:%B %Y}: {str(exc)[:160]}")
                cursor = nxt
                continue
            localdb.mark_period(kind, company, m_from, m_to, (marker["rows"] if marker else 0) + added[0])
            cursor = nxt
        return kind

    def purchase_invoice_headers(self, company, date_from, date_to):
        """Posted purchase invoices (number, supplier, dates) of a period; not kept here (the caller keeps
        them), so the small ledger cache is not pushed out."""
        return self._get_all(self._url(company, config.E_PINV),
                             {"$filter": f"Posting_Date ge {date_from} and Posting_Date le {date_to}",
                              "$select": "No,Buy_from_Vendor_No,Buy_from_Vendor_Name,Posting_Date,Due_Date"},
                             page_size=5000)

    ITEM_FIELDS = ["No", "Description", "InventorybyDate", "InventoryField", "Unit_Cost", "Last_Direct_Cost",
                   "Item_Category_Code", "Base_Unit_of_Measure", "Costing_Method", "Blocked", "Vendor_No",
                   "Inventory_Posting_Group"]

    def item_snapshot(self, company, as_of, location=None, max_age=900):
        """Stock on hand per item at a date, calculated by BC through the item card's
        Inventory flow field. 15,000 item cards, instead of 290,000 ledger entries a month."""
        def go():
            flt = f"Date_Filter eq '..{as_of}'"
            if location:
                flt += f" and Location_Filter eq '{location}'"
            return self._get_all(self._url(company, config.E_ITEMS),
                                 {"$filter": flt, "$select": ",".join(self.ITEM_FIELDS)})
        return self._cached(("items", company, as_of, location or ""), max_age, go)

    def locations(self, company, max_age=3600):
        """Location codes. The published page carries the code only, so nothing else is
        selected: asking for a field that does not exist fails the whole request."""
        def go():
            rows = self._get_all(self._url(company, config.E_LOCATIONS), {"$select": "Code"})
            return sorted(str(r.get("Code")).strip() for r in rows if r.get("Code"))
        return self._cached(("locs", company), max_age, go)

    def stock_by_location(self, company, location, as_of, max_age=900):
        """{item: quantity} on hand at one location on one date, non-zero items only.

        BC evaluates the InventorybyDate flow field for the filter, so asking only for
        the items where it is not zero brings back about a thousand rows per location
        instead of every one of the 15,000 item cards. Only the quantity is kept; the
        cost comes from the one item-card read shared by every location."""
        def go():
            flt = (f"Date_Filter eq '..{as_of}' and Location_Filter eq '{location}' "
                   f"and InventorybyDate ne 0")
            rows = self._get_all(self._url(company, config.E_ITEMS),
                                 {"$filter": flt, "$select": "No,InventorybyDate"})
            return {str(r.get("No")): float(r.get("InventorybyDate") or 0) for r in rows}
        return self._cached(("locqty", company, location, as_of), max_age, go)

    def financial_report_kpis(self, company, max_age=900):
        """pbfinance: account-schedule KPIs. Its own date filter is ignored by the service,
        so the whole (small) table is read and filtered here."""
        return self._cached(("finrep", company), max_age, lambda: self._get_all(
            self._url(company, config.E_FINREPORT)))
