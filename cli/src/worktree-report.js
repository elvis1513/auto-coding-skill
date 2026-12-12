import fs from "node:fs";
import path from "node:path";
import { spawnSync } from "node:child_process";

// An explanation, never a cleanup plan. No paths, Git diagnostics, lock messages
// or remote URLs leave this module. In particular, a merged tip proves no ownership.
function git(cwd, args, network = false) {
  const env = { ...process.env };
  for (const key of Object.keys(env)) {
    if (key.startsWith("GIT_") && !["GIT_CONFIG_GLOBAL", "GIT_CONFIG_NOSYSTEM"].includes(key)) delete env[key];
  }
  Object.assign(env, {
    GIT_TERMINAL_PROMPT: "0", GIT_NO_LAZY_FETCH: "1", GIT_NO_REPLACE_OBJECTS: "1",
    GIT_ALLOW_PROTOCOL: network ? "https:ssh:file" : "",
    GIT_SSH_COMMAND: "ssh -o BatchMode=yes -o StrictHostKeyChecking=yes -o UpdateHostKeys=no -o ConnectTimeout=5",
  });
  return spawnSync("git", ["--no-optional-locks", "-c", "core.fsmonitor=false", ...args],
    { cwd, env, encoding: "utf8", timeout: 12000, maxBuffer: 16 * 1024 * 1024 });
}

function read(cwd, ...args) {
  const r = git(cwd, args);
  return r.status === 0 ? r.stdout.replace(/\n$/, "") : null;
}

function liveRefs(root) {
  const dest = read(root, "remote", "get-url", "--push", "--all", "origin");
  if (!dest) return { status: "unavailable" };
  // Never invoke remote helpers, option-like names, ambiguous destinations,
  // interactive credential helpers, or a second URL rewrite on the push URL.
  if (/[\r\n\0]/.test(dest) || !/^(?:https:\/\/[^/@\s]+\/|ssh:\/\/(?:[\w.-]+@)?[^/@\s]+\/|(?:[\w.-]+@)?[\w.-]+:(?![:/])|file:\/\/|\/|\.{1,2}\/)/.test(dest)
      || read(root, "ls-remote", "--get-url", "--", dest) !== dest) return { status: "unsafe-destination" };
  const r = git(root, ["-c", "credential.helper=", "-c", "core.askPass=", "-c", "http.extraHeader=",
    "ls-remote", "--refs", "--", dest, "refs/heads/dev", "refs/heads/codex/*"], true);
  if (r.status !== 0) return { status: "unavailable" };
  return { status: "checked", refs: refsOf(r.stdout) };
}

function refsOf(output) {
  const refs = new Map();
  for (const line of output.split("\n")) {
    const m = /^([a-f0-9]{40}|[a-f0-9]{64})\trefs\/(heads|remotes\/origin)\/(dev|codex\/.+)$/.exec(line);
    if (m) refs.set((m[2] === "heads" ? "" : "origin/") + m[3], m[1]);
  }
  return refs;
}

function fileCounts(dir) {
  // Status may otherwise execute a repository's clean/process filter or
  // recurse into an independently configured submodule. Surface uncertainty.
  const keys = read(dir, "config", "--name-only", "--null", "--list");
  if (keys === null) return null;
  const overrides = [];
  for (const key of new Set(keys.split("\0").filter(k => /^filter\..*\.(clean|process)$/is.test(k)))) {
    if (!/^filter\.[\w.-]+\.(clean|process)$/i.test(key)) return null;
    overrides.push("-c", key + "=", "-c", key.replace(/\.[^.]+$/, ".required=false"));
  }
  const entries = read(dir, ...overrides, "status", "--porcelain=v1", "-z", "--no-renames",
    "--untracked-files=all", "--ignored=matching", "--ignore-submodules=all");
  if (entries === null) return null;
  const counts = { tracked: 0, untracked: 0, ignored: 0, categories: {} };
  for (const item of entries.split("\0").filter(Boolean)) {
    counts[item.startsWith("??") ? "untracked" : item.startsWith("!!") ? "ignored" : "tracked"]++;
    const file = item.slice(3);
    const category = file.startsWith(".local/") ? "scratch"
      : /(^|\/)(node_modules|vendor|\.venv)(\/|$)/.test(file) ? "dependencies"
      : /(^|\/)(\.cache|__pycache__|\.pytest_cache)(\/|$)/.test(file) ? "cache"
      : /(^|\/)(build|dist|target|coverage)(\/|$)/.test(file) ? "build" : "other";
    counts.categories[category] = (counts.categories[category] || 0) + 1;
  }
  return counts;
}

function checkout(dir) {
  const info = read(dir, "rev-parse", "--path-format=absolute", "--show-toplevel", "--git-common-dir", "--git-dir");
  const [top, common, gitDir, extra] = info?.split("\n") ?? [];
  try {
    if (!gitDir || extra !== undefined || fs.realpathSync(top) !== fs.realpathSync(dir)) return null;
    return { top: fs.realpathSync(top), common: fs.realpathSync(common), gitDir: fs.realpathSync(gitDir) };
  } catch { return null; }
}

