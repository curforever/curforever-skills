"""Offline protocol tests. No account or network required."""
import io
import json
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import aihaoji as ai

BASE = "https://www.bilibili.com/video/BV1abcdefghJ"
URL = BASE + "?p=1"
P2 = BASE + "?p=2"
AUTH = dict(valid=True, membership_active=True, user_id=45,
            permissions=["note:list", "note:read", "note:create"])
FOLDER = {"folder_name": "家", "folder_id": 123}
MD = ("# 选灯\n\n## 元信息\n- 作者：设计师\n- 来源链接：" + URL +
      "\n\n## 大纲\n要点\n\n## 总结\n## 分析\n建议\n\n## 全文\n原话")


class Service:
    def __init__(self):
        self.auth = AUTH
        self.folders = [FOLDER]
        self.records = []
        self.posted = []
        self.tasks = []
        self.document = MD

    def __call__(self, key, path, *, params=None, body=None, idem=None):
        if path == "/auth/verify":
            return self.auth
        if path == "/folders":
            return {"folders": self.folders}
        if path == "/notes":
            return {"list": self.records, "total": len(self.records)}
        if path == "/note-tasks":
            self.posted.append((body, idem))
            return {"success": True, "biz_id": "task_1"}
        if path == "/note-tasks/task_1":
            self.tasks.append(path)
            return {"status": "running"}
        if path == "/notes/n_1":
            return {"meta": {"note_id": "n_1"}, "export_markdown": self.document}
        raise AssertionError(path)


