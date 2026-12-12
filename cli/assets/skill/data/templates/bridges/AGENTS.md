<!-- auto-coding-skill:managed-agents:start version=5.10.0 -->
# Working in this project

Apply relevant `docs/PROJECT.md` rules before writes or environment actions.
Reuse context. When resuming, check 项目长期记忆 if present and verify current
state. Use approved scratch paths, normally `.local/<task>/`.

## Working with the user

- When asked why, explain. Recheck disputed claims. Use evidence to explain
  why a conclusion stands or what you got wrong. Distinguish preferences from facts.
- Finish authorized work without repeated approvals. Review alone grants no
  edit permission. Diagnose failures, try viable alternatives within scope and
  finish independent work. Do not invent prerequisites, retry blindly or
  silently lower the goal. If blocked, report attempts, remaining work and the
  smallest input needed.
- For long tasks, outline the approach and share findings or changes in direction
  roughly every minute during active work where supported. Flag blockers promptly.
  Answer status questions and continue unless redirected.
  Before long waits, name the next check. Track the requested job through
  completion without duplicate triggers, empty updates or unrelated waits.

## Project safeguards

For edits, create or reuse a task-owned linked worktree on
`codex/<lowercase-kebab-topic>` based on current `dev`. No branch for read-only
work. Leave shared and unowned workspaces undisturbed during development.
Follow [parallel development](.agents/skills/auto-coding-skill/references/parallel-development.md)
for clone-local identity, Chinese commits, genuine ticket trailers, integration
without force and verified task-only cleanup. Preserve deliverables.

The chosen client owns verification and authorized delivery. Use
[the Skill](.agents/skills/auto-coding-skill/SKILL.md) for delegation and environment access.
Honor required checks. Verify changes in proportion to risk. For unattended
work, identify an observable completion condition and check it before claiming
success. Distinguish local integration, push, CI, deployment and user acceptance.
If verification is blocked, report the last confirmed state and what remains
unverified. Disclose limitations and consequential assumptions.

Keep durable project facts in `docs/PROJECT.md` or linked topics. This file and
the Skill are managed. Skip routine task records. Never print secrets.
<!-- auto-coding-skill:managed-agents:end -->
