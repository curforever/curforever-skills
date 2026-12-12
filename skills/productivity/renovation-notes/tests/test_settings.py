import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import settings


URL = "https://test.feishu.cn/sheets/Tmp123"
ENV = {"FEISHU_APP_ID": "cli_fake", "FEISHU_APP_SECRET": "fake-app-secret",
       "FEISHU_SHEET_URL": URL}
CONFIG = {"app_id": "cli_fake", "app_secret": "fake-app-secret", "url": URL}


class SettingsTests(unittest.TestCase):
    def setUp(self):
        self.win=self.enterContext(patch('settings._windows_key',return_value=''))
        # Some Windows app-container TEMP volumes reject atomic os.replace.
        base = "." if "#!sandbox." in tempfile.gettempdir() else None
        self.tmp = Path(self.enterContext(tempfile.TemporaryDirectory(dir=base)))
        self.home = self.tmp / "private"
        self.enterContext(patch.dict(os.environ, {"RENOVATION_HOME": str(self.home),
                                                 "LOCALAPPDATA": str(self.tmp)}))
        for key in (*ENV, "AIHAOJI_API_KEY"):
            os.environ.pop(key, None)
        self.enterContext(patch.object(Path, "home", return_value=self.tmp))
        self.official = self.tmp / ".aihaoji" / "config.json"
        self.output = self.enterContext(patch("sys.stdout", io.StringIO()))
        self.errors = self.enterContext(patch("sys.stderr", io.StringIO()))

    def configure(self, service, secret, inputs=()):
        with patch("builtins.input", side_effect=inputs), patch("sys.stdin.isatty", return_value=True), \
                patch("getpass.getpass", return_value=secret):
            outcome = settings.main([service])
        self.assertNotIn(secret, self.output.getvalue() + self.errors.getvalue())
        return outcome

    def test_roots_and_missing_settings(self):
        self.assertEqual(settings.root(), self.home)
        self.assertEqual(settings.ai_key(), "")
        self.assertEqual(settings.feishu_config(), {})
        self.assertFalse(self.home.exists())
        del os.environ["RENOVATION_HOME"]
        self.assertEqual(settings.root(), self.tmp / "renovation-notes")

    def test_environment_overrides(self):
        os.environ.update(ENV, AIHAOJI_API_KEY="fake-env-key")
        self.assertEqual(settings.ai_key(), "fake-env-key")
        self.assertEqual(settings.feishu_config(), CONFIG)
        del os.environ["FEISHU_APP_ID"]
        self.assertEqual(settings.feishu_config(), {})

    def test_windows_credential_wins_and_is_never_printed(self):
        import notes
        self.win.return_value='unit-secret-win'
        os.environ["AIHAOJI_API_KEY"]='old'
        with patch('aihaoji.verify',return_value={'valid':True}) as verify:
            notes.run(['doctor','--online'])
            self.win.assert_not_called()
            verify.assert_not_called()
            info=notes.run(['doctor','--online','--api'])
        verify.assert_called_once_with('unit-secret-win','车房装修')
        self.assertEqual(info['aihaoji_source'],'Windows 普通凭据')
        self.assertNotIn('unit-secret-win',repr(info))
        self.assertEqual(settings.ai_key(),'unit-secret-win')
        self.win.side_effect=RuntimeError('test failure')
        with self.assertRaises(RuntimeError):
            settings.ai_key()

    def test_windows_text_encoding(self):
        self.assertEqual(settings.AI_TARGET,'renovation-notes/aihaoji')
        for value in ('test-id','test-id\0'):
            self.assertEqual(settings._password(value.encode('utf-16-le')),'test-id')
        for bad in (b'x',b'', 'secret test'.encode('utf-16-le'), 'x\0y'.encode('utf-16-le')):
            with self.assertRaises(ValueError) as err:
                settings._password(bad)
            self.assertNotIn('secret',str(err.exception))

    def test_invalid_identifiers_and_untrusted_sheet_targets(self):
        for app, url in [("cli_fake", "https://test.feishu.cn.evil/sheets/Tmp"),
                         ("cli_fake", "http://test.feishu.cn/sheets/Tmp"),
                         ("cli_fake", "https://test.feishu.cn/wiki/Tmp"), ("invalid id", URL)]:
            with self.subTest(app=app, url=url):
                self.assertNotEqual(self.configure("feishu", "fake-app-secret", [app, url]), 0)
        self.assertNotEqual(self.configure("aihaoji", "bad\nheader"), 0)
        self.assertFalse(self.home.exists())

    def test_no_raw_keys_as_arguments_or_from_pipes(self):
        with patch("sys.stdin.isatty", return_value=False), patch("getpass.getpass") as hidden:
            self.assertNotEqual(settings.main(["aihaoji", "private-argument"]), 0)
            self.assertNotEqual(settings.main(["aihaoji"]), 0)
            hidden.assert_not_called()
        self.assertNotIn("private-argument", self.output.getvalue() + self.errors.getvalue())
        self.assertFalse(self.home.exists())

    @unittest.skipUnless(os.name == "nt", "Windows DPAPI")
    def test_dpapi_roundtrip_isolation_and_precedence(self):
        self.official.parent.mkdir()
        original = json.dumps({"apiKey": "fake-official-key"})
        self.official.write_text(original, encoding="utf-8")
        self.assertEqual(settings.ai_key(), "fake-official-key")
        self.assertEqual(self.configure("aihaoji", "private-ai-key"), 0)
        self.assertEqual(self.configure("feishu", "fake-app-secret", ["cli_fake", URL]), 0)
        self.assertEqual(settings.feishu_config(), CONFIG)
        self.assertEqual(settings.ai_key(), "private-ai-key")
        for path in self.home.iterdir():
            for value in (b"private-ai-key", b"fake-app-secret", b"cli_fake", URL.encode()):
                self.assertNotIn(value, path.read_bytes())
        os.environ.update(ENV, FEISHU_APP_SECRET="temporary-key", AIHAOJI_API_KEY="env-key")
        self.assertEqual(settings.feishu_config()["app_secret"], "temporary-key")
        self.assertEqual(settings.ai_key(), "env-key")
        self.assertEqual(self.official.read_text(encoding="utf-8"), original)

    @unittest.skipUnless(os.name == "nt", "Windows DPAPI")
    def test_failed_rotation_preserves_previous_ciphertext(self):
        self.assertEqual(self.configure("aihaoji", "first-ai-key"), 0)
        with patch("os.replace", side_effect=OSError("second-ai-key")):
            self.assertNotEqual(self.configure("aihaoji", "second-ai-key"), 0)
        self.assertEqual(settings.ai_key(), "first-ai-key")
        self.assertEqual(len(list(self.home.iterdir())), 1)