class Tests(unittest.TestCase):
    def setUp(self):
        # Some Windows sandbox TEMP locations do not support atomic rename.
        self.state = Path(self.enterContext(tempfile.TemporaryDirectory(dir=Path.cwd())))
        self.s = Service()
        self.enterContext(patch.object(ai, "_api", self.s))

    def fetch(self, url=URL, create=True):
        return ai.fetch(url, self.state, "PRIVATE", "家", create=create, wait=0)

    def test_url(self):
        self.assertEqual(ai.canonical(BASE + "/?spm=abc"), URL)
        self.assertEqual(ai.canonical("https://m.bilibili.com/video/BV1abcdefghJ/?p=02&t=4"), P2)
        for bad in (BASE + "?p=-1", URL + "&p=1", BASE + "?p=", BASE + "?p=0",
                    "https://evil.invalid/" + BASE, "https://{}@evil.invalid/".format("www.bilibili.com"),
                    BASE + "#p=2", BASE.replace("BV", "av"), BASE + "?page=4",
                    BASE.replace(".com/", ".com.fake/")):
            with self.subTest(bad=bad), self.assertRaises(RuntimeError):
                ai.canonical(bad)

    def test_redirect(self):
        with patch.object(ai, "_redirect", return_value=P2):
            self.assertEqual(ai.canonical("https://b23.tv/abc"), P2)
            with self.assertRaises(RuntimeError):
                ai.canonical("https://b23.tv/abc?p=3")
        with patch.object(ai, "_redirect", return_value="https://evil.invalid/") as call:
            with self.assertRaises(RuntimeError):
                ai.canonical("http://b23.tv/short")
            self.assertEqual(call.call_count, 1)

    def test_export(self):
        n = ai.parse_export(MD.replace("\n", "\r\n"))
        self.assertEqual((n["url"], n["transcript"], n["summary"], n["outline"]),
                         (URL, "原话", "## 分析\n建议", "要点"))
        with self.assertRaises(RuntimeError):
            ai.parse_export(MD.split("## 全文")[0])

    def test_read_only(self):
        self.s.auth = dict(AUTH, permissions=["note:list", "note:read"])
        self.assertFalse(ai.verify("PRIVATE", "家")["can_create"])
        self.assertEqual(self.fetch(create=False)["status"], "missing")
        with self.assertRaises(RuntimeError):
            self.fetch()
        self.assertFalse(self.s.posted)

    def test_duplicate_folder(self):
        self.s.folders *= 2
        with self.assertRaises(RuntimeError):
            self.fetch()
        self.assertFalse(self.s.posted)

    def test_existing_notebook(self):
        self.s.records = [{"note_id": "n_1"}]
        self.assertEqual(self.fetch()["transcript"], "原话")
        self.assertFalse(self.s.posted)
        self.assertEqual(self.fetch(P2, create=False)["status"], "missing")

    def test_bad_data_does_not_trigger_create(self):
        self.s.records = [{"note_id": "n_1"}]
        for bad in ("", MD.split("## 全文")[0], MD.replace("- 来源链接：", "链接")):
            self.s.document = bad
            with self.assertRaises(RuntimeError):
                self.fetch()
        self.assertFalse(self.s.posted)

    def test_unknown_list_shape(self):
        with patch.object(ai, "_api", side_effect=lambda k, p, **kw:
                          {"unknown": []} if p == "/notes" else self.s(k, p, **kw)):
            with self.assertRaises(RuntimeError):
                self.fetch()
        self.assertFalse(self.s.posted)

    def test_incomplete_list(self):
        with patch.object(ai, "_api", side_effect=lambda k, p, **kw:
                          {"items":[],"total":1} if p=="/notes" else self.s(k, p, **kw)):
            with self.assertRaises(RuntimeError):
                self.fetch()
        self.assertFalse(self.s.posted)

    def test_concurrent_reuse(self):
        with ThreadPoolExecutor(max_workers=2) as executor:
            res = list(executor.map(self.fetch, (BASE, URL)))
        self.assertEqual([v["task_id"] for v in res], ["task_1", "task_1"])
        self.assertEqual(len(self.s.posted), 1)
        self.assertEqual(self.s.posted[0][0], {"url": URL, "folder_id": 123})
        self.assertEqual(self.fetch()["status"], "pending")
        self.assertEqual(len(self.s.posted), 1)
        self.assertFalse(any(b"PRIVATE" in p.read_bytes() for p in self.state.rglob("*") if p.is_file()))

    def test_resume_post(self):
        def lost(k, p, **kw):
            data = self.s(k, p, **kw)
            if p == "/note-tasks":
                raise RuntimeError("timeout")
            return data
        with patch.object(ai, "_api", side_effect=lost), self.assertRaises(RuntimeError):
            self.fetch()
        self.fetch()
        self.assertTrue(self.s.posted[0][1])
        self.assertEqual(self.s.posted[0], self.s.posted[1])

    def test_timeout_does_not_resubmit_outside_idempotency_window(self):
        def lost(k, p, **kw):
            data = self.s(k, p, **kw)
            if p == "/note-tasks":
                raise RuntimeError("timeout")
            return data
        with patch.object(ai, "_api", side_effect=lost), patch.object(ai.time, "time", return_value=1):
            with self.assertRaises(RuntimeError):
                self.fetch()
        with self.assertRaises(RuntimeError):
            self.fetch()
        self.assertEqual(len(self.s.posted), 1)

    def test_resume_finished_and_verify_part(self):
        self.fetch()
        done = {"status": "finished", "article_biz_id": "n_1"}
        def finish(k, p, **kw):
            return done if p.startswith("/note-tasks/") else self.s(k, p, **kw)
        with patch.object(ai, "_api", side_effect=finish):
            self.s.document = MD.replace(URL, P2)
            with self.assertRaises(RuntimeError):
                self.fetch()
            self.s.document = MD
            self.assertEqual(self.fetch()["note_id"], "n_1")
        self.assertEqual(self.fetch()["status"], "ready")
        self.assertEqual(len(self.s.posted), 1)

    def test_failed_task_stops(self):
        self.fetch()
        with patch.object(ai, "_api", side_effect=lambda k, p, **kw:
                          {"status": "fail"} if p.startswith("/note-tasks/") else self.s(k, p, **kw)):
            with self.assertRaises(RuntimeError):
                self.fetch()
        self.assertEqual(len(self.s.posted), 1)


class Network(unittest.TestCase):
    def test_inactive_membership(self):
        body = {"detail":{"code":"agent_open_membership_inactive", "reason":"membership_inactive"}}
        exc = HTTPError("https://test", 403, "", {}, io.BytesIO(json.dumps(body).encode()))
        with patch.object(ai._OPENER, "open", side_effect=exc):
            with self.assertRaisesRegex(RuntimeError, "会员未生效"):
                ai._api("PRIVATE", "/auth/verify")
    def test_limit_http_200(self):
        response = io.BytesIO(json.dumps({"code": 10001, "message": "今日额度"}).encode())
        response.headers = {"Retry-After": "3600"}
        with patch.object(ai._OPENER, "open", return_value=response):
            with self.assertRaisesRegex(RuntimeError, "3600"):
                ai._api("PRIVATE", "/notes")

    def test_http_failure_no_key_exposed(self):
        exc = HTTPError("https://test", 401, "PRIVATE", {}, None)
        with patch.object(ai._OPENER, "open", side_effect=exc):
            with self.assertRaises(RuntimeError) as caught:
                ai._api("PRIVATE", "/notes")
            self.assertNotIn("PRIVATE", str(caught.exception))
