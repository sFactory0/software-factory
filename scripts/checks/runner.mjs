// Runs declared developer checks and turns each outcome into one status (ADR 0187).
//   passed      every step exited 0 and no test was skipped
//   failed      a step exited non-zero (later steps of that check do not run)
//   incomplete  a declared prerequisite is missing, a preparation could not run, or tests were skipped; the evidence is missing, not passing
//   covered     another selected check already runs these tests in this run, so they are not repeated
// Checks run concurrently, up to `jobs` at a time. Checks that share a `group` never run at once.
import {spawn} from "node:child_process";
import {createWriteStream, existsSync, mkdirSync, writeFileSync} from "node:fs";
import path from "node:path";
import {checksFor, SUBSYSTEMS} from "./registry.mjs";
import {prerequisiteCache, unmetPrerequisites} from "./prerequisites.mjs";

export const EXIT = Object.freeze({passed: 0, failed: 1, incomplete: 2});

/**
 * Makes `directory` a Docker configuration with no credentials (`config.json` holds `{}`), so pulls are anonymous. The
 * directory is created if needed; an existing configuration is left as it is (ADR 0187 decision 5).
 */
export function ensureAnonymousDockerConfig(directory) {
  mkdirSync(directory, {recursive: true});
  const file = path.join(directory, "config.json");
  if (!existsSync(file)) writeFileSync(file, "{}\n");
}

export class UnknownSubsystemError extends Error {}

/** The resource groups a check holds while it runs: `group` may be one name or several (a Docker check that is also a sandbox section). */
export const groupsOf = (check) => [check.group ?? []].flat();

/**
 * Chooses checks by name and tier. A name is a subsystem (all its checks) or a check id (that check). Without names every
 * check of the tier is chosen; runChecks reports the ones another check covers as `covered` instead of running them.
 * @param {{subsystems?: string[], tiers?: string[] | null}} [options]
 */
export function selectChecks(checks, {subsystems = [], tiers = null} = {}) {
  const inTier = tiers ? checks.filter((check) => tiers.includes(check.tier)) : checks;
  if (subsystems.length === 0) return inTier;
  const ids = new Set(checks.map((check) => check.id));
  const unknown = subsystems.filter((name) => !(name in SUBSYSTEMS) && !ids.has(name));
  if (unknown.length) {
    throw new UnknownSubsystemError(`Unknown subsystem or check ${unknown.join(", ")}. Subsystems: ${Object.keys(SUBSYSTEMS).join(", ")}`);
  }
  return subsystems.flatMap((name) => (ids.has(name) ? inTier.filter((check) => check.id === name) : checksFor(inTier, name)));
}

/** The number of tests a run reported as skipped (pytest's summary line), or 0. */
export function skipCount(output) {
  const matches = [...String(output).matchAll(/\b(\d+) skipped\b/g)];
  return matches.length ? Number(matches[matches.length - 1][1]) : 0;
}

/** The first skip reasons pytest printed with `-rs` (`SKIPPED [n] file:line: reason`), for the report. */
export function skipReasons(output, limit = 3) {
  return [...String(output).matchAll(/^SKIPPED \[\d+\] (.+)$/gm)].slice(0, limit).map((match) => match[1].trim());
}

const renderStep = (step) => step.argv.map((part) => (/\s/.test(part) ? JSON.stringify(part) : part)).join(" ");

/** The last non-empty line of a step's output: the message a preparation or check script ends with. */
const lastLine = (output) => String(output ?? "").split("\n").map((line) => line.trim()).filter(Boolean).pop() ?? "";

/**
 * The environment of one step: the inherited variables with the step's own values added. A null value removes the
 * variable, so an operator setting cannot change what a check tests (testing.md, controlled environment).
 */
export function stepEnvironment(inherited, overrides = {}) {
  const result = {...inherited};
  for (const [name, value] of Object.entries(overrides)) {
    if (value === null) delete result[name];
    else result[name] = value;
  }
  return result;
}

