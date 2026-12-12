"""Offline Sheets adapter for a disposable, migrated .xlsx copy. Never opens a live URL."""
from contextlib import contextmanager
from copy import copy
from hashlib import sha256
from io import BytesIO
import os
from pathlib import Path
import re
import tempfile
from urllib.parse import urlsplit

from openpyxl import load_workbook
from openpyxl.cell.cell import MergedCell
from openpyxl.cell.rich_text import CellRichText, TextBlock
from openpyxl.cell.text import InlineFont
from openpyxl.formula import Tokenizer
from openpyxl.styles import PatternFill
from openpyxl.utils import range_boundaries
from openpyxl.worksheet.cell_range import CellRange

from migrate import TABS, check_formula
from xlsx_compat import serialize


def _rect(a1):
    a1 = a1.upper()
    if not re.fullmatch(r"[A-Z]{1,3}[1-9][0-9]{0,6}(:[A-Z]{1,3}[1-9][0-9]{0,6})?", a1):
        raise ValueError("仅支持同一工作表内的 A1 区域")
    x, y, right, bottom = range_boundaries(a1)
    if not (x <= right <= 16384 and y <= bottom <= 1048576):
        raise ValueError("单元格范围无效")
    return x, y, right, bottom


def _run(part):
    if isinstance(part, str):
        return {"type": "text", "text": part}
    font = part.font
    style = {}
    for key, attr in (("bold", "b"), ("italic", "i"), ("strikeThrough", "strike"),
                      ("underline", "u"), ("fontSize", "sz")):
        val = getattr(font, attr)
        if val:
            style[key] = val if key == "fontSize" else True
    if font.color and font.color.type == "rgb":
        style["foreColor"] = "#" + font.color.rgb[-6:]
    return {"type": "text", "text": part.text, "segmentStyle": style}


def _value(cell):
    if cell is None:
        return None
    if cell.hyperlink:
        return [{"type": "url", "text": str(cell.value or ""), "link": cell.hyperlink.target}]
    if isinstance(cell.value, CellRichText):
        return [_run(part) for part in cell.value]
    return cell.value


def _rgb(value):
    if not re.fullmatch(r"#[0-9a-fA-F]{6}", value):
        raise ValueError("颜色应为 #RRGGBB")
    return "FF" + value[1:].upper()


def _set_cell(cell, value):
    if isinstance(cell, MergedCell):
        raise ValueError("不可写入合并区域的从属格")
    cell.hyperlink = None
    if isinstance(value, dict):
        value = [value]
    if isinstance(value, list):
        if len(value) == 1 and value[0].get("type") == "url":
            link = value[0]["link"]
            if urlsplit(link).scheme != "https" or not urlsplit(link).hostname:
                raise ValueError("链接仅允许 HTTPS 地址")
            cell.value = str(value[0].get("text") or link)
            cell.data_type = "s"
            cell.hyperlink = link
            return
        # Reuse original Excel runs when unchanged, preserving font family,
        # theme colors and underline variants omitted from the Sheets model.
        old = list(cell.value) if isinstance(cell.value, CellRichText) else []
        runs = []
        for part in value:
            if isinstance(part, str):
                part = {"type": "text", "text": part}
            if not isinstance(part, dict) or part.get("type") != "text":
                raise ValueError("仅允许文字和单一超链接")
            text = part["text"]
            style = part.get("segmentStyle") or {}
            match = next((i for i, obj in enumerate(old) if _run(obj) == part), None)
            sliced = next((obj for obj in old if isinstance(obj, TextBlock)
                           and text in obj.text and dict(_run(obj), text=text) == part), None)
            if match is not None:
                runs.append(old.pop(match))
            elif sliced is not None:
                runs.append(TextBlock(copy(sliced.font), text))
            elif not style:
                runs.append(text)
            else:
                f = InlineFont(b=style.get("bold"), i=style.get("italic"),
                               strike=style.get("strikeThrough"), sz=style.get("fontSize"),
                               u="single" if style.get("underline") else None,
                               color=_rgb(style["foreColor"]) if style.get("foreColor") else None)
                runs.append(TextBlock(f, text))
        value = CellRichText(runs) if runs else None
    if isinstance(value, (str, CellRichText)) and len(str(value)) > 32767:
        raise ValueError("文字超出 Excel 单元格容量")
    cell.value = value
    if isinstance(value, (str, CellRichText)):
        # Values coming from summaries and videos never become formulas.
        cell.data_type = "s"


