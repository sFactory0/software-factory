#!/usr/bin/env node
// The developer check entry point (ADR 0187, amended for affected selection). Run from the repository root:
//   pnpm check                        affected: the checks and test files the changed files reach
//   pnpm check --all                  complete: every check, each run once
//   pnpm check --regular              affected regular-tier checks only
//   pnpm check --on-demand            affected on-demand checks only
//   pnpm check --on-demand <name>...  the named on-demand checks or subsystems, in full
//   pnpm check <name>...              focused: the named subsystems or check ids, both tiers, in full
//   pnpm check --list                 the declared checks, their tier, and what the current change selects (runs nothing)
// Every run except --list and --help first takes the sandbox's check lock, so one full run executes at a time (ADR 0187).
import os from "node:os";
import {fileURLToPath} from "node:url";
import path from "node:path";
import {DECLARED_READS, EXPLICIT_DEPENDENCIES, developerChecks, PREREQUISITES, SUBSYSTEMS} from "./checks/registry.mjs";
import {defaultProbes, prerequisiteCache, unmetPrerequisites} from "./checks/prerequisites.mjs";
import {changedFiles, defaultBase, selectAffected} from "./checks/selection.mjs";
import {removeBytecodeCaches} from "./checks/generated.mjs";
import {acquireCheckLock, checkLockPath, CheckLockCancelled} from "./checks/lock.mjs";
import {EXIT, formatResult, runChecks, selectChecks, tierSummary, UnknownSubsystemError, verdictFor} from "./checks/runner.mjs";

const repoRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const USAGE_EXIT = 64;
const FAILED_TO_RUN_EXIT = 1;

const usage = `Usage: pnpm check [--all] [--regular] [--on-demand] [--jobs N] [--step-timeout SECONDS] [--prepare-timeout SECONDS] [--base REF] [<subsystem or check id>...]
       pnpm check --list | --help

  pnpm check                      Affected run: checks and test files the branch's changes reach (against --base, default origin/main).
  pnpm check --all                Complete run: every check, each run once.
  pnpm check --regular            Affected regular-tier checks only.
  pnpm check --on-demand          Affected on-demand checks only.
  pnpm check --on-demand NAME     The named on-demand checks or subsystems, whether or not the change touched them.
  pnpm check --regular --on-demand  Affected regular and on-demand checks (the same as pnpm check).
  pnpm check SUBSYSTEM|CHECK      Focused: the named subsystems or check ids, both tiers, in full.
  pnpm check --list               The declared checks, their tier and paths, and which the current change selects.
  --jobs N                        Checks that run at once (default: the CPU count, at most 4).
  --step-timeout SECONDS          Timeout for each step before its process group is terminated (default: 300).
  --prepare-timeout SECONDS       Timeout for each preparation before its process group is terminated (default: 120).
  --base REF                      Branch base for affected selection (default: origin/main).

Subsystems: ${Object.keys(SUBSYSTEMS).join(", ")}.
Exit status: 0 passed, 1 failed, 2 incomplete (a prerequisite is missing or tests were skipped), 64 usage.
Logs of each check are written to .cache/checks/.`;

const out = (line = "") => process.stdout.write(`${line}\n`);

/** Reads the flags and names. Returns {error} for a usage problem. */
export function parseArguments(argv) {
  const options = {all: false, regular: false, onDemand: false, list: false, jobs: null, base: null, stepTimeout: null, prepareTimeout: null};
  const names = [];
  for (let index = 0; index < argv.length; index += 1) {
    const arg = argv[index];
    if (arg === "--all") options.all = true;
    else if (arg === "--regular") options.regular = true;
    else if (arg === "--on-demand") options.onDemand = true;
    else if (arg === "--list") options.list = true;
    else if (arg === "--jobs" || arg === "--base" || arg === "--step-timeout" || arg === "--prepare-timeout") {
      const value = argv[index + 1];
      if (value === undefined || value.startsWith("-")) return {error: `${arg} needs a value.`};
      if (arg === "--base") options.base = value;
      else if (arg === "--jobs") {
        const jobs = Number(value);
        if (!Number.isInteger(jobs) || jobs < 1) return {error: `--jobs needs a whole number of at least 1, not ${value}.`};
        options.jobs = jobs;
      } else {
        const seconds = Number(value);
        if (!Number.isInteger(seconds) || seconds < 1) return {error: `${arg} needs a whole number of seconds of at least 1, not ${value}.`};
        if (arg === "--step-timeout") options.stepTimeout = seconds;
        else options.prepareTimeout = seconds;
      }
      index += 1;
    } else if (arg.startsWith("-")) return {error: `Unknown option ${arg}.`};
    else names.push(arg);
  }
  return {options, names};
}