/** Default step runner: streams output into the check's log and keeps the tail for skip detection. */
export function runStep({argv, cwd, env, logPath}) {
  return new Promise((resolve) => {
    const log = createWriteStream(logPath, {flags: "a"});
    log.write(`\n$ ${argv.join(" ")}   (in ${cwd})\n`);
    let tail = "";
    const capture = (chunk) => {
      log.write(chunk);
      tail = (tail + chunk).slice(-200_000);
    };
    const child = spawn(argv[0], argv.slice(1), {cwd, env: stepEnvironment(process.env, env), stdio: ["ignore", "pipe", "pipe"]});
    child.stdout.on("data", capture);
    child.stderr.on("data", capture);
    child.on("error", (error) => {
      capture(`${error.message}\n`);
      log.end(() => resolve({status: 127, output: tail}));
    });
    child.on("close", (code) => log.end(() => resolve({status: code ?? 1, output: tail})));
  });
}

/**
 * Runs the preparations, then the steps, of one check that has its prerequisites and a free slot. Times the check from its first step.
 * `ran` is true once a step has started, so a check that never started is not counted as on-demand time.
 */
async function runOne(check, {logPath, exec, log}) {
  const started = Date.now();
  const exclusions = (check.excluded ?? []).map((item) => `excluded ${item.path}: ${item.reason}`);
  // Each check starts its log fresh so the file holds only the run that produced the result.
  mkdirSync(path.dirname(logPath), {recursive: true});
  writeFileSync(logPath, [check.label, ...exclusions].map((line) => `${line}\n`).join(""));
  for (const line of exclusions) log(`  ${line}`);
  for (const step of check.steps) {
    if (step.env?.DOCKER_CONFIG) ensureAnonymousDockerConfig(step.env.DOCKER_CONFIG);
  }
  const base = () => {
    const finished = Date.now();
    return {id: check.id, subsystem: check.subsystem, tier: check.tier, label: check.label, ran: true, logPath, startedAt: started, finishedAt: finished, durationMs: finished - started};
  };
  // A preparation makes evidence the check reads available before any step runs (ADR 0187 decision 3). When it fails,
  // the check cannot give its evidence: it is incomplete, and none of its steps run.
  for (const step of check.prepare ?? []) {
    const result = await exec({argv: step.argv, cwd: step.cwd, env: step.env, logPath});
    if (result.status !== 0) {
      const detail = lastLine(result.output);
      return {...base(), status: "incomplete", reason: `could not prepare: ${renderStep(step)} exited ${result.status}${detail ? `: ${detail}` : ""} (log: ${logPath})`};
    }
  }
  let output = "";
  let failure = null;
  for (const [index, step] of check.steps.entries()) {
    const result = await exec({argv: step.argv, cwd: step.cwd, env: step.env, logPath});
    output += result.output ?? "";
    if (result.status !== 0) {
      failure = `step ${index + 1} of ${check.steps.length} exited ${result.status}: ${renderStep(step)}`;
      break;
    }
  }
  if (failure) return {...base(), status: "failed", reason: failure};
  const skipped = check.reportsSkips ? skipCount(output) : 0;
  if (skipped > 0) {
    const reasons = skipReasons(output).join("; ");
    return {...base(), status: "incomplete", reason: `${skipped} test${skipped === 1 ? "" : "s"} skipped, so the check is missing evidence${reasons ? `: ${reasons}` : ""} (log: ${logPath})`};
  }
  return {...base(), status: "passed", reason: ""};
}

/**
 * @param {object} options
 * @param {ReturnType<typeof import("./registry.mjs").developerChecks>} options.checks
 * @param {"focused" | "complete" | "affected"} options.mode
 * @param {string} options.repoRoot
 * @param {string} options.logDir
 * @param {Record<string, (cwd: string) => {ok: boolean, detail: string}>} [options.probes]
 * @param {typeof runStep} [options.exec]
 * @param {(line: string) => void} [options.log]
 * @param {number} [options.jobs] checks that may run at once (default 1: one at a time)
 */
