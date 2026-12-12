"""AI 好记开放平台。只允许显式 create=True 提交单条 B 站解析。"""
from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
import time
import uuid
from contextlib import contextmanager
from http.client import HTTPException
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlencode, urljoin, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


_OPENER = build_opener(_NoRedirect)
_BASE = "https://openapi.aihaoji.com/agent-open/api/v1"
_SHORT = {"b23.tv", "bili2233.cn"}
_FULL = {"www.bilibili.com", "m.bilibili.com", "bilibili.com"}


def _redirect(url):
    # No key, no cookies, no automatic redirects. Check every Location before use.
    try:
        with _OPENER.open(Request(url, headers={"User-Agent": "Mozilla/5.0"}), timeout=12):
            pass
    except HTTPError as error:
        with error:
            target = error.headers.get("Location")
            if error.code in (301, 302, 303, 307, 308) and target:
                return urljoin(url, target)
    except (OSError, ValueError, HTTPException):
        pass
    raise RuntimeError("短链解析失败，请提供 B 站完整视频地址")


def canonical(url: str, *, offline=False) -> str:
    """Resolve a single trusted share link. Never silently discard an ambiguous part."""
    part = None
    url = url.strip()
    for _ in range(5):
        if re.search(r"[\x00-\x20\\\x7f]", url) or len(url) > 8192:
            break
        try:
            parsed = urlsplit(url)
            query = parse_qs(parsed.query, keep_blank_values=True, max_num_fields=100)
        except ValueError:
            break
        host = parsed.netloc.lower()
        if parsed.scheme not in {"http", "https"} or host not in _SHORT | _FULL:
            break
        if (parsed.fragment or {"page", "part", "P"} & query.keys()
                or ("cid" in query and "p" not in query)):
            raise RuntimeError("无法判断分 P，请提供仅含 BV 号和 p 参数的完整链接")
        if "p" in query:
            p = query["p"]
            if len(p) != 1 or not re.fullmatch("[0-9]{1,6}", p[0]) or not int(p[0]):
                raise RuntimeError("无效或重复的分 P 参数")
            if part is not None and part != int(p[0]):
                raise RuntimeError("短链与目标分 P 不一致")
            part = int(p[0])
        if host in _SHORT and re.fullmatch(r"/[A-Za-z0-9_-]{1,100}/?", parsed.path):
            if offline: raise RuntimeError("离线预演需要 B 站 BV 完整链接")
            url = _redirect("https://" + host + parsed.path)
            continue
        if host in _FULL:
            m = re.fullmatch(r"/video/(BV[0-9A-Za-z]{10})/?", parsed.path)
            if m:
                return f"https://www.bilibili.com/video/{m[1]}?p={part or 1}"
        break
    raise RuntimeError("仅支持 B 站单个 BV 视频、b23.tv 或 bili2233.cn 短链，旧 AV 链接请换成 BV 链接")


def _result(url, status, **fields):
    return dict({"url": url, "status": status, "title": "", "author": "", "note_id": "",
                 "task_id": "", "transcript": "", "summary": "", "outline": ""}, **fields)


def _export(markdown, *, offline=False):
    if not isinstance(markdown, str):
        raise RuntimeError("AI 好记未返回 Markdown 导出")
    text = markdown.lstrip("\ufeff").replace("\r\n", "\n")
    # Embedded summary templates can have ## headings. Only export sections count.
    pieces = re.split(r"(?m)^## (元信息|大纲|总结|精华速览|润色全文|原文全文|全文|原文)[ \t]*$", text)
    sections = {k: v.strip() for k, v in zip(pieces[1::2], pieces[2::2])}
    title = re.search(r"(?m)^# +(.+)$", pieces[0])
    meta = sections.get("元信息", "")
    source = re.search(r"(?m)^- 来源链接[：:][ \t]*(.+)$", meta)
    author = re.search(r"(?m)^- 作者[：:][ \t]*(.+)$", meta)
    return dict(url=canonical(source[1].strip(), offline=offline) if source else "",
                title=title[1].strip() if title else "",
                author=author[1].strip() if author else "",
                transcript=sections.get("原文全文") or sections.get("原文") or sections.get("全文", ""),
                outline=sections.get("大纲", ""), summary=sections.get("总结", ""))


