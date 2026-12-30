// Chooses the checks and test files a change affects (ADR 0187 amendment "Affected checks").
// A changed file reaches tests through the reference graph (graph.mjs): imports, path literals, conftests and declared
// reads. Reached Python and Node test files narrow their selectable checks; other checks whose declared paths contain
// the file run whole. A changed code file with no scanned dependent test widens to its subsystem (a changed
// `__init__.py` widens too, because package importers can depend on it indirectly). An unowned file with no scanned
// dependency widens to every check. Shared configuration selects every check. Declared static NO_CHECK_PATHS are
// reported as unowned and select no checks (ADR 0255). Nothing is skipped silently.
import {spawnSync} from "node:child_process";
import path from "node:path";
import {DECLARED_READS, EXPLICIT_DEPENDENCIES, NO_CHECK_PATHS, SHARED_PATHS, SUBSYSTEM_ROOTS} from "./registry.mjs";
import {buildReferenceGraph, chainFrom} from "./graph.mjs";
import {buildTestSuites, narrowCheck} from "./suites.mjs";

const startsWith = (file, pattern) => file.startsWith(pattern);
const CODE_FILE = /\.(?:py|mjs|cjs|js|jsx|ts|tsx|sh|bash|zsh)$/i;

export const isShared = (file) => SHARED_PATHS.some((pattern) => startsWith(file, pattern));

export const isNoCheckPath = (file) =>
  NO_CHECK_PATHS.some((pattern) => (pattern.endsWith("/") ? startsWith(file, pattern) : file === pattern));

export function subsystemOf(file) {
  return (
    Object.keys(SUBSYSTEM_ROOTS).find((name) =>
      SUBSYSTEM_ROOTS[name].some((root) => (root.endsWith("/") ? startsWith(file, root) : file === root)),
    ) ?? null
  );
}

/**
 * The widening reason for an unowned file that reaches no dependent test. It names the owner gap and the exact root that
 * would own the file: the file's own path for a root-level file (a root without a trailing slash matches exactly), else
 * its top-level directory with a trailing slash.
 */
function ownershipGapReason(file) {
  const [top, ...rest] = file.split("/");
  const root = rest.length ? `${top}/` : top;
  return `${file}: ownership gap (no SUBSYSTEM_ROOTS entry covers it), no dependent test reached, widened to every check; add ${JSON.stringify(root)} under its subsystem in scripts/checks/registry.mjs`;
}

const git = (cwd, args) => spawnSync("git", args, {cwd, encoding: "utf8"});
const lines = (text) => text.split("\n").map((line) => line.trim()).filter(Boolean);

/** `origin/main` when the remote branch exists, else the local `main`. */
export function defaultBase(repoRoot) {
  return git(repoRoot, ["rev-parse", "--verify", "-q", "origin/main"]).status === 0 ? "origin/main" : "main";
}

/** Every file this branch changes against `base`: committed, staged, unstaged and untracked (sorted, repository-relative). */
export function changedFiles(repoRoot, base) {
  const mergeBase = git(repoRoot, ["merge-base", "HEAD", base]);
  if (mergeBase.status !== 0) throw new Error(`Cannot find a merge base with ${base}. Pass --base <ref> to name the branch this change starts from.`);
  const tracked = git(repoRoot, ["diff", "--name-only", mergeBase.stdout.trim()]);
  const untracked = git(repoRoot, ["ls-files", "--others", "--exclude-standard"]);
  if (tracked.status !== 0 || untracked.status !== 0) throw new Error("git could not list the changed files.");
  return [...new Set([...lines(tracked.stdout), ...lines(untracked.stdout)])].sort();
}

/** The files the reference graph scans: every tracked file, every untracked file, and any supplied changed path. */
export function repositoryFiles(repoRoot, extra = []) {
  const tracked = git(repoRoot, ["ls-files", "-z"]);
  const untracked = git(repoRoot, ["ls-files", "--others", "--exclude-standard", "-z"]);
  if (tracked.status !== 0 || untracked.status !== 0) throw new Error("git could not list the repository files.");
  const split = (text) => text.split("\0").filter(Boolean);
  return [...new Set([...split(tracked.stdout), ...split(untracked.stdout), ...extra])].sort();
}

/**
 * Selects affected checks and test files for `files` (repository-relative changed paths).
 * @returns {{checks: object[], selected: Map<string, string[]>, details: Map<string, object>, shared: string[],
 *   widened: {file: string, scope: string, reason: string}[], unowned: string[], changed: string[]}}
 */
