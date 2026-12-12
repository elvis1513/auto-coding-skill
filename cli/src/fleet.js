import fs from "node:fs";
import path from "node:path";
import { fleetContext } from "./fleet-context.js";
import { worktreeReport } from "./worktree-report.js";

// Discovery stays one directory deep. No remote enumeration, following
// symlinked children or assuming that every neighboring repo opted in.
function selected(projects) {
  if (projects.length) return [...new Set(projects.map(p => path.resolve(p)))];
  const root = process.cwd();
  const optedIn = dir => {
    const agents = path.join(dir, ".agents");
    return fs.lstatSync(agents, { throwIfNoEntry: false })?.isDirectory()
      && fs.lstatSync(path.join(agents, "managed-install.json"), { throwIfNoEntry: false })?.isFile();
  };
  if (optedIn(root)) return [root];
  return fs.readdirSync(root, { withFileTypes: true }).filter(d => d.isDirectory() && !d.name.startsWith("."))
    .map(d => path.join(root, d.name)).filter(optedIn).sort();
}

export function fleetReport(args, { version, status, doctor, installationPlan }) {
  const groups = new Map();
  const results = selected(args.projects).map(project => {
    try {
      const root = fs.realpathSync(project);
      const plan = installationPlan(root);
      const inspection = doctor(status(root));
      const { project: project_context, ci } = fleetContext(root);
      const git = worktreeReport(root, { remote: args.remote });
      const upgrade = { state: plan.state, changes: plan.changes.length, conflicts: plan.conflicts.length,
        compatible: !["newer-than-cli", "review"].includes(plan.state), workspace_allowed: plan.policy.allowed };
      for (const [file, data] of Object.entries(ci.governance)) {
        if (!data.sha256) continue;
        if (!groups.has(file)) groups.set(file, new Set());
        groups.get(file).add(data.sha256);
      }
      // No project text, arbitrary overlay names, credential values or remote URLs.
      return { project: root, ok: inspection.ok && (!args.remote || git.ok), managed: inspection.managed,
        guard: inspection.guard, upgrade, git, project_context, ci };
    } catch {
      return { project, ok: false, error: "invalid-or-unreadable-project" };
    }
  });
  const count = predicate => results.filter(predicate).length;
  return { version, ok: results.length > 0 && results.every(r => r.ok),
    summary: { projects: results.length, current: count(r => r.managed?.current),
      compatible: count(r => r.upgrade?.compatible), review: count(r => !r.ok),
      governance_variants: Object.fromEntries([...groups].map(([file, hashes]) => [file, hashes.size])) },
    results };
}
