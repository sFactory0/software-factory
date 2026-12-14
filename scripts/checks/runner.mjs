// Runs declared developer checks in focused or complete mode and turns each outcome into one status (ADR 0187).
//   passed      every step exited 0 and no test was skipped
//   failed      a step exited non-zero (later steps of that check do not run)
//   incomplete  a declared prerequisite is missing, or tests were skipped; the evidence is missing, not passing
//   covered     complete mode only: another check already runs these tests, so they are not repeated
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

/**
 * Chooses the checks to run. Without names the complete set is every declared check; runChecks reports the ones another
 * check covers as `covered` instead of running them. Named subsystems select focused checks, which always run.
 */
export function selectChecks(checks, {subsystems = []} = {}) {
  if (subsystems.length === 0) return checks;
  const unknown = subsystems.filter((name) => !(name in SUBSYSTEMS));
  if (unknown.length) throw new UnknownSubsystemError(`Unknown subsystem ${unknown.join(", ")}. Known: ${Object.keys(SUBSYSTEMS).join(", ")}`);
  return subsystems.flatMap((name) => checksFor(checks, name));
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

/** Default step runner: streams output into the check's log and keeps the tail for skip detection. */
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
 * @param {object} options
 * @param {ReturnType<typeof import("./registry.mjs").developerChecks>} options.checks
 * @param {"focused" | "complete"} options.mode
 * @param {string} options.repoRoot
 * @param {string} options.logDir
 * @param {Record<string, (cwd: string) => {ok: boolean, detail: string}>} [options.probes]
 * @param {typeof runStep} [options.exec]
 * @param {(line: string) => void} [options.log]
 */
export async function runChecks({checks, mode, repoRoot, logDir, probes = {}, exec = runStep, log = () => {}}) {
  mkdirSync(logDir, {recursive: true});
  const prereq = prerequisiteCache(probes);
  const results = [];
  for (const check of checks) {
    const logPath = path.join(logDir, `${check.id.replace(":", "--")}.log`);
    const started = Date.now();
    const finish = (status, reason = "") => {
      const result = {id: check.id, subsystem: check.subsystem, label: check.label, status, reason, durationMs: Date.now() - started, logPath};
      results.push(result);
      log(formatResult(result));
      return result;
    };
    if (mode === "complete" && check.coveredBy) {
      finish("covered", `run by ${check.coveredBy}`);
      continue;
    }
    log(`> ${check.id}  ${check.label}`);
    const missing = unmetPrerequisites(check, prereq, repoRoot);
    if (missing.length) {
      finish("incomplete", missing.map((item) => `missing ${item.key}: ${item.description} (${item.detail})`).join("; "));
      continue;
    }
    mkdirSync(path.dirname(logPath), {recursive: true});
    // Each check starts its log fresh so the file holds only the run that produced the result.
    const exclusions = (check.excluded ?? []).map((item) => `excluded ${item.path}: ${item.reason}`);
    writeFileSync(logPath, [check.label, ...exclusions].map((line) => `${line}\n`).join(""));
    for (const line of exclusions) log(`  ${line}`);
    for (const step of check.steps) {
      if (step.env?.DOCKER_CONFIG) ensureAnonymousDockerConfig(step.env.DOCKER_CONFIG);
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
    if (failure) {
      finish("failed", failure);
      continue;
    }
    const skipped = check.reportsSkips ? skipCount(output) : 0;
    if (skipped > 0) {
      const reasons = skipReasons(output).join("; ");
      finish("incomplete", `${skipped} test${skipped === 1 ? "" : "s"} skipped, so the check is missing evidence${reasons ? `: ${reasons}` : ""} (log: ${logPath})`);
      continue;
    }
    finish("passed");
  }
  return results;
}

export function formatResult(result) {
  const label = {passed: "PASS", failed: "FAIL", incomplete: "INCOMPLETE", covered: "COVERED"}[result.status];
  const seconds = result.durationMs ? `${Math.round(result.durationMs / 1000)}s` : "-";
  return `${label.padEnd(11)} ${result.id.padEnd(32)} ${seconds.padStart(6)}  ${result.reason || result.label}`;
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