export function selectAffected(checks, files, {repoRoot, allFiles = null, declaredReads = DECLARED_READS, explicitDependencies = EXPLICIT_DEPENDENCIES} = {}) {
  const changed = [...new Set(files)].sort();
  const repository = allFiles ?? repositoryFiles(repoRoot, changed);
  const graph = buildReferenceGraph({repoRoot, files: repository, declaredReads, explicitDependencies});
  const suites = buildTestSuites({repoRoot, files: repository, checks});
  const checksById = new Map(checks.map((check) => [check.id, check]));
  const entries = new Map();
  const entryFor = (check) => {
    if (!entries.has(check.id)) {
      entries.set(check.id, {check, full: false, tests: null, reasons: new Set(), testReasons: new Map()});
    }
    return entries.get(check.id);
  };
  const chooseFull = (check, reason) => {
    const entry = entryFor(check);
    entry.full = true;
    entry.tests = null;
    entry.reasons.add(reason);
  };
  const chooseTest = (check, testFile, reason) => {
    const entry = entryFor(check);
    if (entry.full) return;
    if (!entry.tests) entry.tests = new Set();
    entry.tests.add(testFile);
    if (!entry.testReasons.has(testFile)) entry.testReasons.set(testFile, reason);
  };

  const shared = [];
  const widened = [];
  const unowned = [];
  for (const file of changed) {
    if (isShared(file)) {
      shared.push(file);
      for (const check of checks) chooseFull(check, `${file} is shared by every check`);
      continue;
    }
    if (isNoCheckPath(file)) {
      unowned.push(file);
      continue;
    }
    const reach = graph.reachFrom(file);
    const specific = graph.specificReachFrom(file);
    const reachedTests = new Set();
    const specificTests = new Set();
    for (const candidate of reach.reached) if (suites.checksByTest.has(candidate)) reachedTests.add(candidate);
    for (const candidate of specific.reached) if (suites.checksByTest.has(candidate)) specificTests.add(candidate);
    if (suites.checksByTest.has(file)) {
      reachedTests.add(file);
      specificTests.add(file);
    }
    for (const testFile of [...reachedTests].sort()) {
      const reason = testFile === file ? `${file} (changed test file)` : chainFrom(reach.via, file, testFile).join(" -> ");
      for (const checkId of suites.checksByTest.get(testFile)) chooseTest(checksById.get(checkId), testFile, reason);
    }
    const subsystem = subsystemOf(file);
    let ownerCheck = false;
    let sameSubsystemOwner = false;
    for (const check of checks) {
      if (check.unitTests) continue;
      if (!(check.paths ?? []).some((pattern) => startsWith(file, pattern))) continue;
      chooseFull(check, `${file} (declared path)`);
      ownerCheck = true;
      if (subsystem && check.subsystem === subsystem) sameSubsystemOwner = true;
    }
    const code = CODE_FILE.test(file);
    const initializer = path.posix.basename(file) === "__init__.py";
    let scope = null;
    if (subsystem) {
      if (initializer && subsystem === "sandboxes") scope = subsystem;
      else if (code && specificTests.size === 0 && !sameSubsystemOwner) scope = subsystem;
      else if (!code && reachedTests.size === 0 && !sameSubsystemOwner) scope = subsystem;
    } else {
      unowned.push(file);
      if (specificTests.size === 0 && !(ownerCheck && reachedTests.size > 0)) scope = "every check";
    }
    if (scope) {
      const targets = scope === "every check" ? checks : checks.filter((check) => check.subsystem === scope);
      const reason = scope === "every check" ? ownershipGapReason(file) : `${file}: no dependent test reached, widened to ${scope} subsystem`;
      for (const check of targets) chooseFull(check, reason);
      widened.push({file, scope, reason});
    }
  }

  const planned = [];
  for (const check of checks) {
    const entry = entries.get(check.id);
    if (!entry) continue;
    const whole = entry.full || !check.unitTests;
    const copy = whole ? {...check, selectedTests: null} : narrowCheck(check, [...entry.tests]);
    if (check.coveredBy) {
      const covering = entries.get(check.coveredBy);
      const coveringCheck = checksById.get(check.coveredBy);
      let confirmed = false;
      if (covering) {
        const coveringFull = covering.full || !coveringCheck?.unitTests;
        const needed = check.coverageTests ?? [];
        confirmed = coveringFull || (needed.length > 0 && needed.every((test) => covering.tests?.has(test)));
      }
      copy.coveredByConfirmed = confirmed;
    }
    planned.push(copy);
  }

  const details = new Map();
  const selected = new Map();
  for (const check of planned) {
    const entry = entries.get(check.id);
    const detail = {
      full: entry.full || !check.unitTests,
      tests: entry.tests ? [...entry.tests].sort() : [],
      testReasons: entry.testReasons,
      reasons: [...entry.reasons],
    };
    details.set(check.id, detail);
    if (detail.full) selected.set(check.id, detail.reasons.length ? detail.reasons : ["selected"]);
    else selected.set(check.id, [
      `selected ${detail.tests.length} test file${detail.tests.length === 1 ? "" : "s"}`,
      ...detail.reasons,
    ]);
  }
  return {checks: planned, selected, details, shared, widened, unowned, changed, testFiles: suites.testFiles};
}
