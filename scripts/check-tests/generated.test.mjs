// The stale bytecode cache sweep that runs before a full developer check (ADR 0187 amendment 2026-12-28). Each test works in a
// temporary checkout, so the repository's own caches are never touched.
import {test} from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import {removeBytecodeCaches} from "../checks/generated.mjs";

function checkout(t) {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), "bytecode-caches-"));
  t.after(() => fs.rmSync(root, {recursive: true, force: true}));
  return root;
}

function writeFile(root, relative, text = "") {
  const target = path.join(root, relative);
  fs.mkdirSync(path.dirname(target), {recursive: true});
  fs.writeFileSync(target, text);
}

test("the sweep removes stale __pycache__ directories, including one left under a retired path, and keeps every source file", (t) => {
  const root = checkout(t);
  writeFile(root, "sandboxes/sandbox/live.py", "VALUE = 1\n");
  writeFile(root, "sandboxes/sandbox/__pycache__/live.cpython-312.pyc");
  writeFile(root, "sandboxes/sandbox/projects/__pycache__/retired.cpython-312.pyc");
  writeFile(root, "scripts/checks/__pycache__/check.cpython-312.pyc");
  const removed = removeBytecodeCaches(root);
  assert.deepEqual(removed, ["sandboxes/sandbox/__pycache__", "sandboxes/sandbox/projects/__pycache__", "scripts/checks/__pycache__"]);
  assert.equal(fs.readFileSync(path.join(root, "sandboxes/sandbox/live.py"), "utf8"), "VALUE = 1\n");
  assert.equal(fs.existsSync(path.join(root, "sandboxes/sandbox/projects")), false, "a directory that held only cache output is removed with it");
  assert.equal(fs.existsSync(path.join(root, "sandboxes/sandbox/__pycache__")), false);
});

test("the sweep never enters dependency, virtual-environment, Git or cache directories", (t) => {
  const root = checkout(t);
  const kept = [
    ".venv/lib/python3.12/site-packages/pkg/__pycache__/dep.cpython-312.pyc",
    "node_modules/pkg/__pycache__/dep.cpython-312.pyc",
    ".cache/checks/pycache/usr/lib/python3.12/x.cpython-312.pyc",
  ];
  for (const relative of kept) writeFile(root, relative);
  assert.deepEqual(removeBytecodeCaches(root), []);
  for (const relative of kept) assert.equal(fs.existsSync(path.join(root, relative)), true, `${relative} must be kept`);
});

test("the sweep keeps the checkout root and any directory that held no cache output, even when the root holds only caches", (t) => {
  const root = checkout(t);
  writeFile(root, "__pycache__/root.cpython-312.pyc");
  fs.mkdirSync(path.join(root, "placeholder"));
  assert.deepEqual(removeBytecodeCaches(root), ["__pycache__"]);
  assert.equal(fs.existsSync(root), true);
  assert.equal(fs.existsSync(path.join(root, "placeholder")), true, "a directory the sweep did not empty is left alone");
});
