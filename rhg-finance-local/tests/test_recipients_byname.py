"""Finance reads Purchasing's list: the people by name on a report go to every company email (Geri, 13 Dec 2026)."""
import recipients


def test_people_by_name_with_the_roles():
    d = {"people": {"SALT": {"accounting": "a@rhg.al"}}, "locations": {"SALT": {"OPA1": {"unit_manager": "u@rhg.al"}}},
         "routing": {"billy_daily": {"to": ["accounting"], "cc": ["unit_manager"], "extra": {"to": ["l@rhg.al"], "cc": ["a@rhg.al"]}}}}
    assert recipients.resolve_in(d, "billy_daily", ["SALT"]) == {"to": ["a@rhg.al", "l@rhg.al"], "cc": [], "source": "company"}
    assert recipients.location_targets_in(d, "billy_daily", "SALT") == [("OPA1", ["u@rhg.al"], [])]
    d["routing"]["billy_daily"]["extra"] = {"to": [], "cc": ["c@rhg.al"]}
    assert recipients.resolve_in(d, "billy_daily", ["TBM"], ["card@rhg.al"])["to"] == ["card@rhg.al"]