def parse_export(markdown: str, *, offline=False) -> dict:
    """Read a local AI 好记 export. Refuse incomplete excerpts."""
    result = _export(markdown, offline=offline)
    if not (result["url"] and result["transcript"] and result["title"]):
        raise RuntimeError("导出缺少 B 站来源、标题或原文，不能完成提炼")
    return _result(status="ready", **result)


def _limit(headers):
    delay = str(headers.get("Retry-After", ""))
    suffix = f"，{delay} 秒后重试" if delay.isdecimal() else "，请检查额度和重置时间"
    raise RuntimeError("AI 好记达到接口限额" + suffix)


def _api(key, path, *, params=None, body=None, idem=None):
    if not key or not key.isascii() or re.search(r"[\x00-\x20\x7f]", key):
        raise RuntimeError("请在本机配置有效的 AI 好记 API Key")
    url = _BASE + path + ("?" + urlencode(params) if params else "")
    headers = {"Authorization": key, "Accept": "application/json"}
    payload = None
    if body is not None:
        headers.update({"Content-Type": "application/json", "Idempotency-Key": idem})
        payload = json.dumps(body, ensure_ascii=False, sort_keys=True).encode()
    try:
        with _OPENER.open(Request(url, data=payload, headers=headers), timeout=25) as response:
            result = json.load(response)
            if isinstance(result, dict) and str(result.get("code")) == "10001":
                _limit(response.headers)
    except HTTPError as exc:
        with exc:
            if exc.code == 429:
                _limit(exc.headers)
            if exc.code in (401, 403):
                try:
                    detail = json.loads(exc.read(8192)).get("detail", {})
                    if (detail.get("code") == "agent_open_membership_inactive" or
                            detail.get("reason") == "membership_inactive"):
                        raise RuntimeError("AI 好记会员未生效（HTTP 403）。请在 AI 好记核对当前密钥对应账号的会员状态") from None
                except (ValueError, AttributeError, OSError, HTTPException):
                    pass
                raise RuntimeError("AI 好记认证失败，请检查密钥、会员和接口权限") from None
            raise RuntimeError(f"AI 好记返回 HTTP {exc.code}，未确认成功") from None
    except (OSError, ValueError, HTTPException) as exc:
        raise RuntimeError(f"AI 好记网络或响应异常（{type(exc).__name__}），未确认成功") from None
    if not isinstance(result, dict) or str(result.get("code")) != "0" or not isinstance(result.get("data"), dict):
        raise RuntimeError("AI 好记业务请求未成功或响应格式异常")
    return result["data"]


def _auth(key):
    data = _api(key, "/auth/verify")
    if not data.get("valid") or not data.get("membership_active"):
        raise RuntimeError("AI 好记认证或会员状态无效")
    perms = data.get("permissions")
    if isinstance(perms, str):
        perms = re.split(r"[,\s]+", perms)
    if not isinstance(perms, list) or not all(p in perms for p in ("note:list", "note:read")):
        raise RuntimeError("AI 好记需要 note:list 与 note:read 权限")
    return data.get("user_id"), [p for p in ("note:list", "note:read", "note:create") if p in perms]


def _folder(key, name):
    def walk(nodes, parents):
        if nodes is None:
            return
        if not isinstance(nodes, list):
            raise RuntimeError("笔记本列表格式异常")
        for node in nodes:
            if not isinstance(node, dict) or not node.get("folder_name"):
                raise RuntimeError("笔记本信息无法识别")
            path = parents + [node["folder_name"]]
            if name in (path[-1], "/".join(path)):
                yield node.get("folder_id")
            yield from walk(node.get("children"), path)
    ids = list(walk(_api(key, "/folders").get("folders"), []))
    if len(ids) != 1 or not ids[0] or not str(ids[0]).isdecimal():
        raise RuntimeError("目标笔记本未找到或存在同名项，请核对名称或用 / 分隔完整路径")
    return int(ids[0])


