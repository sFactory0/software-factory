// Runs declared developer checks and turns each outcome into one status (ADR 0187).
//   passed      every step exited 0, no background descendant was cancelled, and no test was skipped
//   failed      a step exited non-zero, was ended by a signal, or left a background descendant ended before completion (later steps of that check do not run)
//   incomplete  a declared prerequisite is missing, a preparation could not run, was ended by a signal, or lost a background descendant, or tests were skipped;
//               the evidence is missing, not passing
//   covered     another selected check already runs these tests in this run, so they are not repeated
// Checks run concurrently, up to `jobs` at a time. Checks that share a `group` never run at once. A check's `clear` paths are
// removed before its preparations and steps run (ADR 0187 amendment 2026-12-28).
import {spawn} from "node:child_process";
import {appendFileSync, createWriteStream, existsSync, mkdirSync, readdirSync, readFileSync, rmSync, writeFileSync} from "node:fs";
import os from "node:os";
import path from "node:path";
import {checksFor, SUBSYSTEMS} from "./registry.mjs";
import {prerequisiteCache, unmetPrerequisites} from "./prerequisites.mjs";

export const EXIT = Object.freeze({passed: 0, failed: 1, incomplete: 2});

/** A bounded default for each step and each preparation; a step or preparation may declare its own `timeoutMs`. */
export const DEFAULT_STEP_TIMEOUT_MS = 300_000;
export const DEFAULT_PREPARE_TIMEOUT_MS = 120_000;
export const DEFAULT_KILL_GRACE_MS = 5_000;
/** The exit status reported for a timed-out step, as GNU timeout reports it. */
const TIMEOUT_EXIT = 124;
const SIGNAL_EXIT = Object.freeze({SIGINT: 130, SIGTERM: 143});
/** The exit status a shell reports for a child that one signal ended: 128 plus the signal number (1 when no signal ended it). */
const signalExitStatus = (signal) => (signal ? 128 + (os.constants.signals[signal] ?? 0) : 1);
/** The signal name a shell-style status 128 + n names, or null when it names no signal. */
function signalForExitStatus(status) {
  if (!Number.isInteger(status) || status <= 128) return null;
  const number = status - 128;
  for (const [name, value] of Object.entries(os.constants.signals)) {
    if (value === number) return name;
  }
  return null;
}

const duration = (ms) => (ms >= 1000 ? `${Number((ms / 1000).toFixed(1))}s` : `${Math.round(ms)}ms`);

/** Sends `signal` to the process group of one spawned step (or to its pid where process groups do not exist). */
function signalProcessGroup(child, signal) {
  if (!child.pid) return;
  try {
    process.kill(process.platform === "win32" ? child.pid : -child.pid, signal);
  } catch (error) {
    if (error.code !== "ESRCH") throw error;
  }
}

/** Whether any live process remains in the group of one spawned step; a zombie that its parent has not reaped is not alive. */
function processGroupAlive(child) {
  if (!child.pid) return false;
  if (process.platform === "linux") {
    let entries;
    try {
      entries = readdirSync("/proc");
    } catch {
      entries = null;
    }
    if (entries) {
      for (const entry of entries) {
        if (!/^\d+$/.test(entry)) continue;
        let raw;
        try {
          raw = readFileSync(`/proc/${entry}/stat`, "utf8");
        } catch {
          continue;
        }
        const close = raw.lastIndexOf(")");
        if (close < 0) continue;
        const fields = raw.slice(close + 1).trim().split(/\s+/);
        const state = fields[0];
        const pgrp = Number(fields[2]);
        if (pgrp === child.pid && state !== "Z" && state !== "X") return true;
      }
      return false;
    }
  }
  try {
    process.kill(process.platform === "win32" ? child.pid : -child.pid, 0);
    return true;
  } catch (error) {
    return error.code !== "ESRCH";
  }
}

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

/**
 * Default step runner: streams output into the check's log, keeps the tail for skip detection, and runs the command
 * in its own process group. A step whose direct process or wrapper exits because an outside signal ended it, or whose
 * process group/background descendant ends before the step completes, is classified as a non-pass naming the signal
 * when observable; a step that exceeds `timeoutMs` or whose `signal` aborts has its whole group terminated and is
 * reported with exit 124 or the runner cancellation status. Only an observable external signal clears the timeout for
 * prompt cleanup of remaining descendants; a plain non-zero exit keeps the timeout, and runner abort stays active until
 * the step settles. Classification uses the direct process's exit event and process-group liveness, not stdout close
 * alone (ADR 0187 amendment 2026-12-28).
 */
