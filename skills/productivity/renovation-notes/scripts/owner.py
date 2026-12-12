"""Optional Feishu user access. Credentials stay inside the official lark-cli."""
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile

from feishu import Feishu, FeishuError
import settings


_ENDPOINTS = {
    "GET": {"metainfo"},
    "PUT": {"values", "style", "dimension_range"},
    "POST": {"merge_cells", "unmerge_cells", "insert_dimension_range", "dimension_range"},
}
_READ = re.compile(r"(values/[A-Za-z0-9_-]+![A-Z]{1,3}[1-9]\d*:[A-Z]{1,3}[1-9]\d*)"
                   r"\?valueRenderOption=Formula", re.ASCII)
_BINDING = "owner-binding.sha256"


def _context():
    folder = settings.root()
    exe = folder / "bin" / "lark-cli.exe"
    config = folder / "lark-config"
    if (not folder.is_absolute() or str(folder).startswith("\\\\") or
            not exe.is_file() or exe.resolve() != exe or
            not config.is_dir() or config.resolve() != config):
        raise FeishuError("未找到独立的飞书 CLI 或配置目录，请完成本人身份设置。")
    # Do not inherit other services' secrets, token overrides, CLI profiles or
    # alternative API hosts. Use the same isolated profile as initial setup.
    env = {k: os.environ[k] for k in (
        "SYSTEMROOT", "WINDIR", "USERPROFILE", "HOMEDRIVE", "HOMEPATH", "APPDATA",
        "LOCALAPPDATA", "TEMP", "TMP", "USERNAME", "USERDOMAIN", "COMPUTERNAME",
    ) if k in os.environ}
    env.update(LARKSUITE_CLI_CONFIG_DIR=str(config), LARKSUITE_CLI_NO_UPDATE_NOTIFIER="1",
               LARKSUITE_CLI_NO_SKILLS_NOTIFIER="1")
    return exe, folder, env


def _run(args, payload=None):
    exe, folder, env = _context()
    # Never place sheet cell text on the command line. No shell or .cmd wrapper.
    body = b"" if payload is None else json.dumps(
        payload, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode("utf-8")
    try:
        proc = subprocess.run([str(exe), *args], input=body, stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL, shell=False, env=env, cwd=folder,
                              timeout=45, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        if proc.returncode:
            raise FeishuError("飞书 CLI 失败，请核对本人授权与表格权限，已尝试写入时先回读。")
        result = json.loads(proc.stdout)
    except (ValueError, OSError, subprocess.SubprocessError, RecursionError):
        raise FeishuError("未能确认飞书 CLI 结果，请先核对登录及表格，勿重复写入。") from None
    if not isinstance(result, dict) or result.get("identity") != "user":
        raise FeishuError("飞书 CLI 未确认本人身份，已暂停。")
    return result


def _fingerprint(spreadsheet, verify=False):
    # auth status prints a flat object. Only API commands use the ok/data envelope.
    status = _run(["auth", "status", "--json"] + (["--verify"] if verify else []))
    identities = status.get("identities")
    user = identities.get("user") if isinstance(identities, dict) else None
    if (status.get("brand") != "feishu" or not isinstance(user, dict)
            or status.get("verified", not verify) is not True):
        raise FeishuError("未验证飞书本人登录状态，请重新授权。")
    app_id, open_id = status.get("appId"), user.get("openId")
    if not all(isinstance(v, str) and v for v in (app_id, open_id)):
        raise FeishuError("无法核对应用与飞书用户，请检查 CLI 版本及登录状态。")
    scope = user.get("scope")
    if isinstance(scope, str):
        scope = re.split(r"[,\s]+", scope)
    if not isinstance(scope, list) or "sheets:spreadsheet" not in scope:
        raise FeishuError("飞书本人授权缺少 sheets:spreadsheet 权限。")
    return hashlib.sha256(json.dumps([app_id, open_id, spreadsheet]).encode()).hexdigest()


def bind_user(url: str, check=None):
    """Only an explicit configuration action may pin or replace the binding."""
    book = FeishuUser(url)
    digest = _fingerprint(book._spreadsheet, verify=True)
    folder = settings.root()
    previous = folder / _BINDING
    if previous.exists() and previous.read_text("ascii") != digest:
        raise FeishuError("此前已绑定其他身份或表格，已停止。请先确认原账号和表格。")
    # A signed-in enterprise account may have no access to the private target.
    # Never pin it merely because it could authenticate.
    result = None
    if check:
        book._probe = digest
        try:
            result = check(book)
        finally:
            del book._probe
    tmp = tempfile.NamedTemporaryFile(dir=folder, delete=False)
    try:
        with tmp:
            tmp.write(digest.encode("ascii"))
        os.replace(tmp.name, folder / _BINDING)
    finally:
        Path(tmp.name).unlink(missing_ok=True)
    return result


def set_target(url):
    from urllib.parse import urlsplit
    FeishuUser(url)
    if urlsplit(url).netloc.lower() != "my.feishu.cn":
        raise ValueError("只接受个人飞书 my.feishu.cn 的电子表格直链。")
    clean = "https://my.feishu.cn/sheets/" + FeishuUser(url)._spreadsheet
    existing = target()
    if existing and existing != clean:
        raise FeishuError("已存在另一份目标表，禁止自动替换。")
    if not existing:
        settings._save("owner", {"url": clean})
    return {"target": "已记录个人飞书表格，尚未验证在线权限"}


def target():
    url = settings._read(settings.root() / 'owner.dpapi').get('url')
    if url:
        FeishuUser(url)
        if not url.startswith("https://my.feishu.cn/sheets/"):
            raise FeishuError("仅允许个人飞书直链。")
    return url


def configured_book():
    url = target()
    if not url:
        raise FeishuError("尚未设置个人飞书表格，请先选择目标。")
    if not (settings.root() / _BINDING).is_file():
        raise FeishuError("已指定个人飞书表格，请先完成本人授权。离线副本可用 --local。")
    return FeishuUser(url)


class FeishuUser(Feishu):
    def __init__(self, url: str):
        # Reuse URL validation, range handling and protocol helpers only. Never
        # get an app token or fall back to an app if user authorization fails.
        super().__init__("user", "user", url)
        self._credentials = {}

    def _login(self):
        raise FeishuError("本人模式不能切换到应用身份。")

    def _call(self, method, endpoint, payload=None):
        query = []
        read = _READ.fullmatch(endpoint) if method == "GET" else None
        if read:
            endpoint = read[1]
            query = ["--params", '{"valueRenderOption":"Formula"}']
        elif endpoint not in _ENDPOINTS.get(method, ()):
            raise FeishuError("拒绝超出已绑定表格操作范围的请求。")
        if hasattr(self, "_probe"):
            if method != "GET":
                raise FeishuError("授权核验期间仅允许读取。")
            pinned = self._probe
        else:
            try:
                pinned = (settings.root() / _BINDING).read_text("ascii")
            except (OSError, ValueError):
                raise FeishuError("请先绑定飞书本人身份和目标电子表格。") from None
        if pinned != _fingerprint(self._spreadsheet):
            raise FeishuError("飞书账号、应用或目标表与首次绑定不符，已暂停。")
        args = ["api", method, self._base + endpoint, "--as", "user", "--format", "json", *query]
        if payload is not None:
            args.extend(["--data", "-"])
        result = _run(args, payload)
        data = result.get("data")
        if (result.get("ok") is not True or not isinstance(data, dict)
                or data.get("spreadsheetToken", self._spreadsheet) != self._spreadsheet):
            raise FeishuError("飞书本人操作结果或目标不匹配，请回读核对。")
        return data
