"""Finance reads Purchasing's list: the people by name on a report go to every company email (Geri, 13 Dec 2026)."""
import recipients


def test_people_by_name_with_the_roles():
    d = {"people": {"SALT": {"accounting": "a@rhg.al"}}, "locations": {"SALT": {"OPA1": {"unit_manager": "u@rhg.al"}}},
         "routing": {"billy_daily": {"to": ["accounting"], "cc": ["unit_manager"], "extra": {"to": ["l@rhg.al"], "cc": ["a@rhg.al"]}}}}
    assert recipients.resolve_in(d, "billy_daily", ["SALT"]) == {"to": ["a@rhg.al", "l@rhg.al"], "cc": [], "source": "company"}
    assert recipients.location_targets_in(d, "billy_daily", "SALT") == [("OPA1", ["u@rhg.al"], [])]
    d["routing"]["billy_daily"]["extra"] = {"to": [], "cc": ["c@rhg.al"]}
    assert recipients.resolve_in(d, "billy_daily", ["TBM"], ["card@rhg.al"])["to"] == ["card@rhg.al"]


def test_roles_of_administration_alike_in_finance():
    d = {"people": {}, "locations": {}, "admin_people": {"Sales analyst": [{"email": "l@rhg.al", "scope": {"companies": "*", "locations": {}}},
                                                                          {"email": "o@rhg.al", "scope": {"companies": ["SALT"], "locations": {"SALT": ["OPA1"]}}}]},
         "routing": {"billy_daily": {"to": [], "cc": [], "admin": {"to": ["Sales analyst"], "cc": []}}}}
    assert recipients.resolve_in(d, "billy_daily", ["SALT"])["to"] == ["l@rhg.al"]
    assert recipients.location_targets_in(d, "billy_daily", "SALT") == [("OPA1", ["o@rhg.al"], [])]
