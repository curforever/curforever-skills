# 首次接入、授权及恢复

## 环境

- Windows，Python 3.12。脚本均可用绝对路径运行，示例从技能目录执行。云端常规读写只用标准库。Excel 模式需要 openpyxl 3.1.5。若已配置独立环境，在 PowerShell 中以 `& "$env:LOCALAPPDATA\renovation-notes\venv\Scripts\python.exe" -B -X utf8` 替代 python。
- 真实进度和加密配置在当前用户的 LocalAppData 下的 renovation-notes。测试可设 RENOVATION_HOME 指向隔离的可写目录，并用 RENOVATION_LIBRARY 指向对应的本地笔记本。工作区沙箱中配置不可见时要说明需要访问个人本机配置，不能在临时目录中假装已绑定。
- `python scripts/notes.py doctor` 仅查本地可用性，追加 `--online` 进行官方接口只读鉴权，核实笔记本和三表。不得根据网页已登录推断 API 授权。

## 一次性设置

1. 用户明确提供原表后，执行 `python scripts/migrate.py "原件.xlsx" "新副本.xlsx"`。保留语雀原件，只提取装修页和两个新辅助页。文件名已存在会停止。目标缺少「装修」、存在跨页引用、外部链接或多余数据列时先核实，禁止把完整原本上传。只要已导入就不重复迁移。
2. 在用户指定空间将副本导入为飞书电子表格。核对表头、预算与 SUM 范围、颜色、分区、合并、局部加粗、删除线、换行和总计。导入后的首轮只读检查先运行 inspect 并与源数据核对。无法识别的分区不自动搬动或改名。
3. 只允许个人飞书私人空间。链接分享保持关闭，确认只有本人。运行 `python scripts/notes.py target "个人电子表格直链"`（仅 my.feishu.cn/sheets/…），将目标以 Windows DPAPI 加密保存。锁定后不接受换表或换身份。不添加协作者，不把应用作为文档成员，不复用企业身份。
4. 将校验后的[飞书官方 CLI](https://github.com/larksuite/cli)（已测命令版本 1.0.101）置于本机配置目录的 bin/lark-cli.exe，单独建立 lark-config 子目录。运行 `python scripts/personal.py`。说明首次需创建应用，授权范围可能涵盖个人可访问的其他表格。只有用户自愿在本机输入 YES 后才启动流程。两步都选个人身份，申请 sheets:spreadsheet，不要求全域授权。若只支持企业、要求组织审批或其他业务权限则停止。脚本仅在核对 CLI 用户身份、范围和目标表可读后绑定。用 `python scripts/notes.py bind-owner` 可以在授权后重新核验。每次操作核对应用、用户与表格摘要，不会回退到应用身份。参阅[身份与权限说明](https://github.com/larksuite/cli/blob/main/skills/lark-shared/references/lark-shared-identity-and-permissions.md)。
5. 打开 [AI 好记技能中心](https://aihaoji.com/skill)，选「立即获取API key」。核实账号具备开放平台权益。需要 note:list、note:read，新建解析还需 note:create。Win + R 运行 `control /name Microsoft.CredentialManager`，进入 Windows 凭据，添加普通凭据。地址写 `renovation-notes/aihaoji`，用户名写字面量 `apiKey`，密码只粘贴密钥原文。优先使用这条普通凭据。无此项才依次尝试 AIHAOJI_API_KEY、技能原有加密配置和官方本地配置。doctor 只输出来源及状态。收到 membership_inactive 时核对相应账号权益，不付费、不替用户轮换凭据。已导出本地笔记可执行 `python scripts/notes.py library "对应笔记本目录"`。同一视频有不同原文时用 --export 明确版本。
6. 用户有可用的本机初始快照时，保存在配置目录 baseline.xlsx，只供预演。用独立 Python 环境依次执行 `python scripts/notes.py prepare "BV 完整链接" --offline` 和 `python scripts/notes.py apply "变更.json" --offline`。无联网和改表操作，明确说明快照可能落后于飞书。正式执行时重新读取云端和比对差异，不能复用快照计划。正式上线前用一条用户指定的新视频及其重复链接核实。测试在独立副本中完成，禁止用虚构数据污染日常表。

## 重试与恢复

- `python scripts/notes.py inspect` 读当前快照。所有命令都能在 inspect/prepare/apply/resume/restore 后加 `--local "已迁移的测试副本.xlsx"`，本地模式不能创建新的远程解析。预演只读数据，不运行 --commit。
- `python scripts/notes.py resume` 检查未完成批次。核对原请求授权和当前目标之后加 `--commit` 续跑。主表已有变化时只补缺项，遇到外部改动、插行结果不明或权限不足要保留快照并反馈。不要直接删状态文件。
- 逐项授权后，用 prepare 原链接加 `--review`，检查 review、原句和拟改句。按原待审列表重建计划，已批准项用 refine/add/new，未决定用 review，用户明确放弃用 skip。每项 where、before 和 after 的文本必须与原提案一致。用 `apply "变更.json" --approved` 预览，核实后再加 `--commit`。预算修改及删除旧知识不属于常规编辑命令，须明确单独处理。
- 恢复指定批次先执行 `python scripts/notes.py restore 批次号`，用户明确要求恢复该批次时加 `--commit`。只有该批次之后的现值、目标位置仍一致才可恢复。按原单元格内容恢复并记录操作，保留插入的空行，避免移位伤及其他数据。原地格式变化仍需对照原件和历史版本。
