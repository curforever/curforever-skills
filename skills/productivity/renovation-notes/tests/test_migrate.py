import sys
import tempfile
import unittest
from pathlib import Path
from zipfile import ZipFile

from openpyxl import Workbook, load_workbook
from openpyxl.cell.rich_text import CellRichText, TextBlock
from openpyxl.cell.text import InlineFont
from openpyxl.comments import Comment
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.workbook.defined_name import DefinedName

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from migrate import make_demo, migrate
from layout import LOG_HEADERS, SOURCE_HEADERS


class MigrationTest(unittest.TestCase):
    def setUp(self):
        scratch = ROOT.parent / "migration-tests" if ROOT.parent.name == "work" else None
        if scratch:
            scratch.mkdir(exist_ok=True)
        tmp = tempfile.TemporaryDirectory(dir=scratch)
        self.addCleanup(tmp.cleanup)
        self.src = Path(tmp.name) / "多页导出.xlsx"
        self.out = Path(tmp.name) / "装修知识库.xlsx"
        self.wb = Workbook()
        self.wb.properties.creator = "PRIVATE_CREATOR"
        self.wb.active.title = "PRIVATE_OTHER"
        self.wb.active["A1"] = "PRIVATE_VALUE"
        self.wb.active["A1"].hyperlink = "https://example.org/PRIVATE_SITE"
        self.wb.defined_names.add(DefinedName("PRIVATE_NAME", attr_text="'PRIVATE_OTHER'!$A$1"))
        sheet = self.wb.create_sheet("装修")
        self.sheet = sheet
        sheet.append(["地点", "名称", "预算下限", "预算上限", "组成 材质 颜色"])
        sheet.append(["客厅", "灯", 120, 180, None])
        sheet["E2"] = CellRichText(TextBlock(InlineFont(b=True), "参数"), " 样例\n【避坑】")
        sheet["E2"].alignment = Alignment(wrap_text=True)
        sheet.append([None, "示例", 230, 260, "备注"])
        sheet.merge_cells("A2:A3")
        sheet.append(["合计", None, "=SUM($C$2:C3)", "='装修'!D2+D3"])
        sheet["C4"].number_format = "#,##0.00"
        sheet["E3"].font = Font(color="FFFF0000", strike=True)
        sheet["E3"].fill = PatternFill("solid", fgColor="FFE0FFFF")
        sheet.row_dimensions[2].height = 19.548872180451127  # Yuque exported points
        sheet.column_dimensions["E"].width = 76
        sheet.freeze_panes = "A2"
        sheet["G1"].font = Font(bold=True)  # Empty exported styling is not a sixth column.

    def test_isolates_target_and_keeps_rich_text_format_and_formulas(self):
        self.wb.save(self.src)
        original = self.src.read_bytes()
        migrate(self.src, self.out)
        self.assertEqual(self.src.read_bytes(), original)
        with ZipFile(self.out) as archive:
            for name in archive.namelist():
                self.assertNotIn(b"PRIVATE_", archive.read(name), name)
        copy = load_workbook(self.out, rich_text=True)
        self.assertEqual(copy.sheetnames, ["装修", "视频来源", "更新记录"])
        sheet = copy.active
        self.assertEqual(sheet.max_column, 5)
        self.assertEqual(sheet["C4"].value, "=SUM($C$2:C3)")
        self.assertEqual(sheet["D4"].value, "='装修'!D2+D3")
        self.assertEqual(sheet["C4"].number_format, "#,##0.00")
        self.assertEqual(str(sheet["E2"].value), "参数 样例\n【避坑】")
        self.assertTrue(sheet["E2"].value[0].font.b)
        self.assertTrue(sheet["E2"].alignment.wrap_text)
        self.assertTrue(sheet["E3"].font.strike)
        self.assertEqual(sheet["E3"].fill.fgColor.rgb, "FFE0FFFF")
        # Two lines need enough room when imported into Feishu.
        self.assertAlmostEqual(sheet.row_dimensions[2].height, 2 * 15.5 + 6)
        self.assertEqual(sheet.column_dimensions["E"].width, 76)
        self.assertEqual(str(sheet.merged_cells), "A2:A3")
        self.assertEqual(sheet.freeze_panes, "A2")
        for tab, headers in (("视频来源", SOURCE_HEADERS), ("更新记录", LOG_HEADERS)):
            self.assertEqual([c.value for c in copy[tab][1]], headers)
            self.assertTrue(copy[tab]["A1"].font.bold)
            self.assertEqual(copy[tab].max_row, 1)

    def test_rejects_other_sheet_external_and_ambiguous_references(self):
        for expr in ("='其他页'!A1", "=[1]Sheet1!C2", "=INDIRECT(A2)",
                     "=SUM(C2:F2)", "=PRIVATE_NAME", '=HYPERLINK("https://example.org")'):
            with self.subTest(expression=expr):
                self.sheet["C4"] = expr
                self.wb.save(self.src)
                with self.assertRaises(ValueError):
                    migrate(self.src, self.out)
                self.assertFalse(self.out.exists())

    def test_rejects_unknown_columns_headers_hidden_content_and_annotations(self):
        def reject():
            self.wb.save(self.src)
            with self.assertRaises(ValueError):
                migrate(self.src, self.out)
            self.assertFalse(self.out.exists())

        self.sheet["F55"] = "敏感备注"
        reject()
        self.sheet["F55"] = None
        self.sheet["E1"] = "未知列"
        reject()
        self.sheet["E1"] = "组成 材质 颜色"
        self.sheet.row_dimensions[2].hidden = True
        reject()
        self.sheet.row_dimensions[2].hidden = False
        self.sheet["E3"].comment = Comment("不应转发", "某人")
        reject()
        self.sheet["E3"].comment = None
        self.sheet["E3"].hyperlink = "https://example.org/"
        reject()
        self.sheet.title = "装修参考"
        reject()

    def test_no_overwrite_even_if_target_is_source(self):
        self.wb.save(self.src)
        original = self.src.read_bytes()
        self.out.write_bytes(b"existing")
        for path in (self.src, self.out):
            with self.assertRaises(FileExistsError):
                migrate(self.src, path)
        self.assertEqual(self.src.read_bytes(), original)
        self.assertEqual(self.out.read_bytes(), b"existing")

    def test_equal_sign_in_user_text_is_not_promoted_to_a_formula(self):
        self.sheet["E3"] = "=1+2"
        self.sheet["E3"].data_type = "s"
        self.wb.save(self.src)
        migrate(self.src, self.out)
        cell = load_workbook(self.out).active["E3"]
        self.assertEqual((cell.value, cell.data_type), ("=1+2", "s"))

    def test_ambiguous_sheet_and_out_of_scope_merge_are_not_silently_trimmed(self):
        self.wb.create_sheet("装修 ")
        self.wb.save(self.src)
        with self.assertRaisesRegex(ValueError, "唯一"):
            migrate(self.src, self.out)
        self.wb["装修 "].title = "别的工作表"
        self.sheet.merge_cells("D5:F6")
        self.wb.save(self.src)
        with self.assertRaisesRegex(ValueError, "合并"):
            migrate(self.src, self.out)
        self.assertFalse(self.out.exists())

    def test_demo_is_isolated_and_reusable(self):
        make_demo(self.src)
        with self.assertRaises(FileExistsError):
            make_demo(self.src)
        migrate(self.src, self.out)
        copy = load_workbook(self.out, rich_text=True)
        main = copy.active
        values = [str(c.value) for row in main for c in row if c.value is not None]
        for text in ("显色指数 ≥95", "吊顶轻钢龙骨照片", "推荐", "防范在先", "狗都不使"):
            self.assertIn(text, values)
        self.assertGreaterEqual(len(main.merged_cells.ranges), 3)

    def test_retains_cached_budget_totals_and_unmerged_notes_after_color_groups(self):
        self.sheet["C4"] = "=SUM(C2:C3)"
        self.sheet["D4"] = "=SUM(D2:D3)"
        self.sheet["B35"] = "未合并的物品"
        self.sheet["A69"] = "附加提醒"
        self.sheet["E72"] = "末条记录"
        self.wb.save(self.src)
        buf = self.src.with_name("有缓存.xlsx")
        with ZipFile(self.src) as original, ZipFile(buf, "w") as updated:
            for item in original.namelist():
                data = original.read(item)
                if item == "xl/worksheets/sheet2.xml":
                    data = data.replace(b"<v />", b"<v></v>").replace(b"<v/>", b"<v></v>")
                    data = data.replace(b"SUM(C2:C3)</f><v></v>", b"SUM(C2:C3)</f><v>350</v>")
                    data = data.replace(b"SUM(D2:D3)</f><v></v>", b"SUM(D2:D3)</f><v>440</v>")
                updated.writestr(item, data)
        self.assertEqual(load_workbook(buf, data_only=True)["装修"]["D4"].value, 440)
        migrate(buf, self.out)
        sheet = load_workbook(self.out, data_only=True).active
        self.assertEqual([sheet[pos].value for pos in ("C4", "D4")], [350, 440])
        self.assertEqual(sheet["B35"].value, "未合并的物品")
        self.assertEqual(sheet["A69"].value, "附加提醒")
        self.assertEqual(sheet["E72"].value, "末条记录")


if __name__ == "__main__":
    unittest.main()
