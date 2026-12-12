#!/usr/bin/env node
import crypto from "node:crypto";
import { spawnSync } from "node:child_process";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { diagnostics, workspace } from "./diagnostics.js";
import { fleetReport } from "./fleet.js";
import { worktreeReport } from "./worktree-report.js";

const packageRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..", "..");
// Use the packaged helper even in projects without installed hooks. No project
// script or shell is executed. No batch/path selection for branch retirement.
if (process.argv[2] === "finish" && process.argv.includes("--explain")) {
  const options = process.argv.slice(3);
  if (options.some(arg => !["--explain", "--remote", "--json"].includes(arg))) fail("finish --explain is read-only; no --apply or target selection");
  const report = worktreeReport(process.cwd(), { remote: options.includes("--remote") });
  console.log(JSON.stringify(report, null, 2));
  process.exit(report.ok ? 0 : 1);
}
if (["finish", "check-commit", "artifacts"].includes(process.argv[2])) {
  const artifacts = process.argv[2] === "artifacts";
  const result = spawnSync("python3", ["-I", "-B", path.join(packageRoot, artifacts ? "cli/src/artifacts.py" : "src/git-workflow/guard.py"),
    ...process.argv.slice(artifacts ? 3 : 2)], { stdio: "inherit" });
  if (result.error) console.error("[autocoding] Git policy commands require Python 3.9+");
  process.exit(result.status ?? 1);
}
const assetsRoot = path.join(packageRoot, "cli", "assets");
const assetSkill = path.join(assetsRoot, "skill");
const assetAgents = path.join(assetSkill, "data", "templates", "bridges", "AGENTS.md");
const pkg = JSON.parse(fs.readFileSync(path.join(packageRoot, "package.json"), "utf8"));
const projectEntry = "docs/PROJECT.md";
const legacyEnvironment = "docs/ENVIRONMENT.md";
// Size and SHA-256 of the v5.6.0 packaged card. Never distribute the old endpoints.
const legacyCardBytes = 1146;
const legacyCardHash = "480b0f1095138fff10e066e06ee29b306c6fcf7e3722a798767f9dbc09e72017";
const lookupPointer = "# Environment lookup\n\nUse the approved inventory linked from [PROJECT.md](PROJECT.md). Keep credentials in the approved private channel.\n";

function fail(message) { console.error(`\n[autocoding] ERROR: ${message}\n`); process.exit(1); }
function reject(message) { throw new Error(message); }
function exists(file) { try { fs.accessSync(file); return true; } catch { return false; } }
function sha256(file) { return crypto.createHash("sha256").update(fs.readFileSync(file)).digest("hex"); }
function toJson(value, json) { if (json) console.log(JSON.stringify(value, null, 2)); else console.log(value); }
function mkdirFor(file) { fs.mkdirSync(path.dirname(file), { recursive: true }); }
function copyFile(source, target) {
  if (exists(target) && sha256(target) === sha256(source)) return;
  mkdirFor(target);
  fs.copyFileSync(source, target);
}

function listFiles(root, base = root) {
  const out = [];
  for (const entry of fs.readdirSync(root, { withFileTypes: true })) {
    if (entry.name === ".DS_Store" || entry.name === "__pycache__") continue;
    const file = path.join(root, entry.name);
    if (entry.isDirectory()) out.push(...listFiles(file, base));
    else out.push(path.relative(base, file).split(path.sep).join("/"));
  }
  return out.sort();
}

function copyTree(source, target) {
  for (const relative of listFiles(source)) copyFile(path.join(source, relative), path.join(target, relative));
}

