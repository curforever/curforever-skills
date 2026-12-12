# Local Project Continuity Protocol

## Project ownership before file operations

A workspace can contain broad parent projects and specific child projects at any depth. Directory depth, terminal cwd, Git roots, package manifests, and the presence of an AGENTS file are evidence, not a project boundary by themselves. A parent may have its own planning work as well as independently maintained children.

Resolve the current work item before reading broadly or writing. An explicit skill call is required for initialization or restructuring. A quoted skill name, discussion, code refactor, missing files, project switch, or a previous plan does not invoke either skill. An independently authorized task may proceed within its own scope.

1. Use the user's explicit project goal and applicable local scope declarations. Resolve a supplied file path to its owning project; do not turn a source module into a project. When the user explicitly chooses a broad planning scope, use that parent for the planning work.
2. Look up a project name or chat alias through the available workspace/parent navigation and verify the local AGENTS declaration. For a path, find the nearest applicable declared project; generic ancestor instructions alone do not prove ownership.
3. A useful scope declaration identifies role (workspace/parent/child/associated materials), project root, responsibility, parent project, progress entry, and independent children. Use local relative paths where practical. Existing equivalent conventions are acceptable; no new machine-readable registry is required.
4. An associated-materials folder may explicitly point to the owning child elsewhere in the same authorized workspace. Keep its original files in place and use the owner's progress. Follow the declared logical parent chain as well as applicable physical ancestor instructions; detect cycles or conflicting mappings before writing. A link does not grant new permissions.
5. In legacy folders, use the task, existing handoff, deliverable and maintenance responsibility. High-confidence ownership can be stated and used without asking again. An uninitialized module/task is recorded in the nearest responsible parent; do not create a new project just to save a checkpoint. Ask only when competing roots materially change ownership or authorization.
6. Do not recognize dependencies, vendor trees, downloaded upstream repositories, caches, generated artifacts, test fixtures or reference snapshots as personal child projects merely because they contain AGENTS or Git metadata. When actually editing authorized upstream code, still honor its applicable development instructions.

For substantive work, briefly identify the owning project, current task scope and progress destination. Reuse that resolution for the work item. A chat can change projects or include multiple work items; resolve each instead of permanently tying the chat to its initial cwd. Never use home, the skill installation folder, or an unrelated workspace as a fallback.

## Read child context carefully and parent context briefly

- Read the owning project's AGENTS and relevant PROGRESS sections carefully: current goal, verified results, blockers, next steps and conventions. Read its README, decisions and indexed knowledge only as needed for the task.
- Along the declared parent chain, read the parent's goals, constraints, coordination summary and relevant child index briefly. Expand only when these affect the task; do not recursively load every child, sibling or parent's historical knowledge. A broad parent task starts from its own summary/index and follows relevant children selectively.
- Inherit applicable ancestor instructions. Keep instruction inheritance distinct from progress ownership: reading parent instructions does not move child progress into the parent.
- A parent's old product record may be historical. Prefer the dated, owning child's current handoff for that product; preserve discrepancies rather than silently converting old verification into current verification.

## Authorized write set and close propagation

Keep detailed progress, decisions and reusable knowledge with the owner. In the direct parent, keep the child name, responsibility and relative progress link. Temporarily surface dependencies, blockers or decisions only where another project needs them. Remove resolved notices while preserving evidence at the owner. Leave already correct indexes untouched. Repair missing higher navigation only as authorized. Never mirror child timelines or personal material upward.

Without an independent child, write the task under the nearest responsible parent's PROGRESS with a clear task label. With multiple projects in one chat, update each actual owner and its index; the workspace receives only real workspace governance/coordination work. No new project is required for every temporary task.

Read the latest file just before editing. Merge by work direction and preserve concurrent edits, other directions, valid decisions and authorizations. Verify the resulting diff against the newest content. Preserve competing versions when a conflict cannot be reconciled safely. No substantive change means no timestamp-only rewrite.

The allowed write set is the selected project plus the small parent/ancestor indexes above, or an explicitly authorized governance/migration set. Do not broaden into business source, other projects, remote services, external dependencies or a standalone cross-project knowledge base. Git/remote operations are not part of documentation maintenance unless separately authorized. Related paths do not themselves authorize sensitive access or external publication.

## Documents proportional to the project

