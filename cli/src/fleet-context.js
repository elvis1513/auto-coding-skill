import crypto from "node:crypto";
import fs from "node:fs";
import path from "node:path";

// Inspect only regular files under the selected checkout. A link check stops at
// metadata; it never reads a linked document or resolves an external target.
function inspect(root, relative, contents = false) {
  let fd;
  try {
    let file = root;
    let stat = fs.lstatSync(file);
    for (const part of relative.split("/")) {
      if (!stat.isDirectory() || part === ".." || part === ".git") return { state: "unsafe" };
      file = path.join(file, part);
      stat = fs.lstatSync(file);
    }
    if (!contents && (stat.isFile() || stat.isDirectory())) return { state: "present" };
    if (!stat.isFile()) return { state: "unsafe" };
    fd = fs.openSync(file, fs.constants.O_RDONLY | fs.constants.O_NOFOLLOW | fs.constants.O_NONBLOCK);
    const actual = fs.fstatSync(fd);
    if (!actual.isFile() || actual.dev !== stat.dev || actual.ino !== stat.ino) return { state: "unsafe" };
    if (actual.size > 1024 * 1024) return { state: "oversize" };
    const bytes = fs.readFileSync(fd);
    return { state: bytes.toString().trim() ? "present" : "empty", bytes };
  } catch (error) {
    return { state: error.code === "ENOENT" ? "missing" : "unreadable" };
  } finally {
    if (fd !== undefined) fs.closeSync(fd);
  }
}