function parseArgs(argv) {
  const [,, rawCommand, ...rest] = argv;
  const args = { command: (!rawCommand || rawCommand === "-h" || rawCommand === "--help") ? "help" : rawCommand, dest: null, projects: [], json: false, dryRun: false, replaceManaged: false, backupDir: null };
  for (let index = 0; index < rest.length; index += 1) {
    const value = rest[index];
    const take = () => {
      const item = rest[++index];
      if (!item?.trim() || item.startsWith("-")) fail(value + " requires a path");
      return item;
    };
    if (value === "--dest" && !args.dest) args.dest = take();
    else if (value === "--projects") {
      const paths = take().split(",");
      if (paths.some(p => !p.trim())) fail("empty project path");
      args.projects.push(...paths);
    }
    else if (value === "--fleet") args.fleet = true;
    else if (value === "--remote") args.remote = true;
    else if (value === "--json") args.json = true;
    else if (value === "--dry-run") args.dryRun = true;
    else if (value === "--replace-managed") args.replaceManaged = true;
    else if (value === "--backup-dir" && !args.backupDir) args.backupDir = take();
    else if (value === "-h" || value === "--help") args.command = "help";
    else if (!value.trim() || value.startsWith("-")) fail("unknown or repeated option");
    else args.projects.push(value);
  }
  if (args.command === "help") return args;
  if (args.dest && args.projects.length) fail("choose one target selector, not both");
  if (args.command === "init" && args.projects.length) fail("init takes --dest PATH, not --projects or positional paths");
  if (args.command === "sync" && args.dest) fail("sync takes --projects PATHS, not --dest");
  if (args.fleet && args.command !== "doctor") fail("--fleet is only for doctor");
  if (args.remote && !args.fleet) fail("--remote requires doctor --fleet");
  if (args.fleet && args.dest) fail("use --projects for an explicit fleet");
  if (!["init", "sync", "guard-sync"].includes(args.command) && (args.replaceManaged || args.backupDir || args.dryRun)) fail("unexpected installation option");
  return args;
}

function writePolicy(root) {
  const w = workspace(root);
  const managed = [".agents/managed-install.json", ".agents/skills/auto-coding-skill"]
    .some(relative => exists(path.join(root, relative)));
  const allowed = w.kind === "standalone" || w.task_branch === true
    || (!managed && ["primary", "linked"].includes(w.kind));
  return { kind: w.kind, branch: w.branch ?? null, allowed };
}

function newerVersion(installed) {
  if (typeof installed !== "string" || !/^\d+\.\d+\.\d+$/.test(installed)) return false;
  const current = pkg.version.split(".").map(Number);
  const parts = installed.split(".").map(Number);
  const i = parts.findIndex((n, index) => n !== current[index]);
  return i !== -1 && parts[i] > current[i];
}

function environmentAction(root, previous) {
  const target = managedTarget(root, legacyEnvironment);
  if (!target) return "preserve";
  const stat = fs.lstatSync(target, { throwIfNoEntry: false });
  if (!stat) return null;
  // Leave project files alone, including copies of the card without ownership proof.
  if (!stat.isFile() || stat.nlink !== 1 || stat.size !== legacyCardBytes || previous?.skill_version !== "5.6.0"
      || previous.schema_version !== 3 || !Array.isArray(previous.entries)) return "preserve";
  const matches = previous.entries.filter(entry => entry?.path === legacyEnvironment);
  if (matches.length !== 1 || matches[0].ownership !== "managed" || matches[0].sha256 !== legacyCardHash
      || (Array.isArray(previous.legacy_entries) && previous.legacy_entries.some(entry => entry?.path === legacyEnvironment))) return "preserve";
  return sha256(target) === legacyCardHash ? "remove-legacy-endpoints" : "preserve";
}

function installSnapshot(root) {
  const skill = managedTarget(root, ".agents/skills/auto-coding-skill");
  const previous = readManifest(root);
  // New package paths may collide with existing directories even when
  // neither the old manifest nor the file walk contains that name.
  const paths = new Set([".agents/managed-install.json", projectEntry,
    ...expectedEntries().map(entry => entry.path)]);
  if (skill && exists(skill)) {
    if (!fs.statSync(skill).isDirectory()) reject("installed skill path is not a directory");
    for (const file of listFiles(skill)) paths.add(`.agents/skills/auto-coding-skill/${file}`);
  }
  for (const entry of [...(Array.isArray(previous?.entries) ? previous.entries : []), ...(Array.isArray(previous?.legacy_entries) ? previous.legacy_entries : [])]) {
    if (legacyManagedPath(entry?.path)) paths.add(entry.path);
  }
  const files = [...paths].sort().map(relative => {
    const file = managedTarget(root, relative);
    if (!file) reject("unsafe install path");
    if (!exists(file)) return { path: relative, sha256: null };
    if (!fs.statSync(file).isFile()) reject("expected a regular file in managed paths");
    return { path: relative, sha256: sha256(file) };
  });
  return { files, environment: environmentAction(root, previous) };
}