- Core handoff: AGENTS.md and PROGRESS.md. Preserve an existing lightweight convention.
- README.md is optional. Keep useful public pages, generated indexes, run/build instructions and reader documentation. Change generators where applicable. To retire redundant navigation under separate authorization, first preserve unique content, update inbound links, and keep a recoverable copy.
- DECISIONS.md: create/use when there are actual future-shaping decisions.
- knowledge/INDEX.md and topic files: create/use when there is reusable project knowledge; do not manufacture empty documents.
- PRODUCT, DESIGN, thematic logs and other useful existing documents are valid; do not rename or delete them to force a template.
- Keep AGENTS.md as the editable rule source. If CLAUDE.md is supported, its intended target is a symbolic link to the same directory's AGENTS.md. Check the target and any independent instructions before editing. Preserve distinct content for reconciliation. Record unsupported or incorrect links and continue unaffected work. Do not create copied substitutes.

Keep scope declarations and stable guidance concise. Put current results in PROGRESS and child navigation in a short parent index. Standard projects may use the fuller structure below; lightweight projects need only enough sections to resume safely.

## PROGRESS content

Keep a working summary for each direction. Record the objective, last verified state and date, meaningful evidence and changed paths, open items, blockers, live decisions and next action. No fixed set of empty headings. A direction label need not be a Git branch or session identifier.

Use separate sections in PROGRESS.md for simultaneous directions in one project. Only split durable parallel work or recurring edit collisions into progress/<direction>.md, linking from the project PROGRESS.md. Use existing supplements if they already serve this purpose. Preserve work in other sections.

At full close consolidate each affected direction to the latest three substantive updates. Exclude duplicate or date-only events. Summarize older useful results as dated milestones and archive detail only when it helps recovery. Remove stale repetitions from the working summary. Retain all open work, blockers, active decisions, evidence and meaningful dates regardless of age. Preserve continuing directions and original source material. Use Asia/Shanghai for dates unless a local convention applies. Moving a record does not rerun a test, verify a remote, or complete a task.

## Decisions and knowledge

Material decisions identify date, context, choice, rationale, alternatives, impact, source, status (已验证/暂定/待验证) and review trigger. Reusable knowledge identifies source, date, confidence/status, last review and review trigger. Existing equivalent formats can remain. Project knowledge remains separate from standalone cross-project memory; do not load a whole knowledge tree by default.

Sensitive material (keys, cookies, personal/internal/customer data or unredacted records) is not copied into handoffs, parent indexes or public documents. Respect existing explicit authorization for necessary handling; when new sensitive recording is required, identify the exact destination and obtain the missing authorization. Do not ask again for already authorized routine governance actions.

## Migration, structure changes and reversibility

Honor a user's explicit governance plan and subsequent corrections. Once approved, carry out the authorized migration without per-file approval. Preserve meaningful history with backups and an old-to-new ownership/path mapping. A governance change may move records without moving the application or original materials. Prefer redirects where old links must remain valid, and do not overwrite a distinct destination silently.

Routine scope/index/link fixes may proceed within authorization. Stop only the ambiguous or destructive part if there is a material goal/source conflict, unclear mapping, irreversible overwrite/deletion, new sensitive recording, permission problem with necessary effects, or external impact. Continue independent approved work. Do not impose a full-workspace scan on ordinary init/resume/close; broad scans require the user's scope.

## Lightweight verification and platform compatibility

Check selected scope/parent paths, cycle-free ownership, relevant navigation links, expected files/sections for the chosen document level, migration mappings and actual symbolic-link targets. Resume reports only and never repairs. Validate skill edits at their real source if installed through a symlink/junction; preserve installation links and unrelated UI/configuration. Skill text is guidance, not a filesystem sandbox or guaranteed hook.

Codex and Claude use the same workflow and AGENTS body; discoverability of the skill in each platform must be checked independently. A missing Claude entry does not justify changing app configuration, installing global copies or blocking unrelated project work.

## Example ownership outcomes

- A deep tool folder can own its handoff; its parent receives only an index.
- A shallower presentation project can include multiple repos/components under one goal without splitting each component.
- A book library can be a parent with individual book projects, while original manuscripts remain in explicitly associated folders.
- A domain parent can contain ordinary material subfolders and independent apps; tasks in uninitialized material folders fall back to the domain parent's progress.