def verify(key: str, folder: str) -> dict:
    """Read-only. Return no personal data, credential or folder ID."""
    _, perms = _auth(key)
    _folder(key, folder)
    return dict(valid=True, folder_found=True, can_create="note:create" in perms, permissions=perms)


def _id(value):
    if not value or not re.fullmatch(r"[A-Za-z0-9_-]{1,200}", str(value)):
        raise RuntimeError("AI 好记返回的笔记或任务标识无效")
    return str(value)


def _source(data):
    for name in ("source_url", "origin_url", "original_url", "video_url", "url"):
        if data.get(name):
            return canonical(str(data[name]))
    return ""


def _detail(key, note_id, url, *, search=False):
    # Non-chunked platform export includes the transcript and optional other views.
    data = _api(key, "/notes/" + _id(note_id), params={"include_export_markdown": "true"})
    meta = data.get("meta") or {}
    if not isinstance(meta, dict):
        raise RuntimeError("AI 好记笔记元数据格式异常")
    check = meta.get("note_id") or data.get("note_id")
    if check and str(check) != note_id:
        raise RuntimeError("AI 好记笔记标识不一致")
    fields = _export(data.get("export_markdown") or "")
    link = fields["url"] or _source(meta)
    if not link:
        raise RuntimeError("无法核对已有笔记来源，暂停新增")
    if search and link != url:
        return None
    if link != url:
        raise RuntimeError("返回的笔记属于其他视频或分 P，暂停处理")
    fields["url"] = link
    fields["title"] = fields["title"] or str(meta.get("title") or "")
    fields["author"] = fields["author"] or str(meta.get("author") or "")
    if not fields["transcript"] or not fields["title"]:
        raise RuntimeError("已匹配视频，但原文或标题尚不可读，未重新提交解析")
    return _result(status="ready", note_id=note_id, **fields)


def _find(key, url):
    seen = set()
    for keyword in (url, url.partition("?")[0]):
        loaded = 0
        for page in range(1, 11):
            data = _api(key, "/notes", params={"keyword": keyword, "page_no": page, "page_size": 20})
            items = next((data[k] for k in ("notes", "list", "items", "records", "note_list")
                          if isinstance(data.get(k), list)), None)
            if items is None or any(not isinstance(row, dict) for row in items):
                raise RuntimeError("AI 好记检索响应格式异常，不能安全查重")
            for item in items:
                nid = _id(item.get("note_id"))
                if nid in seen:
                    continue
                seen.add(nid)
                candidate = _detail(key, nid, url, search=True)
                if candidate:
                    return candidate
            total = data.get("total", data.get("total_count"))
            if total is not None and not str(total).isdigit():
                raise RuntimeError("AI 好记返回无效的结果总数")
            loaded += len(items)
            more = data.get("has_more") or (int(total) > loaded if total is not None else len(items) == 20)
            if not more:
                break
            if not items:
                raise RuntimeError("AI 好记检索结果不完整，已停止提交")
        else:
            raise RuntimeError("检索结果过多，未能完成查重，已停止提交")
    return None


@contextmanager
def _lock(path):
    """One per account and video. OS releases locks on process exit."""
    with path.with_suffix(".lock").open("a+b") as stream:
        if os.name == "nt":
            import msvcrt
            def acquire():
                stream.seek(0)
                msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
            def release():
                stream.seek(0)
                msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl
            def acquire():
                fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
            def release():
                fcntl.flock(stream, fcntl.LOCK_UN)
        stop = time.monotonic() + 60
        while True:
            try:
                acquire()
                break
            except OSError:
                if time.monotonic() > stop:
                    raise RuntimeError("同一链接正在处理中，请稍后续查") from None
                time.sleep(.1)
        try:
            yield
        finally:
            release()


