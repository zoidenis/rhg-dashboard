"""An identifier with leading zeros (item or document 00123) stays text in the Excel of a screen (design standard v1):
the screen sends it as text (Pulse.sheets keeps it), and the workbook writes it as text, never as the number 123."""
import io
import unittest

import xlsxtable


class Identifiers(unittest.TestCase):
    def test_leading_zeros_stay_text(self):
        from openpyxl import load_workbook
        raw = xlsxtable.render([{"title": "Items", "header": ["Item", "Qty"], "formats": ["text", "num"],
                                 "rows": [["00123", 1250], ["A100", 3]]}], ["SALT · 1–17 Dec 2026"])
        ws = load_workbook(io.BytesIO(raw))["Items"]
        self.assertEqual(ws["A2"].value, "00123")
        self.assertEqual(ws["A2"].data_type, "s")
        self.assertEqual(ws["B2"].value, 1250)


if __name__ == "__main__":
    unittest.main()
