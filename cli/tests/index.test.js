import assert from "node:assert/strict";
import crypto from "node:crypto";
import fs from "node:fs";
import { isIP } from "node:net";
import os from "node:os";
import path from "node:path";
import { spawnSync } from "node:child_process";
import { fileURLToPath } from "node:url";

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..", "..");
const cli = path.join(root, "cli/src/index.js");
const version = JSON.parse(fs.readFileSync(path.join(root, "package.json"))).version;
const tmp = fs.mkdtempSync(path.join(os.tmpdir(), "autocoding-docs-"));
const manifestPath = ".agents/managed-install.json";
const skillPath = ".agents/skills/auto-coding-skill";
const hash = text => crypto.createHash("sha256").update(text).digest("hex");
const read = (project, relative) => fs.readFileSync(path.join(project, relative), "utf8");
const present = (project, relative) => fs.existsSync(path.join(project, relative));
function write(project, relative, content) {
  const file = path.join(project, relative);
  fs.mkdirSync(path.dirname(file), { recursive: true });
  fs.writeFileSync(file, content);
}
function project(name) {
  const directory = path.join(tmp, name);
  fs.mkdirSync(directory);
  return directory;
}
function run(args, cwd = root, exitCode = 0) {
  const result = spawnSync(process.execPath, [cli, ...args], { cwd, encoding: "utf8" });
  assert.equal(result.status, exitCode, result.stderr || result.stdout);
  return result.stdout;
}
function status(directory, exitCode = 0) {
  return JSON.parse(run(["status", "--projects", directory, "--json"], root, exitCode)).results[0];
}
function manifest(directory, change) {
  const value = JSON.parse(read(directory, manifestPath));
  change(value);
  write(directory, manifestPath, JSON.stringify(value));
}

// Only the replacement pointer must be endpoint-free. Project inventories are private.
function hasEndpoint(card) {
  const authority = /(?:[a-z][\w+.-]*:)?\/\/|[\w.-]+@[\w.-]+:|\b[a-z][\w.-]*:\d{2,5}\b/i;
  const host = /\b(?:[a-z0-9-]+\.)+[a-z]{2,}\b/gi;
  return authority.test(card)
    || (card.match(host) ?? []).some(name => !name.toLowerCase().endsWith(".md"))
    || (card.match(/\b(?:\d{1,3}\.){3}\d{1,3}\b/g) ?? []).some(token => isIP(token) === 4)
    || (card.match(/[a-f\d:.]+/gi) ?? []).some(token => isIP(token.replace(/^[.]|[.]$/g, "")));
}

