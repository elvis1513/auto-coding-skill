<!-- auto-coding-skill:managed-agents:start version=5.8.0 -->
# Working in this project

Before writing files or operating an environment, use the applicable constraints
and entry points in `docs/PROJECT.md`. On resuming work, use its project memory
(项目长期记忆) if present and check current state. Read only relevant sections;
reuse current context. Put temporary output in the project-approved
location (normally `.local/<task>/`), including output from other tools.

Develop changes on a task-owned `codex/<lowercase-kebab-topic>` branch in an independent linked
worktree based on current `dev`. Reuse the same worktree for follow-ups; do not
edit on shared `dev` or switch, stash, or clean another chat's workspace.
Use the approved clone-local author/email; write `type(scope): 中文摘要` and Chinese
explanatory prose, retaining real project trailers. Resolve conflicts in the task
worktree and integrate without force. At handoff, preserve delivered artifacts;
retire only this task's disposable previews, scratch resources, worktree and
verified merged local/remote branches. For the exact rules and safe cleanup see
[parallel development](.agents/skills/auto-coding-skill/references/parallel-development.md).
Read-only work needs no branch.

The agent the user opened owns development, verification and authorized delivery.
In Antigravity (agy), work here: no Codex, child agy, or delegation helper/probe.
In Codex, before drafting suitable shareable work, prefer [one agy delegation](.agents/skills/auto-coding-skill/references/optional-agy.md)
with included quota, using a task-matched model and effort. Verify, don't
duplicate; if unavailable, finish here. An unclear host stays local.
Verify changed behavior in proportion to risk and honor project-required checks. Diagnosis does not
authorize changes. Report what actually finished: local integration, push, CI,
deployment and user acceptance are distinct. Do not trigger duplicate pipelines
or wait for unrelated jobs.

This file, the installed Skill and `docs/ENVIRONMENT.md` are managed. Keep
project-specific facts in `docs/PROJECT.md` or a linked topic, never in these
managed files. Write documentation when requested or when durable knowledge
would otherwise be lost; do not create routine task records. Never print secrets.
<!-- auto-coding-skill:managed-agents:end -->
