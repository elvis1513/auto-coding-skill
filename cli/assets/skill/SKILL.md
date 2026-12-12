---
name: auto-coding-skill
description: Use in opted-in projects for development and delivery in the current agent, optional Gemini assistance from Codex, or safe updates to managed guidance.
---

# Auto Coding Skill

The repository's `AGENTS.md` is the shared entry point. If its instructions and
the applicable project context are already in this chat, use them; revisit when
the checkout, constraints, or task scope changes.

Find project facts in the relevant section of `docs/PROJECT.md`. For an
environment-dependent action, follow that project's link to its approved
inventory. `docs/ENVIRONMENT.md` explains lookup and missing-source handling;
it contains no endpoints. Never dump access records into tool or chat output.

For branch names, repository identity, Chinese commits, integration or cleanup
of task worktrees, visualizations, temporary outputs and refs, see
[parallel development](references/parallel-development.md). For a Skill upgrade,
preview with `autocoding init --dry-run`. If managed content has diverged,
review and migrate project facts before explicitly replacing it with a private
external backup. Existing project documents are never overwritten by init/sync.
For an optional read-only comparison across projects, run `autocoding doctor
--fleet` from their parent or supply `--projects PATHS`. Only add `--remote`
to request live Git checks. Neither diagnostic is a development gate.

When changing a Jenkinsfile or its stage table, use the
[Jenkins stage guide](references/jenkins-stages.md) to keep display changes
separate from execution, dependencies and release gates.

The agent the user opened owns development, verification and authorized delivery.
Use the actual session, not the model name, installed executables, branch prefix
or an inherited environment variable, to decide what to do:

- **Antigravity (agy) directly:** work in this session with its selected model
  and native tools. Do not invoke Codex, start another agy, or run the delegation
  helper (even to probe). If quota blocks progress, report what remains here.
- **Codex directly:** before drafting a shareable, independently checkable result
  that saves meaningful work, prefer [one agy delegation](references/optional-agy.md)
  when included quota permits. Select model and effort for the task; verify the
  candidate instead of drafting it again. If unavailable or unsuccessful, finish
  the remaining work in this Codex session.

Other or unclear host: stay in the current session. Both direct hosts use the
same project permissions, task branch, linked worktree and delivery checks.
