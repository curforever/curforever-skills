"""Isolate the 装修 sheet in a new local workbook. Never upload or edit the source."""

import argparse
from copy import copy
from decimal import Decimal, InvalidOperation
import json
from math import isclose
from pathlib import Path
import re
from zipfile import BadZipFile, ZipFile

from openpyxl import Workbook, load_workbook
from openpyxl.cell.rich_text import CellRichText, TextBlock
from openpyxl.cell.text import InlineFont
from openpyxl.formula import Tokenizer
from openpyxl.formula.tokenizer import TokenizerError
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from layout import LOG_HEADERS, SOURCE_HEADERS
from xlsx_compat import opaque, serialize


MAIN_HEADERS = ["地点", "名称", "预算下限", "预算上限", "组成 材质 颜色"]
TABS = ("装修", "视频来源", "更新记录")
SAFE_FUNCTIONS = {
    "SUM", "SUMIF", "SUMIFS", "MIN", "MAX", "AVERAGE", "COUNT", "COUNTA",
    "COUNTIF", "COUNTIFS", "IF", "IFERROR", "AND", "OR", "ROUND", "ROUNDUP",
    "ROUNDDOWN", "ABS", "SUBTOTAL", "PRODUCT", "SUMPRODUCT", "INT",
}
REF = re.compile(r"\$?[A-E]\$?[1-9]\d{0,6}", re.I)
STYLE = ("font", "fill", "border", "alignment", "number_format", "protection", "quotePrefix")


def check_formula(cell):
    """Fail closed on external, dynamic, named and out-of-scope references."""
    where = cell.coordinate
    if not isinstance(cell.value, str):
        raise ValueError(f"{where} 使用数组或数据表公式，需单独核对")
    try:
        tokens = Tokenizer(cell.value).items
    except TokenizerError as exc:
        raise ValueError(f"{where} 的公式无法解析") from exc
    for token in tokens:
        if token.type == "FUNC" and token.subtype == "OPEN":
            if token.value[:-1].upper() not in SAFE_FUNCTIONS:
                raise ValueError(f"{where} 含未核准函数，请先核对公式依赖")
        if token.subtype == "ERROR":
            raise ValueError(f"{where} 的公式含错误值")
        if token.subtype != "RANGE":
            continue
        if "[" in token.value or "]" in token.value:
            raise ValueError(f"{where} 含外部工作簿或表名引用")
        for part in token.value.split(":"):
            tab, sep, address = part.rpartition("!")
            if sep and tab not in {"装修", "'装修'"}:
                raise ValueError(f"{where} 跨页引用 {tab}，请核对原表依赖")
            if not REF.fullmatch(address):
                raise ValueError(f"{where} 引用了五列之外的数据、名称或不明确的范围")


def validate(ws):
    """Limit migration to visible, self-contained data in the agreed five columns."""
    if ws.sheet_state != "visible" or ws.sheet_format.zeroHeight or ws.protection.sheet:
        raise ValueError("装修表隐藏或受保护，请核对可迁移范围")
    if ws.tables or ws.conditional_formatting or ws.data_validations.count:
        raise ValueError("装修表含结构化表、条件样式或数据验证，请核对导出格式")
    if ws._charts or ws._images or ws._pivots:
        raise ValueError("装修表含图表、图片或透视表，请先确认是否需要另行保存")
    if any(r.hidden for r in ws.row_dimensions.values()) or any(
        c.hidden and c.min <= 5 for c in ws.column_dimensions.values()
    ):
        raise ValueError("装修表存在隐藏行列，请先核对可见内容")
    if any(area.max_col > 5 for area in ws.merged_cells.ranges):
        raise ValueError("合并区域超出 A 至 E 列，请核对表格范围")
    values = [ws.cell(1, col).value for col in range(1, 6)]
    normalize = lambda seq: ["".join(str(v).split()) for v in seq]
    if normalize(values) != normalize(MAIN_HEADERS):
        raise ValueError("首行应依次为地点、名称、预算下限、预算上限、组成 材质 颜色")
    for cell in ws._cells.values():
        if cell.hyperlink or cell.comment:
            raise ValueError(f"{cell.coordinate} 含链接或批注，请先核对其内容")
        if cell.value is None:
            continue
        if cell.column > 5:
            raise ValueError(f"{cell.coordinate} 位于五列以外，未导出")
        if cell.data_type == "e":
            raise ValueError(f"{cell.coordinate} 含错误值，请先核对原表")
        if cell.data_type == "f":
            check_formula(cell)


def copy_style(old, new):
    # Style IDs in different workbooks have different meanings.
    for attr in STYLE:
        setattr(new, attr, copy(getattr(old, attr)))


