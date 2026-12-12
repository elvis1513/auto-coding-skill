# auto-coding-skill

`auto-coding-skill` 5.x provides lightweight general engineering guidance plus a
small documentation layout. It is not a workflow engine.

The guidance asks agents to explain disputed decisions using evidence, recover
from failed approaches and finish independent work when blocked. During long
tasks, give useful updates and follow the requested job through its outcome.
For unattended tasks, check an observable completion condition and report
any gap in verification. Use authorized native tools to understand media when
available. Preserve transcripts, timestamps and frame evidence when required.

The Skill preserves task authorization and scales verification to risk. It leaves model choice,
reasoning effort, and execution strategy to the user and runtime; it ships no
fixed agent profiles or Gate runtime. Repository changes use task-owned
`codex/*` branches and independent worktrees, with verified integration into
`dev`; read-only questions do not need a branch. Development stays parallel,
while integration resolves conflicts against current `dev` without force pushes.

One installation serves both entry points. Open the project in Antigravity
(agy) to develop, verify and deliver directly in that session, without Codex or
a second agy. Open it in Codex to prefer a single [agy delegation](cli/assets/skill/references/optional-agy.md)
for suitable, shareable work under included Gemini quota. Codex chooses a live
model and effort for the task and verifies the result rather than duplicating
it. If delegation is unavailable, Codex continues. Both use the same branch,
worktree, project-specific permissions and delivery checks.

For Jenkinsfile and stage-table changes, the optional
[Jenkins stage guide](cli/assets/skill/references/jenkins-stages.md) covers
component visibility, dependency order and finalizers. Installing or upgrading
the Skill does not create or edit a Jenkinsfile or a view.

## Install

```bash
npm install -g @elvis1513/auto-coding-skill
autocoding init
```

Initialization installs the managed general `AGENTS.md` and Skill. It creates
only the project entry under `docs/` if missing. Add topic documents when useful.

```text
docs/PROJECT.md
```

Projects that rely on shared infrastructure should link their approved
inventory from `docs/PROJECT.md` (project memory, topic and access index or the
relevant operating section). Keep project exceptions there and credentials in
their approved channel. Projects without shared services need no inventory. If
a link is missing, continue independent work and confirm the target before an
environment-dependent action. Upgrading neither rewrites project documents
nor changes Git remotes, registry settings or pipelines.

The installed `.agents/skills/auto-coding-skill/` tree and `AGENTS.md` are
managed and refreshed by later `init` or `sync` runs.
Put custom guidance in project-owned documents, not managed files.
Project documents are created only when missing and are never
overwritten. Documentation is optional: record durable facts only when the user
asks or when they will help future work. Do not create a document for every task,
review, test, or commit.

## Commands

```bash
autocoding init
autocoding init --dry-run --json
autocoding sync --projects /path/project-a,/path/project-b
autocoding status --projects . --json
autocoding doctor --projects . --json
autocoding doctor --fleet --projects /path/project-a,/path/project-b --json
autocoding finish --explain
```

These local commands do not start project tests, builds, Jenkins jobs or
deployments. The optional live Git check below only queries remote refs.

`status` checks both install-time integrity (`integrity`) and alignment with the
running CLI's version and packaged assets (`current`). It also reports unexpected
installed skill files and recognizable legacy workflow files. `ok` is true only
when both checks pass and no leftovers need review; otherwise status exits with
code 1. This is a local comparison, not an npm registry update check or an
engineering gate. Project-owned document contents are not inspected for drift.

`doctor` separates managed integrity, project-owned context/legacy profiles,
the selected worktree, and clone-local Git guard health. A primary checkout is
normal for inspection, not a failed check. Profiles are reported by path and pin
presence, not loaded, removed or printed. No project script is executed.

### Optional fleet and worktree diagnostics

Run `autocoding doctor --fleet` from a project or a parent of opted-in projects
(one level, no symlinked children), or select paths with `--projects`. The
JSON report distinguishes **installed integrity**, **compatibility with this
CLI**, and **whether this checkout permits writes**. A previously edited file
that already matches the new asset can be reconciled without forcing a backup.
The command exits nonzero for an empty selection, a stale or unhealthy install,
or a failed requested live check. Optional context findings are advisory:
local links in the working context, memory and topic/access index, possible
credential and HTTP reference counts, job
layout, and distinct governance file hashes. Counts are hints, not evidence
of valid credentials, broken external links or incorrect CI behavior. No
document text is included; reports still identify repositories and branches.

`autocoding finish --explain` diagnoses just the current clone, including
unattached branches, ignored-file categories and missing ancestry. It cannot
be combined with `--apply`. Neither command deletes, fetches or fast-forwards.
Add `--remote` to either for a read-only check of the single origin push
destination. A tracking ref may be stale. A remote tip missing locally has
unknown ancestry, not proof of integration. These checks are optional and
cannot determine who is still using a checkout.

