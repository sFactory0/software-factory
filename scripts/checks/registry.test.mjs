// Invariants of the declared developer checks (ADR 0187). Runs under `node --test` and under the sandbox pytest run.
import {test} from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import {fileURLToPath} from "node:url";
import {developerChecks, expandPattern, FROZEN_TESTS, PREREQUISITES, SUBSYSTEMS} from "./registry.mjs";

const repoRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..", "..");
const checks = developerChecks(repoRoot);
const byId = new Map(checks.map((check) => [check.id, check]));

test("every check id is unique and names a declared subsystem and prerequisites", () => {
  assert.equal(byId.size, checks.length, "check ids must be unique");
  for (const check of checks) {
    assert.ok(check.subsystem in SUBSYSTEMS, `${check.id} names an undeclared subsystem`);
    for (const key of check.requires) assert.ok(key in PREREQUISITES, `${check.id} requires undeclared prerequisite ${key}`);
    assert.ok(check.steps.length > 0, `${check.id} declares no steps`);
  }
});

test("every subsystem has at least one check", () => {
  for (const subsystem of Object.keys(SUBSYSTEMS)) {
    assert.ok(checks.some((check) => check.subsystem === subsystem), `${subsystem} has no checks`);
  }
});

test("a covered check names an existing check that runs its own tests", () => {
  for (const check of checks.filter((item) => item.coveredBy)) {
    const target = byId.get(check.coveredBy);
    assert.ok(target, `${check.id} is covered by unknown check ${check.coveredBy}`);
    assert.equal(target.coveredBy, undefined, `${check.id} is covered by ${check.coveredBy}, which is itself covered`);
  }
});

test("no complete run executes the same command in the same directory twice", () => {
  const seen = new Map();
  for (const check of checks.filter((item) => !item.coveredBy)) {
    for (const step of check.steps) {
      const key = `${step.cwd}\0${step.argv.join("\0")}`;
      assert.ok(!seen.has(key), `${check.id} repeats the step of ${seen.get(key)}: ${step.argv.join(" ")}`);
      seen.set(key, check.id);
    }
  }
});

test("the Node test files of the dev runner and check runner are declared once and exist", () => {
  const scriptsTests = byId.get("scripts:node-tests");
  const files = scriptsTests.steps[0].argv.slice(2);
  assert.ok(files.length >= 3, "expected the dev runner and check runner test files");
  for (const file of files) assert.ok(fs.existsSync(path.join(repoRoot, file)), `${file} is declared but missing`);
});

test("expandPattern returns sorted matches of a single-star final segment", () => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), "registry-pattern-"));
  try {
    fs.mkdirSync(path.join(root, "pkg"));
    for (const name of ["b.test.mjs", "a.test.mjs", "c.mjs"]) fs.writeFileSync(path.join(root, "pkg", name), "");
    assert.deepEqual(expandPattern(root, "pkg/*.test.mjs"), ["pkg/a.test.mjs", "pkg/b.test.mjs"]);
    assert.deepEqual(expandPattern(root, "missing/*.test.mjs"), []);
    assert.deepEqual(expandPattern(root, "pkg/exact.mjs"), ["pkg/exact.mjs"]);
  } finally {
    fs.rmSync(root, {recursive: true, force: true});
  }
});

test("only App Template steps put the pnpm 12 shim first on PATH, so the sandbox lockfile test keeps the operator's pnpm", () => {
  const shim = path.join(repoRoot, "scripts", "checks", "pnpm12", "pnpm");
  fs.accessSync(shim, fs.constants.X_OK);
  const shimDir = path.dirname(shim);
  const appTemplate = checks.filter((check) => check.subsystem === "app-template");
  assert.ok(appTemplate.length > 0, "the App Template checks must be declared");
  for (const check of appTemplate) {
    for (const step of check.steps) {
      assert.equal(step.env?.PATH?.split(path.delimiter)[0], shimDir, `${check.id} must put the shim first on PATH`);
    }
  }
  for (const check of checks.filter((check) => check.subsystem !== "app-template")) {
    for (const step of check.steps) {
      assert.equal(step.env?.PATH, undefined, `${check.id} must leave PATH to the operator`);
    }
  }
});

test("the sandbox suite leaves each frozen test file out by name, names it in the check output, and keeps the file", () => {
  const sandbox = byId.get("sandboxes:pytest");
  assert.ok(FROZEN_TESTS.length > 0, "the frozen Clean-Room test file must be declared");
  for (const item of FROZEN_TESTS) {
    assert.ok(sandbox.steps[0].argv.includes(`--ignore=${item.path}`), `${item.path} must be ignored by name`);
    assert.ok(sandbox.excluded.some((entry) => entry.path === item.path), `${item.path} must be named in the check output`);
    assert.ok(fs.existsSync(path.join(repoRoot, item.path)), `${item.path} is frozen but missing`);
  }
});

test("the Docker steps pull through the anonymous Docker configuration, and no other step sets one", () => {
  const anonymous = path.join(repoRoot, ".cache", "checks", "docker-anonymous");
  for (const check of checks) {
    const pullsThroughDocker = check.subsystem === "sandboxes" || check.subsystem === "app-template";
    for (const step of check.steps) {
      if (pullsThroughDocker) assert.equal(step.env?.DOCKER_CONFIG, anonymous, `${check.id} must pull anonymously`);
      else assert.equal(step.env?.DOCKER_CONFIG, undefined, `${check.id} must not set a Docker configuration`);
    }
  }
});
