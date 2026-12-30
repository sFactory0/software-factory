// The per-sandbox developer check lock (ADR 0187 amendment 2026-12-28): one full run at a time, released on exit or crash, and
// never taken by --list or --help. Every lock here lives under a temporary HOME, so no test touches the operator's real lock.
import {test} from "node:test";
import assert from "node:assert/strict";
import {spawn} from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import {fileURLToPath, pathToFileURL} from "node:url";
import {acquireCheckLock, CheckLockCancelled, CheckLockError, checkLockPath} from "../checks/lock.mjs";

const here = path.dirname(fileURLToPath(import.meta.url));
const repoRoot = path.resolve(here, "..", "..");
const checkCli = path.join(repoRoot, "scripts", "check.mjs");
const lockModuleUrl = pathToFileURL(path.join(here, "..", "checks", "lock.mjs")).href;
const WAITING = "Waiting for another developer check run";

function tempHome(t) {
  const home = fs.mkdtempSync(path.join(os.tmpdir(), "check-lock-home-"));
  t.after(() => fs.rmSync(home, {recursive: true, force: true}));
  return home;
}

async function until(condition, {timeoutMs = 10_000, message = "a condition"} = {}) {
  const deadline = Date.now() + timeoutMs;
  while (!condition()) {
    if (Date.now() > deadline) throw new Error(`Timed out waiting for ${message}`);
    await new Promise((resolve) => setTimeout(resolve, 25));
  }
}

async function within(promise, timeoutMs, label) {
  let timer;
  try {
    return await Promise.race([
      promise,
      new Promise((_, reject) => {
        timer = setTimeout(() => reject(new Error(`${label} did not finish within ${timeoutMs} ms`)), timeoutMs);
      }),
    ]);
  } finally {
    clearTimeout(timer);
  }
}

/** Runs the check entry point with a controlled HOME, so its lock is this test's lock. Resolves with its status and output. */
function runCheckCli(args, home, {timeoutMs = 120_000} = {}) {
  return new Promise((resolve, reject) => {
    const child = spawn(process.execPath, [checkCli, ...args], {cwd: repoRoot, env: {...process.env, HOME: home}, stdio: ["ignore", "pipe", "pipe"]});
    let stdout = "";
    let stderr = "";
    child.stdout.on("data", (chunk) => {
      stdout += chunk;
    });
    child.stderr.on("data", (chunk) => {
      stderr += chunk;
    });
    const timer = setTimeout(() => {
      child.kill("SIGKILL");
      reject(new Error(`check.mjs ${args.join(" ")} did not finish within ${timeoutMs} ms`));
    }, timeoutMs);
    child.once("close", (code, signal) => {
      clearTimeout(timer);
      resolve({code, signal, stdout, stderr});
    });
  });
}

test("the check lock lives in the operator's configuration directory of the sandbox", () => {
  assert.equal(checkLockPath("/home/operator"), path.join("/home/operator", ".config", "software-factory", "pnpm-check.lock"));
});

test("a second run waits for the lock, says so, and proceeds once the first run releases it", async (t) => {
  const lockPath = path.join(tempHome(t), ".config", "software-factory", "pnpm-check.lock");
  const first = await acquireCheckLock({lockPath});
  const lines = [];
  let secondHeld = null;
  const second = acquireCheckLock({lockPath, log: (line) => lines.push(line)}).then((lock) => {
    secondHeld = lock;
    return lock;
  });
  await until(() => lines.some((line) => line.startsWith(WAITING)), {message: "the second run to report its wait"});
  await new Promise((resolve) => setTimeout(resolve, 300));
  assert.equal(secondHeld, null, "the second run must not proceed while the first run holds the lock");
  await first.release();
  const held = await within(second, 10_000, "the second run's acquisition");
  assert.ok(lines.some((line) => line.startsWith("The developer check lock is free")), "the second run must say it proceeds");
  await held.release();
});

for (const ending of ["exit", "crash"]) {
  test(`the lock is released when its holder ${ending === "exit" ? "exits normally" : "crashes"}, so the next run takes it`, async (t) => {
    const lockPath = path.join(tempHome(t), ".config", "software-factory", "pnpm-check.lock");
    const end = ending === "crash" ? 'process.kill(process.pid, "SIGKILL");' : "process.exit(0);";
    const program = [
      `const {acquireCheckLock} = await import(${JSON.stringify(lockModuleUrl)});`,
      `await acquireCheckLock({lockPath: ${JSON.stringify(lockPath)}});`,
      'process.stdout.write("held\\n");',
      end,
    ].join("\n");
    const holder = spawn(process.execPath, ["--input-type=module", "-e", program], {stdio: ["ignore", "pipe", "pipe"]});
    let stdout = "";
    holder.stdout.on("data", (chunk) => {
      stdout += chunk;
    });
    const closed = new Promise((resolve) => holder.once("close", (code, signal) => resolve({code, signal})));
    await until(() => stdout.includes("held"), {message: "the holder to take the lock"});
    const outcome = await within(closed, 10_000, "the holder to end");
    if (ending === "crash") assert.equal(outcome.signal, "SIGKILL");
    else assert.equal(outcome.code, 0);
    const lock = await within(acquireCheckLock({lockPath}), 10_000, "the next run's acquisition");
    await lock.release();
  });
}

