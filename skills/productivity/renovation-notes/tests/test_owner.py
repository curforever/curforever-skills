"""No real CLI, account, credentials, or cloud document is used."""
import json
import os
from pathlib import Path
from subprocess import CompletedProcess, DEVNULL, TimeoutExpired
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import owner
from feishu import FeishuError


URL = "https://my.feishu.cn/sheets/Target123?sheet=Abc"
BASE = "/open-apis/sheets/v2/spreadsheets/Target123/"
STATUS = {"identity": "user", "verified": True, "brand": "feishu", "appId": "cli_demo",
          "identities": {"user": {"openId": "ou_abc", "scope": "sheets:spreadsheet"}}}
OK = {"ok": True, "identity": "user", "data": {}}


def result(data, code=0):
    return CompletedProcess([], code, json.dumps(data).encode(), b"SECRET-STDERR")


class UserTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch('settings.ai_credential',return_value=('', '未配置')))
        self.tmp = Path(self.enterContext(tempfile.TemporaryDirectory(dir="."))).resolve()
        self.enterContext(patch.dict(os.environ, {"RENOVATION_HOME": str(self.tmp),
                                                 "AIHAOJI_API_KEY": "other-key",
                                                 "LARKSUITE_CLI_CONFIG_DIR": "ignored"}))
        self.exe = self.tmp / "bin" / "lark-cli.exe"
        self.exe.parent.mkdir()
        self.exe.touch()
        (self.tmp / "lark-config").mkdir()
        self.run_cli = self.enterContext(patch("owner.subprocess.run"))

    def bind(self):
        self.run_cli.return_value = result(STATUS)
        owner.bind_user(URL)
        cmd = self.run_cli.call_args.args[0]
        self.assertEqual(cmd, [str(self.exe), "auth", "status", "--json", "--verify"])
        self.run_cli.reset_mock()
        return owner.FeishuUser(URL)

    def test_api_result_and_query(self):
        client = self.bind()
        data = {"spreadsheetToken": "Target123", "valueRange": {"values": [["原文", 12]]}}
        self.run_cli.side_effect = [result(STATUS), result({**OK, "data": data})]
        self.assertEqual(client.read("Abc", "A1:B1"), [["原文", 12]])
        args, kw = self.run_cli.call_args
        cmd = args[0]
        self.assertEqual(cmd[:4], [str(self.exe), "api", "GET", BASE + "values/Abc!A1:B1"])
        self.assertEqual(cmd[cmd.index("--as") + 1], "user")
        self.assertEqual(cmd[cmd.index("--format") + 1], "json")
        self.assertEqual(json.loads(cmd[cmd.index("--params") + 1]), {"valueRenderOption": "Formula"})
        self.assertFalse(kw.get("shell"))
        self.assertEqual(kw["stderr"], DEVNULL)
        self.assertNotIn("AIHAOJI_API_KEY", kw["env"])
        self.assertEqual(kw["env"]["LARKSUITE_CLI_CONFIG_DIR"], str(self.tmp / "lark-config"))

    def test_writes_use_utf8_stdin_never_command_line(self):
        client = self.bind()
        self.run_cli.side_effect = [result(STATUS), result(OK)]
        values = [["中文 \n | %APPDATA% & \" ; @foo <x>"]]
        client.write("Abc", "E4", values)
        args, kw = self.run_cli.call_args
        cmd = args[0]
        self.assertEqual(cmd[:4], [str(self.exe), "api", "PUT", BASE + "values"])
        self.assertEqual(cmd[cmd.index("--data") + 1], "-")
        self.assertNotIn("APPDATA", " ".join(cmd))
        self.assertEqual(json.loads(kw["input"].decode("utf-8"))["valueRange"]["values"], values)

    def test_binding_requires_verified_user_and_scope(self):
        for status in ({"identity": "bot"}, {"verified": False}, {"brand": "lark"},
                       {"identities": {"user": {"openId": "ou_a", "scope": "docs:read"}}},
                       {"identities": {"user": {"scope": "sheets:spreadsheet"}}}):
            self.run_cli.return_value = result({**STATUS, **status})
            with self.subTest(status=status), self.assertRaises(FeishuError):
                owner.bind_user(URL)

    def test_no_unbound_calls_or_silent_rebind(self):
        with self.assertRaises(FeishuError):
            owner.FeishuUser(URL).sheets()
        self.run_cli.assert_not_called()
        client = self.bind()
        for url in ("https://my.feishu.cn/sheets/Another", URL):
            self.run_cli.return_value = result({**STATUS, "appId": "cli_other"} if url == URL else STATUS)
            with self.subTest(url=url), self.assertRaises(FeishuError):
                (client if url == URL else owner.FeishuUser(url)).insert("Abc", 1)
        for call in self.run_cli.call_args_list:
            self.assertNotIn("api", call.args[0])

    def test_probe_before_pinning_is_read_only_and_fail_closed(self):
        self.run_cli.return_value = result(STATUS)
        with self.assertRaises(FeishuError):
            owner.bind_user(URL, lambda book: book.write('Abc', 'A1', [['no']]))
        self.assertFalse((self.tmp / owner._BINDING).exists())
        self.run_cli.side_effect = [result(STATUS), result(STATUS), result({}, 1)]
        with self.assertRaises(FeishuError):
            owner.bind_user(URL, lambda book: book.sheets())
        self.assertFalse((self.tmp / owner._BINDING).exists())
        self.run_cli.side_effect = [result(STATUS), result(STATUS), result({**OK, "data":{"sheets":[]}})]
        self.assertEqual(owner.bind_user(URL, lambda book: book.sheets()), [])
        self.assertTrue((self.tmp / owner._BINDING).is_file())

    def test_refuse_change_of_bound_user(self):
        self.bind()
        self.run_cli.return_value = result({**STATUS, "appId":"another"})
        with self.assertRaises(FeishuError):
            owner.bind_user(URL)

    def test_only_personal_target_with_no_bot_fallback(self):
        import notes
        with self.assertRaises(ValueError):
            notes.run(['target','https://org.feishu.cn/sheets/Other'])
        with patch('settings.feishu_config', side_effect=AssertionError):
            self.assertEqual(notes.run(['doctor'])['feishu'], '未配置')
            with self.assertRaises(FeishuError):
                notes.run(['inspect'])

    @unittest.skipUnless(os.name == 'nt', 'DPAPI')
    def test_pin_encrypted_url(self):
        import notes
        notes.run(['target',URL])
        self.assertNotIn(b'Target123', (self.tmp/'owner.dpapi').read_bytes())
        self.assertEqual(owner.target(), URL.split('?')[0])
        self.assertIn('本人授权',notes.run(['doctor'])['feishu'])
        with self.assertRaises(FeishuError):
            notes.run(['target','https://my.feishu.cn/sheets/Other'])
        with patch('owner.bind_user',return_value=dict(entries=['test'])) as bind:
            self.assertTrue(notes.run(['bind-owner'])['read'])
            bind.assert_called_once_with(owner.target(), notes.inspect)

    def test_login_rejects_without_explicit_opt_in(self):
        import personal
        self.run_cli.return_value = result({"error":{"subtype":"not_configured"}},3)
        with patch('sys.stdin.isatty',return_value=True), patch('owner.target',return_value=URL), \
                patch('builtins.input',return_value=''), patch('builtins.print'):
            self.assertEqual(personal.main(), 1)
        self.assertEqual(self.run_cli.call_count, 1)
        self.assertEqual(self.run_cli.call_args.args[0][1:], ['auth','status','--json'])

    def test_login_only_requests_sheets(self):
        import personal
        self.run_cli.side_effect = [result({"error":{"subtype":"not_configured"}},3),result({}),result({})]
        with patch('sys.stdin.isatty',return_value=True), patch('owner.target',return_value=URL), \
                patch('builtins.input',return_value='YES'),patch('builtins.print'), \
                patch('notes.run',return_value={'entries':1}) as verify:
            self.assertEqual(personal.main(), 0)
            verify.assert_called_once_with(['bind-owner'])
        self.assertEqual(self.run_cli.call_args.args[0][1:], ['auth','login','--scope','sheets:spreadsheet'])

    def test_no_raw_success_fallback_or_unknown_write_replay(self):
        client = self.bind()
        for bad in (result({"code": 0, "data": {}}), result({**OK, "identity": "bot"}),
                    result({**OK, "data": {"spreadsheetToken": "Another"}}),
                    result({"ok": False, "error": {"message": "SECRET"}}, 1),
                    TimeoutExpired("SECRET", 1), CompletedProcess([], 0, b"SECRET", b"SECRET")):
            self.run_cli.reset_mock()
            self.run_cli.side_effect = [result(STATUS), bad]
            with self.subTest(bad=bad), self.assertRaises(FeishuError) as caught:
                client.insert("Abc", 1)
            self.assertNotIn("SECRET", str(caught.exception))
            self.assertNotIn("Target123", str(caught.exception))
            self.assertEqual(self.run_cli.call_count, 2)

    def test_no_arbitrary_path_or_executable(self):
        with self.assertRaises(ValueError):
            owner.FeishuUser("https://my.feishu.cn.evil/sheets/Bad")
        client = self.bind()
        for endpoint in ("../../auth", "/open-apis/drive", "values/a!A1?evil", "values/a!A1:B2&x"):
            with self.subTest(endpoint=endpoint), self.assertRaises(FeishuError):
                client._call("GET", endpoint)
        self.run_cli.assert_not_called()
        self.exe.rename(self.exe.with_suffix(".cmd"))
        with self.assertRaises(FeishuError):
            client.sheets()
        self.run_cli.assert_not_called()
