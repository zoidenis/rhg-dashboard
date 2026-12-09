"""Buying → Import orders (9 Dec 2026): the import approval form worked out from BC and carried through its steps."""
import json
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import importpo

P = dict(importpo.DEFAULTS)


def month(purchase=0.0, asm=0.0, sale=0.0, neg=0.0, pos=0.0, tout=0.0):
    net = purchase - asm - sale - neg + pos
    return {"purchase": purchase, "asm": asm, "sale": sale, "neg": neg, "pos": pos, "output": 0.0, "net": net,
            "tout": tout, "transfer": 0.0}


def snap(months, stock, theory=None, po_qty=260.0, price=23.5):
    """Order of striploin, 260 kg at 23.50 EUR, today 9 Dec 2026, base Jun–Nov 2026."""
    return {"read_at": "2026-12-09T08:00:00", "today": "2026-12-09", "local": "ALL", "receiving": "MAGAZINE",
            "po": {"no": "300279", "vendor_no": "F1643", "vendor": "TradeRoute", "status": "Open", "purchaser": "PM-ERJON",
                   "requested": "", "currency": "EUR", "location": "MAGAZINE", "lead": "", "group": "HUAJ"},
            "vendor": {"no": "F1643", "name": "TradeRoute", "lead": "30D", "currency": "EUR"},
            "lines": [{"item": "KR6823E", "description": "STRIPLOIN", "uom": "KG", "qty": po_qty, "per": 1.0,
                       "qty_base": po_qty, "price": price, "price_base": price, "amount": po_qty * price,
                       "location": "MAGAZINE", "received": 0.0, "expected": ""}],
            "items_read": ["KR6823E"],
            "cards": {"KR6823E": {"description": "STRIPLOIN Half Cut Black Angus", "uom": "KG", "stock": stock,
                                  "unit_cost": 3260.0, "last_direct": 3262.0, "group": "MISH&SHPENDE · VIC"}},
            "months": {"KR6823E": months}, "last_purchase": {}, "by_location": {"KR6823E": {"MAGAZINE": stock}},
            "open_orders": {}, "contracts": {}, "fx": {"currency": "EUR", "rate": 97.0, "date": "2026-12-01"},
            "theory": theory if theory is not None else {"items": {}}, "theory_period": ["2026-06-01", "2026-11-30"]}


def base_months(**kw):
    return {m: month(**kw) for m in ("2026-06", "2026-07", "2026-08", "2026-09", "2026-10", "2026-11")}


