"""Contract prices: who an item was bought from, and the item lists the pop-ups read (contracts.py)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import contracts

S = {"thresholds": {"price_above_contract_pct": 2}}
OK = {"available": True, "count": 2}


def row(item, doc, cost, qty, loc="L1"):
    return {"Item_No": item, "Item_Description": item, "Document_No": doc, "Cost_Amount_Actual": cost,
            "Item_Ledger_Entry_Quantity": qty, "Location_Code": loc,
            "Document_Type": "Purchase Invoice" if doc.startswith("PI") else "Purchase Receipt"}


def test_supplier_is_the_one_that_invoiced_most():
    rows = [row("A", "PI1", 1000, 10), row("A", "PI2", 300, 3), row("B", "RCPT9", 500, 5)]
    sup = {"PI1": {"vendor": "ROAL FOOD"}, "PI2": {"vendor": "OTHER"}}
    prices = {"A": {"price": 100, "vendor": "V1"}, "B": {"price": 90, "vendor": "V2"}}
    r = contracts.build(rows, prices, OK, {}, S, "", sup, {"V2": "Meat Co"})
    by = {x["item"]: x for x in r["items"]}
    assert by["A"]["vendor"] == "ROAL FOOD"
    assert by["B"]["vendor"] == "Meat Co"                      # received, not invoiced: the agreed price's supplier
    assert {s["supplier"] for s in r["suppliers"]} == {"ROAL FOOD", "Meat Co"}


def test_status_and_lists():
    rows = [row("A", "PI1", 1100, 10), row("B", "PI1", 800, 10), row("C", "PI1", 500, 5), row("D", "PI1", 300, 3)]
    prices = {"A": {"price": 100}, "B": {"price": 100}, "C": {"price": 100}}
    r = contracts.build(rows, prices, OK, {}, S, "", {"PI1": {"vendor": "X"}}, {})
    st = {x["item"]: x["status"] for x in r["items"]}
    assert st == {"A": "above", "B": "below", "C": "within", "D": "none"}
    assert r["items_total"] == 4 and r["suppliers"][0]["below"] < 0


def test_invoices_of_receipts_count_for_their_supplier():
    """18 Dec 2026, SALT 2026 to date, A2537 Gjiro mish Pule: Tona-Alb invoices receipts posted before (actual cost
    +X, expected −X, no quantity of its own, 333.33 a kg); MEGAS YEEROS invoiced 240 kg once, with no receipt. The
    item is Tona-Alb's, at 333.33 a kg; it was MEGAS's, at 15,775 a kg, and 45 M "paid above the agreed price"."""
    import operations
    rows, sup = [], {"MEG1": {"vendor": "MEGAS YEEROS S.A", "vendor_no": "F0900"}}
    for i in range(20):
        kg = 300 + i
        rows.append({"Item_No": "A2537", "Item_Description": "Gjiro mish Pule", "Document_No": f"PR{i}",
                     "Document_Type": "Purchase Receipt", "Item_Ledger_Entry_Quantity": kg, "Cost_Amount_Actual": 0.0,
                     "Cost_Amount_Expected": round(kg * 333.33, 2), "Cost_per_Unit": 333.33, "Location_Code": "OPA TEG"})
        rows.append({"Item_No": "A2537", "Item_Description": "Gjiro mish Pule", "Document_No": f"TA{i}",
                     "Document_Type": "Purchase Invoice", "Item_Ledger_Entry_Quantity": 0,
                     "Cost_Amount_Actual": round(kg * 333.33, 2), "Cost_Amount_Expected": -round(kg * 333.33, 2),
                     "Cost_per_Unit": 333.33334, "Location_Code": "OPA TEG"})
        sup[f"TA{i}"] = {"vendor": "Tona-Alb shpk", "vendor_no": "F0101"}
    rows.append({"Item_No": "A2537", "Item_Description": "Gjiro mish Pule", "Document_No": "MEG1",
                 "Document_Type": "Purchase Invoice", "Item_Ledger_Entry_Quantity": 240, "Cost_Amount_Actual": 109982.0,
                 "Cost_Amount_Expected": 0.0, "Cost_per_Unit": 458.26, "Location_Code": "MAGAZINE"})
    avg = operations.vendor_averages(rows, sup)
    assert abs(avg[("A2537", "F0101")][0] - 333.33) < 0.01
    assert abs(avg[("A2537", "F0900")][0] - 458.26) < 0.01
    prices = {"A2537": {"price": 333.33, "vendor": "F0101"}}
    r = contracts.build(rows, prices, OK, {}, S, "", sup, {"F0101": "Tona-Alb shpk"})
    it = {x["item"]: x for x in r["items"]}["A2537"]
    assert it["vendor"] == "Tona-Alb shpk"
    assert {s["supplier"] for s in r["suppliers"]} == {"Tona-Alb shpk"}
