"""Email recipients: people by name on a report, besides its roles (Geri, 13 Dec 2026)."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import recipients
import store


@pytest.fixture(autouse=True)
def fresh(tmp_path, monkeypatch):
    monkeypatch.setattr(recipients, "FILE", tmp_path / "recipients.json")
    monkeypatch.setattr(store, "audit", lambda *a, **k: None)
    yield


def test_people_by_name_go_to_every_company_email_not_the_locations():
    recipients.save({"people": {"SALT": {"accounting": "a@rhg.al"}, "TBM": {"accounting": "t@rhg.al"}},
                     "locations": {"SALT": {"OPA1": {"unit_manager": "u@rhg.al"}}},
                     "routing": {"billy_daily": {"to": ["accounting"], "cc": ["unit_manager"],
                                                 "extra": {"to": ["LPlaku@rhg.al"], "cc": ["lplaku@rhg.al", "c@rhg.al"]}}}}, "geri")
    d = recipients.load()
    assert d["routing"]["billy_daily"]["extra"] == {"to": ["lplaku@rhg.al"], "cc": ["c@rhg.al"]}
    assert d["routing"]["cash_daily"]["extra"] == {"to": [], "cc": []}
    r = recipients.resolve("billy_daily", ["TBM"], ["card@rhg.al"])
    assert r == {"to": ["t@rhg.al", "lplaku@rhg.al"], "cc": ["c@rhg.al"], "source": "company"}
    assert recipients.location_targets("billy_daily", "SALT") == [("OPA1", ["u@rhg.al"], [])]
    assert recipients.public()["routing"]["billy_daily"]["extra"]["to"] == ["lplaku@rhg.al"]


def test_a_company_with_nobody_in_the_roles_still_gets_the_people_by_name():
    recipients.save({"routing": {"cash_daily": {"to": ["accounting"], "cc": [], "extra": {"to": [], "cc": ["cfo@rhg.al"]}}}}, "geri")
    r = recipients.resolve("cash_daily", ["ZOI"], ["card@rhg.al"])
    assert r["to"] == ["card@rhg.al"] and r["cc"] == ["cfo@rhg.al"]


def test_a_wrong_address_by_name_is_refused():
    with pytest.raises(ValueError):
        recipients.save({"routing": {"cash_daily": {"to": [], "cc": [], "extra": {"to": ["not an email"]}}}}, "geri")


ADMIN = {"Sales analyst": [{"email": "lplaku@rhg.al", "scope": {"companies": "*", "locations": {}}},
                           {"email": "opa@rhg.al", "scope": {"companies": ["SALT"], "locations": {"SALT": ["OPA1", "OPA3"]}}}],
         "AP & AR accountant": [{"email": "tbm@rhg.al", "scope": {"companies": ["TBM"], "locations": {}}}]}


def test_roles_of_administration_go_to_their_accounts_by_access(monkeypatch):
    monkeypatch.setattr(recipients, "administration", lambda: {"roles": [{"name": n, "department": ""} for n in ADMIN], "people": ADMIN})
    recipients.save({"routing": {"billy_daily": {"to": [], "cc": [], "admin": {"to": ["Sales analyst"], "cc": ["AP & AR accountant"]}}}}, "geri")
    assert recipients.load()["routing"]["billy_daily"]["admin"] == {"to": ["Sales analyst"], "cc": ["AP & AR accountant"]}
    salt = recipients.resolve("billy_daily", ["SALT"], ["card@rhg.al"])
    assert salt["to"] == ["lplaku@rhg.al"] and salt["cc"] == []            # opa@ holds only two restaurants of SALT
    tbm = recipients.resolve("billy_daily", ["TBM"])
    assert tbm["to"] == ["lplaku@rhg.al"] and tbm["cc"] == ["tbm@rhg.al"]
    assert recipients.location_targets("billy_daily", "SALT") == [("OPA1", ["opa@rhg.al"], []), ("OPA3", ["opa@rhg.al"], [])]
    assert {r["name"] for r in recipients.public()["admin_roles"]} == set(ADMIN)


def test_people_set_for_one_company_or_one_restaurant(monkeypatch):
    monkeypatch.setattr(recipients, "administration", lambda: {"roles": [], "people": {}, "names": {}})
    recipients.save({"people": {"SALT": {"purchasing_coordinator": "pc@rhg.al"}, "TBM": {"purchasing_coordinator": "tc@rhg.al"}},
                     "routing": {"purchasing_daily": {"to": ["purchasing_coordinator"], "cc": [], "exclude": ["X@rhg.al"],
                                                      "by": {"SALT|LIFT": {"to": ["lift@rhg.al"], "cc": ["boss@rhg.al"]},
                                                             "SALT|OPA BLLOK": {"to": ["opa@rhg.al"]},
                                                             "TBM": {"cc": ["t2@rhg.al"], "exclude": ["tc@rhg.al"]}}}}}, "geri")
    r = recipients.load()["routing"]["purchasing_daily"]
    assert r["exclude"] == ["x@rhg.al"] and r["by"]["TBM"] == {"to": [], "cc": ["t2@rhg.al"], "exclude": ["tc@rhg.al"]}
    assert recipients.resolve("purchasing_daily", ["SALT"])["to"] == ["pc@rhg.al"]       # the restaurants' people stay theirs
    tbm = recipients.resolve("purchasing_daily", ["TBM"], ["card@rhg.al"])
    assert tbm["to"] == ["card@rhg.al"] and tbm["cc"] == ["t2@rhg.al"]                    # tc@ taken off TBM's email only
    assert recipients.location_targets("purchasing_daily", "SALT") == [("LIFT", ["lift@rhg.al"], ["boss@rhg.al"]),
                                                                      ("OPA BLLOK", ["opa@rhg.al"], [])]
    assert recipients.location_targets("purchasing_daily", "TBM") == []
