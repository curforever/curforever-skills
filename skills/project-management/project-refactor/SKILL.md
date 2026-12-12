---
name: project-refactor
description: "仅在用户明确调用 $project-refactor 梳理目录、项目归属和交接引用时使用。讨论方案、普通代码重构、缺失链接都不触发搬迁。"
---

# Project Refactor

Proceed only when the user deliberately invokes $project-refactor or selects this skill explicitly. An explicit client slash command also qualifies. A mention, design discussion or ordinary code change is insufficient. Read [the continuity protocol](references/protocol.md). Distinguish inspection from permission to move. For a review-only request, present the map and stop before any write.

## Map the affected ownership

Record old/new paths or governance roots and the user's intent. An ownership change may move the handoff into a child while keeping the application and original materials physically unchanged. Resolve the affected child and parent chain, reading detailed child context and brief parent context.

Inspect affected AGENTS, PROGRESS, optional README, Claude links, decisions, indexes and the minimal necessary topics. Confirm real paths, junctions, Git roots, active edits, ownership cycles and destination collisions. If a move is already complete and correct, verify and leave it untouched.

## Apply clear mappings

For authorized moves, preserve originals and working changes with a reversible map and checksums. Update the relevant scope declarations, progress destinations, indexes, scripts and shortcuts within the requested scope. Validate each batch before starting the next. Keep existing compatibility links unless explicitly retired.

Reread before each write; merge concurrent changes instead of restoring a stale snapshot. Handle clear one-to-one moves and links within existing authorization. Isolate only materially ambiguous mappings, distinct destination content, irreversible overwrite/deletion or new sensitive/external effects; continue independent approved work.

Check actual paths, Git state, direction links, parent chains, prior references and symlink targets. Test affected entry points when authorized. If reverting, preserve edits made since the snapshot. Report changes, verified outcomes, historical mappings and remaining exceptions. No implicit remote or destructive actions.
