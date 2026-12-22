"""B2B customers (NIPT), phase 1: the journal read, the joined parts, the parser and the store."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import b2b
import simphony

PART1 = ("TIRANA BISTRO MANAGEMENT\nNUIS: M32230026H\nKamarier: Arben\nGran Espresso HOT   3   450.00\n"
         "Bleresi: ALFA TRADE SHPK\nNUIS: L12345678A\nTOTAL 1,450.00\n")
PART2 = ("Nr. Fatures: 201976/2026/rx939wt517\nNSLF: FD4BB62B14E119B7A03D6C34A791CC4B\n"
         "NIVF: 68ee080c-8994-42fe-aaaa-f8635a719508\nEIC: 1f2e3d4c-0000-4abc-8def-123456789abc\nAccount\n")


def entry(cid, t, txt, seq, typ=128):
    return {"guestCheckId": cid, "transLcl": t, "journalTxt": txt, "seqNum": seq, "type": typ, "chkNum": 77, "rvcNum": 2}


class Parser(unittest.TestCase):
    def test_full_receipt(self):
        r = b2b.parse(PART1 + PART2, own_nuis={"M32230026H"})
        self.assertEqual(r["nuis"], "L12345678A")
        self.assertTrue(r["nuis_ok"])
        self.assertEqual(r["buyer"], "ALFA TRADE SHPK")
        self.assertEqual(r["nivf"], "68ee080c-8994-42fe-aaaa-f8635a719508")
        self.assertEqual(r["nslf"], "FD4BB62B14E119B7A03D6C34A791CC4B")
        self.assertEqual(r["inv_no"], "201976/2026/rx939wt517")
        self.assertEqual(r["total"], 1450.0)
        self.assertEqual(r["tender"], "account")
        self.assertEqual(r["fiscal"], "OK")

    def test_statuses_and_bad_nuis(self):
        self.assertEqual(b2b.fiscal_status("", "", ""), "NO_NIVF")
        self.assertEqual(b2b.fiscal_status("x", "1/2026/ab123cd456", ""), "NIVF_NO_EIC")
        r = b2b.parse("Bleresi: BETA\nNUIS: K1234567\nTOTAL 100,00", own_nuis={"M32230026H"})
        self.assertEqual(r["nuis"], "K1234567")
        self.assertFalse(r["nuis_ok"])
        self.assertEqual(r["total"], 100.0)
        self.assertEqual(r["fiscal"], "NO_NIVF")


class Journal(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        for name, val in (("DB_PATH", Path(self.tmp.name) / "b.db"), ("CFG_PATH", Path(self.tmp.name) / "b.json"),
                          ("_conn", None)):
            p = patch.object(b2b, name, val)
            p.start()
            self.addCleanup(p.stop)
        self.addCleanup(lambda: b2b._conn and b2b._conn.close())
        p = patch.object(b2b, "_check_tenders", lambda ref, day: {})
        p.start()
        self.addCleanup(p.stop)

    def fake(self, refuse_ids=False):
        old = [entry(5, "2026-12-15T07:54:00", "Bleresi: ALFA TRADE SHPK\nNUIS: L12345678A\nTOTAL 450.00", 1)]
        new = [entry(5, "2026-12-15T07:55:00", PART2, 2), entry(5, "2026-12-15T07:55:00", PART1, 1),
               entry(5, "2026-12-15T07:55:00", "ignored", 3, typ=7)]
        calls = []

        def call(api, body):
            crit = body["searchCriteria"]
            calls.append(crit)
            if "guestCheckId in" in crit:
                if refuse_ids:
                    raise simphony.SimphonyError("bad criteria")
                rows = old + new
            elif "'NUIS'" in crit:
                rows = [e for e in old + new if "NUIS" in e["journalTxt"]]
            else:
                word = crit.split("'")[1]
                rows = [e for e in old + new if word in e["journalTxt"]]
            return {"revenueCenters": [{"rvcNum": 2, "logDetails": rows}]}
        return call, calls

    def test_parts_joined_last_print_kept_and_stored(self):
        call, calls = self.fake()
        with patch.object(simphony, "call", call):
            entries, mode = b2b.read_day("1001", "2026-12-15")
        self.assertEqual(mode, "ids")
        recs = b2b.receipts("1001", "2026-12-15", entries, own={"M32230026H"})
        self.assertEqual(len(recs), 1)                        # the reopened check is one receipt, its last print
        r = recs[0]
        self.assertEqual((r["total"], r["fiscal"], r["prints"], r["chk_num"]), (1450.0, "OK", 2, "77"))
        b2b.store_day("1001", "2026-12-15", recs, mode, "TBM")
        b2b.rebuild_clients()
        db = b2b._db()
        self.assertEqual(db.execute("SELECT nuis, name, first_seen FROM b2b_clients").fetchall(),
                         [("L12345678A", "ALFA TRADE SHPK", "2026-12-15")])
        self.assertEqual(b2b.days_to_read("1001", "2026-12-17", {"from": "2026-12-15"}), ["2026-12-16"])

    def test_keywords_when_ids_refused(self):
        call, calls = self.fake(refuse_ids=True)
        with patch.object(simphony, "call", call):
            entries, mode = b2b.read_day("1001", "2026-12-15")
        self.assertEqual(mode, "keywords")
        r = b2b.receipts("1001", "2026-12-15", entries, own={"M32230026H"})[0]
        self.assertEqual((r["nivf"][:8], r["fiscal"]), ("68ee080c", "OK"))

    def test_sample_hides_employee_lines_and_stores_nothing(self):
        call, _ = self.fake()
        with patch.object(simphony, "call", call), patch.object(b2b, "own_nuis", lambda: {"M32230026H"}):
            out = b2b.sample("1001", "2026-12-15")
        self.assertTrue(out["ok"])
        self.assertNotIn("Arben", out["samples"][0]["text"])
        self.assertIn("[employee line hidden]", out["samples"][0]["text"])
        self.assertEqual(out["samples"][0]["parts"], 2)
        self.assertEqual(b2b._db().execute("SELECT COUNT(*) FROM b2b_receipts").fetchone()[0], 0)

    def test_probe_when_nothing_found(self):
        day = {"busDt": "2026-12-20", "logs": [{"rvcNum": 3, "entries": [
            {"guestCheckId": 9, "type": 128, "transLcl": "2026-12-20T13:00:00", "journalTxt": "Kamarier: Arben\nNIPT L12345678A\nTOTAL 100"}]}]}

        def call(api, body):
            if body.get("searchCriteria"):
                return {"revenueCenters": []}
            return day
        with patch.object(simphony, "call", call), patch.object(b2b, "own_nuis", lambda: set()):
            out = b2b.sample("1001", "2026-12-20")
        p = out["probe"]
        self.assertEqual((out["checks"], p["all"]["entries"], p["all"]["checks"]), (0, 1, 1))
        self.assertEqual(p["words"]["NIPT"], {"search": 0, "in_day": 1})
        self.assertNotIn("Arben", p["examples"][0]["text"])
        self.assertEqual(len(b2b._entries(day)), 1)                 # found whatever the nesting

    def test_settings(self):
        s = b2b.save({"enabled": True, "from": "2026-02-01", "read_time": "07:10"}, "t")
        self.assertEqual((s["enabled"], s["from"], s["read_time"]), (True, "2026-02-01", "07:10"))
        with self.assertRaises(ValueError):
            b2b.save({"read_time": "7"}, "t")


if __name__ == "__main__":
    unittest.main()
