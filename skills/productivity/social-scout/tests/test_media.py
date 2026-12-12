import importlib.util
import json
import subprocess
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "media.py"


class MediaTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        spec = importlib.util.spec_from_file_location("scout_media", SCRIPT)
        cls.media = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.media)

    def test_local_files_only(self):
        for name in ("https://example.invalid/1.png", "file://localhost/1.png",
                     r"\\example.invalid\share\1.png", "//server/share/pic.png",
                     r"\\?\UNC\server\share\pic.png", "missing-file-123.png"):
            with self.subTest(name=name), self.assertRaises(ValueError):
                self.media.local_file(name)
        self.assertEqual(self.media.local_file(str(SCRIPT)), SCRIPT)

    def test_environment_without_tools(self):
        with patch.object(self.media, "ocr_request", side_effect=RuntimeError("OCR 不可用")), \
                patch.object(self.media.shutil, "which", return_value=None):
            result = self.media.probe()
        self.assertFalse(result["ocr"]["available"])
        self.assertFalse(result["whisper_cli"])

    def test_ocr_keeps_untrusted_text_and_requires_review(self):
        with patch.object(self.media, "ocr_request", return_value={
                "language": "zh-Hans-CN", "text": "饮品 1O.5 元"}):
            result = self.media.ocr(SCRIPT.with_suffix(".png"), "zh-Hans-CN")
        self.assertEqual(result["text"], "饮品 1O.5 元")
        self.assertIn("原图", result["warning"])

    def test_ocr_empty_is_not_evidence(self):
        with patch.object(self.media, "ocr_request", return_value={"text": "  "}):
            with self.assertRaisesRegex(RuntimeError, "文字"):
                self.media.ocr(SCRIPT.with_suffix(".png"), None)

    def test_no_asr_engine(self):
        with patch.object(self.media.shutil, "which", return_value=None):
            with self.assertRaisesRegex(RuntimeError, "whisper-cli"):
                self.media.transcribe(SCRIPT.with_suffix(".wav"), SCRIPT.with_suffix(".bin"))

    def test_asr_failure_does_not_return_partial_transcript(self):
        with patch.object(self.media.shutil, "which", return_value="whisper-cli"), \
                patch.object(self.media, "check_wav"), \
                patch.object(self.media.subprocess, "run", return_value=subprocess.CompletedProcess(
                    [], 1, b"unverified text", b"error")):
            with self.assertRaisesRegex(RuntimeError, "失败"):
                self.media.transcribe(SCRIPT.with_suffix(".wav"), SCRIPT.with_suffix(".bin"))

    def test_asr_rejects_disguised_playlist(self):
        with self.assertRaises(ValueError):
            self.media.check_wav(SCRIPT)

    def test_cli_failure_is_json(self):
        proc = subprocess.run([sys.executable, "-B", str(SCRIPT), "ocr",
                               "https://example.invalid/a.png"], capture_output=True)
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("本地", json.loads(proc.stdout)["error"])
