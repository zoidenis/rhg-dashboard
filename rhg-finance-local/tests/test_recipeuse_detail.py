"""Received vs discharged, one line in detail: the movements of the code and its paired code at the location."""
import movement
import recipeuse


class FakeBC:
    def __init__(self, docs, last=None):
        self.docs, self.last, self.calls = docs, last or {}, []

    def _url(self, company, entity):
        return f"bc/{company}/{entity}"

    def _get_all(self, url, params=None, limit=None, **kw):
        self.calls.append(params)
        f = params["$filter"]
        if "Posting_Date lt" in f:
            for code, row in self.last.items():
                if f"Item_No eq '{code}'" in f:
                    return [row]
            return []
        return [d for d in self.docs if f"Item_No eq '{d['Item_No']}'" in f][: limit or None]


def _setup(monkeypatch, tmp_path, rows):
    monkeypatch.setattr(movement, "DB_PATH", tmp_path / "mv.db")
    monkeypatch.setattr(movement, "_conn", None)
    db = movement._db()
    db.executemany("INSERT INTO mv VALUES (?,?,?,?,?,?,?,?)", rows)
    db.commit()
    recipeuse._dcache.clear()


def _r():
    line = {"location": "VESPER", "item": "A6436", "desc": "Vaj ulliri tavoline", "unit": "LITER", "status": "not_received",
            "note": "n", "action": "Replace A6436 with A639", "value": 16000, "unit_cost": 566, "opening": 0, "closing": -1.5,
            "ratio": None, "cover": None, "in_recipes": 2, "received": 0, "made": 0,
            "pair": {"item": "A639", "desc": "Vaj ulliri", "score": 0.6, "status": "not_used"},
            "recipes": [{"parent": "500200002", "desc": "Salad", "per": 0.02, "unit": "LITER", "no_conversion": False, "sold": 40},
                        {"parent": "500200004", "desc": "Pasta", "per": 2, "unit": "CL", "no_conversion": True, "sold": 10}]}
    pair = {"location": "VESPER", "item": "A639", "desc": "Vaj ulliri", "unit": "KG", "status": "not_used", "note": "", "action": "",
            "value": 15000, "unit_cost": 375, "opening": 0, "closing": 36, "ratio": None, "cover": None, "in_recipes": 0,
            "received": 40, "made": 0, "paired_with": ["A6436"], "recipes": []}
    other = dict(pair, location="OPA1", received=12)
    return {"from": "2026-11-14", "as_of": "2026-12-13", "period": 30, "lines": [line, pair, other]}


def test_the_detail_sums_the_movements_by_kind_and_day_and_lists_the_documents(monkeypatch, tmp_path):
    _setup(monkeypatch, tmp_path, [
        ("SALT", "2026-11-14", "VESPER", "A6436", "consumption", -0.5, -283, 12),
        ("SALT", "2026-11-15", "VESPER", "A6436", "consumption", -1.0, -566, 20),
        ("SALT", "2026-11-16", "VESPER", "A639", "receipt", 40, 15000, 1),
        ("SALT", "2026-11-16", "VESPER", "A639", "adj_neg", -4, -1500, 1),
        ("SALT", "2026-11-10", "VESPER", "A639", "receipt", 99, 1, 1),        # before the period
        ("SALT", "2026-11-16", "OPA1", "A6436", "receipt", 5, 1, 1)])         # another location
    bc = FakeBC([{"Entry_No": 1, "Entry_Type": "Purchase", "Item_No": "A639", "Posting_Date": "2026-11-16",
                  "Document_No": "PRCPT1", "Document_Type": "Purchase Receipt", "Quantity": 40, "Unit_of_Measure_Code": "KG",
                  "Cost_Amount_Actual": 15000, "Remaining_Quantity": 12}],
                last={"A6436": {"Posting_Date": "2026-03-02", "Entry_Type": "Transfer", "Document_No": "TR9", "Quantity": 2}})
    d = recipeuse.detail(bc, "SALT", _r(), "VESPER", "A6436")
    assert d["pair"] == "A639" and [c["item"] for c in d["codes"]] == ["A6436", "A639"]
    main, pair = d["codes"]
    assert {f["kind"]: f["qty"] for f in main["flows"]} == {"consumption": -1.5}
    assert main["flows"][0]["entries"] == 32
    assert main["days"] == [["2026-11-14", 0, 0.5], ["2026-11-15", 0, 1.0]]
    assert {f["kind"]: f["qty"] for f in pair["flows"]} == {"receipt": 40, "adj_neg": -4}
    assert main["recipes"][0]["expected"] == 0.8 and main["recipes"][1]["expected"] is None    # CL is not the base unit
    assert main["last_in"] == {"date": "2026-03-02", "type": "Transfer", "doc": "TR9", "qty": 2.0, "times": 1, "total": 2.0}
    assert "Posting_Date ge 2025-11-14" in bc.calls[1]["$filter"] and "$orderby" not in bc.calls[1]
    assert pair["last_in"] is None and pair["elsewhere"] == [["OPA1", 12]]
    assert [x["doc"] for x in d["docs"]] == ["PRCPT1"] and d["docs"][0]["kind"] == "receipt"
    f = bc.calls[0]["$filter"]
    assert "Location_Code eq 'VESPER'" in f and "Entry_Type ne 'Assembly Consumption'" in f and "Item_No eq 'A639'" in f
    assert d["errors"] == []


