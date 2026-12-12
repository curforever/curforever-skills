"""Local checks for migrated disposable workbooks."""
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from openpyxl import load_workbook
from openpyxl.cell.rich_text import CellRichText, TextBlock
from openpyxl.cell.text import InlineFont
from localbook import LocalBook
from migrate import make_demo


class LocalTests(unittest.TestCase):
    def setUp(self):
        root = self.enterContext(tempfile.TemporaryDirectory(dir=Path.cwd()))
        self.path = Path(root) / "demo.xlsx"
        make_demo(self.path)
        self.book = LocalBook(self.path)

    def test_metadata(self):
        info = self.book.sheets()
        self.assertEqual([s["sheet_id"] for s in info], ["装修", "视频来源", "更新记录"])
        self.assertIn([5, 1, 6, 4], info[0]["merges"])
        self.assertEqual(self.book.read("装修", "C3"), [["=SUM(C2:C2)"]])
        with self.assertRaises(ValueError):
            self.book.read("装修", "别处!E2")
        self.assertIsNone(self.book.read("装修", "E90")[0][0])

    def test_rich(self):
        runs = self.book.read("装修", "E2")[0][0]
        self.assertTrue(runs[0]["segmentStyle"]["bold"])
        runs += [{"type":"text","text":"\n例外","segmentStyle":{"foreColor":"#CC1122","strikeThrough":True}}]
        self.book.write("装修", "E2", [[runs]])
        self.assertEqual(LocalBook(self.path).read("装修", "E2")[0][0], runs)

    def test_old_runs_survive_new_text(self):
        wb = load_workbook(self.path, rich_text=True)
        old = TextBlock(InlineFont(rFont="微软雅黑", b=True, i=True, color="FFFFABCD", sz=12), "旧段")
        wb.active["E2"] = CellRichText(old, " 保留")
        wb.save(self.path)
        book = LocalBook(self.path)
        runs = book.read("装修", "E2")[0][0]
        runs.append({"type":"text","text":"\n补充"})
        book.write("装修", "E2", [[runs]])
        self.assertEqual(load_workbook(self.path, rich_text=True).active["E2"].value[0], old)

    def test_keep_original_font_when_refining_one_line(self):
        wb = load_workbook(self.path, rich_text=True)
        font = InlineFont(rFont="微软雅黑", b=True, color="FFFFABCD", sz=12)
        wb.active["E2"] = CellRichText(TextBlock(font, "旧段\n保留"))
        wb.save(self.path)
        book = LocalBook(self.path)
        old = book.read("装修", "E2")[0][0][0]
        runs = [{"type":"text","text":"修改"}, dict(old, text="\n保留")]
        book.write("装修", "E2", [[runs]])
        saved = load_workbook(self.path, rich_text=True).active["E2"].value
        self.assertEqual(saved[-1].font, font)

    def test_link_and_formula_injection(self):
        link = [{"type":"url","text":"回看","link":"https://www.bilibili.com/video/BV1abcdefghJ?p=1"}]
        self.book.write("视频来源", "C2:D2", [["=1+2", link]])
        self.assertEqual(self.book.read("视频来源", "D2"), [[link]])
        ws = load_workbook(self.path, rich_text=True)["视频来源"]
        self.assertEqual(ws["C2"].data_type, "s")
        with self.assertRaises(ValueError):
            self.book.write("视频来源", "C2", [[[{"type":"url","text":"假","link":"file:///a"}]]])

    def test_insert(self):
        self.book.height("装修", 3, 3, 68)
        self.book.insert("装修", 3, 2)
        ws = load_workbook(self.path, rich_text=True).active
        self.assertEqual(ws["C5"].value, "=SUM(C2:C4)")
        self.assertEqual(ws["D5"].value, "=SUM(D2:D4)")
        self.assertEqual(ws.row_dimensions[5].height, 51)
        self.assertIn([7, 1, 8, 4], self.book.sheets()[0]["merges"])
        self.book.insert("装修", 8)
        self.assertIn([7, 1, 9, 4], self.book.sheets()[0]["merges"])
        self.assertEqual(self.book.read("装修", "A7"), [["推荐"]])

    def test_merge_and_styles(self):
        self.book.unmerge("装修", "A5:D6")
        self.book.merge("装修", "A5:D6")
        self.book.style("装修", "E6", {"font":{"bold":True}, "foreColor":"#FF0000",
                                         "textDecoration":2, "wrapStrategy":2})
        cell = load_workbook(self.path).active["E6"]
        self.assertEqual((cell.font.bold, cell.font.strike, cell.font.color.rgb), (True, True, "FFFF0000"))
        with self.assertRaises(ValueError):
            self.book.merge("装修", "A2:B2")

    def test_stale_copy(self):
        second = LocalBook(self.path)
        self.book.write("装修", "E2", [["手改"]])
        with self.assertRaises(RuntimeError):
            second.write("装修", "E2", [["后写"]])
        self.assertEqual(LocalBook(self.path).read("装修", "E2"), [["手改"]])

    def test_atomic_failure(self):
        before = self.path.read_bytes()
        with patch("localbook.os.replace", side_effect=PermissionError):
            with self.assertRaises(RuntimeError):
                self.book.write("装修", "E2", [["新"]])
        self.assertEqual(before, self.path.read_bytes())
        self.assertEqual(list(self.path.parent.iterdir()), [self.path])
