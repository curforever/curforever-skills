"""Per-user Windows settings. No network calls and no credentials on the command line."""
import ctypes as ct
import getpass
import json
import os
from pathlib import Path
import re
import sys
import tempfile
import warnings

from feishu import Feishu


def root() -> Path:
    override = os.getenv("RENOVATION_HOME")
    if override:
        return Path(override).expanduser()
    base = os.getenv("LOCALAPPDATA")
    if base and "#!sandbox." in base:
        # A per-process temporary directory cannot retain the user's settings.
        base = None
    return (Path(base) if base else Path.home() / "AppData" / "Local") / "renovation-notes"


class _Blob(ct.Structure):
    _fields_ = [("size", ct.c_uint32), ("data", ct.c_void_p)]


def _dpapi(data: bytes, decrypt=False) -> bytes:
    if os.name != "nt":
        raise RuntimeError("本地加密配置需要 Windows，可改用环境变量。")
    crypt = ct.WinDLL("crypt32")
    transform = crypt.CryptUnprotectData if decrypt else crypt.CryptProtectData
    transform.argtypes = [ct.POINTER(_Blob), ct.c_void_p, ct.c_void_p, ct.c_void_p,
                          ct.c_void_p, ct.c_uint32, ct.POINTER(_Blob)]
    transform.restype = ct.c_int
    free = ct.WinDLL("kernel32").LocalFree
    free.argtypes = [ct.c_void_p]
    free.restype = ct.c_void_p
    buf = ct.create_string_buffer(data)
    source = _Blob(len(data), ct.addressof(buf))
    target = _Blob()
    try:
        # CRYPTPROTECT_UI_FORBIDDEN only. Never use CRYPTPROTECT_LOCAL_MACHINE.
        if not transform(ct.byref(source), None, None, None, None, 1, ct.byref(target)):
            raise RuntimeError("Windows 无法处理本地加密配置，请在原账户下重新设置。")
        return ct.string_at(target.data, target.size)
    finally:
        ct.memset(ct.addressof(buf), 0, len(buf))
        if target.data:
            ct.memset(target.data, 0, target.size)
            free(target.data)


def _read(file, encrypted=True):
    try:
        data = file.read_bytes()
        if encrypted:
            data = _dpapi(data, decrypt=True)
        result = json.loads(data.decode("utf-8-sig"))
        if not isinstance(result, dict):
            raise ValueError
        return result
    except FileNotFoundError:
        return {}
    except (OSError, ValueError):
        raise RuntimeError("无法读取本地配置，请检查文件权限或重新设置。") from None


def _save(service, settings):
    # Protect the entire record before touching disk. Preserve a previous
    # working configuration if an interrupted update cannot replace it.
    ciphertext = _dpapi(json.dumps(settings).encode("utf-8"))
    folder = root()
    folder.mkdir(parents=True, exist_ok=True)
    tmp = tempfile.NamedTemporaryFile(dir=folder, delete=False)
    try:
        with tmp:
            tmp.write(ciphertext)
            tmp.flush()
            os.fsync(tmp.fileno())
        os.replace(tmp.name, folder / (service + ".dpapi"))
    finally:
        Path(tmp.name).unlink(missing_ok=True)


def _key(value):
    if not isinstance(value, str) or not re.fullmatch(r"[!-~]+", value):
        raise ValueError("密钥不能为空或包含空白、控制字符。")
    return value


AI_TARGET = 'renovation-notes/aihaoji'


class _Credential(ct.Structure):
    # Prefix of WinCred CREDENTIALW through CredentialBlob.
    _fields_ = [('Flags',ct.c_uint32),('Type',ct.c_uint32),
                ('TargetName',ct.c_void_p),('Comment',ct.c_void_p),
                ('TimeLow',ct.c_uint32),('TimeHigh',ct.c_uint32),
                ('CredentialBlobSize',ct.c_uint32),('CredentialBlob',ct.c_void_p)]