function installationPlan(project) {
  const root = fs.realpathSync(path.resolve(project));
  if (sourceRepository(root)) reject("this is the skill source repository; use npm run sync-assets and npm run release:check, not init/sync");
  for (const relative of [".agents/skills/auto-coding-skill", ".agents/managed-install.json", "AGENTS.md", projectEntry]) {
    if (!managedTarget(root, relative)) reject(`unsafe install path (symlink or invalid path): ${relative}`);
  }
  const snapshot = installSnapshot(root);
  const expected = new Map(expectedEntries().map(entry => [entry.path, entry.sha256]));
  const previous = readManifest(root);
  const recorded = new Map();
  for (const entry of Array.isArray(previous?.entries) ? previous.entries : []) {
    if (!safeRelativePath(entry?.path) || !/^[a-f0-9]{64}$/.test(entry?.sha256)) continue;
    recorded.set(entry.path, recorded.has(entry.path) ? null : entry.sha256);
  }
  const conflicts = [];
  for (const entry of snapshot.files) {
    if (!entry.sha256 || !(entry.path.startsWith(".agents/skills/auto-coding-skill/") || entry.path === "AGENTS.md")) continue;
    if (entry.sha256 === expected.get(entry.path) || entry.sha256 === recorded.get(entry.path)) continue;
    conflicts.push({ path: entry.path, sha256: entry.sha256, reason: recorded.has(entry.path) ? "modified managed file" : "unowned file would be replaced" });
  }
  const current = new Map(snapshot.files.map(entry => [entry.path, entry.sha256]));
  const changes = [...expected].filter(([relative, digest]) => current.get(relative) !== digest)
    .map(([relative]) => ({ path: relative, action: current.get(relative) ? "refresh" : "install" }));
  for (const entry of snapshot.files) if (entry.sha256 && entry.path.startsWith(".agents/skills/auto-coding-skill/") && !expected.has(entry.path)) changes.push({ path: entry.path, action: "retire" });
  if (!current.get(projectEntry)) changes.push({ path: projectEntry, action: "create" });
  const warnings = [];
  if (snapshot.environment === "remove-legacy-endpoints") {
    changes.push({ path: legacyEnvironment, action: snapshot.environment });
  } else if (snapshot.environment === "preserve" && (previous?.skill_version !== pkg.version || recorded.has(legacyEnvironment))) {
    warnings.push("Existing docs/ENVIRONMENT.md stays project-owned. Review any outdated settings privately. No contents are copied to PROJECT.md.");
  }
  const policy = writePolicy(root);
  const newer = newerVersion(previous?.skill_version);
  const state = newer ? "newer-than-cli" : conflicts.length ? "review" : changes.length ? "refresh"
    : status(root).assets_current ? "current" : "manifest-refresh";
  return { project: root, conflicts, changes, warnings, snapshot, policy, state };
}

function assertUnchanged(plan) {
  if (JSON.stringify(writePolicy(plan.project)) !== JSON.stringify(plan.policy)) fail("checkout changed during preflight");
  if (JSON.stringify(installSnapshot(plan.project)) !== JSON.stringify(plan.snapshot)) fail(`project changed during upgrade preparation; nothing further was refreshed: ${plan.project}`);
}

