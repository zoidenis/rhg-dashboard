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