export async function runChecks({checks, mode, repoRoot, logDir, probes = {}, exec = runStep, log = () => {}, jobs = 1}) {
  mkdirSync(logDir, {recursive: true});
  const prereq = prerequisiteCache(probes);
  const results = new Array(checks.length);
  const pending = checks.map((check, index) => ({check, index}));
  const busyGroups = new Set();
  let running = 0;
  const logPathFor = (check) => path.join(logDir, `${check.id.replace(":", "--")}.log`);
  const settle = (index, result) => {
    results[index] = result;
    log(formatResult(result));
  };
  const unstarted = (check, status, reason) => ({
    id: check.id, subsystem: check.subsystem, tier: check.tier, label: check.label, status, reason, ran: false, durationMs: 0, logPath: logPathFor(check),
  });

  await new Promise((resolve, reject) => {
    const pump = () => {
      let position = 0;
      while (position < pending.length) {
        const {check, index} = pending[position];
        const coveringRuns = mode === "complete" || check.coveredByConfirmed === true;
        if (check.coveredBy && coveringRuns) {
          pending.splice(position, 1);
          settle(index, unstarted(check, "covered", `run by ${check.coveredBy}`));
          continue;
        }
        const missing = unmetPrerequisites(check, prereq, repoRoot);
        if (missing.length) {
          pending.splice(position, 1);
          log(`> ${check.id}  ${check.label}`);
          settle(index, unstarted(check, "incomplete", missing.map((item) => `missing ${item.key}: ${item.description} (${item.detail})`).join("; ")));
          continue;
        }
        const groups = groupsOf(check);
        if (running >= jobs || groups.some((group) => busyGroups.has(group))) {
          position += 1;
          continue;
        }
        pending.splice(position, 1);
        running += 1;
        for (const group of groups) busyGroups.add(group);
        log(`> ${check.id}  ${check.label}`);
        runOne(check, {logPath: logPathFor(check), exec, log}).then((result) => {
          running -= 1;
          for (const group of groups) busyGroups.delete(group);
          settle(index, result);
          pump();
        }, reject);
      }
      if (running === 0 && pending.length === 0) resolve();
    };
    pump();
  });
  return results;
}

export function formatResult(result) {
  const label = {passed: "PASS", failed: "FAIL", incomplete: "INCOMPLETE", covered: "COVERED"}[result.status];
  const seconds = result.durationMs ? `${Math.round(result.durationMs / 1000)}s` : "-";
  return `${label.padEnd(11)} ${result.id.padEnd(32)} ${seconds.padStart(6)}  ${result.reason || result.label}`;
}

/**
 * The time lines for one tier (testing.md, Verify and report). The on-demand tier always names its result: `none (0s)`
 * when no on-demand check ran. Elapsed time is the span from the first start to the last finish, which is shorter than
 * the summed check time when checks ran together.
 * @param {"regular" | "ondemand"} tier
 */
export function tierSummary(results, tier) {
  const rows = results.filter((result) => result.tier === tier);
  const ran = rows.filter((result) => result.ran);
  const notRun = rows.filter((result) => !result.ran && result.status !== "covered");
  const seconds = (ms) => Math.round(ms / 1000);
  const lines = [];
  if (tier === "regular" && rows.length === 0) return lines;
  if (ran.length === 0) {
    lines.push(tier === "ondemand" ? "On-demand tests: none (0s)." : "Regular tests: no check ran (0s).");
  } else {
    const elapsed = Math.max(...ran.map((result) => result.finishedAt)) - Math.min(...ran.map((result) => result.startedAt));
    const summed = ran.reduce((total, result) => total + result.durationMs, 0);
    const budget = tier === "regular" ? " (budget 60s)" : "";
    const name = tier === "ondemand" ? "On-demand tests" : "Regular tests";
    lines.push(`${name}: ${ran.length} ${ran.length === 1 ? "check" : "checks"} ran in ${seconds(elapsed)}s elapsed, ${seconds(summed)}s summed over checks${budget}.`);
    for (const result of ran) lines.push(`  ${result.status.toUpperCase().padEnd(10)} ${result.id.padEnd(32)} ${String(seconds(result.durationMs)).padStart(4)}s`);
  }
  for (const result of notRun) lines.push(`  not run: ${result.id} (${result.reason})`);
  return lines;
}

/** The verdict of a run: failed beats incomplete, which beats passed. Covered checks count as passing. */
export function verdictFor(results) {
  const count = (status) => results.filter((result) => result.status === status).length;
  if (count("failed")) return {verdict: "failed", exitCode: EXIT.failed, counts: summaryCounts(results)};
  if (count("incomplete")) return {verdict: "incomplete", exitCode: EXIT.incomplete, counts: summaryCounts(results)};
  return {verdict: "passed", exitCode: EXIT.passed, counts: summaryCounts(results)};
}

function summaryCounts(results) {
  return Object.fromEntries(["passed", "failed", "incomplete", "covered"].map((status) => [status, results.filter((result) => result.status === status).length]));
}
