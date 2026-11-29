---
name: auto-coding-skill
description: Use in opted-in projects for project context, task-matched Gemini-first assistance under Codex control, or safe updates to managed guidance.
---

# Auto Coding Skill

The repository's `AGENTS.md` is the shared entry point. If its instructions and
the applicable project context are already in this chat, use them; revisit when
the checkout, constraints, or task scope changes.

For a project fact, start at the relevant section of `docs/PROJECT.md` and
follow its links. Shared endpoint and credential **lookup** guidance lives in
`docs/ENVIRONMENT.md`; do not dump access records into tool or chat output.

For branch names, repository identity, Chinese commits, integration or cleanup
of task worktrees, visualizations, temporary outputs and refs, see
[parallel development](references/parallel-development.md). For a Skill upgrade,
preview with `autocoding init --dry-run`. If managed content has diverged,
review and migrate project facts before explicitly replacing it with a private
external backup. Existing project documents are never overwritten by init/sync.
`autocoding doctor` is an optional read-only diagnostic, not a development step.

Codex owns delivery. Before drafting a shareable, independently checkable result
that would save meaningful Codex work, prefer [agy](references/optional-agy.md)
as its first producer when included Gemini quota is available. Choose one live
model and thinking effort for this task. Validate its result locally; do not
produce a second draft for comparison. Keep trivial, private or privileged work
here. If agy is unavailable, out of quota or unsuccessful, continue in this chat.