function backupConflicts(plans, directory) {
  const requested = path.resolve(directory);
  // Resolve even a not-yet-created suffix, so a symlinked parent cannot point into a project.
  let ancestor = requested;
  const suffix = [];
  while (!exists(ancestor)) { suffix.unshift(path.basename(ancestor)); ancestor = path.dirname(ancestor); }
  const resolved = path.join(fs.realpathSync(ancestor), ...suffix);
  for (const plan of plans) {
    const relative = path.relative(plan.project, resolved);
    if (!relative || (!relative.startsWith(`..${path.sep}`) && relative !== ".." && !path.isAbsolute(relative))) fail("backup directory must be outside every target project");
  }
  fs.mkdirSync(resolved, { recursive: true, mode: 0o700 });
  const backup = fs.mkdtempSync(path.join(resolved, "autocoding-managed-"));
  fs.chmodSync(backup, 0o700);
  const records = [];
  for (const plan of plans) {
    assertUnchanged(plan);
    const key = `${path.basename(plan.project)}-${crypto.createHash("sha256").update(plan.project).digest("hex").slice(0, 12)}`;
    for (const conflict of plan.conflicts) {
      const target = path.join(backup, key, conflict.path);
      fs.mkdirSync(path.dirname(target), { recursive: true, mode: 0o700 });
      fs.writeFileSync(target, fs.readFileSync(path.join(plan.project, conflict.path)), { flag: "wx", mode: 0o600 });
      if (sha256(target) !== conflict.sha256) fail("managed file changed while backing up; no replacement was started");
      records.push({ project: plan.project, ...conflict, backup_path: path.relative(backup, target) });
    }
  }
  fs.writeFileSync(path.join(backup, "backup.json"), `${JSON.stringify({ version: pkg.version, files: records }, null, 2)}\n`, { flag: "wx", mode: 0o600 });
  return backup;
}

function installProjects(projects, args) {
  if (args.replaceManaged && !args.backupDir) fail("--replace-managed requires --backup-dir outside the target projects; review and migrate project facts first");
  if (args.backupDir && !args.replaceManaged) fail("--backup-dir requires --replace-managed");
  verifyBundle();
  let plans;
  try {
    plans = [...new Set(projects.map(project => fs.realpathSync(path.resolve(project))))].map(installationPlan);
  } catch (error) { fail(error.code ? "unreadable project or installation path" : error.message); }
  const conflicts = plans.some(plan => plan.conflicts.length > 0);
  const wrongTree = plans.some(plan => !plan.policy.allowed);
  const downgrade = plans.some(plan => plan.state === "newer-than-cli");
  const preview = { version: pkg.version, dry_run: args.dryRun, can_apply: !wrongTree && !downgrade && (!conflicts || args.replaceManaged), results: plans.map(({ snapshot, ...plan }) => plan) };
  if (args.dryRun || !preview.can_apply) {
    // The default console depth hides the individual changes and warnings.
    if (args.json) toJson(preview, true);
    else console.dir(preview, { depth: null });
    if (wrongTree) {
      console.error("[autocoding] Managed Git upgrades require a task-owned linked codex/<topic> worktree. No files changed.");
      if (!args.dryRun) process.exitCode = 1;
    }
    if (downgrade) {
      console.error("[autocoding] A selected installation is newer than this CLI; use the newer release. No files changed.");
      process.exitCode = 1;
    }
    if (conflicts && !args.replaceManaged) {
      console.error("[autocoding] No files changed. Review the listed files, migrate useful facts to PROJECT.md/topic docs, then use --replace-managed --backup-dir <private-external-directory> if replacement is intended. No file contents or credentials are printed.");
      process.exitCode = 1;
    }
    return;
  }
  const backup = conflicts ? backupConflicts(plans, args.backupDir) : null;
  // Preflight the whole batch before the first installation, not one project at a time.
  for (const plan of plans) assertUnchanged(plan);
  const results = plans.map(plan => { assertUnchanged(plan); return { ...init(plan.project, plan.changes), warnings: plan.warnings, backup }; });
  toJson(args.command === "init" ? results[0] : { version: pkg.version, results }, args.json);
}

