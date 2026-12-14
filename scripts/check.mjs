#!/usr/bin/env node
// The developer check entry point (ADR 0187, amended for tiers). Run from the repository root:
//   pnpm check                        complete: every check, each run once
//   pnpm check --regular              the regular tier (about a minute on a prepared sandbox)
//   pnpm check --on-demand            the on-demand checks that the changed files touch (against --base)
//   pnpm check --on-demand <name>...  the named on-demand checks or subsystems
//   pnpm check <name>...              focused: the named subsystems or check ids, both tiers
//   pnpm check --list                 the declared checks, their tier, and what the current change selects (runs nothing)
import os from "node:os";
import {fileURLToPath} from "node:url";
import path from "node:path";
import {developerChecks, PREREQUISITES, SUBSYSTEMS} from "./checks/registry.mjs";
import {defaultProbes, prerequisiteCache, unmetPrerequisites} from "./checks/prerequisites.mjs";
import {changedFiles, defaultBase, selectOnDemand} from "./checks/selection.mjs";
import {formatResult, runChecks, selectChecks, tierSummary, UnknownSubsystemError, verdictFor} from "./checks/runner.mjs";

const repoRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const USAGE_EXIT = 64;
const FAILED_TO_RUN_EXIT = 1;

const usage = `Usage: pnpm check [--regular] [--on-demand] [--jobs N] [--base REF] [<subsystem or check id>...]
       pnpm check --list | --help

  pnpm check                      Complete run: every check, each run once.
  pnpm check --regular            Regular tier: inexpensive logic, contract checks and typechecks.
  pnpm check --on-demand          On-demand checks whose paths the changed files touch (against --base, default origin/main).
  pnpm check --on-demand NAME     The named on-demand checks or subsystems, whether or not the change touched them.
  pnpm check --regular --on-demand  Regular tier plus the on-demand checks the change touches.
  pnpm check SUBSYSTEM|CHECK      Focused: the named subsystems or check ids, both tiers.
  pnpm check --list               The declared checks, their tier and paths, and which the current change selects.
  --jobs N                        Checks that run at once (default: the CPU count, at most 4).

Subsystems: ${Object.keys(SUBSYSTEMS).join(", ")}.
Exit status: 0 passed, 1 failed, 2 incomplete (a prerequisite is missing or tests were skipped), 64 usage.
Logs of each check are written to .cache/checks/.`;

const out = (line = "") => process.stdout.write(`${line}\n`);

/** Reads the flags and names. Returns {error} for a usage problem. */
export function parseArguments(argv) {
  const options = {regular: false, onDemand: false, list: false, jobs: null, base: null};
  const names = [];
  for (let index = 0; index < argv.length; index += 1) {
    const arg = argv[index];
    if (arg === "--regular") options.regular = true;
    else if (arg === "--on-demand") options.onDemand = true;
    else if (arg === "--list") options.list = true;
    else if (arg === "--jobs" || arg === "--base") {
      const value = argv[index + 1];
      if (value === undefined || value.startsWith("-")) return {error: `${arg} needs a value.`};
      if (arg === "--base") options.base = value;
      else {
        const jobs = Number(value);
        if (!Number.isInteger(jobs) || jobs < 1) return {error: `--jobs needs a whole number of at least 1, not ${value}.`};
        options.jobs = jobs;
      }
      index += 1;
    } else if (arg.startsWith("-")) return {error: `Unknown option ${arg}.`};
    else names.push(arg);
  }
  return {options, names};
}

/** The tiers a run includes, or null for every tier (the complete run and focused runs without a tier flag). */
export function tiersFor({regular, onDemand}) {
  if (!regular && !onDemand) return null;
  return [...(regular ? ["regular"] : []), ...(onDemand ? ["ondemand"] : [])];
}

function describeSelection(files, base, selection, checks) {
  const chosen = checks.filter((check) => selection.selected.has(check.id));
  const onDemandCount = checks.filter((check) => check.tier === "ondemand").length;
  const lines = [`On-demand selection: ${chosen.length} of ${onDemandCount} on-demand checks for ${files.length} changed file${files.length === 1 ? "" : "s"} against ${base}.`];
  for (const check of chosen) lines.push(`  ${check.id.padEnd(26)} ${selection.selected.get(check.id)[0]}${selection.selected.get(check.id).length > 1 ? ` (+${selection.selected.get(check.id).length - 1} more)` : ""}`);
  if (selection.shared.length) lines.push(`  shared change (${selection.shared.join(", ")}): every on-demand check is selected. Run pnpm check for the complete check.`);
  if (selection.unowned.length) lines.push(`  not covered by any on-demand check: ${selection.unowned.join(", ")}`);
  return lines;
}

function listChecks(checks, {selection}) {
  const cache = prerequisiteCache(defaultProbes(repoRoot));
  out("Declared checks");
  for (const check of checks) {
    const missing = unmetPrerequisites(check, cache, repoRoot);
    const state = missing.length ? `missing ${missing.map((item) => item.key).join(", ")}` : "prerequisites present";
    const tier = check.tier === "regular" ? "regular  " : "on-demand";
    let note = "";
    if (check.coveredBy) note = `  (complete runs skip it: covered by ${check.coveredBy})`;
    else if (check.tier === "ondemand") note = selection?.selected.has(check.id) ? "  (the current change selects it)" : "  (the current change does not select it)";
    out(`  ${check.id.padEnd(30)} ${tier} ${state}${note}`);
    out(`      ${check.label}`);
    if (check.paths) out(`      paths: ${check.paths.join(", ")}`);
  }
  out("");
  out("Prerequisites");
  for (const [key, description] of Object.entries(PREREQUISITES)) out(`  ${key.padEnd(34)} ${description}`);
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

  // Only `--on-demand` without names uses the change; with names the named checks run whether or not the change touched them.
  const needsChange = options.list || (options.onDemand && names.length === 0);
  let selection = null;
  let files = [];
  if (needsChange) {
    try {
      files = changedFiles(repoRoot, base);
    } catch (error) {
      process.stderr.write(`${error.message}\n`);
      return FAILED_TO_RUN_EXIT;
    }
    selection = selectOnDemand(checks, files);
  }
  if (options.list) {
    listChecks(checks, {selection: {selected: selection.selected}});
    return 0;
  }

  let selected;
  try {
    selected = selectChecks(checks, {subsystems: names, tiers: tiersFor(options)});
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
  if (selection) {
    out(describeSelection(files, base, selection, checks).join("\n"));
    selected = selected.filter((check) => check.tier !== "ondemand" || selection.selected.has(check.id));
  }

  const mode = names.length ? "focused" : "complete";
  const regularCount = selected.filter((check) => check.tier === "regular").length;
  const onDemandCount = selected.length - regularCount;
  const jobs = options.jobs ?? Math.min(4, os.availableParallelism());
  out(`Developer checks (${mode}): ${selected.length} selected, ${regularCount} regular, ${onDemandCount} on-demand, up to ${jobs} at once. Logs: .cache/checks/`);
  const results = await runChecks({
    checks: selected,
    mode,
    repoRoot,
    logDir: path.join(repoRoot, ".cache", "checks"),
    probes: defaultProbes(repoRoot),
    log: out,
    jobs,
  });
  const {verdict, exitCode, counts} = verdictFor(results);
  out("");
  out("Summary");
  for (const result of results) out(formatResult(result));
  out("");
  for (const line of [...tierSummary(results, "regular"), ...tierSummary(results, "ondemand")]) out(line);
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
