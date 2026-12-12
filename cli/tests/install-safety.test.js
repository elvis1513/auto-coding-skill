import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { spawnSync } from "node:child_process";
import { fileURLToPath } from "node:url";

const cli = fileURLToPath(new URL("../src/index.js", import.meta.url));
const tmp = fs.mkdtempSync(path.join(os.tmpdir(), "skill-upgrade-"));
const primary = path.join(tmp, "project");
const job = path.join(tmp, "task");
const wrong = path.join(tmp, "wrong");
const first = path.join(tmp, "first");
const manifest = ".agents/managed-install.json";
const file = (root, name) => path.join(root, name);
const execute = (cwd, program, args, code = 0) => {
  const result = spawnSync(program, args, { cwd, encoding: "utf8",
    env: { ...process.env, GIT_CONFIG_GLOBAL: os.devNull, GIT_CONFIG_NOSYSTEM: "1" } });
  assert.equal(result.status, code, result.stderr || result.stdout);
  return result.stdout;
};
const run = (cwd, args, code = 0) => execute(cwd, process.execPath, [cli, ...args], code);
const git = (...args) => execute(primary, "git", args);
try {
  for (const dir of [first, primary]) fs.mkdirSync(dir);
  for (const args of [
    ["init", "--projects", primary], ["init", primary], ["sync", "--dest", primary],
    ["init", "--dest", "--dry-run"], ["init", "--dest", first, "--dest", primary],
    ["sync", "--projects", ","], ["sync", "--projects", primary + ","],
    ["sync", "--projects", "--json"], ["init", "--fleet"], ["sync", "--remote"],
    ["doctor", "--dest", first, "--projects", primary], ["finish", "--explain", "--apply", "ignored"],
  ]) run(first, args, 1);
  for (const dir of [first, primary]) assert.deepEqual(fs.readdirSync(dir), []);
  git("init", "-q", "--initial-branch=dev");
  git("config", "user.name", "Synthetic");
  git("config", "user.email", "fixture@example.invalid");
  run(primary, ["init"]);
  const old = JSON.parse(fs.readFileSync(file(primary, manifest)));
  old.skill_version = "5.6.0";
  const entry = ".agents/skills/auto-coding-skill/data/templates/PROJECT.md";
  // A deployed asset already matches the incoming version but not its stale manifest.
  old.entries.find(e => e.path === entry).sha256 = "0".repeat(64);
  fs.writeFileSync(file(primary, manifest), JSON.stringify(old));
  fs.writeFileSync(file(primary, "docs/PROJECT.md"), "# Project\r\n## 项目长期记忆\r\npassword: synthetic-record-9105\r\n");
  git("add", ".");
  git("commit", "-qm", "fixture");
  git("worktree", "add", "-qb", "codex/review", job);
  git("worktree", "add", "-qb", "other/topic", wrong);
  const preview = JSON.parse(run(primary, ["init", "--dry-run", "--json"]));
  assert.equal(preview.can_apply, false);
  assert.equal(preview.results[0].state, "manifest-refresh");
  run(primary, ["init"], 1);
  run(wrong, ["sync"], 1);
  run(primary, ["sync", "--projects", [first, job, primary].join(",")], 1);
  assert.deepEqual(fs.readdirSync(first), []);
  assert.equal(execute(job, "git", ["status", "--porcelain"]), "");
  const fleet = run(tmp, ["doctor", "--fleet", "--json"], 1);
  assert.ok(!fleet.includes("synthetic-record"));
  const before = JSON.parse(fleet);
  assert.equal(before.summary.projects, 3);
  assert.equal(before.summary.compatible, 3);
  assert.equal(before.results.filter(r => r.upgrade.workspace_allowed).length, 1);
  assert.equal(before.results.filter(r => r.managed.integrity).length, 0);
  const blocked = path.join(tmp, "blocked");
  const collision = file(blocked, ".agents/skills/auto-coding-skill/references/jenkins-stages.md");
  fs.mkdirSync(collision, { recursive: true });
  for (const opts of [["--dry-run", "--json"], []]) {
    run(first, ["sync", "--projects", [first, blocked].join(","), ...opts], 1);
    assert.deepEqual(fs.readdirSync(first), []);
    assert.deepEqual(fs.readdirSync(blocked), [".agents"]);
    assert.deepEqual(fs.readdirSync(path.dirname(collision)), ["jenkins-stages.md"]);
    assert.deepEqual(fs.readdirSync(collision), []);
  }
  run(job, ["sync", "--projects", job]);
  assert.equal(execute(job, "git", ["diff", "--name-only"]).trim(), manifest);
  const stat = () => [manifest, "AGENTS.md", entry, ".agents/skills/auto-coding-skill/SKILL.md"].map(f => {
    const s = fs.statSync(file(job, f), { bigint: true });
    return [s.ino, s.mtimeNs];
  });
  const snapshot = stat();
  run(job, ["init"]);
  assert.deepEqual(stat(), snapshot);
  const result = JSON.parse(run(job, ["doctor", "--fleet", "--json"]));
  assert.equal(result.results[0].upgrade.state, "current");
  assert.equal(result.results[0].project_context.credential_candidates, 1);
  assert.equal(result.results[0].git.summary.worktrees, 2);
  const explain = JSON.parse(run(job, ["finish", "--explain"]));
  assert.ok(explain.worktrees.some(t => t.current && t.reasons.includes("tracked-entries")));
  assert.equal(git("status", "--porcelain"), "");
  old.skill_version = "99.0.0";
  fs.writeFileSync(file(job, manifest), JSON.stringify(old));
  run(job, ["init", "--replace-managed", "--backup-dir", path.join(tmp, "backups")], 1);
  assert.equal(JSON.parse(fs.readFileSync(file(job, manifest))).skill_version, "99.0.0");
  assert.ok(!fs.existsSync(path.join(tmp, "backups")));
  console.log("Install/doctor: target errors, linked task preflight, batch isolation, version repair, no-op, redaction and downgrade checks passed");
} finally {
  fs.rmSync(tmp, { recursive: true, force: true });
}
