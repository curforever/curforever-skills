"""Exercise the Feishu wire protocol entirely in memory."""
import json
import sys
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from feishu import Feishu, FeishuError


URL = "https://demo.feishu.cn/sheets/Ab12xY?sheet=ignored&source=ignored"
BASE = "/open-apis/sheets/v2/spreadsheets/Ab12xY/"
AUTH = {"code": 0, "tenant_access_token": "mock.jwt.value", "expire": 7200}
OK = {"code": 0, "data": {}}


def response(obj, status=200):
    body = obj if isinstance(obj, bytes) else json.dumps(obj).encode()
    return Mock(status=status, read=Mock(return_value=body))


class FeishuTests(unittest.TestCase):
    def setUp(self):
        self.https = self.enterContext(patch("feishu.HTTPSConnection"))
        self.connection = self.https.return_value
        self.client = Feishu("app", "private-test-key", URL)

    def fixtures(self, *items):
        self.connection.getresponse.side_effect = [response(AUTH), *items]

    def request(self, index=-1):
        return self.connection.request.call_args_list[index].args

    def payload(self, index=-1):
        return json.loads(self.request(index)[2])

    def test_only_direct_feishu_links(self):
        for url in ("http://a.feishu.cn/sheets/X", "https://a.feishu.cn.evil/sheets/X",
                    "https://{}@evil/sheets/X".format("a.feishu.cn"),
                    "https://{}@a.feishu.cn/sheets/X".format("evil"),
                    "https://a.feishu.cn/wiki/X", "https://a.feishu.cn/sheets/A%2FB",
                    "https://a.feishu.cn:8888/sheets/X", "https://a.feishu.cn/sheets/X/.."):
            with self.subTest(url=url), self.assertRaises(ValueError):
                Feishu("app", "private-test-key", url)
        self.https.assert_not_called()

    def test_login_and_one_based_sheet_metadata(self):
        sheets = [{"sheetId": "Ab12", "title": "装修", "rowCount": 99, "columnCount": 20,
                   "merges": [{"startRowIndex": 38, "startColumnIndex": 0,
                               "rowCount": 7, "columnCount": 4}]},
                  {"sheetId": "Cd34", "title": "来源", "rowCount": 1, "columnCount": 1}]
        self.fixtures(response({"code": 0, "data": {"sheets": sheets}}))
        self.assertEqual(self.client.sheets(), [
            {"sheet_id": "Ab12", "title": "装修", "row_count": 99, "column_count": 20,
             "merges": [[39, 1, 45, 4]]},
            {"sheet_id": "Cd34", "title": "来源", "row_count": 1, "column_count": 1,
             "merges": []}])
        hosts = [c.args[0] for c in self.https.call_args_list]
        self.assertEqual(hosts, ["open.feishu.cn", "open.feishu.cn"])
        method, path, body, headers = self.request(0)
        self.assertEqual((method, path), ("POST", "/open-apis/auth/v3/tenant_access_token/internal"))
        self.assertEqual(json.loads(body), {"app_id": "app", "app_secret": "private-test-key"})
        self.assertNotIn("Authorization", headers)
        self.assertEqual(self.request()[:2], ("GET", BASE + "metainfo"))
        self.assertEqual(self.request()[3]["Authorization"], "Bearer mock.jwt.value")

    def test_read_and_write_preserve_rich_text_numbers_and_formulas(self):
        rich = [{"type": "text", "text": "尺寸", "segmentStyle": {"bold": True}},
                {"type": "text", "text": "≤ 55 cm"}]
        rows = [[rich, 2500, {"type": "formula", "text": "=B1+B2"}]]
        self.fixtures(response({"code": 0, "data": {"valueRange": {"values": rows}}}),
                      response(OK), response({"code": 0, "data": {"valueRange": {"range": ""}}}))
        self.assertEqual(self.client.read("Ab", "A1:C1"), rows)
        self.assertEqual(self.request()[:2], ("GET", BASE + "values/Ab!A1:C1?valueRenderOption=Formula"))
        self.client.write("Ab", "A1:C1", rows)
        self.assertEqual(self.request()[:2], ("PUT", BASE + "values"))
        self.assertEqual(self.payload(), {"valueRange": {"range": "Ab!A1:C1", "values": rows}})
        self.assertEqual(self.client.read("Ab", "D1"), [])
        self.assertEqual(self.connection.request.call_count, 4)

    def test_insert_zero_based_half_open_height_one_based_inclusive(self):
        self.fixtures(response(OK), response(OK))
        self.client.insert("Ab", 4, 2)
        self.assertEqual(self.request()[:2], ("POST", BASE + "insert_dimension_range"))
        self.assertEqual(self.payload(), {"inheritStyle": "BEFORE", "dimension": {
            "sheetId": "Ab", "majorDimension": "ROWS", "startIndex": 3, "endIndex": 5}})
        self.client.height("Ab", 4, 5, 35)
        self.assertEqual(self.request()[:2], ("PUT", BASE + "dimension_range"))
        self.assertEqual(self.payload(), {"dimensionProperties": {"fixedSize": 35}, "dimension": {
            "sheetId": "Ab", "majorDimension": "ROWS", "startIndex": 4, "endIndex": 5}})

    def test_extend_sheet_at_end_without_moving_last_row(self):
        self.fixtures(response({"code": 0, "data": {"addCount": 2, "majorDimension": "ROWS"}}))
        self.client.append_rows("Ab", 2)
        self.assertEqual(self.request()[:2], ("POST", BASE + "dimension_range"))
        self.assertEqual(self.payload(), {"dimension": {"sheetId": "Ab", "majorDimension": "ROWS",
                                                       "length": 2}})

    def test_extend_requires_confirmed_row_count(self):
        for count in (0, -1, 5001, 1.1, True):
            with self.subTest(count=count), self.assertRaises(ValueError):
                self.client.append_rows("Ab", count)
        self.https.assert_not_called()
        self.fixtures(response({"code": 0, "data": {"addCount": 1, "majorDimension": "ROWS"}}))
        with self.assertRaises(FeishuError):
            self.client.append_rows("Ab", 2)
        self.assertEqual(self.connection.request.call_count, 2)

    def test_link_cell_and_formula_are_distinct_from_text(self):
        self.fixtures(response(OK))
        url = "https://www.bilibili.com/video/BV1demo8xyz3?p=2"
        link = {"type": "url", "text": url, "link": url}
        label = [{"type": "text", "text": "=not-a-formula"}]
        formula = {"type": "formula", "text": "=SUM(C2:C36)"}
        self.client.write("Ab", "A1:C1", [[[link], label, formula]])
        self.assertEqual(self.payload()["valueRange"]["values"], [[link, label, formula]])

    def test_impossible_merges_or_unexpected_tab_type_fail_closed(self):
        area = {"startRowIndex": 0, "startColumnIndex": 0, "rowCount": 3, "columnCount": 4}
        base = {"sheetId": "X", "title": "装修", "rowCount": 2, "columnCount": 5}
        for changes in ({"merges": [area]}, {"blockInfo": {"blockType": "bitable"}},
                        {"rowCount": "2"}, {"merges": "unknown"}):
            with self.subTest(changes=changes):
                self.fixtures(response({"code": 0, "data": {"sheets": [{**base, **changes}]}}))
                with self.assertRaises(FeishuError):
                    Feishu("app", "private-test-key", URL).sheets()

    def test_merge_split_style(self):
        self.fixtures(response(OK), response(OK), response(OK))
        self.client.merge("Ab", "A39:D45")
        self.assertEqual(self.request()[:2], ("POST", BASE + "merge_cells"))
        self.assertEqual(self.payload(), {"range": "Ab!A39:D45", "mergeType": "MERGE_ALL"})
        self.client.unmerge("Ab", "A39:D45")
        self.assertEqual(self.request()[:2], ("POST", BASE + "unmerge_cells"))
        self.assertEqual(self.payload(), {"range": "Ab!A39:D45"})
        style = {"textDecoration": 2, "foreColor": "#ff0000"}
        self.client.style("Ab", "E55:E68", style)
        self.assertEqual(self.request()[:2], ("PUT", BASE + "style"))
        self.assertEqual(self.payload(), {"appendStyle": {"range": "Ab!E55:E68", "style": style}})

    def test_reject_ambiguous_targets_and_side_effects(self):
        for op, args in [(self.client.read, ("X/../", "A1")),
                         (self.client.read, ("X", "Y!B2")),
                         (self.client.write, ("X", "C2", [["a", "b"]])),
                         (self.client.write, ("X", "A1", [[{"type": "mention", "notify": True}]])),
                         (self.client.merge, ("X", "B3:A1")),
                         (self.client.height, ("X", 0, 1, 42)),
                         (self.client.insert, ("X", 1, 0))]:
            with self.subTest(op=op), self.assertRaises(ValueError):
                op(*args)
        self.https.assert_not_called()

    def test_expired_token_refreshed_once(self):
        expired = response({"code": 99991663}, 400)
        self.fixtures(expired, response({**AUTH, "tenant_access_token": "renewed"}), response(OK))
        self.client.insert("X", 1)
        self.assertEqual(self.request()[3]["Authorization"], "Bearer renewed")
        self.assertEqual(self.connection.request.call_count, 4)

    def test_refresh_is_bounded_even_if_second_token_fails(self):
        rejected = response({"code": 99991663, "msg": "private-test-key"}, 401)
        self.fixtures(rejected, response(AUTH), rejected)
        with self.assertRaisesRegex(FeishuError, "99991663"):
            self.client.sheets()
        self.assertEqual(self.connection.request.call_count, 4)

    def test_refresh_before_local_expiry(self):
        self.fixtures(response(OK), response({**AUTH, "tenant_access_token": "new"}), response(OK))
        with patch("feishu.monotonic", side_effect=[0, 7190, 7190]):
            self.client.insert("Ab", 1)
            self.client.insert("Ab", 2)
        self.assertEqual(self.request()[3]["Authorization"], "Bearer new")

    def test_missing_data_is_not_an_empty_sheet(self):
        for data in (None, {}, {"valueRange": {}}, {"valueRange": {"values": ["flat"]}},
                     {"valueRange": {"values": [["x"]], "range": "Other!A1:A1"}},
                     {"spreadsheetToken": "Other", "valueRange": {"values": [["x"]]}}):
            with self.subTest(data=data):
                self.fixtures(response({"code": 0, "data": data}))
                with self.assertRaises(FeishuError):
                    Feishu("app", "private-test-key", URL).read("Ab", "A1")

    def test_permission_and_auth_errors_do_not_leak_secrets(self):
        leak = "private-test-key mock.jwt.value"
        self.fixtures(response({"code": 1310213, "msg": leak}, 400))
        with self.assertRaisesRegex(FeishuError, "权限") as failure:
            self.client.sheets()
        self.assertNotIn("mock.jwt.value", str(failure.exception))
        self.assertEqual(self.connection.request.call_count, 2)
        self.connection.getresponse.side_effect = [response({"code": 20002, "error_description": leak}, 400)]
        with self.assertRaisesRegex(FeishuError, "20002") as failure:
            Feishu("app", "private-test-key", URL).sheets()
        self.assertNotIn("private-test-key", str(failure.exception))

    def test_unconfirmed_write_never_replayed(self):
        for item in (response(b"invalid"), response(OK, 302), response(OK, 503),
                     TimeoutError("mock.jwt.value")):
            with self.subTest(item=item):
                self.connection.request.reset_mock()
                self.fixtures(item)
                with self.assertRaises(FeishuError) as failure:
                    Feishu("app", "private-test-key", URL).insert("X", 4)
                self.assertNotIn("mock.jwt.value", str(failure.exception))
                self.assertEqual(self.connection.request.call_count, 2)