def isolate(ws):
    # Never delete tabs from an existing workbook and save it. That would retain
    # other sheets' names, metadata, external links, caches and named ranges.
    dst = Workbook()
    dst.epoch = ws.parent.epoch
    new = dst.active
    new.title = TABS[0]
    new.sheet_format = copy(ws.sheet_format)
    new.sheet_view.showGridLines = ws.sheet_view.showGridLines
    new.freeze_panes = ws.freeze_panes
    for ix, old in ws.row_dimensions.items():
        row = new.row_dimensions[ix]
        row.height = old.height
        if old.has_style:
            copy_style(old, row)
    for ix, old in ws.column_dimensions.items():
        if old.min > 5:
            continue
        dim = new.column_dimensions[ix]
        dim.min, dim.max = old.min, min(old.max, 5)
        dim.width, dim.bestFit = old.width, old.bestFit
        if old.has_style:
            copy_style(old, dim)
    for (row, col), old in ws._cells.items():
        if col > 5 or (old.value is None and not old.has_style):
            continue
        cell = new.cell(row, col)
        cell.value = old.value
        cell.data_type = old.data_type  # Keep literal text starting with "=" as text.
        copy_style(old, cell)
    for area in ws.merged_cells.ranges:
        new.merge_cells(str(area))
    return dst


def header(ws, titles, widths, color):
    ws.sheet_view.showGridLines = False
    ws.sheet_properties.tabColor = color
    ws.freeze_panes = "A2"
    ws.row_dimensions[1].height = 30
    for index, label in enumerate(titles, 1):
        ws.column_dimensions[get_column_letter(index)].width = widths[index - 1]
        cell = ws.cell(1, index, label)
        cell.font = Font(name="微软雅黑", size=11, bold=True, color="FFFFFFFF")
        cell.alignment = Alignment(horizontal="center", vertical="center")
        cell.fill = PatternFill("solid", fgColor=color)


def verify(original, saved, heights):
    if tuple(saved.sheetnames) != TABS:
        raise ValueError("回读时工作表清单不符")
    for tab, labels in zip(TABS[1:], (SOURCE_HEADERS, LOG_HEADERS)):
        if [c.value for c in saved[tab][1]] != list(labels) or saved[tab].max_row != 1:
            raise ValueError(f"{tab} 的表头或行数不符")
    main = saved.active
    if (main.max_column != 5 or original.merged_cells != main.merged_cells
            or original.freeze_panes != main.freeze_panes):
        raise ValueError("回读时列数、合并区域或冻结行列不符")
    # Excel serializes dimensions to a limited number of significant digits.
    for ix, dim in original.row_dimensions.items():
        h = main.row_dimensions[ix].height
        expected = heights.get(ix, dim.height)
        if h != expected and (h is None or expected is None or not isclose(h, expected)):
            raise ValueError(f"第 {ix} 行行高不符")
    for ix, dim in original.column_dimensions.items():
        if dim.min <= 5 and not isclose(dim.width, main.column_dimensions[ix].width):
            raise ValueError(f"{ix} 列列宽不符")
    for key, old in original._cells.items():
        if old.column > 5 or (old.value is None and not old.has_style):
            continue
        new = main.cell(*key)
        if opaque(old.value) != new.value or (old.value is not None and old.data_type != new.data_type):
            raise ValueError(f"{old.coordinate} 的原值、富文本或公式回读不符")
        if any(copy(getattr(old, attr)) != copy(getattr(new, attr)) for attr in STYLE):
            raise ValueError(f"{old.coordinate} 的样式回读不符")


def numeric_cache(source, ws):
    """Carry only numeric results for inspected formulas, never cached strings from other tabs."""
    formulas = {key: c.coordinate for key, c in ws._cells.items() if c.data_type == "f"}
    if not formulas:
        return {}
    cache = {}
    wb = load_workbook(source, read_only=True, data_only=True, keep_links=False)
    try:
        rows = wb[ws.title].iter_rows(max_row=max(formulas)[0], max_col=5, values_only=True)
        for i, row in enumerate(rows, 1):
            for j, val in enumerate(row, 1):
                pos = formulas.get((i, j))
                if not pos or val is None:
                    continue
                try:
                    number = Decimal(str(val))
                except InvalidOperation:
                    continue
                if number.is_finite():
                    cache[pos] = number
    finally:
        wb.close()
    return cache


def destination(path):
    path = Path(path)
    if path.suffix.lower() != ".xlsx":
        raise ValueError("目标应是新的 .xlsx 文件")
    if path.exists():
        raise FileExistsError("目标已存在，请改用新文件名")
    return path