test("cancelling a wait ends it with CheckLockCancelled and leaves the lock with its holder", async (t) => {
  const lockPath = path.join(tempHome(t), ".config", "software-factory", "pnpm-check.lock");
  const holder = await acquireCheckLock({lockPath});
  const controller = new AbortController();
  const waitLines = [];
  const cancelled = acquireCheckLock({lockPath, signal: controller.signal, log: (line) => waitLines.push(line)});
  await until(() => waitLines.length > 0, {message: "the cancelled run to report its wait"});
  controller.abort("SIGTERM");
  await assert.rejects(
    within(cancelled, 10_000, "the cancelled wait"),
    (error) => error instanceof CheckLockCancelled && /cancelled by SIGTERM while waiting for the check lock/.test(error.message),
  );
  const laterLines = [];
  const later = acquireCheckLock({lockPath, log: (line) => laterLines.push(line)});
  await until(() => laterLines.some((line) => line.startsWith(WAITING)), {message: "a later run to wait behind the holder"});
  await holder.release();
  const lock = await within(later, 10_000, "the later run");
  await lock.release();
});

test("a Python that cannot start is reported as a check-lock error that names what the lock needs", async () => {
  await assert.rejects(
    acquireCheckLock({lockPath: path.join(os.tmpdir(), "unused-check-lock"), python: "/nonexistent/check-lock-python"}),
    (error) => error instanceof CheckLockError && /the check lock needs \/nonexistent\/check-lock-python \(Python 3\.11 or later\)/.test(error.message),
  );
});

test("a lock file that cannot be opened is reported, and no run waits on it forever", async (t) => {
  const lockPath = path.join(tempHome(t), "pnpm-check.lock");
  fs.mkdirSync(lockPath); // a directory cannot be opened as the lock file
  await assert.rejects(
    within(acquireCheckLock({lockPath}), 10_000, "the acquisition that cannot open its lock"),
    (error) => error instanceof CheckLockError && /ended before it took the lock/.test(error.message),
  );
});

test("--list and --help do not take the check lock, so they finish while another run holds it", async (t) => {
  const home = tempHome(t);
  const holder = await acquireCheckLock({lockPath: checkLockPath(home)});
  t.after(() => holder.release());
  const listed = await runCheckCli(["--list", "--base", "HEAD"], home);
  assert.equal(listed.code, 0, listed.stderr);
  assert.match(listed.stdout, /^Declared checks$/m);
  assert.doesNotMatch(listed.stdout, new RegExp(WAITING));
  const help = await runCheckCli(["--help"], home);
  assert.equal(help.code, 0, help.stderr);
  assert.match(help.stdout, /Usage: pnpm check/);
  assert.doesNotMatch(help.stdout, new RegExp(WAITING));
});

test("a check run that finds the lock busy says it is waiting, and a SIGTERM while it waits fails the run before any check starts", async (t) => {
  const home = tempHome(t);
  const holder = await acquireCheckLock({lockPath: checkLockPath(home)});
  t.after(() => holder.release());
  const child = spawn(process.execPath, [checkCli, "--base", "HEAD", "--regular"], {cwd: repoRoot, env: {...process.env, HOME: home}, stdio: ["ignore", "pipe", "pipe"]});
  let stdout = "";
  child.stdout.on("data", (chunk) => {
    stdout += chunk;
  });
  const closed = new Promise((resolve) => child.once("close", (code, signal) => resolve({code, signal})));
  await until(() => stdout.includes(WAITING), {message: "the run to report its wait"});
  child.kill("SIGTERM");
  const outcome = await within(closed, 60_000, "the cancelled run");
  assert.equal(outcome.code, 1, stdout);
  assert.equal(outcome.signal, null);
  assert.match(stdout, /Verdict: failed \(cancelled by SIGTERM while waiting for the check lock\); no check ran\./);
  assert.doesNotMatch(stdout, /^(PASS|FAIL|INCOMPLETE|COVERED)\s/m, "no check may report a result when none ran");
});