class Evaluate(unittest.TestCase):
    def test_windows(self):
        w = importpo.windows(date(2026, 12, 9), 6, date(2027, 1, 8), 3.0)
        self.assertEqual(w["base"], ["2026-06", "2026-07", "2026-08", "2026-09", "2026-10", "2026-11"])
        self.assertEqual(w["ly"][0], "2025-06")
        self.assertEqual(w["season"], ["2026-01", "2026-02", "2026-03"])
        self.assertEqual(importpo.lead_days("30D"), 30.0)
        self.assertEqual(importpo.lead_days("2W"), 14.0)
        self.assertIsNone(importpo.lead_days(""))

    def test_in_agreement_real_is_the_basis(self):
        # 100 kg bought and 100 kg recorded each month, 80 kg in stock all along
        m = base_months(purchase=100, asm=95, sale=5)
        s = snap(m, 80.0)
        inputs = {"header": {"lead_days": "30", "next_order_days": "60", "menu_ok": True},
                  "lines": {"KR6823E": {"shelf_days": "300", "storage": "frozen"}},
                  "risks": {k: {"level": "Low"} for k, _ in importpo.RISKS}}
        ev = importpo.evaluate(s, inputs, P)
        x = ev["lines"][0]
        self.assertEqual(x["B"]["base"]["real"], 600.0)
        self.assertEqual(x["B"]["status"], "ok")
        self.assertEqual(x["C"]["a"], 100.0)
        # b = 90 days / 30.44 = 2.96 months; c = 14 days of use; f = a·b + c − d − e
        self.assertAlmostEqual(x["C"]["f"], 100 * 90 / 30.4375 + 100 * 14 / 30.4375 - 80, places=2)
        self.assertEqual(x["C"]["g"], 260.0)
        self.assertAlmostEqual(x["C"]["h"], (80 + 260) / 100, places=2)
        self.assertTrue(x["C"]["j"]) and self.assertTrue(x["C"]["cover_ok"])
        self.assertEqual(x["D"]["price_local"], 2279.5)
        self.assertEqual(round(x["D"]["change"], 1), -30.1)
        self.assertFalse(ev["needs_cc"])
        self.assertFalse(ev["needs_cfo"])
        # 260 against 261.7 worked out: within 10%, no reason asked (line k)
        self.assertFalse(x["C"]["need_reason"])
        x2 = importpo.evaluate(snap(m, 80.0, po_qty=400), inputs, P)
        self.assertIn("STRIPLOIN Half Cut Black Angus: the reason for the quantity (line k).", x2["missing"])
        # the order in BC has no Requested Receipt Date
        self.assertTrue(any("Requested Receipt Date" in t for t in ev["missing"]))

    def test_striploin_stops(self):
        # what BC shows: 527 kg bought in six months, 1,066 kg recorded, 430 kg of positive adjustments
        m = {k: month() for k in ("2026-06", "2026-07", "2026-08", "2026-09", "2026-10", "2026-11")}
        m["2026-07"] = month(purchase=527.25, asm=1032.48, sale=34.34, pos=429.7, neg=16.42)
        s = snap(m, 70.955)
        ev = importpo.evaluate(s, {"header": {"lead_days": "30"}}, P)
        x = ev["lines"][0]
        self.assertEqual(x["B"]["status"], "stop")
        self.assertGreater(x["B"]["diff"], 20)
        self.assertTrue(ev["needs_cc"])
        # the Cost Controller sets the verified consumption: the line goes on with it
        ev2 = importpo.evaluate(s, {"header": {"lead_days": "30"}, "verified": {"KR6823E": {"monthly": 85, "comment": "ok"}}}, P)
        self.assertFalse(ev2["needs_cc"])
        self.assertEqual(ev2["lines"][0]["C"]["a"], 85.0)
        self.assertEqual(ev2["lines"][0]["B"]["basis"], "verified")

    def test_lower_band_and_theory_and_exception(self):
        m = base_months(purchase=100, asm=85, neg=15)  # recorded 15% below real (the count took 15 kg a month)
        theory = {"items": {"KR6823E": {"qty": 300.0, "direct": 0, "via_recipes": 300.0, "recipes": 4, "top": []}}}
        s = snap(m, 80.0, theory, po_qty=900)
        inputs = {"header": {"lead_days": "30", "next_order_days": "60"},
                  "lines": {"KR6823E": {"shelf_days": "90", "storage": "chilled"}}}
        ev = importpo.evaluate(s, inputs, P)
        x = ev["lines"][0]
        # theoretical 300 kg against 600 kg real: off by 50%, so it stops even in the 10–20% band
        self.assertEqual(x["B"]["theory"]["diff"], 50.0)
        self.assertEqual(x["B"]["status"], "stop")
        s["theory"] = {"items": {}}
        x = importpo.evaluate(s, inputs, P)["lines"][0]
        self.assertEqual(x["B"]["status"], "lower")
        self.assertEqual(x["C"]["a"], 85.0)
        # 900 kg on 85 kg a month = 11.5 months: above 3 months for chilled, above 70% of 90 days
        self.assertFalse(x["C"]["cover_ok"])
        self.assertFalse(x["C"]["j"])
        self.assertTrue(x["C"]["exception"])
        self.assertTrue(importpo.evaluate(s, inputs, P)["needs_cfo"])

    def test_seasonality_and_stock_at_month_end(self):
        months = base_months(purchase=100, asm=100)
        for k in ("2025-06", "2025-07", "2025-08", "2025-09", "2025-10", "2025-11"):
            months[k] = month(purchase=50, asm=50)
        for k in ("2026-01", "2026-02", "2026-03"):
            months[k] = month(purchase=100, asm=100)    # the winter a year earlier: twice the base of last year
        months["2026-12"] = month(purchase=0, asm=20)   # December so far
        s = snap(months, 60.0)
        inputs = {"header": {"lead_days": "30", "next_order_days": "60", "season": True}}
        x = importpo.evaluate(s, inputs, P)["lines"][0]
        self.assertEqual(x["B"]["base"]["closing"], 80.0)       # 60 today + the 20 used in December
        self.assertEqual(x["B"]["factor"], 2.0)
        self.assertEqual(x["C"]["a"], 200.0)