def _password(raw):
    try:
        value = raw.decode('utf-16-le').removesuffix('\0')
        return _key(value)
    except ValueError:
        raise ValueError("请编辑装修技能的 Windows 普通凭据，密码只填 API Key 原文。") from None


def _windows_key():
    if os.name != 'nt':
        return ''
    api = ct.WinDLL('Advapi32',use_last_error=True)
    ptr = ct.POINTER(_Credential)()
    read = api.CredReadW
    read.argtypes = [ct.c_wchar_p,ct.c_uint32,ct.c_uint32,ct.POINTER(ct.POINTER(_Credential))]
    read.restype = ct.c_int
    free = api.CredFree
    free.argtypes = [ct.c_void_p]
    free.restype = None
    # Ask only for this exact generic credential. Never enumerate other records.
    if not read(AI_TARGET,1,0,ct.byref(ptr)):
        if ct.get_last_error() == 1168:  # ERROR_NOT_FOUND
            return ''
        raise RuntimeError("无法访问指定的 Windows 普通凭据，请在原用户账户下重试。")
    try:
        entry = ptr.contents
        if not entry.CredentialBlob or not 0 < entry.CredentialBlobSize <= 2560:
            raise ValueError("装修技能的 Windows 普通凭据为空或格式不符。")
        return _password(ct.string_at(entry.CredentialBlob, entry.CredentialBlobSize))
    finally:
        free(ptr)


def ai_credential():
    for label, get in (
        ('Windows 普通凭据', _windows_key),
        ('环境变量', lambda: os.getenv("AIHAOJI_API_KEY")),
        ('技能加密配置', lambda: _read(root() / "aihaoji.dpapi").get("apiKey")),
        ('AI 好记原有配置', lambda: _read(Path.home() / ".aihaoji" / "config.json", encrypted=False).get("apiKey")),
    ):
        value = get()
        if value: return _key(value),label
    return "", "未配置"


def ai_key() -> str:
    return ai_credential()[0]


def _feishu(app_id, app_secret, url):
    if not isinstance(app_id, str) or not re.fullmatch(r"cli_[A-Za-z0-9_-]+", app_id):
        raise ValueError("飞书自建应用 App ID 格式无效。")
    _key(app_secret)
    if not isinstance(url, str) or re.search(r"\s", url):
        raise ValueError("飞书电子表格链接格式无效。")
    Feishu(app_id, app_secret, url)  # Constructor validates the URL without making a request.
    return {"app_id": app_id, "app_secret": app_secret, "url": url}


def feishu_config() -> dict:
    env = {"app_id": os.getenv("FEISHU_APP_ID"), "app_secret": os.getenv("FEISHU_APP_SECRET"),
           "url": os.getenv("FEISHU_SHEET_URL")}
    # A partial environment must not silently rebind a stored credential to another file.
    source = env if any(env.values()) else _read(root() / "feishu.dpapi")
    if any(not source.get(k) for k in env):
        return {}
    return _feishu(*(source[k] for k in env))


def main(argv=None):
    args = sys.argv[1:] if argv is None else argv
    if args not in (["aihaoji"], ["feishu"]) or not sys.stdin.isatty():
        print("请在交互式终端执行 python -B scripts/settings.py feishu 或 aihaoji，"
              "不要将密钥写入命令。", file=sys.stderr)
        return 2
    service = args[0]
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", getpass.GetPassWarning)
            if service == "feishu":
                app_id = input("飞书自建应用 App ID > ").strip()
                secret = getpass.getpass("App Secret（隐藏输入）> ")
                url = input("飞书电子表格直链 > ").strip()
                config = _feishu(app_id, secret, url)
            else:
                config = {"apiKey": _key(getpass.getpass("AI 好记 API Key（隐藏输入）> "))}
        _save(service, config)
    except (OSError, EOFError, KeyboardInterrupt, getpass.GetPassWarning, RuntimeError, ValueError):
        print("未保存。请核对凭据格式、表格直链、Windows 终端及本地目录权限。", file=sys.stderr)
        return 1
    print("已为当前 Windows 用户加密保存。尚未验证在线权限。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