export function runStep({argv, cwd, env, logPath, timeoutMs = DEFAULT_STEP_TIMEOUT_MS, graceMs = DEFAULT_KILL_GRACE_MS, signal}) {
  return new Promise((resolve) => {
    const log = createWriteStream(logPath, {flags: "a"});
    log.write(`\n$ ${argv.join(" ")}   (in ${cwd})\n`);
    let tail = "";
    let settled = false;
    let timer = null;
    let killTimer = null;
    let fallbackTimer = null;
    let groupTimer = null;
    let interruption = null;
    let closedResult = null;
    let closed = false;
    let outcome = null;
    let backgroundObserved = false;
    const capture = (chunk) => {
      log.write(chunk);
      tail = (tail + chunk).slice(-200_000);
    };
    const resultFor = (extra = {}) => {
      const result = {output: tail, ...extra};
      if (!interruption) return result;
      const {kind, label} = interruption;
      return {
        ...result,
        status: kind === "timeout" ? TIMEOUT_EXIT : (SIGNAL_EXIT[label] ?? 1),
        timedOut: kind === "timeout",
        cancelled: kind === "cancelled",
        cancelSignal: kind === "cancelled" ? label : undefined,
        timeoutMs: kind === "timeout" ? timeoutMs : undefined,
      };
    };
    const child = spawn(argv[0], argv.slice(1), {
      cwd,
      env: stepEnvironment(process.env, env),
      stdio: ["ignore", "pipe", "pipe"],
      detached: process.platform !== "win32",
    });
    const finish = (result) => {
      if (settled) return;
      settled = true;
      if (timer) clearTimeout(timer);
      if (killTimer) clearTimeout(killTimer);
      if (fallbackTimer) clearTimeout(fallbackTimer);
      if (groupTimer) clearTimeout(groupTimer);
      if (signal) signal.removeEventListener("abort", onAbort);
      log.end(() => resolve(result));
    };
    const maybeFinish = () => {
      if (settled || interruption || !outcome || !closed) return;
      if (processGroupAlive(child)) return;
      finish(resultFor({...outcome}));
    };
    const watchGroup = () => {
      if (groupTimer || settled) return;
      const poll = () => {
        groupTimer = null;
        if (settled) return;
        if (processGroupAlive(child)) {
          groupTimer = setTimeout(poll, 25);
          return;
        }
        if (interruption) {
          if (closed) finish(resultFor(closedResult ?? {status: 1}));
          return;
        }
        if (backgroundObserved && !outcome) {
          outcome = {status: 1, backgroundEnded: true, directStatus: 0};
        }
        maybeFinish();
      };
      groupTimer = setTimeout(poll, 25);
    };
    const stopGroup = (kind, label) => {
      if (interruption) return;
      interruption = {kind, label};
      if (timer) {
        clearTimeout(timer);
        timer = null;
      }
      if (killTimer) {
        clearTimeout(killTimer);
        killTimer = null;
      }
      if (fallbackTimer) {
        clearTimeout(fallbackTimer);
        fallbackTimer = null;
      }
      capture(kind === "timeout"
        ? `\n[check runner] step timed out after ${duration(timeoutMs)}; terminating process group\n`
        : `\n[check runner] cancelled by ${label}; terminating process group\n`);
      signalProcessGroup(child, "SIGTERM");
      killTimer = setTimeout(() => {
        killTimer = null;
        signalProcessGroup(child, "SIGKILL");
        fallbackTimer = setTimeout(() => {
          fallbackTimer = null;
          child.stdout?.destroy();
          child.stderr?.destroy();
          finish(resultFor(closedResult ?? {status: 1}));
        }, 250);
      }, graceMs);
    };
    const terminateRemainingGroup = () => {
      signalProcessGroup(child, "SIGTERM");
      killTimer = setTimeout(() => {
        killTimer = null;
        signalProcessGroup(child, "SIGKILL");
        fallbackTimer = setTimeout(() => {
          fallbackTimer = null;
          if (settled) return;
          child.stdout?.destroy();
          child.stderr?.destroy();
          if (outcome) finish(resultFor({...outcome}));
        }, 250);
      }, graceMs);
    };
    const scheduleCloseFallback = () => {
      if (fallbackTimer) return;
      fallbackTimer = setTimeout(() => {
        fallbackTimer = null;
        if (settled) return;
        child.stdout?.destroy();
        child.stderr?.destroy();
        if (outcome && !processGroupAlive(child)) finish(resultFor({...outcome}));
      }, 250);
    };
    const onAbort = () => {
      if (signal?.aborted) stopGroup("cancelled", String(signal.reason ?? "signal"));
    };
    if (signal) {
      if (signal.aborted) onAbort();
      else signal.addEventListener("abort", onAbort, {once: true});
    }
    timer = setTimeout(() => stopGroup("timeout", null), timeoutMs);
    child.stdout.on("data", capture);
    child.stderr.on("data", capture);
    child.on("error", (error) => {
      capture(`${error.message}\n`);
      finish(resultFor({status: 127, error: error.message}));
    });
    child.on("exit", (code, exitSignal) => {
      if (settled || interruption) return;
      const status = code ?? signalExitStatus(exitSignal);
      const externalSignal = exitSignal ?? (typeof code === "number" ? signalForExitStatus(code) : null);
      const directOutcome = externalSignal ? {status, exitSignal: externalSignal} : {status};
      if (status === 0) {
        if (processGroupAlive(child)) {
          backgroundObserved = true;
          watchGroup();
          return;
        }
        outcome = directOutcome;
        maybeFinish();
        return;
      }
      outcome = directOutcome;
      if (externalSignal) {
        // Only an observable external signal takes prompt cleanup and clears the timeout; a plain non-zero exit
        // keeps the existing wait/timeout behavior, and runner SIGINT/SIGTERM stays able to cancel it until settle.
        if (timer) {
          clearTimeout(timer);
          timer = null;
        }
        if (processGroupAlive(child)) {
          terminateRemainingGroup();
          watchGroup();
        } else {
          scheduleCloseFallback();
        }
        return;
      }
      if (processGroupAlive(child)) watchGroup();
    });
    child.on("close", (code, closeSignal) => {
      closed = true;
      closedResult = {status: code ?? signalExitStatus(closeSignal), exitSignal: closeSignal};
      if (settled) return;
      if (interruption) {
        // The child's stdout/stderr closed; wait for the rest of its group to exit or for the pending SIGKILL.
        if (!processGroupAlive(child)) finish(resultFor(closedResult));
        else watchGroup();
        return;
      }
      maybeFinish();
    });
  });
}