For clones **already opted into** the optional Git guard, its single source and
hermetic tests are in `src/git-workflow/` in this package. In a task-owned
linked worktree use `autocoding guard-sync --dry-run` and then
`autocoding guard-sync` to refresh a recognized source/test pair under
`config/git-workflow/`. Unknown downstream changes are never overwritten.
After verification, `python3 config/git-workflow/guard.py install` explicitly
updates that clone's hooks and preserves its baseline, receipts and prior hook
chain. New clones do not inherit local activation. Neither init/sync nor doctor
installs a hook; no Jenkins, repository protection or publishing settings change.

Guard v3 also pins the clone-local author/email to the approved origin, rejects
malformed new `codex/<kebab-topic>` names, and checks actual new commits for
`type(scope): 中文摘要` and Chinese body prose. Confirm ownership and set both
clone-local identity fields before installing/upgrading; never use global
identity as a fallback. Existing commits and in-flight branch names are not
rewritten. A changed origin/identity needs explicit review, not an automatic
repin. Existing project hooks continue to enforce project-specific ticket rules.

`autocoding check-commit [REV]` checks an actual commit without installing hooks.
`autocoding artifacts` previews this task's scratch/visualization boundaries.
Select exact disposable files with `--scratch FILE` or `--visual ABS_FILE`
and use the resulting `--archive PLAN` only after integration. Moves are
recoverable; final deliverables, shared output and other chats are not swept.
`autocoding finish [--remote]` previews retirement of the current task only.
Add `--apply FULL_TIP` after confirming no active user, handoff or open MR needs
it. Local cleanup requires ancestry in local `dev`; remote mode also verifies
live remote `dev` and uses a lease on the exact temporary ref. Neither command is
an installer, a batch cleanup or a CI gate. See the
[delivery rules](src/auto-coding-skill/references/parallel-development.md).

`init` takes one `--dest`; `sync` takes `--projects`. Incompatible target
options fail rather than falling back to the current directory. Both commands
preflight the whole batch. Existing managed Git checkouts require a linked
`codex/<topic>` worktree for writes, even with `--replace-managed`. A primary
checkout can still preview changes (`can_apply: false`). First-time setup and
ordinary non-Git directories are supported. Newer installed releases are not
downgraded. Unchanged files are left in place, including on repeated syncs.
Modified or unowned files in the managed skill tree or at `AGENTS.md` block
replacement. Their contents are never printed.
`--dry-run --json` previews affected paths and conflicts without writing files.
Review the differences and migrate useful project facts into `PROJECT.md` or
topic documents first. If replacement is then intended, explicitly request it:

```bash
autocoding init --replace-managed --backup-dir /private/external/skill-backups
```

The backup directory must be outside all target projects, including through
symlinks. Each replacement creates a new private backup directory (0700), copies
the conflicting files with mode 0600, verifies their hashes, and records their
source paths. It does not overwrite an earlier backup. A dry-run does not create
backups. Review backups as potentially credential-bearing data; never commit them.
The override does not merge project instructions automatically or authorize
discarding them. Whole-batch preflight prevents known conflicts from producing a
partial upgrade; it is not a filesystem transaction for failures such as disk loss.

During upgrades, unchanged manifest-owned legacy files can be retired; the old
`docs/ENGINEERING.md` policy is archived first. Modified legacy files outside the
managed skill tree are preserved and reported across subsequent upgrades.
Unowned legacy candidates are reported, never automatically deleted. Review
their useful content before moving or removing them. Existing `docs/PROJECT.md`
is always preserved verbatim.

### Upgrading to 5.9

The installer no longer manages or creates `docs/ENVIRONMENT.md` or copies its
contents into a new project entry. It preserves project-specific copies and
existing topic directories. An exact original 5.6.0 guide with verified
manifest ownership and a matching published hash is replaced once with a
short pointer to the project entry. The preview lists this as
`remove-legacy-endpoints`. Other copies stay in place. Check references in
project documentation and validation scripts before retiring an unused guide.
The installed Skill's old internal templates retire under the usual managed
file rules.

## Developing this skill

Edit `src/auto-coding-skill/`. The repository's discoverable skill at
`.agents/skills/auto-coding-skill` links directly to this source. Keep that symlink
intact; `autocoding init` and `sync` reject this source repository so they cannot
overwrite its own development instructions. Here, `status` reports source
discovery, packaged asset alignment, and legacy leftovers instead of expecting a
project install manifest.

Keep project constraints and validation entry points near the top of
`PROJECT.md`; read them before writing files or operating environments, including
when another skill suggests a default output path. Link to relevant existing
topic docs for historical detail. Shared managed files are not project overrides.

```bash
npm run sync-assets
npm run release:check
```

Before changing shared instructions, try representative requests with the
intended models: a read-only diagnosis, a focused fix, an already-authorized
delivery, and a blocked external job. Compare scope adherence, verification,
completion evidence, and unnecessary questions or repeated work. These are
evaluation scenarios, not required steps for every consuming project task.

Include regressions for artifact paths, managed-file ownership, preservation
during upgrades, concurrent worktrees with conflicting changes, and a completed
application delivery followed by an unrelated documentation build. The last case
must not add an unrequested CI wait or background monitor. For parallel work,
exercise a rejected stale push, conflict reconciliation, verification of both
changes, and non-force integration; do not merely test instruction wording.
