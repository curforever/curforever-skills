"""Interactive opt-in to an isolated official Feishu CLI. No credentials in arguments."""
import json
import subprocess
import sys
import owner
import notes


def needs_setup(exe, folder, env):
    # Read only the status code. Never echo identifiers or credentials.
    p = subprocess.run([str(exe), "auth", "status", "--json"], cwd=folder, env=env,
                       capture_output=True, timeout=20)
    try:
        state = json.loads(p.stdout or p.stderr)
        if state.get("error", {}).get("subtype") == "not_configured":
            return True
        if not p.returncode and state.get("brand") == "feishu" and state.get("appId"):
            return False
    except (ValueError, AttributeError):
        pass
    raise RuntimeError("无法确认独立飞书配置，已停止。请保留窗口以便排查。")


def main():
    if not sys.stdin.isatty() or not owner.target():
        raise RuntimeError("请先设定个人飞书目标后，在本机终端运行本程序。")
    exe, folder, env = owner._context()
    create = needs_setup(exe, folder, env)
    print("装修速查 · 个人飞书授权\n请全程选择个人身份。如页面只允许企业，要求组织审批、其他业务权限或添加协作者，请取消。")
    if create:
        print("首次授权将打开飞书官方应用创建流程，随后需用个人身份授权电子表格。")
    print("申请 sheets:spreadsheet。飞书的授权范围可能包含你可访问的其他电子表格。")
    print("本技能只操作已选的私人表格。不更改分享设置，也不接入已有的其他工作区。")
    if input("同意继续请输入 YES 并回车，其他输入退出 > ").strip() != "YES":
        print("已取消。")
        return 1

    def interactive(*args):
        if subprocess.run([str(exe), *args], cwd=folder, env=env).returncode:
            raise RuntimeError("官方授权未完成，未尝试写表。请保留非敏感错误提示。")

    if create:
        interactive("config", "init", "--new", "--brand", "feishu", "--lang", "zh")
    interactive("auth", "login", "--scope", "sheets:spreadsheet")
    result = notes.run(["bind-owner"])
    print(f"本人身份和三页结构已核验，可读 {result['entries']} 个位置。本次未写入表格。")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (KeyboardInterrupt, EOFError, OSError, RuntimeError, ValueError, subprocess.SubprocessError) as e:
        print(str(e) if isinstance(e, (RuntimeError, ValueError)) else "授权已中断，请检查终端和网络。")
        sys.exit(1)