const key = /^(?:password|passwd|(?:access[_ -]?)?token|api[_ -]?key|secret|密码|口令|密钥|令牌)$/i;
const clean = value => value.trim().replace(/^[\x60*'"]+|[\x60*'"]+$/g, "");
function literal(value) {
  const v = clean(value);
  return /^[a-z0-9_!@#%+=$&*.-]{8,}$/i.test(v) && /[a-z]/i.test(v) && /\d/.test(v)
    && !/^(?:[$]|example|placeholder|sample|dummy|redacted|change[-_]?me|your[-_])/i.test(v)
    && !/^[A-Z_][A-Z0-9_]+$/.test(v);
}

// A triage hint, not a secret scanner. Never return rows, values or fingerprints
// of the project document. Match explicit assignments and named table columns.
function candidateCount(lines) {
  let count = 0;
  let columns = [];
  for (const [index, line] of lines.entries()) {
    if (line.includes("|")) {
      const cells = line.trim().replace(/^\||\|$/g, "").split("|");
      if (/^\s*\|?\s*:?-{3,}:?\s*\|/.test(lines[index + 1] ?? "")) {
        columns = cells.flatMap((cell, i) => key.test(clean(cell)) ? [i] : []);
      } else {
        for (const i of columns) if (literal(cells[i] ?? "")) count++;
      }
    } else {
      columns = [];
      const pair = line.match(/^\s*(?:[-*]\s+)?([^:=：]{1,30})[:=：]\s*(\S+)/);
      if (pair && key.test(clean(pair[1])) && literal(pair[2])) count++;
    }
  }
  return count;
}

function checkLink(root, href) {
  if (/^(?:[a-z][\w+.-]*:|\/\/|#)/i.test(href)) return null;
  let file;
  try { file = decodeURIComponent(href.split(/[?#]/, 1)[0]); }
  catch { return "unsafe"; }
  if (!file) return null;
  if (path.win32.isAbsolute(file) || /[\\:\x00-\x1f]/.test(file)) return "unsafe";
  const relative = path.posix.join("docs", file);
  return inspect(root, relative).state;
}

// PROJECT.md used "Runtime and topic index" before "Topic and access index".
const indexHeading = /^(?:topic (?:and|&) access index|runtime and topic index|(?:主题|专题)(?:文档)?(?:[与及和](?:访问|接入))?索引|访问索引)$/i;
// Inline destinations may be angle-quoted or contain one level of balanced
// parentheses. Do not truncate a filename at the first closing parenthesis.
const inlineLink = /(?<!\\)\[[^[\]\n]*\]\(\s*(?:<([^<>]+)>|((?:[^\s()\\]|\\\S|\([^\s()]*\))+))(?:\s+"[^"]*")?\s*\)/g;
const httpCount = text => (text.match(/\bhttp:\/\//gi) ?? []).length;
function projectContext(root) {
  const { state, bytes } = inspect(root, "docs/PROJECT.md", true);
  const links = { checked: 0, broken: 0, unsafe: 0 };
  const text = bytes?.toString() ?? "";
  const lines = text.split(/\r?\n/);
  let current = false, memory = false, active = false, fence;
  for (const line of lines) {
    const marker = line.match(/^ {0,3}(\x60{3,}|~{3,})/)?.[1];
    if (marker && !fence) { fence = marker; continue; }
    if (fence) { if (marker?.startsWith(fence)) fence = null; continue; }
    const heading = line.match(/^ {0,3}#{1,2}(?:\s+(.*)|$)/);
    if (heading) {
      const title = (heading[1] ?? "").trim().replace(/\s#+$/, "").trimEnd();
      const entry = /^(?:当前开发入口|当前上下文|current working context|current context)$/i.test(title);
      const remembered = /^(?:项目长期记忆|project (?:long[- ]term )?memory)$/i.test(title);
      current ||= entry;
      memory ||= remembered;
      active = entry || remembered || indexHeading.test(title);
    }
    if (!active) continue;
    const prose = line.replace(/\x60[^\x60]*\x60/g, "");
    for (const match of prose.matchAll(inlineLink)) {
      const status = checkLink(root, (match[1] ?? match[2]).replace(/\\([()])/g, "$1"));
      if (!status) continue;
      links.checked++;
      if (status === "missing") links.broken++;
      else if (status !== "present") links.unsafe++;
    }
  }
  return { state, current_entry: current, long_term_memory: memory, links,
    credential_candidates: bytes ? candidateCount(lines) : null, http_refs: bytes ? httpCount(text) : null };
}

function asset(root, file) {
  const { state, bytes } = inspect(root, file, true);
  if (!bytes) return { state };
  const text = bytes.toString();
  const result = { state, sha256: crypto.createHash("sha256").update(bytes).digest("hex"), http_refs: httpCount(text) };
  if (file.endsWith(".json")) {
    try { JSON.parse(text); result.valid_json = true; }
    catch { result.valid_json = false; }
  }
  return result;
}

// Optional comparison points, never required files or a project layout policy.
// Do not enumerate untrusted filenames or run repository-supplied scripts.
const governanceNames = ["image-lifecycle.lock.json", "image-policy.json", "runtime-image-policy.json",
  "image_lifecycle.py", "image-lifecycle.groovy", "image-runtime.sh", "image-connection.groovy",
  "dependency-governance.py", "cleanup_owned.py"];

export function fleetContext(root) {
  const pipelines = {};
  for (const file of ["Jenkinsfile", "Jenkinsfile.test", "Jenkinsfile.prod"]) {
    const detail = asset(root, file);
    if (detail.state !== "missing") pipelines[file] = detail;
  }
  const split = Number(Boolean(pipelines["Jenkinsfile.test"])) + Number(Boolean(pipelines["Jenkinsfile.prod"]));
  const layout = pipelines.Jenkinsfile ? (split ? "mixed" : "single") : ["none", "partial", "split"][split];
  const governance = {};
  for (const dir of ["config/jenkins", "config/ci", "ci"]) {
    for (const name of governanceNames) {
      const file = dir + "/" + name;
      const detail = asset(root, file);
      if (detail.state !== "missing") governance[file] = detail;
    }
  }
  return { project: projectContext(root), ci: { layout, pipelines, governance } };
}
