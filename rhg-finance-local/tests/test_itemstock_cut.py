"""Item cards → Stock by location: a person limited to some locations sees theirs only (Geri, 14 Dec 2026)."""
import itemstock


def _r():
    return {"available": True, "company": "SALT", "as_of": "2026-12-14", "notes": {"access": "x", "no_location": "y"},
            "items": [["A196", "Moet", "PCS", "", "", "", False, 5000.0, 21, 105000, {"VESPER": 11, "SALT": 6, "LIFT": 4}],
                      ["A1", "Gin", "PCS", "", "", "", False, 10.0, 5, 50, {"MAGAZINE": 5}]],
            "locations": [{"code": "MAGAZINE"}, {"code": "VESPER"}, {"code": "SALT"}, {"code": "(no location)"}],
            "failed": ["LIFT: timeout"]}


def test_a_limited_person_sees_only_their_locations():
    c = itemstock.cut(_r(), {"VESPER", "VESPER_DEPT"})
    assert [x["code"] for x in c["locations"]] == ["VESPER"]
    assert c["items"][0][8:] == [11, 55000, {"VESPER": 11}] and c["items"][1][8:] == [0, 0, {}]
    assert c["failed"] == [] and "no_location" not in c["notes"] and c["cut"] is True


def test_everyone_else_sees_every_location():
    r = _r()
    assert itemstock.cut(r, None) is r
    assert itemstock.cut({"pending": True}, {"VESPER"}) == {"pending": True}