function readManifest(project) {
  const file = managedTarget(project, ".agents/managed-install.json");
  if (!file || !exists(file)) return null;
  try { return JSON.parse(fs.readFileSync(file, "utf8")); } catch { return null; }
}

function safeRelativePath(relative) {
  return typeof relative === "string" && relative.length > 0
    && !relative.includes("\\") && !relative.includes("\0")
    && !relative.includes(":")
    && relative.split("/").every(part => part && part !== "." && part !== "..");
}

// Managed paths must stay inside the project, including through parent symlinks.
function managedTarget(project, relative) {
  if (!safeRelativePath(relative)) return null;
  let target = project;
  for (const part of relative.split("/")) {
    target = path.join(target, part);
    try { if (fs.lstatSync(target).isSymbolicLink()) return null; }
    catch (error) { if (error.code !== "ENOENT") return null; }
  }
  return target;
}

function sourceRepository(project) {
  return exists(path.join(project, "src/auto-coding-skill/SKILL.md"))
    && exists(path.join(project, "cli/src/index.js"));
}

function legacyManagedPath(relative) {
  return safeRelativePath(relative) && (relative.startsWith(".agents/skills/auto-coding-skill/")
    || relative.startsWith(".agents/agents/")
    || relative === "docs/tools/autopipeline/ap.py"
    || relative === "docs/ENGINEERING.md");
}

function retireExactLegacyFiles(project) {
  const previous = readManifest(project);
  const retired = [];
  const retained = [];
  const entries = [...(Array.isArray(previous?.entries) ? previous.entries : []),
    ...(Array.isArray(previous?.legacy_entries) ? previous.legacy_entries : [])];
  for (const entry of entries) {
    if (!legacyManagedPath(entry?.path) || typeof entry.sha256 !== "string") continue;
    // Installed skill files are handled by the checked per-file plan below.
    if (entry.path.startsWith(".agents/skills/auto-coding-skill/")) continue;
    const target = managedTarget(project, entry.path);
    if (!target) continue;
    if (exists(target) && fs.statSync(target).isFile() && sha256(target) === entry.sha256) {
      if (entry.path === "docs/ENGINEERING.md") {
        const version = String(previous.skill_version || "legacy").replace(/[^0-9A-Za-z._-]/g, "_");
        const archive = managedTarget(project, `.agents/archive/auto-coding-skill/${version}/docs/ENGINEERING.md`);
        if (!archive) fail("unsafe legacy archive path; no policy file was removed");
        copyFile(target, archive);
      }
      fs.rmSync(target);
      retired.push(entry.path);
    } else if (exists(target) && !entry.path.startsWith(".agents/skills/auto-coding-skill/")) {
      retained.push(entry);
    }
  }
  return { retired, retained };
}

function buildManifest(project, retained) {
  const entries = [];
  const installedSkill = path.join(project, ".agents", "skills", "auto-coding-skill");
  for (const relative of listFiles(installedSkill)) {
    const target = path.join(installedSkill, relative);
    entries.push({ path: `.agents/skills/auto-coding-skill/${relative}`, sha256: sha256(target), ownership: "managed" });
  }
  const agentsTarget = path.join(project, "AGENTS.md");
  entries.push({ path: "AGENTS.md", sha256: sha256(agentsTarget), ownership: "managed" });
  return {
    schema_version: 3,
    skill_version: pkg.version,
    entries,
    legacy_entries: retained,
    managed_documents: [],
    project_documents: [projectEntry],
    note: "Init/sync refresh the installed skill and AGENTS.md. PROJECT.md is created only when missing.",
  };
}

