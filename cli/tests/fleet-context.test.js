import assert from "node:assert/strict";
import crypto from "node:crypto";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { test } from "node:test";
import { fleetContext } from "../src/fleet-context.js";

function fixture(t) {
  const temp = fs.mkdtempSync(path.join(os.tmpdir(), "fleet-context-"));
  const root = path.join(temp, "project");
  fs.mkdirSync(root);
  t.after(() => fs.rmSync(temp, { recursive: true, force: true }));
  const write = (file, data) => {
    const target = path.join(root, file);
    fs.mkdirSync(path.dirname(target), { recursive: true });
    fs.writeFileSync(target, data);
  };
  return { root, write, scan: () => fleetContext(root) };
}

test("context checks only local entry and memory links; no document content or paths escape", t => {
  const { write, scan } = fixture(t);
  write("docs/notes/current guide.md", "password: linkedDoc42!\n");
  write("README.md", "Owner text\n");
  write("docs/PROJECT.md", [
    "## 当前上下文", "[记忆](#项目长期记忆)", "[notes](notes/current%20guide.md#summary)",
    "[remote](https://example.invalid/private)", "[readme](../README.md)", "## Archive",
    "[not current](obsolete.md)", "## 项目长期记忆", "### Links", "[missing](private-name.md)",
    "[manual](<notes/current guide.md>)", "\x60[inline](not-a-link)\x60",
    "~~~", "[illustration](missing-example.md)", "~~~",
  ].join("\r\n"));
  const { project } = scan();
  assert.equal(project.current_entry, true);
  assert.equal(project.long_term_memory, true);
  assert.deepEqual(project.links, { checked: 4, broken: 1, unsafe: 0 });
  assert.equal(project.credential_candidates, 0);
  assert.doesNotMatch(JSON.stringify(project), /private-name|linkedDoc|example\.invalid|README|notes\//);
});

test("topic and access indexes check relative links without claiming a current entry or memory", t => {
  const { write, scan } = fixture(t);
  write("docs/deployment/清单 1.md", "password: linkedDoc42!\n");
  write("README.md", "Project\n");
  for (const title of ["Topic and access index", "Runtime and topic index", "主题与访问索引", "专题与访问索引", "专题索引"]) {
    write("docs/PROJECT.md", [
      "# Project", "## " + title, "[清单](./deployment/清单%201.md#服务)", "### 入口",
      "[根目录](../README.md?raw=1)", "[缺失](deployment/private-link.md)",
      "[锚点](#入口)", "[外部](https://example.invalid)", "[外部](//example.invalid)",
      "\x60[inline](example.md)\x60", "~~~md", "[ignored](example.md)", "~~~",
      "  ## Archive", "[旧入口](archived.md)",
    ].join("\n"));
    const { project } = scan();
    assert.deepEqual(project.links, { checked: 3, broken: 1, unsafe: 0 }, title);
    assert.equal(project.current_entry, false);
    assert.equal(project.long_term_memory, false);
    assert.equal(project.credential_candidates, 0);
    assert.doesNotMatch(JSON.stringify(project), /private-link|deployment|linkedDoc|清单|README/);
  }
});

test("link checks preserve balanced parentheses in filenames and ignore escaped examples", t => {
  const { write, scan } = fixture(t);
  write("docs/guide(v2).md", "Guide\n");
  write("docs/PROJECT.md", [
    "## Current context", "[guide](guide(v2).md#check)", "[escaped](guide\\(v2\\).md)",
    "\\[example](fake.md)", "[missing](missing(v2).md)",
  ].join("\n"));
  assert.deepEqual(scan().project.links, { checked: 3, broken: 1, unsafe: 0 });
});

test("literal assignments and credential columns are count-only; skip references and masks", t => {
  const { write, scan } = fixture(t);
  write("docs/PROJECT.md", [
    "## Current working context", "password: \x60fixtureA42!\x60", "token: $API_TOKEN", "api_key: EXAMPLE_VALUE_1",
    "password: redacted", "secret: vault://owner/record", "http://example.invalid/somewhere",
    "| item | 密码 | token |", "| --- | :---: | --- |", "| server | fixtureB93! | ******** |",
    "| worker | Example123456 | \x60safe\x60 |", "", "## Project memory", "- User: user000000",
  ].join("\n"));
  const result = scan();
  assert.equal(result.project.credential_candidates, 2);
  assert.equal(result.project.http_refs, 1);
  assert.equal(result.project.long_term_memory, true);
  assert.doesNotMatch(JSON.stringify(result), /fixtureA|fixtureB|owner|API_TOKEN|example\.invalid|user0000/);
});

test("missing, empty and oversized context remain advisory; absence does not create CI", t => {
  const { write, scan, root } = fixture(t);
  assert.equal(scan().project.state, "missing");
  assert.equal(scan().project.credential_candidates, null);
  assert.equal(scan().ci.layout, "none");
  assert.deepEqual(fs.readdirSync(root), []);
  write("docs/PROJECT.md", "  \r\n");
  assert.equal(scan().project.state, "empty");
  write("docs/PROJECT.md", Buffer.alloc(1024 * 1024 + 1, 65));
  assert.equal(scan().project.state, "oversize");
  assert.equal(scan().project.http_refs, null);
});

test("local paths refuse escapes, malformed encoding and symlinks even in parent directories", t => {
  const { write, scan, root } = fixture(t);
  write("../outside/topic.md", "password: external42!\n");
  write("docs/PROJECT.md", [
    "## 当前开发入口", "[relative](../../outside/topic.md)", "[encoded](%2e%2e/%2e%2e/outside/topic.md)",
    "## Topic and access index", "[broken encoding](%ZZ)", "[directory link](alias/topic.md)", "[file link](file.md)",
    "[escape](../../outside/topic.md)", "[git](../.git/config)", "[windows](..\\outside\\topic.md)",
  ].join("\n"));
  fs.symlinkSync("../../outside", path.join(root, "docs/alias"), "dir");
  fs.symlinkSync("../../outside/topic.md", path.join(root, "docs/file.md"));
  fs.symlinkSync("../outside/topic.md", path.join(root, "Jenkinsfile"));
  const result = scan();
  assert.deepEqual(result.project.links, { checked: 8, broken: 0, unsafe: 8 });
  assert.deepEqual(result.ci.pipelines.Jenkinsfile, { state: "unsafe" });
  fs.renameSync(path.join(root, "docs"), path.join(root, "archived"));
  fs.symlinkSync("archived", path.join(root, "docs"), "dir");
  assert.equal(scan().project.state, "unsafe");
});

test("pipeline layouts are descriptive; governance comparisons use raw bytes and validate JSON", t => {
  const { write, scan, root } = fixture(t);
  const script = "throw new Error('never run'); // http://example.invalid/raw\r\n";
  write("config/jenkins/image_lifecycle.py", script);
  write("config/jenkins/image-policy.json", "{ invalid");
  write("ci/unknown-private-file.json", "ignored");
  write("Jenkinsfile.test", script);
  assert.equal(scan().ci.layout, "partial");
  write("Jenkinsfile.prod", script);
  const { ci } = scan();
  assert.equal(ci.layout, "split");
  const source = ci.governance["config/jenkins/image_lifecycle.py"];
  assert.equal(source.sha256, crypto.createHash("sha256").update(script).digest("hex"));
  assert.equal(source.http_refs, 1);
  assert.equal(ci.governance["config/jenkins/image-policy.json"].valid_json, false);
  write("config/jenkins/image-policy.json", "{}");
  assert.equal(scan().ci.governance["config/jenkins/image-policy.json"].valid_json, true);
  assert.doesNotMatch(JSON.stringify(ci), /example\.invalid|never run|unknown-private-file/);
  write("Jenkinsfile", script);
  assert.equal(scan().ci.layout, "mixed");
  fs.unlinkSync(path.join(root, "Jenkinsfile.prod"));
  fs.unlinkSync(path.join(root, "Jenkinsfile.test"));
  assert.equal(scan().ci.layout, "single");
});
