"""Shared-string packaging after the initial migration and offline updates."""

from pathlib import Path
import sys
import tempfile
import unittest
from xml.etree import ElementTree as ET
from zipfile import ZipFile

from openpyxl import Workbook, load_workbook
from openpyxl.cell.rich_text import CellRichText, TextBlock
from openpyxl.cell.text import InlineFont

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from localbook import LocalBook
from migrate import MAIN_HEADERS, migrate


class CompatibilityTests(unittest.TestCase):
    def setUp(self):
        folder = self.enterContext(tempfile.TemporaryDirectory(dir=Path.cwd()))
        self.src = Path(folder) / "source.xlsx"
        self.out = Path(folder) / "filtered.xlsx"
        book = Workbook()
        book.active["A1"] = "PRIVATE_UNRELATED"
        sheet = book.create_sheet("装修")
        sheet.append(MAIN_HEADERS)
        sheet.append(["示例空间", "项目甲", 100.2, 200, None])
        sheet["E2"] = CellRichText(TextBlock(InlineFont(b=True), "要点"), "\n",
                                    TextBlock(InlineFont(color="00AB1234"), "第二行"))
        sheet.append([None, "项目乙", 0.1, 300, "要点\n第二行"])
        sheet.merge_cells("A2:A3")
        sheet["C20"] = "1000"
        sheet["D20"] = "待询价"
        sheet["A37"] = "合计"
        sheet["C37"] = "=SUM(C2:C36)"
        sheet["D37"] = "=SUM(D2:D36)"
        sheet.row_dimensions[1].height = 19
        sheet.row_dimensions[2].height = 20
        sheet.row_dimensions[3].height = 120
        sheet.row_dimensions[10].height = 7
        book.save(self.src)

    def check_shared(self):
        with ZipFile(self.out) as z:
            for file in z.namelist():
                self.assertNotIn(b"PRIVATE_UNRELATED", z.read(file))
            self.assertIn(b"sharedStrings", z.read("[Content_Types].xml"))
            self.assertIn(b"sharedStrings", z.read("xl/_rels/workbook.xml.rels"))
            shared = ET.fromstring(z.read("xl/sharedStrings.xml"))
            self.assertEqual(len(shared), int(shared.get("uniqueCount")))
            count = 0
            for index in range(1, 4):
                xml = z.read(f"xl/worksheets/sheet{index}.xml")
                self.assertNotIn(b"inlineStr", xml)
                for cell in ET.fromstring(xml).findall('.//{*}c[@t="s"]'):
                    self.assertLess(int(cell.findtext("{*}v")), len(shared))
                    count += 1
            self.assertEqual(count, int(shared.get("count")))
            self.assertTrue(any(t.text == "\n" and t.get("{http://www.w3.org/XML/1998/namespace}space")
                                == "preserve" for t in shared.findall(".//{*}t")))

    def test_preserves_empty_rows_and_styles_but_gives_wrapped_lines_room(self):
        migrate(self.src, self.out)
        self.check_shared()
        ws = load_workbook(self.out, rich_text=True).active
        self.assertEqual(str(ws.merged_cells), "A2:A3")
        self.assertEqual([ws.row_dimensions[i].height for i in (1, 2, 3, 10)], [19, 37, 120, 7])
        self.assertEqual(str(ws["E2"].value), ws["E3"].value)
        self.assertIsInstance(ws["E3"].value, str)
        self.assertTrue(ws["E2"].value[0].font.b)
        self.assertEqual(ws["E2"].value[2].font.color.rgb, "FFAB1234")
        totals = load_workbook(self.out, data_only=True).active
        self.assertEqual((totals["C37"].value, totals["D37"].value), (100.3, 500))

    def test_offline_edit_refreshes_numeric_budget_and_preserves_shared_strings(self):
        migrate(self.src, self.out)
        local = LocalBook(self.out)
        local.write("装修", "C3:D3", [[15, 230]])
        local.write("视频来源", "D2", [[[{"type":"url","text":"回看","link":"https://example.org/"}]]])
        local.write("装修", "E10", [[""]])
        local.insert("装修", 37)
        self.check_shared()
        result = load_workbook(self.out, rich_text=True)
        self.assertEqual(result.active["C38"].value, "=SUM(C2:C37)")
        self.assertEqual(result["视频来源"]["D2"].hyperlink.target, "https://example.org/")
        self.assertIsNone(result.active["E10"].value)
        totals = load_workbook(self.out, data_only=True).active
        self.assertEqual((totals["C38"].value, totals["D38"].value), (115.2, 430))


if __name__ == "__main__":
    unittest.main()