function init(project, changes) {
  const root = path.resolve(project);
  if (!exists(root)) fail(`project directory does not exist: ${root}`);
  if (sourceRepository(root)) fail("this is the skill source repository; use npm run sync-assets and npm run release:check, not init/sync");
  for (const relative of [".agents/skills/auto-coding-skill", ".agents/managed-install.json", "AGENTS.md", projectEntry]) {
    if (!managedTarget(root, relative)) fail(`unsafe install path (symlink or invalid path): ${relative}`);
  }
  const { retired, retained } = retireExactLegacyFiles(root);
  const installedSkill = path.join(root, ".agents", "skills", "auto-coding-skill");
  for (const change of changes) {
    if (change.action !== "retire") continue;
    const file = managedTarget(root, change.path);
    if (!file) fail("unsafe retirement path");
    fs.unlinkSync(file);
    retired.push(change.path);
  }
  copyTree(assetSkill, installedSkill);
  copyFile(assetAgents, path.join(root, "AGENTS.md"));
  const created = [];
  if (changes.some(change => change.path === projectEntry && change.action === "create")) {
    const target = path.join(root, projectEntry);
    mkdirFor(target);
    fs.copyFileSync(path.join(assetSkill, "data/templates/PROJECT.md"), target, fs.constants.COPYFILE_EXCL);
    created.push(projectEntry);
  }
  const replacedGuide = changes.some(change => change.path === legacyEnvironment && change.action === "remove-legacy-endpoints");
  if (replacedGuide) {
    if (environmentAction(root, readManifest(root)) !== "remove-legacy-endpoints") fail("legacy environment guide changed during upgrade");
    const target = path.join(root, legacyEnvironment);
    const staged = `${target}.${crypto.randomUUID()}.tmp`;
    fs.writeFileSync(staged, lookupPointer, { flag: "wx" });
    try { fs.renameSync(staged, target); }
    catch (error) { fs.rmSync(staged, { force: true }); throw error; }
  }
  const manifest = buildManifest(root, retained);
  const manifestPath = path.join(root, ".agents", "managed-install.json");
  mkdirFor(manifestPath);
  const content = `${JSON.stringify(manifest, null, 2)}\n`;
  if (!exists(manifestPath) || fs.readFileSync(manifestPath, "utf8") !== content) fs.writeFileSync(manifestPath, content);
  return { project: root, version: pkg.version, created, retired, legacy_files: legacyFiles(root, manifest),
    migrated_environment: false, removed_legacy_endpoints: replacedGuide, managed: manifest.entries.length };
}

function verifyBundle() {
  const manifest = JSON.parse(fs.readFileSync(path.join(assetsRoot, "managed-install.json"), "utf8"));
  const files = listFiles(assetSkill).map(relative => ({ path: relative, sha256: sha256(path.join(assetSkill, relative)) }));
  if (manifest.skill_version !== pkg.version || manifest.schema_version !== 2
      || JSON.stringify(manifest.asset_files) !== JSON.stringify(files)
      || !fs.readFileSync(assetAgents, "utf8").startsWith(`<!-- auto-coding-skill:managed-agents:start version=${pkg.version} -->`)) {
    fail("CLI version, managed entry or packaged asset hashes disagree; reinstall the CLI");
  }
}

function expectedEntries() {
  return [...listFiles(assetSkill).map(relative => ({
    path: `.agents/skills/auto-coding-skill/${relative}`, sha256: sha256(path.join(assetSkill, relative)),
  })), { path: "AGENTS.md", sha256: sha256(assetAgents) }];
}

function legacyFiles(project, manifest) {
  const candidates = new Set(["docs/tools/autopipeline/ap.py"]);
  for (const entry of Array.isArray(manifest?.legacy_entries) ? manifest.legacy_entries : []) {
    if (legacyManagedPath(entry?.path)) candidates.add(entry.path);
  }
  const agents = managedTarget(project, ".agents/agents");
  const scan = ["docs/ENGINEERING.md"];
  if (agents && exists(agents) && fs.statSync(agents).isDirectory()) {
    scan.push(...fs.readdirSync(agents).filter(file => file.endsWith(".toml")).map(file => `.agents/agents/${file}`));
  }
  for (const relative of scan) {
    const target = managedTarget(project, relative);
    if (!target || !exists(target) || !fs.statSync(target).isFile()) continue;
    const text = fs.readFileSync(target, "utf8");
    if (/orchestration-v1\.schema\.json|ap\.py classify|docs\/tools\/autopipeline\//.test(text)
        || (relative === "docs/ENGINEERING.md" && text.includes("auto-coding-skill"))) candidates.add(relative);
  }
  return [...candidates].filter(relative => {
    const target = managedTarget(project, relative);
    return target && exists(target);
  }).sort();
}

