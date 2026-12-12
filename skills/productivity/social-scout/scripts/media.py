"""离线媒体工具。仅处理本机图片或 WAV，不下载模型，不登录平台。"""

import argparse
import json
import os
from pathlib import Path, PureWindowsPath
import shutil
import stat
import subprocess
import sys
import wave


def local_file(name):
    windows = PureWindowsPath(name)
    if (not name or windows.drive.startswith("\\") or ":" in name[len(windows.drive):]
            or (windows.drive and not windows.root)):
        raise ValueError("只接受本地文件路径，不能传链接或共享路径。")
    path = Path(os.path.abspath(name))
    if os.name == "nt":
        import ctypes
        if not windows.is_absolute() and path.drive.startswith("\\"):
            raise ValueError("请使用本地磁盘文件。")
        if ctypes.windll.kernel32.GetDriveTypeW(path.anchor) not in (2, 3, 6):
            raise ValueError("请使用本地磁盘文件。")
    try:
        for part in [*reversed(path.parents), path]:
            info = part.lstat()
            if (stat.S_ISLNK(info.st_mode) or
                    getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
                raise ValueError("请使用本地文件的实际路径，不接受符号链接。")
        if stat.S_ISREG(info.st_mode):
            return path
    except OSError as exc:
        raise ValueError("本地文件不存在或不能读取。") from exc
    raise ValueError("请提供本地普通文件。")


def ocr_request(*args):
    if os.name != "nt":
        raise RuntimeError("Windows OCR 仅适用于 Windows。")
    shell = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    proc = subprocess.run([str(shell), "-NoProfile", "-NonInteractive", "-File",
                           str(Path(__file__).with_name("ocr.ps1")), *args],
                          capture_output=True, timeout=60)
    try:
        result = json.loads(proc.stdout)
    except (ValueError, UnicodeError) as exc:
        raise RuntimeError("无法启动 Windows OCR，请检查脚本权限和语言包。") from exc
    if proc.returncode or "error" in result:
        raise RuntimeError("Windows OCR 失败。" + result.get("error", "未返回识别结果。"))
    return result


def probe():
    try:
        status = ocr_request("-Probe")
    except (OSError, RuntimeError, subprocess.TimeoutExpired) as exc:
        status = {"available": False, "error": str(exc)}
    return {"ocr": status, "whisper_cli": bool(shutil.which("whisper-cli")),
            "note": "只检测引擎和语言包。实际识别须试跑。语音转写另需本地模型。"}


def ocr(path, lang):
    if path.suffix.lower() not in {".png", ".jpg", ".jpeg", ".bmp"}:
        raise ValueError("只接受 PNG、JPEG、BMP 图片。")
    args = ["-ImagePath", str(path)]
    if lang:
        args.extend(["-Language", lang])
    result = ocr_request(*args)
    if not result.get("text", "").strip():
        raise RuntimeError("未识别到文字，请人工核对原图。")
    return dict(result, file=path.name, warning="逐项对照原图，尤其是品名、规格、价格和小数点。")


def check_wav(path):
    try:
        with wave.open(str(path), "rb") as stream:
            if (stream.getnchannels(), stream.getsampwidth(), stream.getframerate()) == (1, 2, 16000):
                if stream.getnframes() > 0:
                    return
    except (wave.Error, EOFError):
        pass
    raise ValueError("需要本地 16 kHz 单声道 16 位 PCM WAV 音频。")


def transcribe(path, model):
    tool = shutil.which("whisper-cli")
    if not tool:
        raise RuntimeError("缺少 whisper.cpp 的 whisper-cli，未转写。可改读已有字幕。")
    if path.suffix.lower() != ".wav" or model.suffix.lower() != ".bin":
        raise ValueError("请提供本地 WAV 音频和 whisper.cpp 的 .bin 模型。")
    check_wav(path)
    proc = subprocess.run([tool, "-m", str(model), "-f", str(path), "-l", "zh"],
                          capture_output=True, timeout=900)
    if proc.returncode or not proc.stdout.strip():
        raise RuntimeError("本地转写失败或无文字，检查音频与模型，改读已有字幕。")
    return {"file": path.name, "text": proc.stdout.decode("utf-8").strip(),
            "warning": "仅为自动语音转写，按时间点复核原声和画面。"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("probe", help="检查 Windows OCR 和 whisper-cli")
    image = commands.add_parser("ocr", help="读取一张本地图片")
    image.add_argument("image", help="本地 PNG / JPEG / BMP")
    image.add_argument("--lang", help="已安装的语言标签，优先简体中文")
    audio = commands.add_parser("transcribe", help="本地中文语音转写")
    audio.add_argument("audio", help="本地 16 kHz 单声道 16 位 WAV")
    audio.add_argument("--model", required=True, help="已备好的本地 whisper.cpp 中文兼容模型 .bin")
    args = parser.parse_args()
    try:
        if args.command == "probe":
            result = probe()
        elif args.command == "ocr":
            result = ocr(local_file(args.image), args.lang)
        else:
            result = transcribe(local_file(args.audio), local_file(args.model))
    except (OSError, RuntimeError, ValueError, subprocess.TimeoutExpired) as exc:
        result = {"error": str(exc)}
    print(json.dumps(result, ensure_ascii=False))
    return int("error" in result)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