def test_the_left_out_adjustments_are_taken_off_and_marked(monkeypatch, tmp_path):
    _setup(monkeypatch, tmp_path, [("SALT", "2026-11-20", "VESPER", "A639", "adj_pos", 10, 100, 2)])
    bc = FakeBC([{"Entry_No": 2, "Entry_Type": "Positive Adjmt.", "Item_No": "A639", "Posting_Date": "2026-11-20",
                  "Document_No": "SHITJE-1", "Document_Type": "", "Quantity": 6, "Cost_Amount_Actual": 60}])
    d = recipeuse.detail(bc, "SALT", _r(), "VESPER", "A639", excluded={("VESPER", "A639"): [("2026-11-20", 6, 60, "SHITJE-1")]})
    pair = d["codes"][0]
    assert pair["item"] == "A639" and d["pair"] == "A6436"
    assert {f["kind"]: f["qty"] for f in pair["flows"]} == {"adj_pos": 4}
    assert pair["left_out"] == {"qty": 6, "docs": ["SHITJE-1"]} and d["docs"][0]["left_out"] is True


def test_a_bc_error_is_said_and_not_kept(monkeypatch, tmp_path):
    _setup(monkeypatch, tmp_path, [])

    class Down(FakeBC):
        def _get_all(self, *a, **k):
            raise RuntimeError("timeout")
    d = recipeuse.detail(Down([]), "SALT", _r(), "VESPER", "A6436")
    assert d["errors"] and d["docs"] == [] and not recipeuse._dcache


def test_a_line_outside_the_period_is_refused(monkeypatch, tmp_path):
    _setup(monkeypatch, tmp_path, [])
    try:
        recipeuse.detail(FakeBC([]), "SALT", _r(), "LIFT", "A6436")
    except ValueError as e:
        assert "not among the lines" in str(e)
    else:
        raise AssertionError("expected a refusal")


def test_every_recipe_the_code_is_in_with_its_sales_here(monkeypatch, tmp_path):
    _setup(monkeypatch, tmp_path, [("SALT", "2026-11-20", "VESPER", "500200002", "sale", -40, -1, 40),
                                   ("SALT", "2026-11-21", "VESPER", "500200002", "sale_return", 2, 1, 1),
                                   ("SALT", "2026-11-20", "LIFT", "1011002", "sale", -9, -1, 9)])
    master = {"items": {"A6436": {"Base_Unit_of_Measure": "LITER"}, "A639": {"Base_Unit_of_Measure": "KG"},
                        "500200002": {"Description": "Salad"}, "1011002": {"Description": "TRUFFLE TAGLIOLINI"},
                        "77": {"Description": "Old", "Blocked": True}},
              "uom": [["A6436", "CL", 0.01]],
              "bom": [["500200002", 1, "Item", "A6436", "", False, 0.02, "LITER"],
                      ["1011002", 1, "Item", "A6436", "", False, 2, "CL"],
                      ["77", 1, "Item", "A6436", "", False, 0.01, "LITER"], ["77", 2, "Item", "A6436", "", False, 0.01, "LITER"],
                      ["500200002", 2, "Item", "A639", "", False, 0.5, "GR"]]}
    d = recipeuse.detail(FakeBC([]), "SALT", _r(), "VESPER", "A6436", master=master)
    rec = {x["parent"]: x for x in d["codes"][0]["recipes"]}
    assert [x["parent"] for x in d["codes"][0]["recipes"]] == ["500200002", "1011002", "77"]   # sold here first
    assert rec["500200002"]["sold"] == 38 and rec["500200002"]["expected"] == 0.76
    assert rec["1011002"]["sold"] == 0 and rec["1011002"]["expected"] == 0.0               # sold at LIFT, not here
    assert rec["77"]["lines"] == 2 and rec["77"]["per"] == 0.02 and rec["77"]["blocked"] is True
    assert d["codes"][1]["recipes"][0]["no_conversion"] is True                            # GR of A639: no conversion
