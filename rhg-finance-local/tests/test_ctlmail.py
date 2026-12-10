"""The daily control emails: cash & bank checks, fiscalization Simphony ↔ Billy (ctlmail.py)."""
import io
from datetime import date

import ctlmail
import store


class FakeBank:
    def get(self, client, company, wait=False):
        return {}


class FakeClient:
    def companies(self):
        return ["SALT", "RHG"]


CASH = {"total": 7757249.86, "accounts": [
    {"account": "513400", "name": "ARKA ALL", "balance": 8140143.86, "movement": 1000, "direct": 0.0,
     "banks": [{"no": "A001", "name": "ARKA QENDRORE ALL", "currency": "", "balance": 8038229.87, "balance_own": 8038229.87, "movement": 1000},
               {"no": "A005", "name": "Arka Green Coast ALL", "currency": "", "balance": 101913.99, "balance_own": 101913.99, "movement": 0}]},
    {"account": "53102", "name": "Arka SALT Tirana", "balance": -382894, "movement": -382894, "direct": 0.0,
     "banks": [{"no": "ARKA-SALT", "name": "Arka shitjesh SALT Tirana", "currency": "", "balance": -382894, "balance_own": -382894, "movement": -382894}]}],
    "checks": [{"code": "cash-negative-ARKA-SALT", "severity": "critical", "account": "53102", "rule": "Cash box below zero",
                "title": "ARKA-SALT Arka shitjesh SALT Tirana is -382,894.00 local currency", "detail": "d", "impact": 382894, "next_action": "n"},
               {"code": "cash-shared-513400", "severity": "warning", "account": "513400", "rule": "One G/L account holds several bank accounts",
                "title": "513400 ARKA ALL holds 2 bank accounts", "detail": "d", "impact": 101913.99, "next_action": "n"}],
    "by_bank": {"ready": True}}


def test_cash_email_marks_what_is_new_and_attaches_the_excel(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "DATA_DIR", tmp_path)
    m = ctlmail.CashMail(FakeClient(), lambda co: {"cash": CASH, "meta": {"currency": "ALL", "checked_at": "2026-12-11T07:45:00",
                                                                          "current": ["2026-12-01", "2026-12-11"]}}, FakeBank())
    assert m.all_companies() == ["SALT", "RHG"]
    d = m.build("SALT")
    p = m.view(d, "SALT")
    assert p["first"] and "1 critical, 1 warning" in m.subject(p)
    body, text = m.render(p)
    assert "A005 Arka Green Coast ALL" in body and "NEW</span>" not in body          # the first email: nothing is new
    m.sent("SALT", dict(p, checks=p["checks"][1:]))                                  # the last email had only the shared one
    p2 = m.view(d, "SALT")
    assert not p2["first"] and [k["new"] for k in p2["checks"]] == [True, False] and "(1 new)" in m.subject(p2)
    name, kind, data = m.attachment(d, p2)
    from openpyxl import load_workbook
    wb = load_workbook(io.BytesIO(data), read_only=True)
    assert wb.sheetnames[:2] == ["Checks", "Accounts and bank accounts"]
    assert sum(1 for _ in wb["Accounts and bank accounts"].iter_rows()) >= 4


def test_cash_email_skips_a_company_without_cash_accounts(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "DATA_DIR", tmp_path)
    m = ctlmail.CashMail(FakeClient(), lambda co: {"cash": {"accounts": []}, "meta": {}}, FakeBank())
    assert m.view(m.build("X"), "X") is None


def test_schedule_once_a_day_in_its_window(tmp_path, monkeypatch):
    from datetime import datetime
    monkeypatch.setattr(store, "DATA_DIR", tmp_path)
    monkeypatch.setattr(store, "get_settings", lambda: {"cash_report": {"enabled": True, "time": "07:45", "days": "weekdays"}})
    m = ctlmail.CashMail(FakeClient(), None, FakeBank())
    assert m.due(datetime(2026, 12, 11, 7, 44)) is None                 # Friday, before the time
    assert m.due(datetime(2026, 12, 11, 7, 50)) == "2026-12-11"
    assert m.due(datetime(2026, 12, 12, 8, 0)) is None                  # Saturday: weekdays only
    assert m.next_run(datetime(2026, 12, 11, 15, 0)) == "2026-12-14T07:45"


