"""No browser, real user folders, credentials or external network."""
import json
import os
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import websource

URL = "https://www.bilibili.com/video/BV1234567890?p=3"
NOTE = dict(source_url=URL, title="插座", transcript="甲\n乙", complete=True, note_id="abc-1")


class WebTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(self.enterContext(tempfile.TemporaryDirectory(dir=".")))
        self.enterContext(patch.dict(os.environ, RENOVATION_HOME=str(self.tmp)))
        self.enterContext(patch("aihaoji._api", side_effect=AssertionError))
        self.enterContext(patch("aihaoji._redirect", side_effect=AssertionError))

    def test_required_fields_source_and_no_login_data(self):
        self.assertEqual(websource.parse(NOTE, URL)["transcript"], NOTE["transcript"])
        for changes in ({"complete": False}, {"complete": 1}, {"complete": "true"},
                        {"title": " "}, {"transcript": ""}, {"transcript": []}, {"note_id": "/a/b"},
                        {"source_url": URL[:-1] + "1"}, {"source_url": URL.split("?")[0]},
                        {"source_url": "https://b23.tv/short"}, {"cookie": "PRIVATE"}):
            with self.subTest(changes=changes), self.assertRaises((ValueError, RuntimeError)) as exc:
                websource.parse({**NOTE, **changes}, URL)
            self.assertNotIn("PRIVATE", str(exc.exception))

    def test_reservation_is_single_use_and_survives_restarts(self):
        self.assertEqual(websource.task(URL, "status")["status"], "missing")
        task = websource.task(URL, "begin")
        self.assertTrue(task["may_submit"])
        self.assertFalse(websource.task(URL, "status")["may_submit"])
        with self.assertRaises(RuntimeError): websource.task(URL, "begin")
        with self.assertRaises(RuntimeError): websource.task(URL, "submitted", "bad")
        sent = websource.task(URL, "submitted", task["attempt"])
        self.assertEqual(sent["status"], "submitted")
        self.assertFalse(sent["may_submit"])
        with self.assertRaises(RuntimeError): websource.task(URL, "begin")
        with self.assertRaises(RuntimeError): websource.task(URL, "reset", task["attempt"])
        websource.task(URL, "reset", task["attempt"], confirmed=True)
        retry = websource.task(URL, "begin")
        self.assertNotEqual(task["attempt"], retry["attempt"])
        with self.assertRaises(RuntimeError):
            websource.task(URL, "reset", task["attempt"], confirmed=True)

    def test_two_callers_share_reservation_and_other_parts_are_separate(self):
        def reserve(link):
            try:
                return websource.task(link, "begin")["may_submit"]
            except RuntimeError:
                return False
        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertEqual(sum(pool.map(reserve, [URL, URL + "&from=share"])), 1)
        self.assertTrue(reserve(URL.split("?")[0]))

    def test_corrupt_record_never_allows_a_second_click(self):
        websource.task(URL, "begin")
        state = next(self.tmp.rglob("*.json"))
        state.write_text(json.dumps({"status":"reserved", "url": URL+"4"}))
        with self.assertRaises(RuntimeError):
            websource.task(URL, "begin")

    def test_unresolved_older_api_submission_blocks_first_web_click(self):
        folder = self.tmp / "tasks"
        folder.mkdir()
        record = folder / ("ai-" + "1" * 64 + ".json")
        record.write_text(json.dumps({"url": URL, "idem": "private-test-id"}))
        status = websource.task(URL, "status")
        self.assertEqual(status["status"], "api_pending")
        self.assertNotIn("private-test-id", str(status))
        with self.assertRaises(RuntimeError):
            websource.task(URL, "begin")
        websource.task(URL, "reset", status["attempt"], confirmed=True)
        self.assertTrue(websource.task(URL, "begin")["may_submit"])

    def test_completed_web_source_cannot_be_reset(self):
        attempt = websource.task(URL, "begin")["attempt"]
        websource.task(URL, "ready")
        with self.assertRaises(RuntimeError):
            websource.task(URL, "reset", attempt, confirmed=True)
        with self.assertRaises(RuntimeError):
            websource.task(URL, "submitted", attempt)
        self.assertEqual(websource.task(URL, "status")["status"], "ready")