function sourceStatus(root) {
  const errors = [];
  const source = path.join(root, "src/auto-coding-skill");
  const packaged = path.join(root, "cli/assets/skill");
  const discovery = path.join(root, ".agents/skills/auto-coding-skill");
  if (!exists(discovery) || fs.realpathSync(discovery) !== fs.realpathSync(source)) {
    errors.push("source skill discovery must link to src/auto-coding-skill");
  }
  const sources = listFiles(source);
  const assets = exists(packaged) ? listFiles(packaged) : [];
  if (JSON.stringify(sources) !== JSON.stringify(assets)
      || sources.some(relative => !exists(path.join(packaged, relative)) || sha256(path.join(source, relative)) !== sha256(path.join(packaged, relative)))) {
    errors.push("packaged skill differs from source; run npm run sync-assets");
  }
  let version = "";
  try {
    version = JSON.parse(fs.readFileSync(path.join(root, "package.json"), "utf8")).version;
    const assetManifest = JSON.parse(fs.readFileSync(path.join(root, "cli/assets/managed-install.json"), "utf8"));
    const expected = sources.map(relative => ({ path: relative, sha256: sha256(path.join(source, relative)) }));
    if (assetManifest.schema_version !== 2 || assetManifest.skill_version !== version
        || JSON.stringify(assetManifest.asset_files) !== JSON.stringify(expected)) {
      errors.push("packaged asset manifest differs from source; run npm run sync-assets");
    }
  } catch { errors.push("source package or asset manifest is missing or invalid"); }
  const legacy = legacyFiles(root, null);
  errors.push(...legacy.map(file => `legacy workflow file requires review: ${file}`));
  return { project: root, mode: "source", version, ok: errors.length === 0, errors, legacy_files: legacy };
}

function status(project) {
  const root = path.resolve(project);
  if (sourceRepository(root)) return sourceStatus(root);
  const manifest = readManifest(root);
  const integrityErrors = [];
  const currentErrors = [];
  if (!manifest) integrityErrors.push("managed install manifest is missing or invalid");
  const entries = Array.isArray(manifest?.entries) ? manifest.entries : [];
  if (!entries.length) integrityErrors.push("managed install manifest has no entries");
  const seen = new Set();
  for (const entry of entries) {
    const target = managedTarget(root, entry?.path);
    if (!target || !/^[a-f0-9]{64}$/.test(entry?.sha256) || seen.has(entry.path)) {
      integrityErrors.push("invalid, duplicate, or unsafe managed manifest entry");
      continue;
    }
    seen.add(entry.path);
    if (!exists(target) || !fs.statSync(target).isFile()) integrityErrors.push(`missing managed file: ${entry.path}`);
    else if (sha256(target) !== entry.sha256) integrityErrors.push(`modified managed file: ${entry.path}`);
  }
  if (manifest?.skill_version !== pkg.version) currentErrors.push(`installed version ${manifest?.skill_version || "unknown"} differs from CLI ${pkg.version}`);
  if (manifest?.schema_version !== 3) currentErrors.push("managed manifest schema needs refresh");
  const expected = expectedEntries();
  const expectedPaths = new Set(expected.map(entry => entry.path));
  for (const entry of expected) {
    const recorded = entries.find(item => item?.path === entry.path);
    if (!recorded || recorded.sha256 !== entry.sha256 || recorded.ownership !== "managed") currentErrors.push(`manifest differs from current asset: ${entry.path}`);
    const target = managedTarget(root, entry.path);
    if (!target || !exists(target) || !fs.statSync(target).isFile() || sha256(target) !== entry.sha256) currentErrors.push(`installed file differs from current asset: ${entry.path}`);
  }
  for (const entry of entries) {
    if (safeRelativePath(entry?.path) && !expectedPaths.has(entry.path)) currentErrors.push(`obsolete managed entry: ${entry.path}`);
  }
  const skill = managedTarget(root, ".agents/skills/auto-coding-skill");
  const extra = skill && exists(skill) && fs.statSync(skill).isDirectory()
    ? listFiles(skill).map(file => `.agents/skills/auto-coding-skill/${file}`).filter(file => !expectedPaths.has(file)) : [];
  currentErrors.push(...extra.map(file => `unexpected installed skill file: ${file}`));
  const legacy = legacyFiles(root, manifest);
  const assetsCurrent = currentErrors.length === 0;
  currentErrors.push(...legacy.map(file => `legacy workflow file requires review: ${file}`));
  const errors = [...integrityErrors, ...currentErrors];
  const documents = { [projectEntry]: exists(path.join(root, projectEntry)) };
  return { project: root, version: manifest?.skill_version || "", expected_version: pkg.version,
    integrity: integrityErrors.length === 0, assets_current: assetsCurrent, current: currentErrors.length === 0, ok: errors.length === 0,
    errors, legacy_files: legacy, unexpected_files: extra, documents };
}

