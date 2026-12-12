import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { execFileSync } from "node:child_process";
import { worktreeReport } from "../src/worktree-report.js";

const tmp = fs.realpathSync(fs.mkdtempSync(path.join(os.tmpdir(), "skill-worktrees-")));
const main = path.join(tmp, "main"), linked = path.join(tmp, "private directory"), detached = path.join(tmp, "detached");
const remote = path.join(tmp, "private push.git");
const env = { ...process.env, GIT_CONFIG_NOSYSTEM: "1", GIT_CONFIG_GLOBAL: os.devNull, GIT_TERMINAL_PROMPT: "0" };
for (const k of Object.keys(env)) if (/^GIT_(DIR|WORK_TREE|INDEX_FILE|COMMON_DIR|CONFIG_COUNT|OBJECT_DIRECTORY)$/.test(k)) delete env[k];
function git(dir, ...args) {
  return execFileSync("git", args, { cwd: dir, encoding: "utf8", env, stdio: ["ignore", "pipe", "pipe"] }).trim();
}
function identity(dir) {
  git(dir, "config", "user.name", "CI fixture");
  git(dir, "config", "user.email", "fixture@example.invalid");
}
try {
  git(tmp, "init", "-b", "dev", main);
  identity(main);
  fs.writeFileSync(path.join(main, ".gitignore"), ".local/\nnode_modules/\n");
  fs.writeFileSync(path.join(main, ".gitattributes"), "tracked filter=fixture\n");
  fs.writeFileSync(path.join(main, "tracked"), "before\n");
  git(main, "add", ".");
  git(main, "commit", "-m", "initial");
  const base = git(main, "rev-parse", "HEAD");
  git(main, "branch", "codex/no-tree");
  git(main, "worktree", "add", "-b", "codex/linked", linked);
  git(main, "worktree", "add", "--detach", detached, "dev");
  git(main, "worktree", "lock", "--reason", "sensitive-lock-note", detached);
  git(linked, "commit", "--allow-empty", "-m", "task");
  const tip = git(linked, "rev-parse", "HEAD");
  git(main, "update-ref", "refs/remotes/origin/dev", tip);
  git(tmp, "clone", "--bare", "--no-local", main, remote);
  git(remote, "update-ref", "refs/heads/dev", tip);
  git(remote, "update-ref", "refs/heads/codex/linked", base);
  git(remote, "update-ref", "refs/heads/codex/remote-only", tip);
  git(main, "remote", "add", "origin", path.join(tmp, "missing fetch"));
  git(main, "remote", "set-url", "--push", "origin", remote);

  const missing = path.join(tmp, "missing");
  git(main, "worktree", "add", "-b", "codex/stale", missing);
  fs.renameSync(missing, missing + "-moved");
  for (const f of ["tracked", "confidential\nname", ".local/private/notes", "node_modules/secret"]) {
    fs.mkdirSync(path.dirname(path.join(linked, f)), { recursive: true });
    fs.writeFileSync(path.join(linked, f), "changed-sensitive-content\n");
  }
  fs.writeFileSync(path.join(git(linked, "rev-parse", "--absolute-git-dir"), "CHERRY_PICK_HEAD"), tip + "\n");
  const sentinel = path.join(tmp, "unexpected-command");
  git(main, "config", "core.fsmonitor", "touch '" + sentinel + "'");
  git(main, "config", "filter.fixture.clean", "touch '" + sentinel + "'; cat");
  const before = git(main, "show-ref");
  const remoteBefore = git(remote, "show-ref");
  const index = path.join(git(linked, "rev-parse", "--absolute-git-dir"), "index");
  const indexBefore = fs.readFileSync(index);
  Object.assign(process.env, { GIT_DIR: remote, GIT_COMMON_DIR: remote, GIT_WORK_TREE: main,
    GIT_INDEX_FILE: path.join(tmp, "bogus-index"), GIT_CONFIG_GLOBAL: os.devNull, GIT_CONFIG_NOSYSTEM: "1" });

  const local = worktreeReport(linked);
  assert.equal(local.ok, true);
  assert.equal(local.remote, "not-requested");
  assert.equal(local.dev.behind, 1);
  assert.equal(local.dev.ahead, 0);
  assert.equal(local.summary.detached, 1);
  assert.equal(local.summary.worktrees, 3);
  assert.equal(local.summary.unattached, 1);
  assert.equal(local.summary.locked, 1);
  assert.equal(local.summary.prunable, 1);
  assert.equal(local.summary.dirty, 1);
  assert.ok(local.worktrees.find(t => t.detached).reasons.includes("locked"));
  const task = local.worktrees.find(t => t.current);
  assert.equal(task.branch, "codex/linked");
  assert.equal(task.merged_local, false);
  assert.equal(task.merged_tracking, true);
  assert.equal(task.merged_remote, null);
  assert.ok(task.reasons.includes("operation-in-progress"));
  assert.ok(task.reasons.includes("local-dev-behind"));
  assert.deepEqual(task.files, { tracked: 1, untracked: 1, ignored: 2,
    categories: { other: 2, scratch: 1, dependencies: 1 } });
  assert.ok(!local.branches.some(b => b.branch === "codex/remote-only"));
  assert.equal(local.branches.find(b => b.branch === "codex/no-tree").merged_local, true);
  const live = worktreeReport(main, { remote: true });
  assert.equal(live.remote, "checked");
  assert.equal(live.dev.remote, tip);
  assert.ok(live.branches.find(b => b.branch === "codex/linked").reasons.includes("remote-tip-differs"));
  assert.equal(live.branches.find(b => b.branch === "codex/remote-only").merged_remote, true);
  assert.equal(git(main, "show-ref"), before);
  assert.equal(git(remote, "show-ref"), remoteBefore);
  assert.deepEqual(fs.readFileSync(index), indexBefore);
  assert.ok(!fs.existsSync(sentinel));
  assert.ok(!JSON.stringify(live).includes(tmp));
  assert.doesNotMatch(JSON.stringify(live), /private directory|sensitive|confidential|private push|secret/);

  identity(remote);
  const unknown = git(remote, "commit-tree", "HEAD^{tree}", "-p", tip, "-m", "remote update");
  git(remote, "update-ref", "refs/heads/dev", unknown);
  const moved = worktreeReport(linked, { remote: true });
  assert.equal(moved.dev.remote, unknown);
  assert.equal(moved.dev.remote_behind, null);
  assert.equal(moved.worktrees.find(w => w.current).merged_remote, null, "must not fetch a missing commit");
  assert.equal(git(main, "show-ref"), before);
  git(main, "remote", "set-url", "--push", "origin", "ext::touch " + sentinel);
  assert.equal(worktreeReport(main, { remote: true }).remote, "unsafe-destination");
  git(main, "remote", "set-url", "--push", "origin", remote);
  git(main, "remote", "set-url", "--add", "--push", "origin", remote);
  assert.equal(worktreeReport(main, { remote: true }).remote, "unsafe-destination");
  assert.ok(!fs.existsSync(sentinel));
  assert.equal(worktreeReport(tmp).ok, false);
  console.log("Worktree report passed: isolated root, counts, unmounted refs, dev lag, push destination, no writes or path disclosure");
} finally {
  fs.rmSync(tmp, { recursive: true, force: true });
}
