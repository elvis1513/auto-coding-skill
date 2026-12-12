# Parallel repository development

## Choose the task workspace

Check the current branch and `git worktree list`. Name a new task branch
`codex/<topic>`: lowercase ASCII letters/digits, with single hyphens between
words, e.g. `codex/fix-upload-retry` or `codex/ri-2026-421-upload-retry` for a
real ticket. A ticket/date/type prefix is not mandatory. Check the exact name
in local heads, worktrees and the intended remote; on collision pick a distinct
slug, never take over the ref. Existing conversations may finish on their
original names. Reuse the linked worktree owned by this task for follow-ups. If
the host supplied a new **task-owned, clean, detached** linked worktree, confirm
its base and attach a unique task branch there; no second worktree is needed.
If starting in the primary checkout, create a separate linked worktree from
current `dev` (normally fetched `origin/dev`). If the base cannot be refreshed,
say which revision was used. Never repurpose a dirty or unowned workspace.
The `codex/` branch prefix is a repository convention for both direct hosts,
not a request to launch Codex. Run edits and tests in the selected worktree. Devices, databases, ports and
deployments are still shared; worktree isolation does not grant access to them.

## Attribute and describe the change

Determine the owning profile from project context or the owner before committing.
Verify the approved origin and both `git config --local --get user.name` and
`user.email`. If unclear or wrong, stop before commit/push. Never infer identity
from global settings, a machine login, the last author or a similar project.
Configure only the confirmed clone. Do not put personal/company addresses in
this public skill or change global settings. For new work, actual author **and**
committer must match. Preserve others' authors and existing history; for an
authorized cherry-pick use its verified source (`-x`), never `--reset-author`.

Write `type(scope): 中文摘要`; scope is optional. Types: `feat fix docs refactor
perf test build ci chore style revert`; `!` before the colon can mark a breaking
change. E.g. `fix(upload): 修复分片重试导致的重复写入`. Describe the actual change
in Chinese, including explanatory body paragraphs when needed. Keep identifiers,
fenced code and machine trailers in their original spelling. Native merge/revert
commits need Chinese titles too. In ticketed projects, retain genuine required
trailers (e.g. `Req:`/`FP:`, or `Req:`/`SR:`/`FP:` as the project specifies)
after a blank line. Never invent a ticket to pass validation. Check each actual
outgoing task commit; `autocoding check-commit <sha>` works without installing
hooks. It checks language/identity/structure, not whether a ticket really exists.

## Integrate

Reconcile current `dev` in the task branch. Resolve textual and behavioral
conflicts there, preserve both changes and recheck the affected behavior.
Ask only if product intent cannot be reconciled from the evidence. Serialize
final integration using the project's existing queue or a non-forced fast-forward.
If `dev` moves, reconcile and verify again; do not overwrite it.

For **local-only** delivery, fast-forward the local `dev` checkout only if
clean and unused. For authorized remote delivery without a required MR/queue,
`git push origin HEAD:refs/heads/dev` from the task worktree avoids switching
the shared checkout. Respect existing hooks and pipeline triggers. If a shared
checkout is busy, leave it intact and report which ref contains the result.

## Retire this task's outputs, runtime and branches

At handoff, separate the deliverables and evidence people still use from the
scratch work this task created. Keep final visualizations, shared/linked
previews, screenshots used for acceptance, project documents and required
backups accessible. If a deliverable is inside a temporary worktree, preserve
it in the approved durable location and verify the new path before retiring the
worktree. Never classify a file by age, extension, or a shared directory alone.

For disposable screenshots, traces, scratch logs, downloads or generated previews,
`autocoding artifacts` in this task's linked worktree previews the boundaries.
Select exact files with repeatable `--scratch FILE` (relative to
`.local/<branch-topic>/`) or `--visual ABS_FILE` (inside this chat's dated
Codex visualization folder). Review the selected paths; only if this task owns
them, no viewer/handoff still needs them, and local `dev` contains the tip,
repeat with `--archive PLAN` from that preview. Changed contents invalidate the
plan. Files move into a private clone-local recovery folder; the receipt maps
numbered files to original paths. Restore only to a verified, unoccupied
destination. No time-based purge. Missing chat identity, unfamiliar host layout
or an unverified owner means leave the files alone. A direct agy session uses
its task scratch path; never synthesize a Codex chat ID to archive visuals.
Do not remove the host's
chat/date/root folders; siblings may belong to another task or conversation.

Release other **task-owned** resources as applicable: stop the exact preview
server/container started here (verify process identity, not just the port);
remove/archive known disposable tool outputs at project-approved paths and
remove empty task directories with `rmdir`. Keep shared caches, data volumes,
credentials, running jobs and other chats' worktrees untouched. Do not mass
kill processes, prune Docker/Git, or recursively clear project or Codex roots.
No resource ledger is required for tasks that create none.

When delivery is complete, clean up the task-owned worktree and local branch;
if this task published a temporary remote branch, retire that exact branch too
when remote delivery/cleanup is authorized. Never publish a branch just to delete
it. Check that no open MR, handoff, other chat or person still needs it.
Consider both Codex and agy sessions; absence from one host's list is not proof
of inactivity. If ownership is unclear, leave the workspace intact. Preserve
artifacts (including ignored files). A closed MR, squash or cherry-pick alone
does not prove the original tip was integrated: retain it for explicit review.

When cleanup is unclear, `autocoding finish --explain` reports this clone's
branches, ignored output categories and retention reasons without deleting files.
Its default comparison is local; add `--remote` for a live ref check. Unknown
ancestry or another session's ownership means preserve, never assume disposable.
From the task worktree, `autocoding finish` previews local cleanup; add `--remote`
to check the exact branch and live `origin/dev` at the push destination. The
default never deletes anything. With ownership confirmed, repeat the same command
with `--apply <full-tip-from-preview>`. This removes only an unchanged, clean,
unlocked worktree and its exact merged local ref. In remote mode it first deletes
only the matching remote tip using a deletion-only lease and reads it back;
absence is fine. A moved tip, pending integration, unreachable remote or unknown
ownership means keep the branch and report why. If shared local `dev` is behind,
defer cleanup rather than moving a busy checkout. Never sweep `codex/*`, force
remove, rewrite `dev`, or claim remote cleanup after a local-only command.

## Clones with the optional Git guard

`python3 config/git-workflow/guard.py status` checks the local hook chain.
Explicit `install` on an opted-in clone binds its reviewed clone-local identity
to its single origin push destination and preserves existing hooks and task
receipts across linked worktrees; it does not install on CI or prevent editor
writes. Authorized `uninstall` restores the previous hook setting and retains
recovery data. To test the guard itself, run `python3 -B config/git-workflow/test_guard.py`
in an isolated development workspace, not as an application delivery check.
