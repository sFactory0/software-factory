// The per-sandbox lock that lets one full developer check run at a time (ADR 0187 amendment 2026-12-28). Parallel writer runs in
// one sandbox would otherwise share its CPUs and memory, and an outside SIGTERM would cancel them mid-run. The lock is an
// exclusive flock on ~/.config/software-factory/pnpm-check.lock, the kernel lock the claim and merge locks use (ADR 0237). Node
// has no flock, so check_lock.py holds it for this process: the kernel releases it when that helper's pipe closes, on a release,
// a normal exit or a crash.
import {spawn} from "node:child_process";
import os from "node:os";
import path from "node:path";
import {fileURLToPath} from "node:url";

const HELPER = fileURLToPath(new URL("./check_lock.py", import.meta.url));

/** The lock could not be taken: the helper did not start, or it ended before it held the lock. */
export class CheckLockError extends Error {}
/** The wait for the lock was cancelled. The lock stays with the run that holds it. */
export class CheckLockCancelled extends Error {}

/** The lock file of this sandbox, in the operator's configuration directory. */
export function checkLockPath(home = os.homedir()) {
  return path.join(home, ".config", "software-factory", "pnpm-check.lock");
}

/**
 * Waits until this process holds the check lock. `log` gets one line when another run holds the lock, and one when this run
 * takes it after waiting. An aborted `signal` ends the wait with CheckLockCancelled.
 * @returns {Promise<{release: () => Promise<void>}>} `release` frees the lock; a run calls it once its checks have finished
 */
export function acquireCheckLock({lockPath = checkLockPath(), python = "python3", log = () => {}, signal} = {}) {
  const cancelled = () => new CheckLockCancelled(`cancelled by ${String(signal?.reason ?? "a signal")} while waiting for the check lock`);
  return new Promise((resolve, reject) => {
    if (signal?.aborted) {
      reject(cancelled());
      return;
    }
    const child = spawn(python, [HELPER, lockPath], {stdio: ["pipe", "pipe", "pipe"], detached: process.platform !== "win32"});
    let state = "waiting"; // waiting, then locked or failed; only the first transition out of waiting settles the promise
    let announced = false;
    let output = "";
    let errors = "";
    const release = () =>
      new Promise((done) => {
        if (child.exitCode !== null || child.signalCode !== null) {
          done();
          return;
        }
        child.once("close", () => done());
        child.stdin.end();
      });
    const fail = (error) => {
      if (state !== "waiting") return;
      state = "failed";
      signal?.removeEventListener("abort", onAbort);
      child.stdin.end();
      reject(error);
    };
    const onAbort = () => fail(cancelled());
    signal?.addEventListener("abort", onAbort, {once: true});
    child.stdin.on("error", () => {}); // the helper may already have exited when the pipe closes
    child.stdout.setEncoding("utf8");
    child.stderr.setEncoding("utf8");
    child.stdout.on("data", (chunk) => {
      output += chunk;
      for (let end = output.indexOf("\n"); end >= 0; end = output.indexOf("\n")) {
        const line = output.slice(0, end).trim();
        output = output.slice(end + 1);
        if (line === "waiting" && state === "waiting" && !announced) {
          announced = true;
          log(`Waiting for another developer check run in this sandbox to finish (lock: ${lockPath}).`);
        } else if (line === "locked" && state === "waiting") {
          state = "locked";
          signal?.removeEventListener("abort", onAbort);
          if (announced) log("The developer check lock is free; this run starts.");
          resolve({release});
        }
      }
    });
    child.stderr.on("data", (chunk) => {
      errors += chunk;
    });
    child.on("error", (error) => fail(new CheckLockError(`the check lock needs ${python} (Python 3.11 or later): ${error.message}`)));
    child.on("close", (code, closeSignal) => {
      if (state === "waiting") {
        const why = errors.trim() ? `: ${errors.trim().split("\n").pop()}` : "";
        fail(new CheckLockError(`the check lock helper ended before it took the lock (${closeSignal ?? `exit ${code}`})${why}`));
      }
    });
  });
}