class Workflow(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        importpo.DB_PATH = Path(self.tmp.name) / "importpo.db"
        importpo.FILES_DIR = Path(self.tmp.name) / "files"
        importpo._conn = None
        self.pm = {"username": "erjon", "name": "Erjon", "email": "e@x"}
        self.cc = {"username": "cc", "name": "Cost Controller"}
        self.hp = {"username": "head", "name": "Head of purchasing"}
        self.cfo = {"username": "cfo", "name": "CFO"}

    def tearDown(self):
        importpo._conn.close()
        importpo._conn = None
        self.tmp.cleanup()

    def form(self, months, po_qty=260.0):
        fid = importpo.create("SALT", "300279", "", "", [], self.pm)
        s = snap(months, 80.0, po_qty=po_qty)
        s["po"]["requested"] = "2027-01-08"
        importpo._store_snapshot(fid, s)
        importpo.save_inputs(fid, {"header": {"lead_days": "30", "next_order_days": "60", "menu_ok": True},
                                   "lines": {"KR6823E": {"shelf_days": "300", "storage": "frozen", "reason": "MOQ"}},
                                   "risks": {k: {"level": "Low"} for k, _ in importpo.RISKS}}, self.pm)
        return fid

    def test_steps(self):
        fid = self.form(base_months(purchase=100, asm=100))
        with self.assertRaises(ValueError):
            importpo.submit(fid, self.pm)                      # no offer attached
        with self.assertRaises(ValueError):
            importpo.attach(fid, self.pm, "offer.exe", "application/x-msdownload", "AAAA")
        importpo.attach(fid, self.pm, "Oferta TradeRoute.pdf", "application/pdf", "JVBERi0xLjQK")
        self.assertEqual(importpo.submit(fid, self.pm), "approval")
        with self.assertRaises(ValueError):
            importpo.decide(fid, self.pm, "approve")           # who prepared it does not approve it
        with self.assertRaises(ValueError):
            importpo.save_inputs(fid, {"header": {"lead_days": "10"}}, self.pm)
        self.assertEqual(importpo.decide(fid, self.hp, "approve_changed", "200 is enough", {"KR6823E": 200}), "approved")
        v = importpo.view(fid)
        self.assertEqual(v["decision"]["outcome"], "approved_changed")
        self.assertEqual(v["eval"]["lines"][0]["C"]["g"], 200.0)
        self.assertEqual([e["action"] for e in v["events"]], ["created", "edited", "attached", "submitted", "approve_changed"])
        import importpo_doc
        self.assertTrue(importpo_doc.render_pdf(v).startswith(b"%PDF"))
        self.assertTrue(importpo_doc.render_xlsx(v, [[1, "2026-07-01", "Purchase", "KR6823E", "MAGAZINE", 10, 100, "F1"]]).startswith(b"PK"))
        self.assertEqual(importpo_doc.signatures(v)[2][1], "Head of purchasing")
        # the shelf life and storage are remembered for the next form of the item
        self.assertEqual(importpo.memory_of("SALT", ["KR6823E"])["KR6823E"]["storage"], "frozen")

    def test_cost_controller_then_cfo(self):
        m = {k: month() for k in ("2026-06", "2026-07", "2026-08", "2026-09", "2026-10", "2026-11")}
        m["2026-07"] = month(purchase=527.25, asm=1032.48, sale=34.34, pos=429.7, neg=16.42)
        fid = self.form(m, po_qty=2000)
        importpo.attach(fid, self.pm, "offer.pdf", "application/pdf", "JVBERi0xLjQK")
        self.assertEqual(importpo.submit(fid, self.pm), "verification")
        with self.assertRaises(ValueError):
            importpo.verify(fid, self.cc, {}, "checked")
        importpo.verify(fid, self.cc, {"KR6823E": 90}, "Positive adjustments of July were a count correction.")
        self.assertEqual(importpo.view(fid)["status"], "approval")
        # 2,000 kg on 90 kg a month is far above 6 months frozen: an exception, the CFO signs
        self.assertEqual(importpo.decide(fid, self.hp, "approve"), "cfo")
        self.assertEqual(importpo.decide(fid, self.cfo, "return", "Order less"), "draft")
        self.assertEqual(importpo.view(fid)["status"], "draft")


if __name__ == "__main__":
    unittest.main()