function checkEnvironmentUpgrade() {
  for (const sample of ["[notes](PROJECT.md)", "项目长期记忆", "use the project's inventory"]) {
    assert.equal(hasEndpoint(sample), false, sample);
  }
  for (const sample of ["192.0.2.18", "https://example.invalid", "//example.invalid/x",
    "git@example.invalid:group/repo", "repo.example.invalid", "[2001:db8::7]:8443",
    "::ffff:192.0.2.7", "192.0.2.18:8443", "builder:8443"]) {
    assert.equal(hasEndpoint(sample), true, sample);
  }
  const card = "docs/ENVIRONMENT.md";
  const installedCard = skillPath + "/data/templates/ENVIRONMENT.md";
  const synthetic = "<!-- auto-coding-skill:managed-environment -->\n# Shared services\nhttp://192.0.2.9:8080\n";
  const privateNote = "private-fixture-do-not-print\r\n";
  const owned = "# Project\r\n## 项目长期记忆\r\n[服务清单](deployment/inventory.md)\r\n";
  const topic = "docs/deployment/inventory.md";

  // In full clones also exercise the authentic v5.6.0 release. Never ship it,
  // fetch history or include its contents in test failures.
  const digest = "480b0f1095138fff10e066e06ee29b306c6fcf7e3722a798767f9dbc09e72017";
  const release = spawnSync("git", ["show", "v5.6.0:cli/assets/skill/data/templates/ENVIRONMENT.md"],
    { cwd: root, env: { ...process.env, GIT_NO_LAZY_FETCH: "1" }, encoding: "utf8" });
  if (release.status === 0) assert.ok(hash(release.stdout) === digest, "unexpected v5.6.0 asset digest");
  const legacy = release.status === 0 ? release.stdout : synthetic;
  const scenarios = ["modified", "unknown", "wrong-digest", "duplicate", "legacy-duplicate", "unowned",
    "different-version", "missing", "symlink", "hardlink", "no-manifest"];
  if (release.status === 0) scenarios.push("official");
  else console.log("v5.6.0 release fixture unavailable in this checkout. Testing preservation with synthetic data.");
  const projects = scenarios.map(name => {
    const dest = project("env-" + name);
    write(dest, "docs/PROJECT.md", owned);
    write(dest, topic, privateNote);
    write(dest, "docs/design/.gitkeep", "existing placeholder\n");
    const record = { path: card, sha256: digest, ownership: "managed" };
    const old = { schema_version: 3, skill_version: "5.6.0", entries: [record],
      managed_documents: [card], legacy_entries: [] };
    if (name === "different-version") old.skill_version = "5.8.0";
    if (name === "duplicate") old.entries.push(record);
    if (name === "legacy-duplicate") old.legacy_entries.push(record);
    if (name === "unowned") delete record.ownership;
    if (name === "unknown" || name === "wrong-digest") record.sha256 = hash(privateNote);
    if (["symlink", "hardlink"].includes(name)) {
      write(dest, "owner-file", legacy);
      const link = name === "symlink" ? fs.symlinkSync : fs.linkSync;
      link(path.join(dest, "owner-file"), path.join(dest, card));
    } else if (name !== "missing") {
      // Equal-length edits must fail the digest check too.
      const modified = privateNote.padEnd(Buffer.byteLength(legacy), " ");
      write(dest, card, name === "modified" ? modified : name === "unknown" ? privateNote : legacy);
    }
    if (name !== "no-manifest") {
      write(dest, installedCard, legacy);
      old.entries.push({ ...record, path: installedCard, ownership: "managed", sha256: hash(legacy) });
      write(dest, manifestPath, JSON.stringify(old));
    }
    return { name, dest, before: present(dest, card) ? read(dest, card) : null };
  });
  const sync = ["sync", "--projects", projects.map(p => p.dest).join(","), "--json"];
  const invoke = extra => {
    const output = run([...sync, ...extra]);
    assert.ok(!/private-fixture|https?:\/\/|(?:\d{1,3}\.){3}\d{1,3}/.test(output));
    return JSON.parse(output).results;
  };
  const preview = invoke(["--dry-run"]);
  const plain = run(["sync", "--projects", sync[2], "--dry-run"]);
  assert.ok(plain.includes("Review any outdated settings privately") && !plain.includes("private-fixture"));
  if (release.status === 0) assert.ok(plain.includes("remove-legacy-endpoints"));
  for (const [index, { name, dest, before }] of projects.entries()) {
    const plan = preview[index];
    assert.deepEqual(plan.conflicts, []);
    assert.deepEqual(plan.changes.filter(c => c.path === card),
      name === "official" ? [{ path: card, action: "remove-legacy-endpoints" }] : []);
    if (!["official", "missing"].includes(name)) assert.ok(plan.warnings.some(w => w.includes(card)));
    assert.ok((present(dest, card) ? read(dest, card) : null) === before, "project card changed unexpectedly");
    assert.equal(present(dest, installedCard), name !== "no-manifest");
    assert.equal(present(dest, manifestPath), name !== "no-manifest");
  }
  const applied = invoke([]);
  for (const [index, { name, dest, before }] of projects.entries()) {
    assert.equal(applied[index].migrated_environment, false);
    assert.equal(applied[index].removed_legacy_endpoints, name === "official");
    if (name === "official") {
      const pointer = read(dest, card);
      assert.ok(!hasEndpoint(pointer) && pointer.includes("[PROJECT.md](PROJECT.md)"));
    } else {
      assert.ok((present(dest, card) ? read(dest, card) : null) === before, "project card changed unexpectedly");
    }
    if (name === "symlink") assert.ok(fs.lstatSync(path.join(dest, card)).isSymbolicLink());
    if (["symlink", "hardlink"].includes(name)) assert.ok(read(dest, "owner-file") === legacy);
    assert.equal(read(dest, "docs/PROJECT.md"), owned);
    assert.equal(read(dest, topic), privateNote);
    assert.equal(read(dest, "docs/design/.gitkeep"), "existing placeholder\n");
    assert.ok(!present(dest, installedCard));
    const current = JSON.parse(read(dest, manifestPath));
    assert.ok(!current.entries.some(e => e.path === card));
    assert.deepEqual(current.managed_documents, []);
    assert.deepEqual(current.project_documents, ["docs/PROJECT.md"]);
  }
  const reports = JSON.parse(run(["doctor", ...sync.slice(1)])).results;
  assert.ok(reports.every(r => r.ok));
  assert.ok(invoke(["--dry-run"]).every(p => p.state === "current" && !p.changes.length && !p.warnings.length));
}