/** The tiers a run includes, or null for every tier. */
export function tiersFor({regular, onDemand}) {
  if (!regular && !onDemand) return null;
  return [...(regular ? ["regular"] : []), ...(onDemand ? ["ondemand"] : [])];
}

/** The selection explanation printed at the start of an affected run. */
export function describeAffectedSelection(files, base, plan, selected, checks) {
  if (files.length === 0) return [`Affected selection: no changed files against ${base}; no checks selected.`];
  const lines = [`Affected selection: ${selected.length} of ${checks.length} checks for ${files.length} changed file${files.length === 1 ? "" : "s"} against ${base}.`];
  for (const check of selected) {
    const detail = plan.details.get(check.id);
    if (!detail) continue;
    if (detail.full) {
      lines.push(`  ${check.id.padEnd(30)} run whole: ${detail.reasons.join("; ")}`);
    } else {
      lines.push(`  ${check.id.padEnd(30)} selected ${detail.tests.length} test file${detail.tests.length === 1 ? "" : "s"}:`);
      for (const reason of detail.testReasons.values()) lines.push(`      ${reason}`);
    }
  }
  if (plan.shared.length) lines.push(`  shared change (${plan.shared.join(", ")}): every check runs in full.`);
  if (plan.widened.length) {
    lines.push("  widened selection:");
    for (const item of plan.widened) lines.push(`      ${item.reason}`);
  }
  if (plan.unowned.length) lines.push(`  not owned by any subsystem: ${plan.unowned.join(", ")}`);
  return lines;
}

export function listChecks(checks, {plan, probes = defaultProbes(repoRoot), root = repoRoot, write = out} = {}) {
  const cache = prerequisiteCache(probes);
  write("Declared checks");
  for (const check of checks) {
    const missing = unmetPrerequisites(check, cache, root);
    const state = missing.length
      ? missing.map((item) => `missing ${item.key}: ${item.description}`).join("; ")
      : "prerequisites present";
    const tier = check.tier === "regular" ? "regular  " : "on-demand";
    let note = "";
    if (check.coveredBy) note = `  (complete runs skip it: covered by ${check.coveredBy})`;
    if (plan) {
      const detail = plan.details.get(check.id);
      const selection = detail ? (detail.full ? "  (the current change selects it in full)" : `  (the current change selects ${detail.tests.length} test file${detail.tests.length === 1 ? "" : "s"})`) : "  (the current change does not select it)";
      note += selection;
    }
    write(`  ${check.id.padEnd(30)} ${tier} ${state}${note}`);
    write(`      ${check.label}`);
    if (check.unitTests) {
      const suite = check.unitTests.kind === "node" ? "node --test files" : check.unitTests.marker ? `pytest @${check.unitTests.marker}` : "pytest regular";
      write(`      unit tests: ${suite}`);
    }
    if (check.paths) write(`      paths: ${check.paths.join(", ")}`);
  }
  write("");
  write("Prerequisites");
  for (const [key, description] of Object.entries(PREREQUISITES)) write(`  ${key.padEnd(34)} ${description}`);
}

/**
 * Takes the sandbox's check lock before any check starts. A SIGINT or SIGTERM while the run waits cancels the wait: no check runs
 * and the run fails with that reason, as a cancelled run does (ADR 0187). Resolves with the held lock.
 */
function takeCheckLock() {
  const controller = new AbortController();
  const onSigint = () => controller.abort("SIGINT");
  const onSigterm = () => controller.abort("SIGTERM");
  process.on("SIGINT", onSigint);
  process.on("SIGTERM", onSigterm);
  return acquireCheckLock({lockPath: checkLockPath(), log: out, signal: controller.signal}).finally(() => {
    process.off("SIGINT", onSigint);
    process.off("SIGTERM", onSigterm);
  });
}

