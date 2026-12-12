"""Feishu Sheets v2 for one configured spreadsheet. All public row numbers start at 1."""
import json
import re
from http.client import HTTPException, HTTPSConnection
from time import monotonic
from urllib.parse import urlsplit


class FeishuError(RuntimeError):
    """Messages are safe to show. Never include a request, URL or response body."""


_AUTH_PATH = "/open-apis/auth/v3/tenant_access_token/internal"
_EXPIRED = {20005, 20013, 99991663, 99991665, 99991677}
_DENIED = {1310213, 99991672, 99991676, 99991679}


def _exchange(method, path, payload=None, token=None):
    # Only a fixed TLS endpoint. http.client never follows redirect responses.
    headers = {"Content-Type": "application/json; charset=utf-8"}
    if token:
        headers["Authorization"] = "Bearer " + token
    body = None if payload is None else json.dumps(
        payload, allow_nan=False, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    conn = HTTPSConnection("open.feishu.cn", timeout=30)
    try:
        conn.request(method, path, body, headers)
        reply = conn.getresponse()
        status = reply.status
        if status == 403:
            raise FeishuError("飞书权限不足，请检查应用授权及目标表格的编辑权限（HTTP 403）。")
        if 300 <= status < 400 or status >= 500:
            raise FeishuError(f"飞书请求未获确认（HTTP {status}），请先回读核对。")
        result = json.loads(reply.read())
    except (OSError, HTTPException, ValueError, RecursionError):
        raise FeishuError("飞书网络或响应异常，若已尝试写入，请先回读核对。") from None
    finally:
        conn.close()
    if not isinstance(result, dict) or type(result.get("code")) is not int:
        raise FeishuError("飞书响应缺少有效状态码，请先回读核对。")
    code = result["code"]
    if code in _DENIED:
        raise FeishuError(f"飞书权限不足（{code}），请检查应用授权及目标表格的编辑权限。")
    if status >= 400 and not (status in {400, 401} and code in _EXPIRED):
        raise FeishuError(f"飞书请求被拒绝（HTTP {status}，错误码 {code}）。")
    return result


def _sheet_id(sid):
    if not isinstance(sid, str) or not re.fullmatch(r"[A-Za-z0-9_-]+", sid):
        raise ValueError("无效的飞书工作表 ID。")
    return sid


def _column(letters):
    n = 0
    for letter in letters:
        n = n * 26 + ord(letter) - 64
    return n


def _range(sid, a1, rows=None):
    """Build only bounded local cell ranges, never cross-sheet references."""
    cell = r"([A-Z]{1,3})([1-9][0-9]{0,6})"
    m = re.fullmatch(cell + "(?::" + cell + ")?", a1.upper())
    if not m:
        raise ValueError("请指定单元格或矩形范围，例如 E5 或 A1:E100。")
    c, r, end_c, end_r = m.groups()
    end_c, end_r = end_c or c, end_r or r
    height = int(end_r) - int(r) + 1
    width = _column(end_c) - _column(c) + 1
    if min(height, width) < 1:
        raise ValueError("单元格范围的起点不能超过终点。")
    if rows is not None:
        if len(rows) != height or any(not isinstance(row, list) or len(row) != width for row in rows):
            raise ValueError("写入数据与指定区域的行列数不一致。")
        if height > 5000 or width > 100:
            raise ValueError("单次写入超出飞书的 5000 行或 100 列限制。")
    return f"{_sheet_id(sid)}!{c}{r}:{end_c}{end_r}"


def _check_value(value):
    # Feishu mention values can notify people or grant access to the workbook.
    if isinstance(value, dict):
        if value.get("type") not in {"text", "url", "formula"}:
            raise ValueError("不支持此飞书单元格类型。")
    elif isinstance(value, (list, tuple)):
        for part in value:
            _check_value(part)


def _wire_value(value):
    _check_value(value)
    # A dedicated link cell takes a URL object. Preserve arrays of text runs
    # for partial formatting and explicitly typed, formula-like plain text.
    if (isinstance(value, list) and len(value) == 1 and isinstance(value[0], dict)
            and value[0].get("type") == "url"):
        return value[0]
    return value


def _dimension(sid, start, end):
    return {"sheetId": _sheet_id(sid), "majorDimension": "ROWS",
            "startIndex": start, "endIndex": end}


def _metadata(sheet):
    if sheet.get("blockInfo"):
        raise FeishuError("目标电子表格含非工作表页面，请核对迁移副本。")
    rows, cols = sheet["rowCount"], sheet["columnCount"]
    if type(rows) is not int or type(cols) is not int or min(rows, cols) < 1:
        raise FeishuError("飞书工作表尺寸异常。")
    merges = []
    for area in sheet.get("merges") or []:
        r, c = area["startRowIndex"], area["startColumnIndex"]
        h, w = area["rowCount"], area["columnCount"]
        if (not all(type(n) is int for n in (r, c, h, w)) or
                min(r, c) < 0 or min(h, w) < 1 or r + h > rows or c + w > cols):
            raise FeishuError("飞书合并区域坐标异常。")
        merges.append([r + 1, c + 1, r + h, c + w])
    return {"sheet_id": _sheet_id(sheet["sheetId"]), "title": sheet["title"],
            "row_count": rows, "column_count": cols, "merges": merges}


class Feishu:
    def __init__(self, app_id: str, app_secret: str, url: str):
        try:
            parsed = urlsplit(url)
        except ValueError:
            raise ValueError("无效的飞书电子表格链接。") from None
        match = re.fullmatch(r"/sheets/([A-Za-z0-9]+)/?", parsed.path)
        if (parsed.scheme != "https" or not match or
                not re.fullmatch(r"(?:[a-z0-9-]+\.)*feishu\.cn", parsed.netloc.lower())):
            raise ValueError("请使用飞书电子表格的 HTTPS 直链（/sheets/），不接受知识库链接。")
        if not app_id or not app_secret:
            raise ValueError("缺少飞书自建应用凭据。")
        self._spreadsheet = match[1]
        self._base = "/open-apis/sheets/v2/spreadsheets/" + self._spreadsheet + "/"
        self._credentials = {"app_id": app_id, "app_secret": app_secret}
        self._token = None
        self._renew_at = 0

    def _login(self):
        result = _exchange("POST", _AUTH_PATH, self._credentials)
        token = result.get("tenant_access_token")
        ttl = result.get("expire")
        if (result["code"] or not isinstance(token, str) or not re.fullmatch(r"[!-~]+", token)
                or type(ttl) is not int or ttl <= 0):
            raise FeishuError(f"飞书自建应用认证失败（错误码 {result['code']}）。")
        self._token = token
        self._renew_at = monotonic() + max(0, ttl - 60)

    def _call(self, method, endpoint, payload=None):
        if self._token is None or monotonic() >= self._renew_at:
            self._login()
        path = self._base + endpoint
        result = _exchange(method, path, payload, self._token)
        # Retry only a definitive auth rejection. In particular, never replay
        # insert_dimension_range after transport errors or unknown outcomes.
        if result["code"] in _EXPIRED:
            self._login()
            result = _exchange(method, path, payload, self._token)
        if result["code"]:
            raise FeishuError(f"飞书操作失败（错误码 {result['code']}）。")
        data = result.get("data")
        if not isinstance(data, dict):
            raise FeishuError("飞书未返回操作结果，请先回读核对。")
        if data.get("spreadsheetToken", self._spreadsheet) != self._spreadsheet:
            raise FeishuError("飞书返回的电子表格与配置不一致，请先核对目标。")
        return data

    def sheets(self) -> list[dict]:
        # v2 provides merge sizes, avoiding ambiguity about inclusive endpoints.
        data = self._call("GET", "metainfo")
        try:
            return [_metadata(sheet) for sheet in data["sheets"]]
        except (KeyError, ValueError, AttributeError, TypeError):
            raise FeishuError("飞书工作表元数据不完整。") from None

    def read(self, sid, a1) -> list[list]:
        region = _range(sid, a1)
        data = self._call("GET", f"values/{region}?valueRenderOption=Formula")
        area = data.get("valueRange")
        if not isinstance(area, dict) or area.get("majorDimension", "ROWS") != "ROWS":
            raise FeishuError("飞书未返回有效的行数据。")
        location = area.get("range")
        if location and (not isinstance(location, str) or not location.startswith(sid + "!")):
            raise FeishuError("飞书返回的工作表与请求不一致，请先核对目标。")
        rows = area.get("values")
        if rows is None and area.get("range") == "":
            return []
        if not isinstance(rows, list) or not all(isinstance(row, list) for row in rows):
            raise FeishuError("飞书单元格数据不完整。")
        return rows

    def write(self, sid, a1, rows):
        region = _range(sid, a1, rows)
        values = [[_wire_value(cell) for cell in row] for row in rows]
        self._call("PUT", "values", {"valueRange": {"range": region, "values": values}})

    def append_rows(self, sid, count):
        """Add blank rows after the last grid row without shifting any entries."""
        if type(count) is not int or not 1 <= count <= 5000:
            raise ValueError("末尾新增行数须为 1 至 5000 的整数。")
        result = self._call("POST", "dimension_range", {
            "dimension": {"sheetId": _sheet_id(sid), "majorDimension": "ROWS", "length": count}})
        if result.get("majorDimension") != "ROWS" or result.get("addCount") != count:
            raise FeishuError("飞书未确认新增行数，请先回读工作表尺寸。")

    def insert(self, sid, before, count=1):
        if type(before) is not int or before < 1 or type(count) is not int or not 1 <= count <= 5000:
            raise ValueError("无效的插入位置或行数。")
        # Insert uses zero-based [start, end). Updating height uses 1-based [start, end].
        self._call("POST", "insert_dimension_range", {
            "dimension": _dimension(sid, before - 1, before - 1 + count), "inheritStyle": "BEFORE"})

    def merge(self, sid, a1):
        self._call("POST", "merge_cells", {"range": _range(sid, a1), "mergeType": "MERGE_ALL"})

    def unmerge(self, sid, a1):
        self._call("POST", "unmerge_cells", {"range": _range(sid, a1)})

    def style(self, sid, a1, style_dict):
        self._call("PUT", "style", {"appendStyle": {"range": _range(sid, a1), "style": style_dict}})

    def height(self, sid, first, last, pixels):
        if (not all(type(n) is int and n > 0 for n in (first, last, pixels))
                or not 1 <= last - first + 1 <= 5000):
            raise ValueError("无效的行高或行号。")
        self._call("PUT", "dimension_range", {"dimension": _dimension(sid, first, last),
                                              "dimensionProperties": {"fixedSize": pixels}})