/**
 * Removes one generated output that a check declares (`clear`), given repository-relative. Returns whether anything was there.
 * A path that leaves the repository is refused: a check may clear only the checkout's own generated output.
 */
export function clearGeneratedOutput(repoRoot, relative) {
  const target = path.resolve(repoRoot, relative);
  const inside = path.relative(repoRoot, target);
  if (!inside || inside === ".." || inside.startsWith(`..${path.sep}`) || path.isAbsolute(inside)) {
    throw new Error(`${relative} is outside the repository`);
  }
  if (!existsSync(target)) return false;
  rmSync(target, {recursive: true, force: true});
  return true;
}

/**
 * Runs the preparations, then the steps, of one check that has its prerequisites and a free slot. Times the check from its first step.
 * `ran` is true once a step has started, so a check that never started is not counted as on-demand time. A step or preparation that
 * another process ended with a signal, or whose process group/background descendant ended before completion, is classified as
 * non-pass; that is not the runner's own cancellation (ADR 0187).
 */
async function runOne(check, {repoRoot, logPath, exec, log, stepTimeoutMs, prepareTimeoutMs, killGraceMs, signal}) {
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
  const run = (step, timeoutMs) => exec({
    argv: step.argv,
    cwd: step.cwd,
    env: step.env,
    logPath,
    timeoutMs: step.timeoutMs ?? timeoutMs,
    graceMs: step.graceMs ?? killGraceMs,
    signal,
  });
  // Generated output the check declares is cleared first, so a previous revision's output never reaches the check. A path
  // that cannot be cleared leaves the check incomplete: its evidence is not the current revision's.
  for (const relative of check.clear ?? []) {
    let removed;
    try {
      removed = clearGeneratedOutput(repoRoot, relative);
    } catch (error) {
      return {...base(), status: "incomplete", reason: `could not clear generated output ${relative}: ${error.message} (log: ${logPath})`};
    }
    if (removed) {
      appendFileSync(logPath, `removed generated output: ${relative}\n`);
      log(`  removed generated output: ${relative}`);
    }
  }
  // A preparation makes evidence the check reads available before any step runs (ADR 0187 decision 3). When it fails,
  // the check cannot give its evidence: it is incomplete, and none of its steps run.
  for (const step of check.prepare ?? []) {
    if (signal?.aborted) {
      return {...base(), status: "failed", reason: `cancelled by ${String(signal.reason ?? "signal")} before preparing: ${renderStep(step)}`};
    }
    const result = await run(step, prepareTimeoutMs);
    if (result.cancelled) {
      return {...base(), status: "failed", reason: `cancelled by ${result.cancelSignal ?? String(signal?.reason ?? "signal")} during preparation: ${renderStep(step)}`};
    }
    if (result.status !== 0) {
      // A preparation that another process ended is incomplete, not failed: only the runner's own cancellation fails it (above).
      const detail = result.timedOut
        ? `timed out after ${duration(result.timeoutMs ?? step.timeoutMs ?? prepareTimeoutMs)}`
        : result.exitSignal
          ? `cancelled by an external ${result.exitSignal}`
          : result.backgroundEnded
            ? `background descendant ended after the command exited ${result.directStatus ?? 0}; external signal not observable`
            : lastLine(result.output);
      return {...base(), status: "incomplete", reason: `could not prepare: ${renderStep(step)} exited ${result.status}${detail ? `: ${detail}` : ""} (log: ${logPath})`};
    }
  }
  let output = "";
  let failure = null;
  for (const [index, step] of check.steps.entries()) {
    if (signal?.aborted) {
      failure = `cancelled by ${String(signal.reason ?? "signal")} before step ${index + 1} of ${check.steps.length}: ${renderStep(step)}`;
      break;
    }
    const result = await run(step, stepTimeoutMs);
    output += result.output ?? "";
    if (result.cancelled) {
      failure = `step ${index + 1} of ${check.steps.length} exited ${result.status} (cancelled by ${result.cancelSignal ?? String(signal?.reason ?? "signal")}): ${renderStep(step)}`;
      break;
    }
    if (result.status !== 0) {
      const detail = result.timedOut
        ? ` (timed out after ${duration(result.timeoutMs ?? step.timeoutMs ?? stepTimeoutMs)})`
        : result.exitSignal
          ? ` (cancelled by an external ${result.exitSignal})`
          : result.backgroundEnded
            ? ` (background descendant ended after the command exited ${result.directStatus ?? 0}; external signal not observable)`
            : "";
      failure = `step ${index + 1} of ${check.steps.length} exited ${result.status}${detail}: ${renderStep(step)}`;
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
 * @param {number} [options.stepTimeoutMs] per-step timeout
 * @param {number} [options.prepareTimeoutMs] per-preparation timeout
 * @param {number} [options.killGraceMs] wait between SIGTERM and SIGKILL of a step's process group
 */
export async function runChecks({
  checks,
  mode,
  repoRoot,
  logDir,
  probes = {},
  exec = runStep,
  log = () => {},
  jobs = 1,
  stepTimeoutMs = DEFAULT_STEP_TIMEOUT_MS,
  prepareTimeoutMs = DEFAULT_PREPARE_TIMEOUT_MS,
  killGraceMs = DEFAULT_KILL_GRACE_MS,
}) {
  mkdirSync(logDir, {recursive: true});
  const prereq = prerequisiteCache(probes);
  const results = new Array(checks.length);
  const pending = checks.map((check, index) => ({check, index}));
  const busyGroups = new Set();
  const controller = new AbortController();
  let cancelledBy = null;
  let running = 0;
  const logPathFor = (check) => path.join(logDir, `${check.id.replace(":", "--")}.log`);
  const settle = (index, result) => {
    results[index] = result;
    log(formatResult(result));
  };
  const unstarted = (check, status, reason) => ({
    id: check.id, subsystem: check.subsystem, tier: check.tier, label: check.label, status, reason, ran: false, durationMs: 0, logPath: logPathFor(check),
  });

  // The runner is the one owner of child process groups, so SIGINT/SIGTERM cancel active groups and report normal failures.
  const cancel = (signalName) => {
    if (cancelledBy) return;
    cancelledBy = signalName;
    controller.abort(signalName);
  };
  const onSigint = () => cancel("SIGINT");
  const onSigterm = () => cancel("SIGTERM");
  process.on("SIGINT", onSigint);
  process.on("SIGTERM", onSigterm);
  try {
    await new Promise((resolve, reject) => {
      const pump = () => {
        if (cancelledBy) {
          while (pending.length) {
            const {check, index} = pending.shift();
            settle(index, unstarted(check, "failed", `cancelled by ${cancelledBy} before this check started`));
          }
          if (running === 0) resolve();
          return;
        }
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
          runOne(check, {
            repoRoot,
            logPath: logPathFor(check),
            exec,
            log,
            stepTimeoutMs,
            prepareTimeoutMs,
            killGraceMs,
            signal: controller.signal,
          }).then((result) => {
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
  } finally {
    process.off("SIGINT", onSigint);
    process.off("SIGTERM", onSigterm);
  }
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
 * @param {{oneMinute: number, cpus: number} | undefined} load the 1-minute load average and usable CPU count sampled
 *   before the run started; the regular line reports them beside its unchanged budget label
 */
export function tierSummary(results, tier, load) {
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
    const loaded = tier === "regular" && load ? `, 1-minute load ${load.oneMinute.toFixed(2)} on ${load.cpus} CPUs at start` : "";
    const budget = tier === "regular" ? " (budget 60s)" : "";
    const name = tier === "ondemand" ? "On-demand tests" : "Regular tests";
    lines.push(`${name}: ${ran.length} ${ran.length === 1 ? "check" : "checks"} ran in ${seconds(elapsed)}s elapsed, ${seconds(summed)}s summed over checks${loaded}${budget}.`);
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