async function main(argv) {
  if (argv.includes("--help") || argv.includes("-h")) {
    out(usage);
    return 0;
  }
  const parsed = parseArguments(argv);
  if (parsed.error) {
    process.stderr.write(`${parsed.error}\n\n${usage}\n`);
    return USAGE_EXIT;
  }
  const {options, names} = parsed;
  const checks = developerChecks(repoRoot);
  const base = options.base ?? defaultBase(repoRoot);

  // Named checks run in full; --all runs every check in full; otherwise selection uses the change.
  const needsChange = options.list || (names.length === 0 && !options.all);
  let plan = null;
  let files = [];
  if (needsChange) {
    try {
      files = changedFiles(repoRoot, base);
    } catch (error) {
      process.stderr.write(`${error.message}\n`);
      return FAILED_TO_RUN_EXIT;
    }
    plan = selectAffected(checks, files, {repoRoot, declaredReads: DECLARED_READS, explicitDependencies: EXPLICIT_DEPENDENCIES});
  }
  if (options.list) {
    listChecks(checks, {plan});
    return 0;
  }

  let selected;
  let mode;
  try {
    if (names.length) {
      selected = selectChecks(checks, {subsystems: names, tiers: tiersFor(options)});
      mode = "focused";
    } else if (options.all) {
      selected = selectChecks(checks, {subsystems: [], tiers: tiersFor(options)});
      mode = "complete";
    } else {
      const tiers = tiersFor(options);
      selected = plan.checks.filter((check) => !tiers || tiers.includes(check.tier));
      mode = "affected";
      const selectedIds = new Set(selected.map((check) => check.id));
      selected = selected.map((check) => (check.coveredBy && !selectedIds.has(check.coveredBy) ? {...check, coveredByConfirmed: false} : check));
      out(describeAffectedSelection(files, base, plan, selected, checks).join("\n"));
    }
  } catch (error) {
    if (error instanceof UnknownSubsystemError) {
      process.stderr.write(`${error.message}\n`);
      return USAGE_EXIT;
    }
    throw error;
  }
  if (names.length && selected.length === 0) {
    process.stderr.write(`No check matches ${names.join(", ")} in the requested tier.\n`);
    return USAGE_EXIT;
  }

  const regularCount = selected.filter((check) => check.tier === "regular").length;
  const onDemandCount = selected.length - regularCount;
  const jobs = options.jobs ?? Math.min(4, os.availableParallelism());
  out(`Developer checks (${mode}): ${selected.length} selected, ${regularCount} regular, ${onDemandCount} on-demand, up to ${jobs} at once. Logs: .cache/checks/`);
  let lock;
  try {
    lock = await takeCheckLock();
  } catch (error) {
    const cancelled = error instanceof CheckLockCancelled;
    out(`Verdict: ${cancelled ? "failed" : "incomplete"} (${error.message}); no check ran.`);
    return cancelled ? EXIT.failed : EXIT.incomplete;
  }
  // The load is sampled once the lock is held, so it describes the machine as the checks start.
  const load = {oneMinute: os.loadavg()[0], cpus: os.availableParallelism()};
  let results;
  try {
    const removed = removeBytecodeCaches(repoRoot);
    if (removed.length) out(`Removed ${removed.length} stale __pycache__ ${removed.length === 1 ? "directory" : "directories"} from the source tree.`);
    results = await runChecks({
      checks: selected,
      mode,
      repoRoot,
      logDir: path.join(repoRoot, ".cache", "checks"),
      probes: defaultProbes(repoRoot),
      log: out,
      jobs,
      stepTimeoutMs: options.stepTimeout === null ? undefined : options.stepTimeout * 1000,
      prepareTimeoutMs: options.prepareTimeout === null ? undefined : options.prepareTimeout * 1000,
    });
  } finally {
    await lock.release();
  }
  const {verdict, exitCode, counts} = verdictFor(results);
  out("");
  out("Summary");
  for (const result of results) out(formatResult(result));
  out("");
  for (const line of [...tierSummary(results, "regular", load), ...tierSummary(results, "ondemand")]) out(line);
  out("");
  out(`Verdict: ${verdict} (${counts.passed} passed, ${counts.failed} failed, ${counts.incomplete} incomplete, ${counts.covered} covered)`);
  return exitCode;
}

// Run only when executed directly, so tests can import the argument parser.
if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  main(process.argv.slice(2)).then(
    (code) => {
      process.exitCode = code;
    },
    (error) => {
      process.stderr.write(`Developer checks could not run: ${error.stack || error.message}\n`);
      process.exitCode = 1;
    },
  );
}