function help() {
  console.log(`auto-coding-skill ${pkg.version}

  autocoding init [--dest PATH] [--dry-run] [--json]
  autocoding sync [--projects PATH[,PATH...]] [--dry-run] [--json]
  autocoding status [--projects PATH[,PATH...]] [--json]
  autocoding doctor [--projects PATH[,PATH...]] [--json]
  autocoding doctor --fleet [--projects PATH[,PATH...]] [--remote] [--json]
  autocoding guard-sync [--dest PATH] [--dry-run] [--json]
  autocoding check-commit [REV]                     (read-only; defaults to HEAD)
  autocoding artifacts [--scratch FILE | --visual ABS_FILE]... [--archive PLAN]  (default: preview)
  autocoding finish [--remote] [--apply FULL_TIP]   (current task worktree only; default: preview)
  autocoding finish --explain [--remote]            (report this clone only; never deletes)

Changed or unowned managed files block replacement. Migrate project facts first,
then use --replace-managed --backup-dir <private-external-directory> if intended.
Doctor is read-only. Guard-sync only refreshes recognized Git guard source pairs;
it never opts a clone in, changes hooks, starts CI or deploys.`);
}

const args = parseArgs(process.argv);
const local = diagnostics({ packageRoot, managedTarget, sha256 });
if (args.command === "help") help();
else if (args.command === "init") installProjects([args.dest || process.cwd()], args);
else if (args.command === "sync") {
  const projects = args.projects.length ? args.projects : [process.cwd()];
  installProjects(projects, args);
} else if (args.fleet) {
  verifyBundle();
  const report = fleetReport(args, { version: pkg.version, status, doctor: local.doctor, installationPlan });
  if (args.json) toJson(report, true);
  else {
    console.table(report.results.map(row => ({ project: path.basename(row.project), installed: row.managed?.installed,
      upgrade: row.upgrade?.state ?? row.error, guard: row.guard?.status, behind: row.git?.dev?.behind,
      worktrees: row.git?.summary?.worktrees, entry: row.project_context?.state, ci: row.ci?.layout })));
    console.log(report.summary);
  }
  if (!report.ok) process.exitCode = 1;
} else if (args.command === "status" || args.command === "doctor") {
  const projects = args.projects.length ? args.projects : [args.dest || process.cwd()];
  const results = projects.map(p => args.command === "doctor" ? local.doctor(status(p)) : status(p));
  toJson({ version: pkg.version, results }, args.json);
  if (results.some(result => !result.ok)) process.exitCode = 1;
} else if (args.command === "guard-sync") {
  if (args.projects.length || args.replaceManaged || args.backupDir) fail("guard-sync accepts --dest PATH, --dry-run and --json only");
  const result = local.guardSync(fs.realpathSync(args.dest || process.cwd()), args.dryRun);
  toJson(result, args.json);
  if (!result.ok) process.exitCode = 1;
} else fail(`unknown command: ${args.command}`);