def _save(path, data):
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=path.parent, delete=False) as tmp:
        json.dump(data, tmp, ensure_ascii=False)
        tmp.flush()
        os.fsync(tmp.fileno())
    os.replace(tmp.name, path)


def _submit_or_find(key, path, url, folder, create, can_create):
    state = json.loads(path.read_text("utf-8")) if path.exists() else {}
    if not isinstance(state, dict) or (path.exists() and state.get("url") != url):
        raise RuntimeError("本地任务记录无法核对，请先检查，停止提交")
    if state.get("note_id") or state.get("task_id"):
        return state, None
    note = _find(key, url)
    if note:
        state = {"url": url, "note_id": note["note_id"]}
        _save(path, state)
        return state, note
    if not create:
        if state:
            raise RuntimeError("先前提交结果未知，仅查找模式不会再次提交")
        return state, _result(url, "missing")
    if not can_create:
        raise RuntimeError("未找到笔记，解析新链接需要 note:create 权限")
    fid = _folder(key, folder)
    if not state:
        state = {"url": url, "folder": fid, "idem": uuid.uuid4().hex, "at": time.time()}
        _save(path, state)
    if state.get("folder") != fid or not state.get("idem") or not 0 <= time.time() - state["at"] < 23 * 3600:
        raise RuntimeError("先前提交结果不确定，目标已变或已接近幂等期限，请先到 AI 好记核对")
    try:
        data = _api(key, "/note-tasks", body={"url": url, "folder_id": fid}, idem=state["idem"])
        if data.get("success") is not True:
            raise RuntimeError("解析任务未获受理")
        state["task_id"] = _id(data.get("biz_id"))
    except RuntimeError as exc:
        raise RuntimeError(f"{exc}。已保留原请求标识，续查时不要另建任务") from None
    _save(path, state)
    return state, None


def fetch(url: str, state: Path, key: str, folder: str, *, create: bool = False, wait: int = 120) -> dict:
    """Find or resume, optionally create. wait bounds polling, excluding transport time."""
    url = canonical(url)
    user_id, perms = _auth(key)
    if not user_id:
        raise RuntimeError("无法确认 AI 好记账号，已停止处理")
    digest = hashlib.sha256(f"{user_id}:{url}".encode()).hexdigest()
    path = Path(state) / ("ai-" + digest + ".json")
    try:
        with _lock(path):
            job, result = _submit_or_find(key, path, url, folder, create, "note:create" in perms)
        if result:
            return result
        task_id = job.get("task_id", "")
        if job.get("note_id"):
            return dict(_detail(key, job["note_id"], url), task_id=task_id)
        stop = time.monotonic() + wait
        while True:
            info = _api(key, "/note-tasks/" + _id(task_id))
            status = str(info.get("status", "")).lower()
            if status in {"finish", "finished"} and info.get("article_biz_id"):
                nid = _id(info["article_biz_id"])
                result = _detail(key, nid, url)
                with _lock(path):
                    _save(path, dict(job, note_id=nid))
                return dict(result, task_id=task_id)
            if status in {"fail", "failed", "invalid", "cancel", "deleted", "cancelled"}:
                reason = str(info.get("remark") or "").replace(key, "****")[:150]
                raise RuntimeError(f"AI 好记解析失败（{status}）{reason}。保留任务，不重复创建")
            if not status:
                raise RuntimeError("任务状态不明，保留任务用于续查")
            remaining = stop - time.monotonic()
            if remaining <= 0:
                return _result(url, "pending", task_id=task_id)
            time.sleep(min(5, remaining))
    except (OSError, KeyError, ValueError, TypeError) as exc:
        raise RuntimeError(f"AI 好记进度或响应异常（{type(exc).__name__}），请先核对原任务") from None
