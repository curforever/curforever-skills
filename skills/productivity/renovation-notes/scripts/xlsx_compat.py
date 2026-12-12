"""Build importable XLSX files from isolated workbooks without losing rich text."""

from copy import deepcopy
from decimal import Decimal
from io import BytesIO
import re
from xml.etree import ElementTree as ET
from zipfile import ZIP_DEFLATED, ZipFile

from openpyxl.cell.rich_text import CellRichText, TextBlock


SHEET = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
OFFICE = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
RELS = "http://schemas.openxmlformats.org/package/2006/relationships"
TYPES = "http://schemas.openxmlformats.org/package/2006/content-types"
N = "{" + SHEET + "}"
SPACE = "{http://www.w3.org/XML/1998/namespace}space"
TOTAL = re.compile(r"=SUM\(\$?([CD])\$?([1-9]\d*):\$?\1\$?([1-9]\d*)\)", re.I)


def opaque(value):
    """Only force the alpha byte of explicit run colors, leaving inherited colors alone."""
    if isinstance(value, CellRichText):
        value = deepcopy(value)
        for run in value:
            if isinstance(run, TextBlock) and run.font.color and run.font.color.type == "rgb":
                run.font.color.rgb = "FF" + run.font.color.rgb[-6:]
    return value


def prepare(ws):
    """Preserve the header and blank rows. Grow other rows only if necessary."""
    heights = {}
    default = ws.sheet_format.defaultRowHeight or 15
    for c in ws._cells.values():
        if isinstance(c.value, CellRichText):
            c.value = opaque(c.value)
        if c.row == 1 or c.data_type != "s" or not c.value:
            continue
        required = min(409, 15.5 * (str(c.value).count("\n") + 1) + 6)
        dim = ws.row_dimensions.get(c.row)
        if required > (dim.height if dim and dim.height else default):
            ws.row_dimensions[c.row].height = heights[c.row] = required
    return heights


def _budget(ws):
    """Excel SUM over a range ignores literal text, blanks and booleans."""
    totals = {}
    for c in ws._cells.values():
        if c.column not in (3, 4) or c.data_type != "f" or not isinstance(c.value, str):
            continue
        match = TOTAL.fullmatch("".join(c.value.split()))
        if not match or match[1].upper() != c.column_letter:
            continue
        first, last = int(match[2]), int(match[3])
        if not 1 <= first <= last < c.row:
            continue
        total = Decimal(0)
        for cell in ws._cells.values():
            if cell.column != c.column or not first <= cell.row <= last or cell.value is None:
                continue
            if cell.data_type in ("s", "b", "inlineStr"):
                continue
            if cell.data_type != "n":
                break  # Defer complex expressions to Excel, never guess a result.
            total += Decimal(str(cell.value))
        else:
            totals[c.coordinate] = total
    return totals


def _xml(root, namespace):
    ET.register_namespace("", namespace)
    ET.register_namespace("r", OFFICE)
    return ET.tostring(root, encoding="utf-8", xml_declaration=True)


def _worksheet(data, strings, index, cache):
    ET.register_namespace("", SHEET)
    root = ET.fromstring(data)
    count = 0
    for cell in root.iter(N + "c"):
        ref = cell.get("r")
        if ref in cache and cell.find(N + "f") is not None:
            cell.find(N + "v").text = str(cache[ref])
        if cell.get("t") != "inlineStr":
            continue
        inline = cell.find(N + "is")
        if inline is None:  # An explicitly cleared cell. Keep its style and address.
            cell.attrib.pop("t")
            continue
        cell.remove(inline)
        inline.tag = N + "si"
        for t in inline.iter(N + "t"):
            value = t.text or ""
            if value.strip() != value or "\n" in value:
                t.set(SPACE, "preserve")
        # Text alone is not a sufficient key. Equal text can have different runs.
        key = ET.tostring(inline, encoding="utf-8")
        if key not in index:
            index[key] = len(index)
            strings.append(inline)
        cell.set("t", "s")
        ET.SubElement(cell, N + "v").text = str(index[key])
        count += 1
    return _xml(root, SHEET), count


def serialize(wb, cache=None):
    """Rebuild the string table from this new archive, never copy the source SST."""
    if wb.sheetnames != ["装修", "视频来源", "更新记录"]:
        raise ValueError("仅可保存隔离后的装修三表副本")
    heights = prepare(wb["装修"])
    cache = {**(cache or {}), **_budget(wb["装修"])}
    raw, result = BytesIO(), BytesIO()
    wb.save(raw)
    strings = ET.Element(N + "sst")
    index, count = {}, 0
    with ZipFile(raw) as source, ZipFile(result, "w", ZIP_DEFLATED) as dest:
        if "xl/sharedStrings.xml" in source.namelist():
            raise ValueError("写入器已生成共享字符串，需核对 openpyxl 版本")
        for name in source.namelist():
            data = source.read(name)
            if re.fullmatch(r"xl/worksheets/sheet[123]\.xml", name):
                data, n = _worksheet(data, strings, index, cache if name.endswith("/sheet1.xml") else {})
                count += n
            elif name == "xl/_rels/workbook.xml.rels":
                root = ET.fromstring(data)
                ids = {r.get("Id") for r in root}
                rid = next(f"rId{n}" for n in range(1, len(ids)+2) if f"rId{n}" not in ids)
                ET.SubElement(root, "{" + RELS + "}Relationship", {
                    "Id": rid, "Type": OFFICE + "/sharedStrings", "Target": "sharedStrings.xml"})
                data = _xml(root, RELS)
            elif name == "[Content_Types].xml":
                root = ET.fromstring(data)
                ET.SubElement(root, "{" + TYPES + "}Override", {
                    "PartName": "/xl/sharedStrings.xml",
                    "ContentType": "application/vnd.openxmlformats-officedocument.spreadsheetml.sharedStrings+xml"})
                data = _xml(root, TYPES)
            dest.writestr(name, data)
        strings.set("count", str(count))
        strings.set("uniqueCount", str(len(index)))
        dest.writestr("xl/sharedStrings.xml", _xml(strings, SHEET))
    return result, heights, cache
