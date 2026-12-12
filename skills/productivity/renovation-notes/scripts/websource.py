"""Validate visible note content and serialize attempts. No account or browser access."""
import hashlib
import json
from pathlib import Path
import re
import sys
import uuid

import aihaoji
import settings


def parse(note, url):
    """Never infer the note's video from the requested video or a matching title."""
    keys = {"title", "author", "note_id", "transcript", "summary", "outline"}
    if not isinstance(note, dict) or set(note) - keys - {"source_url", "complete"}:
        raise ValueError("网页材料只接收笔记内容字段，不要传入账号或登录信息")
    if note.get("complete") is not True:
        raise ValueError("网页原文未确认完整，不能完成提炼")
    if not all(isinstance(note.get(k, ""), str) for k in keys | {"source_url"}):
        raise ValueError("网页笔记的来源、标识及内容字段须为文本")
    fields = {k: note.get(k, "").replace("\r\n", "\n").strip() for k in keys}
    if not fields["title"] or not fields["transcript"] or not note.get("source_url"):
        raise ValueError("网页笔记缺少原始视频链接、标题或原文")
    if fields["note_id"]:
        aihaoji._id(fields["note_id"])
    link = aihaoji.canonical(note["source_url"], offline=True)
    if link != aihaoji.canonical(url, offline=True):
        raise ValueError("网页原文与视频或分 P 不匹配")
    return aihaoji._result(link, "ready", **fields)


def read(path, url):
    def unique(pairs):
        data = dict(pairs)
        if len(data) != len(pairs):
            raise ValueError("网页笔记字段重复")
        return data
    try:
        if str(path) == "-":
            raw = getattr(sys.stdin, "buffer", sys.stdin).read()
        else:
            raw = Path(path).read_bytes()
        note = json.loads(raw, object_pairs_hook=unique)
    except (OSError, ValueError, RecursionError):
        raise ValueError("无法读取网页笔记，请提供完整且字段唯一的 UTF-8 JSON") from None
    return parse(note, url)


def _existing(path, url):
    if not path.exists():
        # Older versions stored API attempts by account + URL. The local
        # records suffice to detect an earlier submission without reading a key.
        for old in sorted(path.parent.glob("ai-*.json")):
            if old.is_symlink() or not re.fullmatch(r"ai-[a-f0-9]{64}", old.stem):
                continue
            try:
                raw = old.read_bytes()
                saved = json.loads(raw)
            except (OSError, ValueError):
                raise RuntimeError("旧解析记录不可读，请先核对原任务，避免重复提交") from None
            if isinstance(saved, dict) and saved.get("url")==url:
                return {"url": url, "status": "api_pending",
                        "attempt": hashlib.sha256(raw).hexdigest()[:32]}
        return {"url": url, "status": "missing", "attempt": ""}
    try:
        state = json.loads(path.read_text(encoding="utf-8"))
        if (isinstance(state, dict) and set(state)=={"url", "status", "attempt"} and state["url"] == url
                and state["status"] in {"reserved", "submitted", "api_pending", "ready", "reset"}
                and re.fullmatch(r"[0-9a-f]{32}", state["attempt"])):
            return state
    except (OSError, ValueError, KeyError, TypeError):
        pass
    raise RuntimeError("网页任务记录无法核对，请先人工检查，禁止重复提交")


def task(url, action, attempt=None, *, confirmed=False):
    """Only the first begin returns may_submit. No command here clicks or spends."""
    url = aihaoji.canonical(url, offline=True)
    folder = settings.root() / "tasks"
    folder.mkdir(exist_ok=True, parents=True)
    path = folder / ("web-" + hashlib.sha256(url.encode()).hexdigest() + ".json")
    with aihaoji._lock(path):
        state = _existing(path, url)
        status = state["status"]
        if action == "status":
            return dict(state, may_submit=False)
        if action in ("begin", "begin_api"):
            if status not in ("missing", "reset"):
                raise RuntimeError("已有网页或接口任务，请先核对进度，禁止重复提交")
            state = {"url": url, "attempt": uuid.uuid4().hex,
                     "status": "reserved" if action == "begin" else "api_pending"}
        elif action == "ready":
            # Only called by prepare after checking the source and saving it.
            if status == "ready":
                return dict(state, may_submit=False)
            state = {"url": url, "attempt": state["attempt"] or uuid.uuid4().hex, "status": "ready"}
        elif not attempt or attempt != state["attempt"]:
            raise RuntimeError("任务批次已变或缺少 --attempt，请重新核对进度")
        elif action == "submitted" and status in ("reserved", "submitted"):
            state["status"] = "submitted"
        elif action == "reset" and confirmed and status in ("reserved", "submitted", "api_pending"):
            state["status"] = "reset"
        else:
            raise RuntimeError("任务状态不允许此操作，重置前须由用户明确核实未成功提交")
        aihaoji._save(path, state)
        return dict(state, may_submit=action == "begin")