def write_new(wb, original, target, cache=None):
    header(wb.create_sheet(TABS[1]), SOURCE_HEADERS,
           [24, 44, 20, 46, 28, 34, 24, 16, 27, 23], "FF136E68")
    header(wb.create_sheet(TABS[2]), LOG_HEADERS,
           [27, 23, 24, 26, 16, 48, 48, 38, 16, 26], "FF344B72")
    stream, heights, cache = serialize(wb, cache)
    if cache:
        values = load_workbook(stream, data_only=True).active
        for pos, expected in cache.items():
            if values[pos].value is None or not isclose(values[pos].value, expected):
                raise ValueError(f"{pos} 的公式缓存回读不符")
    saved = load_workbook(stream, rich_text=True)
    verify(original, saved, heights)
    # Create exclusively only after validating the full serialized workbook.
    with target.open("xb") as output:
        output.write(stream.getbuffer())
    return {
        "sheets": saved.sheetnames,
        "rows": saved.active.max_row,
        "formulas": sum(c.data_type == "f" for c in saved.active._cells.values()),
        "merges": len(saved.active.merged_cells.ranges),
    }


def migrate(source, target):
    target = destination(target)
    source = Path(source)
    if source.suffix.lower() != ".xlsx":
        raise ValueError("请提供语雀导出的 .xlsx 文件")
    with ZipFile(source) as archive:
        if any(p.startswith(("xl/externalLinks/", "xl/vbaProject", "xl/connections.xml"))
               for p in archive.namelist()):
            raise ValueError("原表含外部连接或宏，请先隔离依赖")
    book = load_workbook(source, rich_text=True, keep_links=False)
    selected = [s for s in book.worksheets if s.title.strip() == TABS[0]]
    if len(selected) != 1 or selected[0].title != TABS[0]:
        raise ValueError("需要名称唯一且准确的「装修」工作表")
    ws = selected[0]
    validate(ws)
    return write_new(isolate(ws), ws, target, numeric_cache(source, ws))


def make_demo(target):
    """Build a synthetic sample for offline integration tests."""
    target = destination(target)
    wb = Workbook()
    ws = wb.active
    ws.title = TABS[0]
    blue = "FF157CE3"
    header(ws, MAIN_HEADERS, [15, 20, 15, 15, 68], blue)
    ws.append(["客厅", "灯", None, None, None])
    ws["E2"] = CellRichText(TextBlock(InlineFont(b=True), "显色指数"), " ≥95")
    ws.append(["合计", None, "=SUM(C2:C2)", "=SUM(D2:D2)"])
    ws.append(["合计"])
    for col in range(1, 6):
        cell = ws.cell(4, col)
        cell.fill = PatternFill("solid", fgColor=blue)
        cell.font = Font(name="微软雅黑", bold=True, color="FFFFFFFF")
    groups = [
        (5, "推荐", "样例方案", "FF008F61"),
        (7, "防范在先", "吊顶轻钢龙骨照片", "FFE57208"),
        (9, "狗都不使", "样例排除项", "FFD83E4B"),
    ]
    for first, label, note, color in groups:
        ws.merge_cells(start_row=first, end_row=first + 1, start_column=1, end_column=4)
        for col, text in ((1, label), (5, note)):
            cell = ws.cell(first, col, text)
            cell.font = Font(name="微软雅黑", size=12 if col == 1 else 11,
                             color=color, bold=col == 1, strike=first == 9)
    for row in ws.iter_rows(min_row=2, max_row=10, max_col=5):
        ws.row_dimensions[row[0].row].height = 30 if row[0].row == 2 else 24
        for cell in row:
            if cell.value is not None:
                cell.alignment = Alignment(horizontal="left" if cell.column == 5 else "center",
                                           vertical="center", wrap_text=True)
    return write_new(wb, ws, target)


def main():
    parser = argparse.ArgumentParser(description="仅在本机提取「装修」并建立两个空白辅助表")
    parser.add_argument("--demo", action="store_true", help="生成脱敏演示文件，无需源文件")
    parser.add_argument("source", nargs="?", help="语雀导出的 .xlsx 文件")
    parser.add_argument("target", help="新文件路径，不能覆盖现有文件")
    args = parser.parse_args()
    if args.demo == bool(args.source):
        parser.error("请指定原表和目标表，或使用 --demo 目标.xlsx")
    try:
        result = make_demo(args.target) if args.demo else migrate(args.source, args.target)
    except (OSError, ValueError, BadZipFile) as exc:
        parser.exit(1, f"迁移未完成，{exc}\n")
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