export function worktreeReport(root, { remote = false } = {}) {
  const source = checkout(root);
  const listing = source && read(root, "worktree", "list", "--porcelain", "-z");
  const raw = source && read(root, "for-each-ref", "--format=%(objectname)%09%(refname)",
    "refs/heads/dev", "refs/heads/codex/", "refs/remotes/origin/dev", "refs/remotes/origin/codex/");
  if (!listing || raw == null) return { ok: false, error: "checkout-unavailable", dev: null,
    remote: "not-checked", worktrees: [], branches: [], summary: { worktrees: 0, branches: 0 } };
  const refs = refsOf(raw);
  const live = remote ? liveRefs(root) : { status: "not-requested" };
  const local = refs.get("dev") ?? null, tracking = refs.get("origin/dev") ?? null;
  const upstream = live.refs?.get("dev") ?? null;
  function distance(other) {
    const raw = local && other && read(root, "rev-list", "--left-right", "--count", local + "..." + other);
    return raw ? raw.split(/\s+/).map(Number) : [null, null];
  }
  const [ahead, behind] = distance(tracking), [remote_ahead, remote_behind] = distance(upstream);
  const dev = { local, tracking, remote: upstream, ahead, behind, remote_ahead, remote_behind };
  const cache = new Map();
  function contains(tip, target) {
    if (!tip || !target) return null;
    const key = tip + ":" + target;
    if (!cache.has(key)) {
      const r = git(root, ["merge-base", "--is-ancestor", tip, target]);
      cache.set(key, r.status === 0 ? true : r.status === 1 ? false : null);
    }
    return cache.get(key);
  }
  function merged(tip, branch, reasons) {
    const merged_local = contains(tip, local), merged_tracking = contains(tip, tracking);
    const merged_remote = contains(tip, upstream);
    if (merged_local !== true) reasons.push(merged_local === false ? "not-in-local-dev" : "local-merge-unknown");
    if (behind > 0 || remote_behind > 0) reasons.push("local-dev-behind");
    if (remote && merged_remote !== true) reasons.push(merged_remote === false ? "not-in-remote-dev" : "remote-merge-unknown");
    if (remote && live.refs?.has(branch) && live.refs.get(branch) !== tip) reasons.push("remote-tip-differs");
    return { merged_local, merged_tracking, merged_remote };
  }
  const rows = listing.split("\0\0").filter(Boolean).map(block => Object.fromEntries(
    block.split("\0").map(field => [field.split(" ", 1)[0], field.slice(field.indexOf(" ") + 1)])));
  const trees = rows.slice(1).map((entry, i) => {
    const branch = entry.branch?.replace(/^refs\/heads\//, "") ?? null;
    const tip = entry.HEAD ?? null, locked = "locked" in entry, prunable = "prunable" in entry;
    const reasons = ["ownership-unverified"];
    const dir = entry.worktree;
    const info = !prunable && dir && checkout(dir);
    const safe = info && info.common === source.common && info.gitDir !== info.common;
    const current = Boolean(safe && info.top === source.top);
    if (!current) reasons.push("not-current-worktree");
    if (locked) reasons.push("locked");
    if (prunable) reasons.push("prunable-registration");
    if (!branch) reasons.push("detached");
    else if (!branch.startsWith("codex/")) reasons.push("non-task-branch");
    if (safe && ["MERGE_HEAD", "CHERRY_PICK_HEAD", "REVERT_HEAD", "rebase-apply", "rebase-merge", "sequencer", "BISECT_START"]
      .some(name => fs.existsSync(path.join(info.gitDir, name)))) reasons.push("operation-in-progress");
    if (safe && fs.existsSync(path.join(dir, ".gitmodules"))) reasons.push("submodules-unchecked");
    const files = safe ? fileCounts(dir) : null;
    if (!files) reasons.push("status-unknown");
    else for (const kind of ["tracked", "untracked", "ignored"]) if (files[kind]) reasons.push(kind + "-entries");
    return { id: i + 1, current, branch, tip, detached: "detached" in entry, locked, prunable,
      files, ...merged(tip, branch, reasons), reasons };
  });
  const names = [...new Set([...refs.keys(), ...(live.refs?.keys() ?? [])]
    .map(name => name.replace(/^origin\//, "")).filter(name => name.startsWith("codex/")))].sort();
  const branches = names.map(branch => {
    const tip = refs.get(branch) ?? null, tracking_tip = refs.get("origin/" + branch) ?? null;
    const remote_tip = live.refs?.get(branch) ?? null;
    const attached = trees.filter(w => w.branch === branch);
    const primary = rows[0].branch === "refs/heads/" + branch;
    const reasons = new Set(attached.flatMap(w => w.reasons));
    if (!tip) reasons.add("no-local-branch");
    if (primary) reasons.add("primary-checkout");
    if (tip && !primary && !attached.length) reasons.add("unattached-branch");
    if (tip && tracking_tip && tracking_tip !== tip) reasons.add("tracking-tip-differs");
    if (attached.some(tree => tree.tip !== tip)) reasons.add("checkout-tip-differs");
    if (attached.length + Number(primary) > 1) reasons.add("multiple-checkouts");
    const why = [];
    const proof = merged(tip ?? remote_tip ?? tracking_tip, branch, why);
    return { branch, tip, tracking_tip, remote_tip, primary, worktrees: attached.map(w => w.id),
      ...proof, reasons: [...new Set([...reasons, ...why, "ownership-unverified"])] };
  });
  const count = predicate => trees.filter(predicate).length;
  return { ok: !remote || live.status === "checked", remote: live.status, dev, worktrees: trees, branches,
    summary: { worktrees: trees.length, branches: branches.length,
      unattached: branches.filter(b => b.reasons.includes("unattached-branch")).length,
      detached: count(w => w.detached), locked: count(w => w.locked), prunable: count(w => w.prunable),
      dirty: count(w => w.files && (w.files.tracked || w.files.untracked || w.files.ignored)),
      unknown: count(w => !w.files), merged_local: count(w => w.merged_local), merged_tracking: count(w => w.merged_tracking) } };
}
