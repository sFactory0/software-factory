// Test-file inventory and narrowing for affected selection (ADR 0187 amendment "Affected checks").
// Python test files belong to the regular pytest check unless every test is marked with an on-demand marker, and to
// each section whose marker appears in the file. Node test files belong to scripts:node-tests. A selectable check can be
// narrowed to the test files a change reaches; checks without unitTests run whole.
import fs from "node:fs";
import path from "node:path";
import {FROZEN_TESTS, ONDEMAND_MARKERS} from "./registry.mjs";

const PYTHON_TEST = /^sandboxes\/tests\/.*\.py$/;
const PYTHON_TEST_NAME = /(?:^|\/)(?:test_[^/]*|[^/]*_test)\.py$/;
const NODE_TEST = /^scripts\/[^/]+\/[^/]*\.test\.mjs$/;
const MARKER_PATTERN = `pytest\\.mark\\.(${ONDEMAND_MARKERS.join("|")})\\b`;
const markersIn = (text) => [...text.matchAll(new RegExp(MARKER_PATTERN, "g"))].map((match) => match[1]);
const hasMarker = (text) => new RegExp(MARKER_PATTERN).test(text);

export const isPythonTestFile = (file) => PYTHON_TEST.test(file) && PYTHON_TEST_NAME.test(file);
export const isNodeTestFile = (file) => NODE_TEST.test(file);
export const isTestFile = (file) => isPythonTestFile(file) || isNodeTestFile(file);

/**
 * Static marker analysis of one Python test file. `moduleMarkers` are applied through `pytestmark = ...`; `present`
 * holds every on-demand marker used anywhere; `allMarked` says every detected test definition carries one.
 */
export function pythonTestMarkers(text) {
  const moduleMarkers = new Set();
  const present = new Set();
  const lines = text.split(/\r?\n/);
  for (const line of lines) {
    for (const marker of markersIn(line)) present.add(marker);
    if (/^\s*pytestmark\s*=/.test(line)) for (const marker of markersIn(line)) moduleMarkers.add(marker);
  }
  let testDefs = 0;
  let markedDefs = 0;
  let pendingMark = false;
  let decoratorDepth = 0;
  const classes = [];
  for (const raw of lines) {
    const trimmed = raw.trim();
    if (!trimmed || trimmed.startsWith("#")) continue;
    const indent = raw.length - raw.trimStart().length;
    if (decoratorDepth > 0) {
      decoratorDepth += (trimmed.match(/\(/g) ?? []).length - (trimmed.match(/\)/g) ?? []).length;
      if (decoratorDepth < 0) decoratorDepth = 0;
      continue;
    }
    if (trimmed.startsWith("@")) {
      if (hasMarker(trimmed)) pendingMark = true;
      decoratorDepth = (trimmed.match(/\(/g) ?? []).length - (trimmed.match(/\)/g) ?? []).length;
      if (decoratorDepth < 0) decoratorDepth = 0;
      continue;
    }
    if (/^class\s/.test(trimmed)) {
      while (classes.length && indent <= classes[classes.length - 1].indent) classes.pop();
      classes.push({indent, marked: pendingMark});
      pendingMark = false;
      continue;
    }
    if (/(?:^|\s)(?:async\s+)?def\s+test_[\w]*\s*\(/.test(trimmed)) {
      while (classes.length && indent <= classes[classes.length - 1].indent) classes.pop();
      const marked = pendingMark || Boolean(classes[classes.length - 1]?.marked);
      testDefs += 1;
      if (marked) markedDefs += 1;
      pendingMark = false;
      continue;
    }
    while (classes.length && indent <= classes[classes.length - 1].indent) classes.pop();
    pendingMark = false;
  }
  return {
    moduleMarkers,
    present,
    testDefs,
    markedTestDefs: markedDefs,
    allMarked: moduleMarkers.size > 0 || (testDefs > 0 && markedDefs === testDefs),
  };
}

/**
 * Which existing test files belong to each selectable check, and which checks own each test file.
 * @returns {{allowedByCheck: Map<string, Set<string>>, checksByTest: Map<string, string[]>, testFiles: Set<string>}}
 */
export function buildTestSuites({repoRoot, files, checks}) {
  const allowedByCheck = new Map();
  const checksByTest = new Map();
  const testFiles = new Set();
  const frozen = new Set(FROZEN_TESTS.map((item) => item.path));
  const add = (checkId, file) => {
    if (!allowedByCheck.has(checkId)) allowedByCheck.set(checkId, new Set());
    allowedByCheck.get(checkId).add(file);
    if (!checksByTest.has(file)) checksByTest.set(file, []);
    if (!checksByTest.get(file).includes(checkId)) checksByTest.get(file).push(checkId);
    testFiles.add(file);
  };
  for (const check of checks) {
    if (!check.unitTests) continue;
    if (check.unitTests.kind === "node") {
      const argv = check.steps[0]?.argv ?? [];
      const at = argv.indexOf("--test");
      for (const file of argv.slice(at + 1)) if (isNodeTestFile(file) && fs.existsSync(path.join(repoRoot, file))) add(check.id, file);
    }
  }
  for (const file of files) {
    if (!isPythonTestFile(file) || frozen.has(file)) continue;
    const absolute = path.join(repoRoot, file);
    if (!fs.existsSync(absolute)) continue;
    const info = pythonTestMarkers(fs.readFileSync(absolute, "utf8"));
    const regular = !info.moduleMarkers.size && !info.allMarked;
    for (const check of checks) {
      if (check.unitTests?.kind !== "pytest") continue;
      const marker = check.unitTests.marker;
      if (marker === null) {
        if (regular) add(check.id, file);
      } else if (info.present.has(marker)) {
        add(check.id, file);
      }
    }
  }
  return {allowedByCheck, checksByTest, testFiles};
}

/** A copy of `check` whose selectable suite is narrowed to `testFiles` (sorted repository-relative paths). */
export function narrowCheck(check, testFiles) {
  const files = [...new Set(testFiles)].sort();
  if (check.unitTests?.kind === "pytest") {
    return {
      ...check,
      selectedTests: files,
      steps: check.steps.map((step, index) => (index === 0 ? {...step, argv: [...step.argv, ...files]} : step)),
    };
  }
  if (check.unitTests?.kind === "node") {
    return {
      ...check,
      selectedTests: files,
      steps: check.steps.map((step, index) => {
        if (index !== 0) return step;
        const at = step.argv.indexOf("--test");
        if (at < 0) return step;
        return {...step, argv: [...step.argv.slice(0, at + 1), ...files]};
      }),
    };
  }
  return {...check};
}