def _moved_formula(cell, before, count):
    check_formula(cell)
    tokens = Tokenizer(cell.value)
    for item in tokens.items:
        if item.subtype != "RANGE":
            continue
        refs = item.value.split(":")
        for i, ref in enumerate(refs):
            number = re.search(r"\d+$", ref)
            row = int(number[0])
            # Inserting before a total adds to, rather than replacing, its sum.
            end_of_budget = (cell.column in (3, 4) and cell.row == before and
                             i == 1 and row == before - 1)
            if row >= before or end_of_budget:
                refs[i] = ref[:number.start()] + str(row + count)
        item.value = ":".join(refs)
    return tokens.render()


class LocalBook:
    """API-compatible working copy. Save and reopen at each write boundary."""

    def __init__(self, path):
        self.path = Path(path)
        if self.path.suffix.lower() != ".xlsx" or self.path.is_symlink():
            raise ValueError("请指定已迁移的 .xlsx 工作副本")
        self._load()

    def _load(self):
        content = self.path.read_bytes()
        self._hash = sha256(content).digest()
        self.wb = load_workbook(BytesIO(content), rich_text=True, keep_links=False)
        if tuple(self.wb.sheetnames) != tuple(TABS):
            raise ValueError("只可操作已隔离的装修三表副本")

    def save(self):
        temp = None
        try:
            with tempfile.NamedTemporaryFile(dir=self.path.parent, suffix=".xlsx", delete=False) as fh:
                temp = Path(fh.name)
                stream, _, _ = serialize(self.wb)
                fh.write(stream.getbuffer())
                fh.flush()
                os.fsync(fh.fileno())
            if sha256(self.path.read_bytes()).digest() != self._hash:
                raise RuntimeError("工作副本已被外部修改，停止覆盖，请重新读取")
            os.replace(temp, self.path)
            temp = None
            self._load()
        except OSError as exc:
            raise RuntimeError("工作副本保存失败，请检查占用与目录写权限") from exc
        finally:
            if temp is not None:
                temp.unlink(missing_ok=True)

    @contextmanager
    def _editing(self, sid):
        try:
            yield self.wb[sid]
            self.save()
        except Exception:
            self._load()
            raise

    def sheets(self):
        return [dict(sheet_id=ws.title, title=ws.title,
                     row_count=max(200, ws.max_row), column_count=ws.max_column,
                     merges=sorted([m.min_row, m.min_col, m.max_row, m.max_col]
                                   for m in ws.merged_cells.ranges))
                for ws in self.wb.worksheets]

    def read(self, sid, a1):
        x, y, right, bottom = _rect(a1)
        cells = self.wb[sid]._cells
        return [[_value(cells.get((r, c))) for c in range(x, right + 1)]
                for r in range(y, bottom + 1)]

    def write(self, sid, a1, rows):
        x, y, right, bottom = _rect(a1)
        if len(rows) != bottom - y + 1 or any(len(r) != right - x + 1 for r in rows):
            raise ValueError("写入行列数与指定区域不一致")
        with self._editing(sid) as ws:
            for row, data in enumerate(rows, y):
                for col, value in enumerate(data, x):
                    _set_cell(ws.cell(row, col), value)

    def insert(self, sid, before, count=1):
        if before < 1 or not 1 <= count <= 5000:
            raise ValueError("插入位置或行数无效")
        with self._editing(sid) as ws:
            for cell in list(ws._cells.values()):
                if cell.data_type == "f":
                    cell.value = _moved_formula(cell, before, count)
            areas = [CellRange(str(area)) for area in ws.merged_cells.ranges]
            for area in areas:
                ws.unmerge_cells(str(area))
            ws.insert_rows(before, count)
            for i in sorted((i for i in ws.row_dimensions if i >= before), reverse=True):
                dim = ws.row_dimensions.pop(i)
                dim.index = i + count
                ws.row_dimensions[dim.index] = dim
            if before > 1:
                for r in range(before, before + count):
                    ws.row_dimensions[r].height = ws.row_dimensions[before - 1].height
                    for c in range(1, ws.max_column + 1):
                        ws.cell(r, c)._style = copy(ws.cell(before - 1, c)._style)
            for area in areas:
                if area.min_row >= before:
                    area.shift(row_shift=count)
                elif before <= area.max_row:
                    area.expand(down=count)
                ws.merge_cells(str(area))
            for cell in ws._cells.values():
                if cell.hyperlink:
                    cell.hyperlink.ref = cell.coordinate

    def append_rows(self, sid, count):
        # Local spreadsheets allocate trailing rows on the first write.
        if sid not in self.wb.sheetnames or not 1 <= count <= 5000:
            raise ValueError("工作表或行数无效")

    def merge(self, sid, a1):
        x, y, right, bottom = _rect(a1)
        with self._editing(sid) as ws:
            if any(not area.isdisjoint(CellRange(a1)) for area in ws.merged_cells.ranges):
                raise ValueError("合并区域与现有合并区域重叠")
            if any(cell.value is not None and (cell.column, cell.row) != (x, y)
                   for row in ws.iter_rows(min_row=y, max_row=bottom, min_col=x, max_col=right)
                   for cell in row):
                raise ValueError("合并会丢失非空内容")
            ws.merge_cells(a1)

    def unmerge(self, sid, a1):
        _rect(a1)
        with self._editing(sid) as ws:
            ws.unmerge_cells(a1)

    def style(self, sid, a1, style_dict):
        x, y, right, bottom = _rect(a1)
        s = style_dict
        with self._editing(sid) as ws:
            for row in ws.iter_rows(min_row=y, max_row=bottom, min_col=x, max_col=right):
                for cell in row:
                    if isinstance(cell, MergedCell):
                        continue
                    font, align = copy(cell.font), copy(cell.alignment)
                    cfg = s.get("font", {})
                    for token in ("bold", "italic"):
                        if token in cfg:
                            setattr(font, token, cfg[token])
                    if cfg.get("fontSize"):
                        font.sz = float(str(cfg["fontSize"]).split("pt")[0])
                    if "foreColor" in s:
                        font.color = _rgb(s["foreColor"])
                    if "textDecoration" in s:
                        font.strike = s["textDecoration"] in (2, 3)
                        font.u = "single" if s["textDecoration"] in (1, 3) else None
                    if "backColor" in s:
                        cell.fill = PatternFill("solid", fgColor=_rgb(s["backColor"]))
                    if "wrapStrategy" in s:
                        align.wrap_text = s["wrapStrategy"] == 2
                    if "hAlign" in s:
                        align.horizontal = {0:"left", 1:"center", 2:"right"}.get(s["hAlign"])
                    if "vAlign" in s:
                        align.vertical = {0:"top", 1:"center", 2:"bottom"}.get(s["vAlign"])
                    cell.font, cell.alignment = font, align

    def height(self, sid, first, last, pixels):
        if not (0 < first <= last and pixels > 0):
            raise ValueError("行高或行号无效")
        with self._editing(sid) as ws:
            for row in range(first, last + 1):
                ws.row_dimensions[row].height = min(409, pixels * 0.75)