class FakeBilly:
    LONG_OPEN = 4
    FSTATUS = {"late": "FISKALIZUAR ME VONESË", "no_fic": "PA FIC"}

    def __init__(self):
        self.rows = {"checks": [
            {"ref": "SALT_TR", "day": "2026-12-10", "num": 5463, "clsd": "2026-12-10T16:07:00", "opn": "2026-12-09T21:35:00",
             "open_h": 18.5, "total": 32464, "emp": 7, "status": "ok"},
            {"ref": "SALT_TR", "day": "2026-12-10", "num": 5470, "clsd": "2026-12-10T22:00:00", "opn": "2026-12-10T20:00:00",
             "open_h": 2, "total": 8050, "emp": 7, "status": "missing", "why": "no invoice of its total"},
            {"ref": "LIFT", "day": "2026-12-10", "num": 11, "clsd": "2026-12-10T21:00:00", "opn": "2026-12-10T20:00:00",
             "open_h": 1, "total": 900, "emp": 3, "status": "missing", "why": ""}],
            "book": [{"ref": "SALT_TR", "num": "161887/2026/ze224sq836", "issue": "2026-12-10T13:22:10", "fisc": "2026-12-10T15:00:00",
                      "fisc_delay": 98, "total": 11430, "fstatus": "late", "bday": "2026-12-10", "chk_num": 5401},
                     {"ref": "SALT_TR", "num": "x", "issue": "2026-12-09T10:00:00", "fstatus": "ok", "bday": "2026-12-09"}]}

    def companies(self):
        return ["SALT"]

    def iter_rows(self, r, kind, keep=None, st=""):
        for x in self.rows[kind]:
            if keep is not None and x["ref"] not in keep:
                continue
            if kind == "checks" and st not in ("all",) and x["status"] != (st or "missing"):
                continue
            yield dict(x)

    def employee_of(self, ref, num):
        return ("Ana", "P1")

    def render_xlsx(self, r, keep=None):
        return b"xlsx"


R = {"gen": "g", "refs": ["SALT_TR", "LIFT"], "range": {"from": "2026-12-04", "to": "2026-12-10"}, "checked_at": "2026-12-11T07:40:00",
     "settings": {"fisc_late": 30}, "errors": [],
     "locations": [{"ref": "SALT_TR", "name": "SALT Tirana", "cells": {"2026-12-10": {"checks": 300, "sim": 900000, "fisc": 850000,
                                                                                         "missing": 1, "missing_value": 8050}}},
                   {"ref": "LIFT", "name": "LIFT", "cells": {"2026-12-10": {"checks": 90, "sim": 300000, "fisc": 299100, "missing": 1,
                                                                             "missing_value": 900}}}]}


def test_billy_email_company_and_restaurant():
    m = ctlmail.BillyMail(FakeBilly(), None)
    p = m.view(R, "SALT")
    assert [x["missing"] for x in p["by_loc"]] == [1, 1] and p["by_loc"][0]["late"] == 1 and p["by_loc"][0]["long"] == 1
    assert m.subject(p).endswith("2 checks not fiscalized, 1 invoice late or without FIC, 1 open > 4 h")
    body, text = m.render(p)
    assert "5463" in body and "161887/2026/ze224sq836" in body and "Ana" in body
    one = m.view(R, "SALT", location="lift")                       # a restaurant's own email: that restaurant only
    assert one["label"] == "SALT · LIFT" and [x["ref"] for x in one["by_loc"]] == ["LIFT"] and not one["bad"]
    assert m.view(R, "SALT", location="NOPE") is None
    assert m.attachment(R, one)[0] == "RHG_SALT_LIFT_simphony_billy_2026-12-10.xlsx"


def test_billy_email_reads_only_a_closed_day():
    from datetime import datetime
    import pytest

    class Br(FakeBilly):
        DAY_START = 5
        asked = []

        def held(self, company):
            return dict(R, checked_at="2026-12-11T00:28:36")         # read before 10 Dec closed

        def request(self, company, latest_fn, refresh=False):
            self.asked.append(refresh)
            return {"reading": False}
    m = ctlmail.BillyMail(Br(), None)
    m.WAIT = 0
    with pytest.raises(RuntimeError, match="still open until 05:00"):
        m.build("SALT", now=datetime(2026, 12, 11, 0, 30))
    m.build("SALT", now=datetime(2026, 12, 11, 8, 30))                # a read made before 05:00 is read again
    assert Br.asked == [True]
    p = m.view(dict(R, locations=[dict(R["locations"][0], cells={"2026-12-10": dict(R["locations"][0]["cells"]["2026-12-10"], pending=6)})]), "SALT")
    assert any("Still open in Simphony" in x for x in p["errors"])
