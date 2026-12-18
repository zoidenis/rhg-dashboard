"""Action Center → Open source (design standard v1.4): the link is offered only for a destination the person's
permissions and access cover, at the item's own company, place and dates; a case of several places gets none."""
import actioncenter as ac

EV = {"section": "inv", "key": "bc", "loc": "SALT-BLL", "locs": ["SALT-BLL"], "from": "2026-12-11", "to": "2026-12-11",
      "vs_from": "", "vs_to": "", "view": "", "view_perm": "", "field": "location", "basis": "stock at the end of 2026-12-11",
      "reason": "", "doc": "A101"}
ALL = ["finance.view", "finance.inventory.view", "purchasing.view", "finance.s.gaps"]


def x(ev=EV, company="SALT", uid="finance:1"):
    return {"uid": uid, "company": company, "evidence": dict(ev)}


def test_link_at_the_item_place_and_date():
    g = ac.goto(x(), {"permissions": ALL, "scope": {"companies": "*"}})
    assert g["state"] == "ok"
    assert g["links"][0]["href"] == "/finance/#loc=bc=SALT-BLL&first=inv&company=SALT&from=2026-12-11&to=2026-12-11"


def test_no_role_for_the_section():
    g = ac.goto(x(), {"permissions": ["finance.view"], "scope": {"companies": "*"}})
    assert g["state"] == "denied" and "Inventory" in g["reason"] and "links" not in g


def test_place_outside_the_access():
    u = {"permissions": ALL, "scope": {"companies": ["SALT"], "locations": {"SALT": ["LIFT"]}}}
    g = ac.goto(x(), u)
    assert g["state"] == "denied" and not any(l.get("href") for l in g["links"])


def test_several_places_one_link_each():
    ev = dict(EV, section="pur", locs=["SALT-BLL", "LIFT"], loc="")
    u = {"permissions": ALL, "scope": {"companies": ["SALT"], "locations": {"SALT": ["LIFT"]}}}
    g = ac.goto(x(ev), u)
    assert g["state"] == "ok" and [l["loc"] for l in g["links"]] == ["SALT-BLL", "LIFT"]
    assert "href" not in g["links"][0] and g["links"][1]["href"].startswith("/purchasing/#loc=bc=LIFT&first=pur")


def test_company_screen_and_no_destination():
    v = dict(EV, section="view", view="gaps", view_perm="finance.s.gaps", locs=[], from_="")
    g = ac.goto(x(dict(v, **{"from": "2026-11-01", "to": "2026-11-30"})), {"permissions": ALL, "scope": {"companies": "*"}})
    assert g["links"][0]["href"] == "/finance/?company=SALT&mode=range&period=2026-11-01..2026-11-30#gaps"
    g = ac.goto(x({"reason": "Tracked by hand"}), {"permissions": ALL})
    assert g["state"] == "none" and g["reason"] == "Tracked by hand"


def test_a_case_gets_one_link_only_when_its_lines_agree():
    u = {"permissions": ALL, "scope": {"companies": "*"}}
    same = {"group": True, "lines": [x(uid="a"), x(uid="b")]}
    other = {"group": True, "lines": [x(uid="a"), x(dict(EV, **{"from": "2026-12-12", "to": "2026-12-12"}), uid="b")]}
    ac.with_goto([same, other], u)
    assert same["goto"]["state"] == "ok" and same["goto"]["doc"] == ""
    assert other["goto"]["state"] == "lines" and all(l["goto"]["state"] == "ok" for l in other["lines"])
