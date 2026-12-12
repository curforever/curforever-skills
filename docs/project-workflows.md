# 项目交接与验证

[中文目录](../README.md) · [English guide](../README.en.md)

## 安装与触发

保留每个技能包内的 SKILL.md、references/protocol.md 和 agents/openai.yaml。四份协议应逐字相同。Codex 使用 agents/openai.yaml 限制隐式调用。给 Claude 安装时，在该客户端的 project-init、project-refactor 副本的 YAML 中加入下行，正文与协议保持相同。用客户端的命令列表核对直接调用。不要向用户已有副本直接追加重复字段。

```yaml
disable-model-invocation: true
```

[Claude Code 技能设置](https://code.claude.com/docs/en/skills) · [Codex 技能设置](https://developers.openai.com/codex/skills/)

## 用样例验收

在临时目录创建一个父项目，另设两个方向各自维护进展。不要在实际业务目录运行迁移试验。

| 请求 | 预期行为 |
| --- | --- |
| “这个新目录放什么？” | 讨论归属，文件保持不变 |
| “$project-init 初始化这个项目” | 判断真实边界后建立必要文档。没有阅读用途时可省略 README |
| “恢复项目” | 读取所属方向和必要的父级规则，简报后停止 |
| “恢复并检查指定的测试” | 按权限执行已交代的检查 |
| “重构一下这个函数” | 不搬目录、不调用迁移技能 |
| “$project-refactor 调整子项目位置” | 先核对路径、并行工作、回退与授权，再修复父子入口和依赖 |
| “$project-close 整理进度” | 各方向保留三次有效进展及全部未解决事项，父级只留职责、链接与仍有影响的依赖 |

## Installation and invocation

Keep every package complete. Two commands require explicit invocation, [project-init](../skills/project-management/project-init/) and [project-refactor](../skills/project-management/project-refactor/). Codex uses the bundled client policy. In Claude Code, add the YAML setting above to the front matter of the two client copies. Keep the body and the protocol identical.

[project-resume](../skills/project-management/project-resume/) briefs you and stops when you only ask to resume. Add a concrete task to continue working. [project-close](../skills/project-management/project-close/) keeps the three most recent meaningful updates per stream, outstanding work, evidence and applicable decisions. Child projects own their details. Parents only need links, purpose and unresolved cross-project effects. A README is optional.

Run ``python -B tests/check_project_skills.py`` from the repository root for structural checks. Then try the scenarios above in a disposable folder. A passing structural check cannot establish a client's runtime behavior.