// The pipeline reference is managed; existing pipelines and views are never scaffolding.
function checkJenkinsOwnership() {
  const guide = "references/jenkins-stages.md";
  const canonical = read(root, "src/auto-coding-skill/" + guide);
  const independent = [
    "pipeline { agent any; stages { stage('build group') { failFast true; parallel {",
    "  stage('server') { steps { echo 'server' } }",
    "  stage('portal') { steps { echo 'portal' } }",
    "} } } }",
  ].join("\n");
  const gated = [
    "pipeline { agent any; parameters { booleanParam(name: 'CONFIG_ONLY', defaultValue: false) }; stages {",
    "  stage('sync') { steps { lock(resource: 'config') { script {",
    "    if (params.CONFIG_ONLY) { echo 'validate backup' }; echo 'sync'",
    "  } } } }",
    "  stage('deploy') { steps { echo 'apply config' } }",
    "  stage('check') { steps { echo 'check deployment' } }",
    "  stage('client') { when { expression { !params.CONFIG_ONLY } }; steps { echo 'build and publish' } }",
    "}; post { aborted { echo 'archive diagnostic' }; always { echo 'cleanup' } } }",
  ].join("\r\n");
  for (const [name, pipeline] of [["independent", independent], ["gated", gated], ["without-jenkins", null]]) {
    const clone = project("pipeline-" + name);
    const owned = { "docs/PROJECT.md": "# " + name + "\r\n" };
    if (pipeline) Object.assign(owned, { Jenkinsfile: pipeline, "ci/view.json": JSON.stringify({ name }) });
    for (const [file, bytes] of Object.entries(owned)) write(clone, file, bytes);
    run(["init"], clone);
    const installedGuide = path.join(clone, skillPath, guide);
    // Simulate a previous install without this reference; an upgrade must add it.
    fs.unlinkSync(installedGuide);
    manifest(clone, old => { old.entries = old.entries.filter(entry => entry.path !== skillPath + "/" + guide); });
    run(["sync", "--projects", clone, "--dry-run"]);
    assert.ok(!fs.existsSync(installedGuide), "dry-run wrote the missing guide");
    run(["sync", "--projects", clone]);
    const entry = read(clone, skillPath + "/SKILL.md");
    const links = [...entry.matchAll(/\[[^\]]+\]\(([^ )#]+)\)/g)].map(m => m[1]);
    assert.ok(links.includes(guide), "installed skill must route to its owned pipeline guide");
    assert.equal(fs.readFileSync(installedGuide, "utf8"), canonical);
    for (const [file, bytes] of Object.entries(owned)) {
      assert.deepEqual(fs.readFileSync(path.join(clone, file)), Buffer.from(bytes), file + " must stay project-owned");
    }
    if (!pipeline) assert.ok(!present(clone, "Jenkinsfile") && !present(clone, "ci"));
    assert.equal(status(clone).current, true);
  }
}

try {
  checkEnvironmentUpgrade();
  checkJenkinsOwnership();
  const a = project("current");
  const fresh = JSON.parse(run(["init", "--dry-run", "--json"], a));
  assert.deepEqual(fresh.results[0].changes.filter(c => c.path.startsWith("docs/")),
    [{ path: "docs/PROJECT.md", action: "create" }]);
  assert.deepEqual(fs.readdirSync(a), []);
  assert.deepEqual(JSON.parse(run(["init", "--json"], a)).created, ["docs/PROJECT.md"]);
  for (const relative of [
    `${skillPath}/SKILL.md`, `${skillPath}/scripts/agy.py`, `${skillPath}/references/optional-agy.md`,
    "AGENTS.md", "docs/PROJECT.md",
  ]) assert.ok(present(a, relative), `missing ${relative}`);
  assert.deepEqual(fs.readdirSync(path.join(a, "docs")), ["PROJECT.md"]);
  assert.ok(!present(a, `${skillPath}/data/templates/ENVIRONMENT.md`));
  assert.ok(!present(a, "docs/tools/autopipeline/ap.py"));
  assert.ok(!present(a, `${skillPath}/scripts/ap.py`));
  assert.ok(!present(a, ".agents/agents"), "must not install fixed agent profiles");
  assert.deepEqual([status(a).integrity, status(a).current, status(a).version], [true, true, version]);
  fs.unlinkSync(path.join(a, "docs/PROJECT.md"));
  const restore = JSON.parse(run(["init", "--dry-run", "--json"], a));
  assert.deepEqual(restore.results[0].changes, [{ path: "docs/PROJECT.md", action: "create" }]);
  assert.ok(!present(a, "docs/PROJECT.md"));
  run(["init"], a);
  assert.deepEqual(fs.readdirSync(path.join(a, "docs")), ["PROJECT.md"]);

  // Doctor distinguishes informational project overlays from managed integrity.
  // A primary checkout or a clone that never opted in is not a failed install.
  const audit = project("diagnostics");
  run(["init"], audit);
  write(audit, ".agents/agents/custom.toml", 'model = "project-choice"\nmodel_reasoning_effort = "custom"\n');
  const entry = "synthetic-sensitive-text";
  write(audit, "docs/PROJECT.md", entry);
  const auditBefore = read(audit, manifestPath);
  const report = run(["doctor", "--projects", audit, "--json"]);
  assert.ok(!report.includes(entry) && !report.includes("project-choice"));
  const findings = JSON.parse(report).results[0];
  assert.equal(findings.guard.status, "not-configured");
  assert.deepEqual([findings.ok, findings.managed.current, findings.context.legacy_profiles[0].pins_model], [true, true, true]);
  assert.equal(read(audit, manifestPath), auditBefore);
  assert.equal(read(audit, "docs/PROJECT.md"), entry);
  fs.appendFileSync(path.join(audit, "AGENTS.md"), "\nlocal rule\n");
  const drift = JSON.parse(run(["doctor", "--projects", audit, "--json"], root, 1)).results[0];
  assert.equal(drift.context.outside_managed_bridge, true);
  assert.equal(drift.managed.integrity, false);
  run(["guard-sync", "--dest", audit], root, 1);
  assert.ok(!present(audit, "config/git-workflow"));
  write(audit, "config/git-workflow/guard.py", "downstream changes\n");
  write(audit, "config/git-workflow/test_guard.py", "downstream tests\n");
  run(["guard-sync", "--dest", audit, "--dry-run"], root, 1);
  run(["guard-sync", "--dest", audit], root, 1);
  assert.equal(read(audit, "config/git-workflow/guard.py"), "downstream changes\n");

  // Project-owned content is byte-for-byte preserved, even under legacy headings.
  const projectText = "# Project\n\n## Migrated access configuration\n```yaml\naccess:\n  password: synthetic-value\n```\n\nProject-owned text.\n";
  write(a, "docs/PROJECT.md", projectText);
  write(a, "docs/design/custom.md", "durable design\n");
  write(a, "AGENTS.md", "changed managed text\n");
  assert.equal(status(a, 1).integrity, false);
  const beforeBlocked = read(a, manifestPath);
  const blocked = JSON.parse(run(["init", "--json"], a, 1));
  assert.deepEqual(blocked.results[0].conflicts.map(entry => entry.path), ["AGENTS.md"]);
  assert.equal(read(a, "AGENTS.md"), "changed managed text\n");
  assert.equal(read(a, manifestPath), beforeBlocked, "blocked replacement must not alter the manifest");
  const replaced = JSON.parse(run(["init", "--replace-managed", "--backup-dir", path.join(tmp, "backups"), "--json"], a));
  const backup = JSON.parse(read(replaced.backup, "backup.json"));
  assert.equal(read(replaced.backup, backup.files[0].backup_path), "changed managed text\n");
  assert.equal(fs.statSync(replaced.backup).mode & 0o777, 0o700);
  assert.equal(fs.statSync(path.join(replaced.backup, backup.files[0].backup_path)).mode & 0o777, 0o600);
  assert.notEqual(read(a, "AGENTS.md"), "changed managed text\n");
  assert.equal(read(a, "docs/PROJECT.md"), projectText);
  assert.equal(read(a, "docs/design/custom.md"), "durable design\n");

  // An intact older install is not a current install.
  manifest(a, value => { value.skill_version = "5.0.4"; });
  assert.equal(status(a, 1).integrity, true);
  assert.equal(status(a, 1).current, false);
  run(["init"], a);

  // A self-consistent manifest cannot hide stale content, even at the same version.
  write(a, "AGENTS.md", "old instructions\n");
  manifest(a, value => { value.entries.find(entry => entry.path === "AGENTS.md").sha256 = hash("old instructions\n"); });
  assert.equal(status(a, 1).integrity, true);
  assert.equal(status(a, 1).current, false);
  run(["init"], a);
  manifest(a, value => { value.entries = value.entries.filter(entry => entry.path !== "AGENTS.md"); });
  assert.equal(status(a, 1).current, false, "must compare the expected asset set, not just recorded entries");
  run(["init"], a);

  for (const broken of ["not json", "null", '{"entries":[]}', '{"entries":[null]}']) {
    write(a, manifestPath, broken);
    assert.equal(status(a, 1).integrity, false);
    run(["init"], a);
  }
  manifest(a, value => { value.entries.push(value.entries[0]); });
  assert.equal(status(a, 1).integrity, false);
  run(["init"], a);

  write(a, `${skillPath}/scripts/old.py`, "obsolete runtime\n");
  write(a, ".agents/agents/old-reviewer.toml", 'instructions = "ap.py classify --scope auto"\n');
  write(a, ".agents/agents/custom.toml", 'instructions = "Review the requested change"\n');
  const stale = status(a, 1);
  assert.deepEqual(stale.unexpected_files, [`${skillPath}/scripts/old.py`]);
  assert.deepEqual(stale.legacy_files, [".agents/agents/old-reviewer.toml"]);
  run(["init"], a, 1);
  assert.equal(read(a, `${skillPath}/scripts/old.py`), "obsolete runtime\n");
  const repaired = JSON.parse(run(["init", "--replace-managed", "--backup-dir", path.join(tmp, "backups"), "--json"], a));
  assert.deepEqual(repaired.legacy_files, [".agents/agents/old-reviewer.toml"]);
  assert.ok(present(a, ".agents/agents/custom.toml"));
  assert.ok(present(a, ".agents/agents/old-reviewer.toml"), "unowned legacy candidates require review, not deletion");

  // Dry-run is read-only; custom AGENTS/environment/skill files are never silently lost.
  const guarded = project("guarded");
  const dry = JSON.parse(run(["init", "--dest", guarded, "--dry-run", "--json"]));
  assert.equal(dry.can_apply, true);
  assert.deepEqual(fs.readdirSync(guarded), [], "fresh dry-run must not create directories");
  run(["init"], guarded);
  const ownedProject = read(guarded, "docs/PROJECT.md");
  const custom = {
    "AGENTS.md": `${read(guarded, "AGENTS.md")}\nproject-only-no-device-dispatch\n`,
    "docs/ENVIRONMENT.md": "private-fixture-password-do-not-print\n",
    [`${skillPath}/SKILL.md`]: "project-custom-skill\n",
    [`${skillPath}/local-notes.md`]: "unowned-local-detail\n",
  };
  for (const [relative, content] of Object.entries(custom)) write(guarded, relative, content);
  const previewText = run(["init", "--dry-run", "--json"], guarded, 1);
  assert.ok(!previewText.includes("private-fixture-password"), "previews must not expose file contents");
  assert.equal(JSON.parse(previewText).results[0].conflicts.length, 3);
  run(["init", "--replace-managed"], guarded, 1);
  run(["init", "--backup-dir", path.join(tmp, "backups")], guarded, 1);
  run(["init", "--replace-managed", "--backup-dir", path.join(guarded, ".local/backup")], guarded, 1);
  const alias = path.join(tmp, "guarded-alias");
  fs.symlinkSync(guarded, alias);
  run(["init", "--replace-managed", "--backup-dir", path.join(alias, "nested/backup")], guarded, 1);
  for (const [relative, content] of Object.entries(custom)) assert.equal(read(guarded, relative), content);

  // A conflict in the last project must not partially refresh an earlier project.
  const batchFirst = project("batch-first");
  run(["sync", "--projects", `${batchFirst},${guarded}`, "--json"], root, 1);
  assert.deepEqual(fs.readdirSync(batchFirst), []);
  const noWriteBackup = path.join(tmp, "dry-backup");
  run(["init", "--replace-managed", "--backup-dir", noWriteBackup, "--dry-run", "--json"], guarded);
  assert.ok(!fs.existsSync(noWriteBackup));
  const done = JSON.parse(run(["sync", "--projects", `${batchFirst},${guarded}`, "--replace-managed", "--backup-dir", path.join(tmp, "backups"), "--json"]));
  const protectedFiles = JSON.parse(read(done.results[1].backup, "backup.json"));
  assert.equal(protectedFiles.files.length, 3);
  for (const entry of protectedFiles.files) assert.equal(read(done.results[1].backup, entry.backup_path), custom[entry.path]);
  assert.ok(!protectedFiles.files.some(f => f.path === "docs/ENVIRONMENT.md"));
  assert.equal(read(guarded, "docs/ENVIRONMENT.md"), custom["docs/ENVIRONMENT.md"]);
  assert.equal(read(guarded, "docs/PROJECT.md"), ownedProject);
  assert.equal(status(guarded).ok, true);
  assert.equal(status(batchFirst).ok, true);

  // Existing unowned guidance needs review, including when a project document already exists.
  const unowned = project("unowned");
  write(unowned, "AGENTS.md", "owner-authored instructions\n");
  write(unowned, "docs/PROJECT.md", "existing project\n");
  write(unowned, "docs/ENVIRONMENT.md", "owner-authored endpoint\n");
  run(["init"], unowned, 1);
  assert.equal(read(unowned, "AGENTS.md"), "owner-authored instructions\n");
  assert.ok(!present(unowned, manifestPath));

  // Symlinked extra content cannot be read, copied, or deleted as part of replacement.
  const nestedLink = project("nested-link");
  run(["init"], nestedLink);
  fs.symlinkSync(path.join(tmp, "backups"), path.join(nestedLink, skillPath, "external"));
  run(["init", "--replace-managed", "--backup-dir", path.join(tmp, "backups")], nestedLink, 1);
  assert.ok(fs.lstatSync(path.join(nestedLink, skillPath, "external")).isSymbolicLink());

  // Retire exact legacy files and archive the policy. Never copy private context into PROJECT.md.
  const b = project("legacy");
  const legacyText = "# Environment\n\nLegacy runtime detail.\n\n## Migrated access configuration\n```yaml\naccess:\n  password: synthetic-value\n```\n";
  write(b, "docs/ENVIRONMENT.md", legacyText);
  const oldFiles = {
    "docs/tools/autopipeline/ap.py": "legacy runtime\n",
    "docs/ENGINEERING.md": "legacy policy\n",
    ".agents/agents/explorer.toml": 'instructions = "ap.py classify"\n',
  };
  for (const [relative, text] of Object.entries(oldFiles)) write(b, relative, text);
  write(b, manifestPath, JSON.stringify({
    schema_version: 1, skill_version: "4.3.7",
    entries: Object.entries(oldFiles).map(([relative, text]) => ({ path: relative, sha256: hash(text) })),
  }));
  const oldPreview = JSON.parse(run(["sync", "--projects", `${a},${b}`, "--dry-run", "--json"]));
  assert.ok(oldPreview.results[1].warnings.some(w => w.includes("docs/ENVIRONMENT.md")));
  assert.ok(!present(b, "docs/PROJECT.md"));
  const oldResult = run(["sync", "--projects", `${a},${b}`, "--json"]);
  assert.ok(!oldResult.includes("synthetic-value"));
  assert.equal(read(a, "docs/PROJECT.md"), projectText);
  assert.equal(read(b, "docs/ENVIRONMENT.md"), legacyText);
  assert.equal(read(b, "docs/PROJECT.md"), read(root, "src/auto-coding-skill/data/templates/PROJECT.md"));
  for (const relative of Object.keys(oldFiles)) assert.ok(!present(b, relative));
  assert.equal(read(b, ".agents/archive/auto-coding-skill/4.3.7/docs/ENGINEERING.md"), oldFiles["docs/ENGINEERING.md"]);
  assert.equal(status(b).ok, true);

  // Modified legacy files survive and remain visible across repeated upgrades.
  const c = project("modified-legacy");
  write(c, "docs/ENGINEERING.md", "project-owned additions\n");
  write(c, manifestPath, JSON.stringify({ schema_version: 1, skill_version: "4.3.7", entries: [
    { path: "docs/ENGINEERING.md", sha256: hash("original policy\n") },
  ] }));
  for (let attempt = 0; attempt < 2; attempt += 1) {
    run(["init"], c);
    assert.equal(read(c, "docs/ENGINEERING.md"), "project-owned additions\n");
    assert.deepEqual(status(c, 1).legacy_files, ["docs/ENGINEERING.md"]);
  }

  // Malformed manifests must never retire a path outside their project.
  const d = project("unsafe-manifest");
  write(tmp, "sentinel", "keep\n");
  write(d, manifestPath, JSON.stringify({ schema_version: 1, skill_version: "4.3.7", entries: [
    { path: ".agents/agents/../../../sentinel", sha256: hash("keep\n") },
  ] }));
  assert.equal(status(d, 1).integrity, false);
  run(["init"], d);
  assert.equal(read(tmp, "sentinel"), "keep\n");

  const e = project("symlink-target");
  fs.mkdirSync(path.join(e, "docs"));
  fs.symlinkSync(path.join(tmp, "sentinel"), path.join(e, "docs/PROJECT.md"));
  run(["init"], e, 1);
  assert.equal(read(tmp, "sentinel"), "keep\n");
  assert.ok(!present(e, "AGENTS.md"), "preflight must reject unsafe paths before installing anything");
  // Even a read-only status reports symlinked managed content as unsafe.
  fs.rmSync(path.join(b, "AGENTS.md"));
  fs.symlinkSync(path.join(tmp, "sentinel"), path.join(b, "AGENTS.md"));
  assert.equal(status(b, 1).integrity, false);

  // Source status detects stale discovery copies and stale packaged metadata.
  const sourceCopy = project("source-copy");
  write(sourceCopy, "cli/src/index.js", "// source repository fixture\n");
  write(sourceCopy, "package.json", JSON.stringify({ version }));
  fs.cpSync(path.join(root, "src"), path.join(sourceCopy, "src"), { recursive: true });
  fs.cpSync(path.join(root, "cli/assets"), path.join(sourceCopy, "cli/assets"), { recursive: true });
  fs.mkdirSync(path.join(sourceCopy, ".agents/skills"), { recursive: true });
  fs.symlinkSync("../../src/auto-coding-skill", path.join(sourceCopy, skillPath));
  assert.equal(status(sourceCopy).ok, true);
  const sourceManifest = read(sourceCopy, "cli/assets/managed-install.json");
  write(sourceCopy, "cli/assets/managed-install.json", sourceManifest.replace(version, "0.0.0"));
  assert.equal(status(sourceCopy, 1).ok, false);
  write(sourceCopy, "cli/assets/managed-install.json", sourceManifest);
  fs.unlinkSync(path.join(sourceCopy, skillPath));
  fs.cpSync(path.join(sourceCopy, "src/auto-coding-skill"), path.join(sourceCopy, skillPath), { recursive: true });
  assert.equal(status(sourceCopy, 1).ok, false, "a separate discovery copy must not silently diverge");

  const before = read(root, "AGENTS.md");
  run(["init", "--dest", root], root, 1);
  run(["sync", "--projects", root], root, 1);
  assert.equal(read(root, "AGENTS.md"), before, "source instructions must not be replaced by installed project guidance");
  const ownStatus = status(root);
  assert.equal(ownStatus.mode, "source");
  assert.equal(ownStatus.ok, true);
  run(["--help"]);
  console.log("CLI regressions passed: install, environment lookup upgrade, pipeline guide and ownership, conflict preflight, private backups, batch protection, dry-run, preservation, freshness, legacy migration, unsafe paths, source discovery");
} finally {
  fs.rmSync(tmp, { recursive: true, force: true });
}
