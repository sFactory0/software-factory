// Status rules of the developer check runner (ADR 0187): missing prerequisites, skipped tests, failures and coverage.
import {test} from "node:test";
import assert from "node:assert/strict";
import {spawn, spawnSync} from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import {fileURLToPath, pathToFileURL} from "node:url";
import {
  clearGeneratedOutput,
  ensureAnonymousDockerConfig,
  EXIT,
  runChecks,
  selectChecks,
  skipCount,
  skipReasons,
  stepEnvironment,
  UnknownSubsystemError,
  verdictFor,
} from "../checks/runner.mjs";

const okProbe = () => ({ok: true, detail: "present"});
const missingProbe = () => ({ok: false, detail: "absent"});

function fixtureChecks() {
  return [
    {id: "tool:unit", subsystem: "tool", label: "unit", requires: ["node"], steps: [{cwd: "/repo", argv: ["unit-a"]}, {cwd: "/repo", argv: ["unit-b"]}], reportsSkips: true},
    {id: "tool:covered", subsystem: "tool", label: "covered", requires: ["node"], steps: [{cwd: "/repo", argv: ["covered"]}], coveredBy: "tool:unit"},
    {id: "docs:needs-docker", subsystem: "docs", label: "docker", requires: ["docker"], steps: [{cwd: "/repo", argv: ["docker-step"]}]},
  ];
}

function recordingExec(results = {}) {
  const calls = [];
  const exec = async ({argv}) => {
    calls.push(argv[0]);
    return results[argv[0]] ?? {status: 0, output: ""};
  };
  return {exec, calls};
}

async function run(checks, {mode = "complete", probes = {node: okProbe, docker: okProbe}, exec, log = () => {}} = {}) {
  const logDir = fs.mkdtempSync(path.join(os.tmpdir(), "check-runner-"));
  try {
    return await runChecks({checks, mode, repoRoot: "/repo", logDir, probes, exec, log});
  } finally {
    fs.rmSync(logDir, {recursive: true, force: true});
  }
}

test("a complete run reports a covered check without executing it", async () => {
  const {exec, calls} = recordingExec();
  const results = await run(fixtureChecks(), {exec});
  const covered = results.find((result) => result.id === "tool:covered");
  assert.equal(covered.status, "covered");
  assert.equal(covered.reason, "run by tool:unit");
  assert.ok(!calls.includes("covered"), "a covered check must not run in a complete run");
});

test("a focused run executes a covered check", async () => {
  const {exec, calls} = recordingExec();
  const results = await run(fixtureChecks().filter((check) => check.subsystem === "tool"), {mode: "focused", exec});
  assert.ok(calls.includes("covered"));
  assert.deepEqual(results.map((result) => result.status), ["passed", "passed"]);
});

test("an affected run skips a covered check only when its covering check confirms it runs the covering tests", async () => {
  const checks = fixtureChecks().map((check) => (check.id === "tool:covered" ? {...check, coverageTests: ["tests/cover.py"]} : check));
  const covered = checks.map((check) => (check.id === "tool:covered" ? {...check, coveredByConfirmed: true} : check));
  const confirmed = recordingExec();
  const confirmedResults = await run(covered, {mode: "affected", exec: confirmed.exec});
  assert.equal(confirmedResults.find((result) => result.id === "tool:covered").status, "covered");
  assert.ok(!confirmed.calls.includes("covered"));
  const unconfirmed = recordingExec();
  const unconfirmedResults = await run(checks, {mode: "affected", exec: unconfirmed.exec});
  assert.equal(unconfirmedResults.find((result) => result.id === "tool:covered").status, "passed");
  assert.ok(unconfirmed.calls.includes("covered"), "without confirmation the covered check must execute");
});

test("a missing prerequisite is incomplete and its commands never run", async () => {
  const {exec, calls} = recordingExec();
  const results = await run(fixtureChecks(), {probes: {node: okProbe, docker: missingProbe}, exec});
  const docker = results.find((result) => result.id === "docs:needs-docker");
  assert.equal(docker.status, "incomplete");
  assert.match(docker.reason, /missing docker: .* \(absent\)/);
  assert.ok(!calls.includes("docker-step"));
});

test("a missing prerequisite's incomplete reason names its exact setup command", async () => {
  const checks = [
    {id: "tool:python", subsystem: "tool", label: "python", requires: ["python-venv"], steps: [{cwd: "/repo", argv: ["python-step"]}]},
    {id: "tool:deps", subsystem: "tool", label: "deps", requires: ["dashboard-dependencies"], steps: [{cwd: "/repo", argv: ["deps-step"]}]},
  ];
  const {exec, calls} = recordingExec();
  const results = await run(checks, {
    probes: {"python-venv": missingProbe, "dashboard-dependencies": missingProbe},
    exec,
  });
  assert.equal(results[0].status, "incomplete");
  assert.match(results[0].reason, /^missing python-venv: /);
  assert.match(results[0].reason, /repo-bootstrap --include python/);
  assert.match(results[0].reason, /\.venv\/bin\/python -m pip install -r requirements\.txt/);
  assert.match(results[1].reason, /`pnpm install` at the repository root/);
  assert.deepEqual(calls, []);
});

test("a failing step fails the check and stops its later steps", async () => {
  const {exec, calls} = recordingExec({"unit-a": {status: 1, output: ""}});
  const results = await run(fixtureChecks().slice(0, 1), {exec});
  assert.equal(results[0].status, "failed");
  assert.match(results[0].reason, /step 1 of 2 exited 1/);
  assert.deepEqual(calls, ["unit-a"]);
});

test("a preparation runs before the steps of its check", async () => {
  const checks = fixtureChecks().slice(0, 1).map((check) => ({...check, prepare: [{cwd: "/repo", argv: ["prep"]}]}));
  const {exec, calls} = recordingExec();
  const results = await run(checks, {exec});
  assert.equal(results[0].status, "passed");
  assert.deepEqual(calls, ["prep", "unit-a", "unit-b"]);
});

test("a failed preparation makes the check incomplete, names what failed, and never runs its steps", async () => {
  const checks = fixtureChecks().slice(0, 1).map((check) => ({...check, prepare: [{cwd: "/repo", argv: ["prep"]}]}));
  const {exec, calls} = recordingExec({prep: {status: 3, output: "fetch refused\nno release tags are available\n"}});
  const results = await run(checks, {exec});
  assert.equal(results[0].status, "incomplete");
  assert.match(results[0].reason, /^could not prepare: prep exited 3: no release tags are available \(log: /);
  assert.deepEqual(calls, ["prep"]);
});

test("skipped tests make a passing check incomplete and name the skip reasons", async () => {
  const output = "3 passed, 2 skipped in 1.2s\nSKIPPED [1] sandboxes/tests/test_a.py:9: needs Docker\nSKIPPED [1] sandboxes/tests/test_b.py:4: root user\n";
  const {exec} = recordingExec({"unit-a": {status: 0, output}});
  const results = await run(fixtureChecks().slice(0, 1), {exec});
  assert.equal(results[0].status, "incomplete");
  assert.match(results[0].reason, /^2 tests skipped, so the check is missing evidence: sandboxes\/tests\/test_a\.py:9: needs Docker; sandboxes\/tests\/test_b\.py:4: root user \(log: /);
});

test("a check without skip detection passes even when its output mentions skips", async () => {
  const checks = fixtureChecks().slice(0, 1).map((check) => ({...check, reportsSkips: false}));
  const {exec} = recordingExec({"unit-a": {status: 0, output: "2 skipped"}});
  const results = await run(checks, {exec});
  assert.equal(results[0].status, "passed");
});

test("prerequisites are probed once per directory, however many checks need them", async () => {
  let probes = 0;
  const probe = () => {
    probes += 1;
    return {ok: true, detail: "present"};
  };
  const checks = [0, 1, 2].map((index) => ({id: `t:${index}`, subsystem: "t", label: "t", requires: ["node"], steps: [{cwd: "/repo", argv: [`s${index}`]}]}));
  await run(checks, {probes: {node: probe}});
  assert.equal(probes, 1);
});

test("the verdict prefers failed over incomplete, and incomplete over passed; covered counts as passing", () => {
  const status = (...values) => values.map((value) => ({status: value}));
  assert.deepEqual(
    {verdict: verdictFor(status("passed", "covered")).verdict, exit: verdictFor(status("passed", "covered")).exitCode},
    {verdict: "passed", exit: EXIT.passed},
  );
  assert.equal(verdictFor(status("incomplete", "passed")).exitCode, EXIT.incomplete);
  assert.equal(verdictFor(status("incomplete", "failed")).exitCode, EXIT.failed);
  assert.equal(verdictFor(status("failed")).verdict, "failed");
});

test("selectChecks returns every check for a complete run and rejects unknown subsystems", () => {
  const checks = fixtureChecks();
  assert.equal(selectChecks(checks).length, checks.length);
  assert.deepEqual(selectChecks(checks, {subsystems: ["docs"]}).map((check) => check.id), ["docs:needs-docker"]);
  assert.throws(() => selectChecks(checks, {subsystems: ["nope"]}), UnknownSubsystemError);
});

test("skipCount reads the last pytest summary and skipReasons reads SKIPPED lines", () => {
  assert.equal(skipCount("455 passed, 2 skipped in 48s"), 2);
  assert.equal(skipCount("1 failed, 4 passed in 2s"), 0);
  assert.equal(skipCount("1 skipped\n4 passed, 3 skipped in 9s"), 3);
  assert.deepEqual(skipReasons("SKIPPED [1] a.py:1: one\nSKIPPED [2] b.py:2: two"), ["a.py:1: one", "b.py:2: two"]);
});

test("a step environment adds its values and a null value removes an inherited variable", () => {
  const inherited = {PATH: "/bin", TZ: "Asia/Kolkata", DEFAULT_TIMEZONE: "Asia/Kolkata"};
  assert.deepEqual(stepEnvironment(inherited, {TZ: null, DEFAULT_TIMEZONE: null, EXTRA: "1"}), {PATH: "/bin", EXTRA: "1"});
  assert.deepEqual(stepEnvironment(inherited), inherited);
  assert.equal(inherited.TZ, "Asia/Kolkata", "the inherited environment is not modified");
});

test("an excluded test file is named in the check's output and log before its steps run", async () => {
  const logDir = fs.mkdtempSync(path.join(os.tmpdir(), "check-runner-"));
  try {
    const checks = fixtureChecks().slice(0, 1).map((check) => ({...check, excluded: [{path: "tests/frozen_test.py", reason: "frozen by the ADR 0144 amendment"}]}));
    const {exec, calls} = recordingExec();
    const lines = [];
    await runChecks({checks, mode: "complete", repoRoot: "/repo", logDir, probes: {node: okProbe}, exec, log: (line) => lines.push(line)});
    assert.ok(lines.includes("  excluded tests/frozen_test.py: frozen by the ADR 0144 amendment"), "the check output must name the excluded file");
    assert.match(fs.readFileSync(path.join(logDir, "tool--unit.log"), "utf8"), /excluded tests\/frozen_test\.py/);
    assert.deepEqual(calls, ["unit-a", "unit-b"], "the check still runs its own steps");
  } finally {
    fs.rmSync(logDir, {recursive: true, force: true});
  }
});

test("an anonymous Docker configuration is created empty, and an existing configuration is left as it is", () => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), "docker-config-"));
  try {
    const directory = path.join(root, "nested", "docker-anonymous");
    ensureAnonymousDockerConfig(directory);
    assert.equal(fs.readFileSync(path.join(directory, "config.json"), "utf8"), "{}\n");
    fs.writeFileSync(path.join(directory, "config.json"), '{"auths":{"registry.example":{}}}');
    ensureAnonymousDockerConfig(directory);
    assert.equal(fs.readFileSync(path.join(directory, "config.json"), "utf8"), '{"auths":{"registry.example":{}}}');
  } finally {
    fs.rmSync(root, {recursive: true, force: true});
  }
});

test("a step that names an anonymous Docker configuration gets one before it runs", async () => {
  const logDir = fs.mkdtempSync(path.join(os.tmpdir(), "check-runner-"));
  try {
    const directory = path.join(logDir, "docker-anonymous");
    const checks = [{id: "tool:docker", subsystem: "tool", label: "docker", requires: ["node"], steps: [{cwd: "/repo", argv: ["docker-step"], env: {DOCKER_CONFIG: directory}}]}];
    const {exec} = recordingExec();
    await runChecks({checks, mode: "complete", repoRoot: "/repo", logDir, probes: {node: okProbe}, exec});
    assert.equal(fs.readFileSync(path.join(directory, "config.json"), "utf8"), "{}\n");
  } finally {
    fs.rmSync(logDir, {recursive: true, force: true});
  }
});

/** Writes a hung Node fixture that records itself and one SIGTERM-ignoring child. */
function writeHangFixture(directory, pidFile, {ignoreParentTerm = true} = {}) {
  const script = path.join(directory, "hang.mjs");
  const childProgram = 'process.on("SIGTERM", () => {}); process.on("SIGINT", () => {}); setInterval(() => {}, 1000);';
  fs.writeFileSync(script, [
    'import {spawn} from "node:child_process";',
    'import fs from "node:fs";',
    'const pidFile = process.argv[2];',
    ...(ignoreParentTerm ? ['process.on("SIGTERM", () => {});', 'process.on("SIGINT", () => {});'] : []),
    `const child = spawn(process.execPath, ["-e", ${JSON.stringify(childProgram)}], {stdio: "ignore"});`,
    'fs.writeFileSync(pidFile, JSON.stringify({parent: process.pid, child: child.pid}));',
    'setInterval(() => {}, 1000);',
  ].join("\n"));
  return script;
}

function isAlive(pid) {
  if (!Number.isInteger(pid) || pid <= 0) return false;
  try {
    const raw = fs.readFileSync(`/proc/${pid}/stat`, "utf8");
    const state = raw.slice(raw.lastIndexOf(")") + 1).trim().split(/\s+/)[0];
    return state !== "Z" && state !== "X";
  } catch {
    try {
      process.kill(pid, 0);
      return true;
    } catch {
      return false;
    }
  }
}

function readPids(pidFile) {
  try {
    const value = JSON.parse(fs.readFileSync(pidFile, "utf8"));
    return value?.parent && value?.child ? value : null;
  } catch {
    return null;
  }
}

async function waitFor(check, {timeoutMs = 5000, intervalMs = 25, message = "condition"} = {}) {
  const deadline = Date.now() + timeoutMs;
  while (Date.now() < deadline) {
    const value = check();
    if (value) return value;
    await new Promise((resolve) => setTimeout(resolve, intervalMs));
  }
  throw new Error(`Timed out waiting for ${message}`);
}

async function withTimeout(promise, ms, label) {
  let timer;
  try {
    return await Promise.race([
      promise,
      new Promise((_, reject) => {
        timer = setTimeout(() => reject(new Error(`${label} timed out`)), ms);
      }),
    ]);
  } finally {
    clearTimeout(timer);
  }
}

function killPids(pids) {
  for (const pid of pids.filter(Boolean)) {
    try {
      process.kill(pid, "SIGKILL");
    } catch {}
  }
}

const delay = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

/** Writes a Node fixture whose direct process starts one background child and exits 0, recording both pids. */
function writeBackgroundExitFixture(directory, pidFile, {backgroundStdio = "inherit"} = {}) {
  const script = path.join(directory, "background-exit.mjs");
  const childProgram = 'setInterval(() => {}, 1000);';
  fs.writeFileSync(script, [
    'import {spawn} from "node:child_process";',
    'import fs from "node:fs";',
    'const pidFile = process.argv[2];',
    `const child = spawn(process.execPath, ["-e", ${JSON.stringify(childProgram)}], {stdio: ${JSON.stringify(backgroundStdio)}});`,
    'fs.writeFileSync(pidFile, JSON.stringify({parent: process.pid, child: child.pid}));',
    'process.exit(0);',
  ].join("\n"));
  return script;
}

/** Writes a Node fixture whose direct process waits for an outside signal while a SIGTERM-ignoring descendant holds stdout. */
function writeSignaledParentFixture(directory, pidFile) {
  const script = path.join(directory, "signaled-parent.mjs");
  const childProgram = 'process.on("SIGTERM", () => {}); process.on("SIGINT", () => {}); setInterval(() => {}, 1000);';
  fs.writeFileSync(script, [
    'import {spawn} from "node:child_process";',
    'import fs from "node:fs";',
    'const pidFile = process.argv[2];',
    `const child = spawn(process.execPath, ["-e", ${JSON.stringify(childProgram)}], {stdio: "inherit"});`,
    'fs.writeFileSync(pidFile, JSON.stringify({parent: process.pid, child: child.pid}));',
    'setInterval(() => {}, 1000);',
  ].join("\n"));
  return script;
}

/** Writes a Node fixture whose direct process starts one descendant and exits 1, recording both pids. */
function writeNonZeroExitFixture(directory, pidFile, {ignoreDescendantTerm = true} = {}) {
  const script = path.join(directory, "nonzero-exit.mjs");
  const signalHandlers = ignoreDescendantTerm ? 'process.on("SIGTERM", () => {}); process.on("SIGINT", () => {}); ' : "";
  const childProgram = `${signalHandlers}require("node:fs").writeFileSync(process.env.READY_FILE, ""); setInterval(() => {}, 1000);`;
  fs.writeFileSync(script, [
    'import {spawn} from "node:child_process";',
    'import fs from "node:fs";',
    'const pidFile = process.argv[2];',
    'const readyFile = `${pidFile}.ready`;',
    `const child = spawn(process.execPath, ["-e", ${JSON.stringify(childProgram)}], {stdio: "inherit", env: {...process.env, READY_FILE: readyFile}});`,
    "const deadline = Date.now() + 5000;",
    "while (!fs.existsSync(readyFile) && Date.now() < deadline) Atomics.wait(new Int32Array(new SharedArrayBuffer(4)), 0, 0, 10);",
    'fs.writeFileSync(pidFile, JSON.stringify({parent: process.pid, child: child.pid}));',
    'process.exit(1);',
  ].join("\n"));
  return script;
}

/** Writes a Node fixture that wraps one grandchild and exits 128 + signal when the grandchild is signaled. */
function writeWrapperFixture(directory, pidFile) {
  const script = path.join(directory, "wrapper.mjs");
  const childProgram = 'setInterval(() => {}, 1000);';
  fs.writeFileSync(script, [
    'import {spawn} from "node:child_process";',
    'import fs from "node:fs";',
    'import os from "node:os";',
    'const pidFile = process.argv[2];',
    `const child = spawn(process.execPath, ["-e", ${JSON.stringify(childProgram)}], {stdio: "inherit"});`,
    'fs.writeFileSync(pidFile, JSON.stringify({parent: process.pid, child: child.pid}));',
    'child.on("exit", (code, signal) => {',
    '  process.exit(signal ? 128 + (os.constants.signals[signal] ?? 0) : (code ?? 1));',
    '});',
  ].join("\n"));
  return script;
}

test("a timed-out step kills its process group, names the command and exit status, and leaves no descendant", async () => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), "runner-timeout-"));
  const logDir = path.join(root, "logs");
  const pidFile = path.join(root, "pids.json");
  const script = writeHangFixture(root, pidFile);
  let pids = null;
  try {
    const checks = [{id: "tool:hang", subsystem: "tool", label: "hung", requires: [], steps: [{cwd: root, argv: [process.execPath, script, pidFile], timeoutMs: 1000}]}];
    const results = await runChecks({checks, mode: "complete", repoRoot: root, logDir, probes: {}, jobs: 1, killGraceMs: 100});
    const result = results[0];
    assert.equal(result.status, "failed");
    assert.match(result.reason, /exited 124 \(timed out after 1s\)/);
    assert.ok(result.reason.includes(script), "the failed result must name the timed-out command");
    assert.deepEqual({verdict: verdictFor(results).verdict, exitCode: verdictFor(results).exitCode}, {verdict: "failed", exitCode: EXIT.failed});
    pids = readPids(pidFile);
    assert.ok(pids, "the hung fixture must record its process and child");
    await waitFor(() => !isAlive(pids.parent) && !isAlive(pids.child), {message: "the hung process group to die"});
    const log = fs.readFileSync(path.join(logDir, "tool--hang.log"), "utf8");
    assert.match(log, /step timed out after 1s; terminating process group/);
  } finally {
    killPids([pids?.parent, pids?.child]);
    fs.rmSync(root, {recursive: true, force: true});
  }
});

test("a timed-out step still kills a SIGTERM-ignoring descendant after its parent exits", async () => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), "runner-timeout-descendant-"));
  const logDir = path.join(root, "logs");
  const pidFile = path.join(root, "pids.json");
  const script = writeHangFixture(root, pidFile, {ignoreParentTerm: false});
  let pids = null;
  try {
    const checks = [{id: "tool:hang", subsystem: "tool", label: "hung", requires: [], steps: [{cwd: root, argv: [process.execPath, script, pidFile], timeoutMs: 800}]}];
    const results = await runChecks({checks, mode: "complete", repoRoot: root, logDir, probes: {}, jobs: 1, killGraceMs: 150});
    assert.equal(results[0].status, "failed");
    assert.match(results[0].reason, /exited 124 \(timed out after 800ms\)/);
    pids = readPids(pidFile);
    assert.ok(pids, "the hung fixture must record its process and child");
    await waitFor(() => !isAlive(pids.child), {message: "the descendant to die after the parent exits"});
  } finally {
    killPids([pids?.parent, pids?.child]);
    fs.rmSync(root, {recursive: true, force: true});
  }
});

test("a timed-out preparation makes the check incomplete, names the timeout, and kills its process group", async () => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), "runner-prepare-timeout-"));
  const logDir = path.join(root, "logs");
  const pidFile = path.join(root, "pids.json");
  const script = writeHangFixture(root, pidFile);
  let pids = null;
  try {
    const checks = [{
      id: "tool:prepare",
      subsystem: "tool",
      label: "preparation",
      requires: [],
      prepare: [{cwd: root, argv: [process.execPath, script, pidFile], timeoutMs: 1000}],
      steps: [{cwd: root, argv: ["never-run"]}],
    }];
    const results = await runChecks({checks, mode: "complete", repoRoot: root, logDir, probes: {}, jobs: 1, killGraceMs: 100});
    const result = results[0];
    assert.equal(result.status, "incomplete");
    assert.match(result.reason, /^could not prepare: .* exited 124: timed out after 1s \(log: /);
    assert.ok(result.reason.includes(script), "the preparation failure must name the timed-out command");
    assert.equal(verdictFor(results).exitCode, EXIT.incomplete);
    pids = readPids(pidFile);
    assert.ok(pids, "the hung preparation must record its process and child");
    await waitFor(() => !isAlive(pids.parent) && !isAlive(pids.child), {message: "the hung preparation group to die"});
  } finally {
    killPids([pids?.parent, pids?.child]);
    fs.rmSync(root, {recursive: true, force: true});
  }
});

for (const signal of ["SIGINT", "SIGTERM"]) {
  test(`${signal} cancellation kills the active process group, fails pending checks, and returns a failed verdict`, async () => {
    const root = fs.mkdtempSync(path.join(os.tmpdir(), "runner-cancel-"));
    const logDir = path.join(root, "logs");
    const pidFile = path.join(root, "pids.json");
    const script = writeHangFixture(root, pidFile);
    const driver = path.join(root, "driver.mjs");
    const runnerUrl = pathToFileURL(path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..", "checks", "runner.mjs")).href;
    fs.writeFileSync(driver, [
      `import {formatResult, runChecks, verdictFor} from ${JSON.stringify(runnerUrl)};`,
      "const [logDir, pidFile, script, root] = process.argv.slice(2);",
      "const checks = [",
      '  {id: "tool:hang", subsystem: "tool", label: "hung", requires: [], steps: [{cwd: root, argv: [process.execPath, script, pidFile], timeoutMs: 30000}]},',
      '  {id: "tool:pending", subsystem: "tool", label: "pending", requires: [], steps: [{cwd: root, argv: ["never-run"]}]},',
      "];",
      'const results = await runChecks({checks, mode: "complete", repoRoot: root, logDir, probes: {}, jobs: 1, killGraceMs: 100});',
      "for (const result of results) process.stdout.write(`${formatResult(result)}\\n`);",
      "const verdict = verdictFor(results);",
      "process.stdout.write(`Verdict: ${verdict.verdict} ${verdict.exitCode}\\n`);",
      "process.exitCode = verdict.exitCode;",
    ].join("\n"));
    let driverProcess = null;
    let pids = null;
    try {
      driverProcess = spawn(process.execPath, [driver, logDir, pidFile, script, root], {cwd: root, stdio: ["ignore", "pipe", "pipe"]});
      let stdout = "";
      let stderr = "";
      driverProcess.stdout.on("data", (chunk) => {
        stdout += chunk;
      });
      driverProcess.stderr.on("data", (chunk) => {
        stderr += chunk;
      });
      const exited = new Promise((resolve) => driverProcess.once("close", (code, closeSignal) => resolve({code, closeSignal})));
      await waitFor(() => readPids(pidFile), {message: `${signal} driver to start its hung step`});
      pids = readPids(pidFile);
      driverProcess.kill(signal);
      const outcome = await withTimeout(exited, 5000, `${signal} driver exit`);
      assert.equal(outcome.code, 1, `driver stdout: ${stdout}\ndriver stderr: ${stderr}`);
      assert.equal(outcome.closeSignal, null);
      assert.match(stdout, /FAIL\s+tool:hang/);
      assert.match(stdout, new RegExp(`exited ${signal === "SIGINT" ? 130 : 143} \\(cancelled by ${signal}\\)`));
      assert.match(stdout, /FAIL\s+tool:pending/);
      assert.match(stdout, new RegExp(`cancelled by ${signal} before this check started`));
      assert.match(stdout, /Verdict: failed 1/);
      await waitFor(() => !isAlive(pids.parent) && !isAlive(pids.child), {message: `the cancelled ${signal} process group to die`});
    } finally {
      if (driverProcess && driverProcess.exitCode === null && driverProcess.signalCode === null) driverProcess.kill("SIGKILL");
      killPids([pids?.parent, pids?.child]);
      fs.rmSync(root, {recursive: true, force: true});
    }
  });
}

/** A command that ends itself with SIGTERM: the runner is not signaled; the child's own signal is what another process would send. */
const selfTerminating = (cwd) => ({cwd, argv: [process.execPath, "-e", "process.kill(process.pid, 'SIGTERM')"]});

test("a step that an outside signal ends fails its check, names the signal, and stops its later steps", async () => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), "runner-external-step-"));
  const marker = path.join(root, "later-step-ran");
  try {
    const checks = [{id: "tool:external", subsystem: "tool", label: "external", requires: [], steps: [
      selfTerminating(root),
      {cwd: root, argv: [process.execPath, "-e", `require("node:fs").writeFileSync(${JSON.stringify(marker)}, "")`]},
    ]}];
    const results = await runChecks({checks, mode: "complete", repoRoot: root, logDir: path.join(root, "logs"), probes: {}, jobs: 1});
    assert.equal(results[0].status, "failed");
    assert.match(results[0].reason, /^step 1 of 2 exited 143 \(cancelled by an external SIGTERM\): /);
    assert.equal(verdictFor(results).exitCode, EXIT.failed);
    assert.equal(fs.existsSync(marker), false, "a failed step stops the check's later steps");
  } finally {
    fs.rmSync(root, {recursive: true, force: true});
  }
});

test("a preparation that an outside signal ends makes its check incomplete rather than failed, names the signal, and runs no step", async () => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), "runner-external-prepare-"));
  const marker = path.join(root, "step-ran");
  try {
    const checks = [{
      id: "tool:external-prepare",
      subsystem: "tool",
      label: "external preparation",
      requires: [],
      prepare: [selfTerminating(root)],
      steps: [{cwd: root, argv: [process.execPath, "-e", `require("node:fs").writeFileSync(${JSON.stringify(marker)}, "")`]}],
    }];
    const results = await runChecks({checks, mode: "complete", repoRoot: root, logDir: path.join(root, "logs"), probes: {}, jobs: 1});
    assert.equal(results[0].status, "incomplete");
    assert.match(results[0].reason, /^could not prepare: .* exited 143: cancelled by an external SIGTERM \(log: /);
    assert.equal(verdictFor(results).exitCode, EXIT.incomplete);
    assert.equal(fs.existsSync(marker), false, "an incomplete preparation runs no step");
  } finally {
    fs.rmSync(root, {recursive: true, force: true});
  }
});

test("a step fails when an outside signal ends a background child holding stdout after its direct process exits 0", async () => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), "runner-background-step-"));
  const pidFile = path.join(root, "pids.json");
  const marker = path.join(root, "later-step-ran");
  const script = writeBackgroundExitFixture(root, pidFile);
  let pids = null;
  try {
    const checks = [{id: "tool:background", subsystem: "tool", label: "background", requires: [], steps: [
      {cwd: root, argv: [process.execPath, script, pidFile], timeoutMs: 10000},
      {cwd: root, argv: [process.execPath, "-e", `require("node:fs").writeFileSync(${JSON.stringify(marker)}, "")`]},
    ]}];
    const running = runChecks({checks, mode: "complete", repoRoot: root, logDir: path.join(root, "logs"), probes: {}, jobs: 1, killGraceMs: 100});
    await waitFor(() => {
      pids = readPids(pidFile);
      return pids !== null && !isAlive(pids.parent);
    }, {message: "the direct process to exit and leave its background child"});
    await delay(100);
    process.kill(pids.child, "SIGTERM");
    const results = await withTimeout(running, 5000, "background step result");
    assert.equal(results[0].status, "failed");
    assert.match(results[0].reason, /^step 1 of 2 exited 1 \(background descendant ended/);
    assert.equal(verdictFor(results).exitCode, EXIT.failed);
    assert.equal(fs.existsSync(marker), false, "a failed step stops the check's later steps");
    await waitFor(() => !isAlive(pids.child), {message: "the background child to die"});
  } finally {
    killPids([pids?.parent, pids?.child]);
    fs.rmSync(root, {recursive: true, force: true});
  }
});

test("a preparation is incomplete when an outside signal ends a background child holding stdout after its direct process exits 0", async () => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), "runner-background-prepare-"));
  const pidFile = path.join(root, "pids.json");
  const marker = path.join(root, "step-ran");
  const script = writeBackgroundExitFixture(root, pidFile);
  let pids = null;
  try {
    const checks = [{
      id: "tool:background-prepare",
      subsystem: "tool",
      label: "background preparation",
      requires: [],
      prepare: [{cwd: root, argv: [process.execPath, script, pidFile], timeoutMs: 10000}],
      steps: [{cwd: root, argv: [process.execPath, "-e", `require("node:fs").writeFileSync(${JSON.stringify(marker)}, "")`]}],
    }];
    const running = runChecks({checks, mode: "complete", repoRoot: root, logDir: path.join(root, "logs"), probes: {}, jobs: 1, killGraceMs: 100});
    await waitFor(() => {
      pids = readPids(pidFile);
      return pids !== null && !isAlive(pids.parent);
    }, {message: "the direct preparation process to exit and leave its background child"});
    await delay(100);
    process.kill(pids.child, "SIGTERM");
    const results = await withTimeout(running, 5000, "background preparation result");
    assert.equal(results[0].status, "incomplete");
    assert.match(results[0].reason, /^could not prepare: .* exited 1: background descendant ended/);
    assert.equal(verdictFor(results).exitCode, EXIT.incomplete);
    assert.equal(fs.existsSync(marker), false, "an incomplete preparation runs no step");
    await waitFor(() => !isAlive(pids.child), {message: "the background child to die"});
  } finally {
    killPids([pids?.parent, pids?.child]);
    fs.rmSync(root, {recursive: true, force: true});
  }
});

test("a signaled direct process is not masked into a timeout while a descendant holds stdout", async () => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), "runner-signaled-parent-"));
  const pidFile = path.join(root, "pids.json");
  const marker = path.join(root, "later-step-ran");
  const script = writeSignaledParentFixture(root, pidFile);
  let pids = null;
  try {
    const checks = [{id: "tool:signaled", subsystem: "tool", label: "signaled", requires: [], steps: [
      {cwd: root, argv: [process.execPath, script, pidFile], timeoutMs: 200},
      {cwd: root, argv: [process.execPath, "-e", `require("node:fs").writeFileSync(${JSON.stringify(marker)}, "")`]},
    ]}];
    const running = runChecks({checks, mode: "complete", repoRoot: root, logDir: path.join(root, "logs"), probes: {}, jobs: 1, killGraceMs: 400});
    await waitFor(() => {
      pids = readPids(pidFile);
      return pids !== null;
    }, {message: "the signaled parent fixture to start"});
    process.kill(pids.parent, "SIGTERM");
    const results = await withTimeout(running, 5000, "signaled parent result");
    assert.equal(results[0].status, "failed");
    assert.match(results[0].reason, /^step 1 of 2 exited 143 \(cancelled by an external SIGTERM\): /);
    assert.doesNotMatch(results[0].reason, /timed out|exited 124/);
    assert.equal(verdictFor(results).exitCode, EXIT.failed);
    assert.equal(fs.existsSync(marker), false, "a failed step stops the check's later steps");
    await waitFor(() => !isAlive(pids.parent) && !isAlive(pids.child), {message: "the signaled process group to die"});
  } finally {
    killPids([pids?.parent, pids?.child]);
    fs.rmSync(root, {recursive: true, force: true});
  }
});

test("a wrapper that exits 143 after an outside signal ends its grandchild is reported as an external SIGTERM cancellation", async () => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), "runner-wrapper-signal-"));
  const pidFile = path.join(root, "pids.json");
  const marker = path.join(root, "later-step-ran");
  const script = writeWrapperFixture(root, pidFile);
  let pids = null;
  try {
    const checks = [{id: "tool:wrapper", subsystem: "tool", label: "wrapper", requires: [], steps: [
      {cwd: root, argv: [process.execPath, script, pidFile], timeoutMs: 10000},
      {cwd: root, argv: [process.execPath, "-e", `require("node:fs").writeFileSync(${JSON.stringify(marker)}, "")`]},
    ]}];
    const running = runChecks({checks, mode: "complete", repoRoot: root, logDir: path.join(root, "logs"), probes: {}, jobs: 1, killGraceMs: 100});
    await waitFor(() => {
      pids = readPids(pidFile);
      return pids !== null;
    }, {message: "the wrapper fixture to start its grandchild"});
    process.kill(pids.child, "SIGTERM");
    const results = await withTimeout(running, 5000, "wrapper signal result");
    assert.equal(results[0].status, "failed");
    assert.match(results[0].reason, /^step 1 of 2 exited 143 \(cancelled by an external SIGTERM\): /);
    assert.equal(verdictFor(results).exitCode, EXIT.failed);
    assert.equal(fs.existsSync(marker), false, "a failed step stops the check's later steps");
    await waitFor(() => !isAlive(pids.parent) && !isAlive(pids.child), {message: "the wrapper process group to die"});
  } finally {
    killPids([pids?.parent, pids?.child]);
    fs.rmSync(root, {recursive: true, force: true});
  }
});

test("a background child with redirected stdout still fails the step when an outside signal ends it", async () => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), "runner-background-redirected-"));
  const pidFile = path.join(root, "pids.json");
  const marker = path.join(root, "later-step-ran");
  const script = writeBackgroundExitFixture(root, pidFile, {backgroundStdio: "ignore"});
  let pids = null;
  try {
    const checks = [{id: "tool:redirected", subsystem: "tool", label: "redirected", requires: [], steps: [
      {cwd: root, argv: [process.execPath, script, pidFile], timeoutMs: 10000},
      {cwd: root, argv: [process.execPath, "-e", `require("node:fs").writeFileSync(${JSON.stringify(marker)}, "")`]},
    ]}];
    const running = runChecks({checks, mode: "complete", repoRoot: root, logDir: path.join(root, "logs"), probes: {}, jobs: 1, killGraceMs: 100});
    await waitFor(() => {
      pids = readPids(pidFile);
      return pids !== null && !isAlive(pids.parent);
    }, {message: "the direct process to exit and leave its redirected child"});
    await delay(100);
    process.kill(pids.child, "SIGTERM");
    const results = await withTimeout(running, 5000, "redirected background step result");
    assert.equal(results[0].status, "failed");
    assert.match(results[0].reason, /^step 1 of 2 exited 1 \(background descendant ended/);
    assert.equal(verdictFor(results).exitCode, EXIT.failed);
    assert.equal(fs.existsSync(marker), false, "a failed step stops the check's later steps");
    await waitFor(() => !isAlive(pids.child), {message: "the redirected background child to die"});
  } finally {
    killPids([pids?.parent, pids?.child]);
    fs.rmSync(root, {recursive: true, force: true});
  }
});

for (const signal of ["SIGINT", "SIGTERM"]) {
  test(`${signal} to the runner during a non-zero preparation's descendant wait fails the preparation and kills its group`, async () => {
    const root = fs.mkdtempSync(path.join(os.tmpdir(), "runner-cancel-nonzero-prepare-"));
    const logDir = path.join(root, "logs");
    const pidFile = path.join(root, "pids.json");
    const script = writeNonZeroExitFixture(root, pidFile);
    const driver = path.join(root, "driver.mjs");
    const runnerUrl = pathToFileURL(path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..", "checks", "runner.mjs")).href;
    fs.writeFileSync(driver, [
      `import {formatResult, runChecks, verdictFor} from ${JSON.stringify(runnerUrl)};`,
      "const [logDir, pidFile, script, root] = process.argv.slice(2);",
      "const checks = [{",
      '  id: "tool:nonzero-prepare",',
      '  subsystem: "tool",',
      '  label: "nonzero preparation",',
      "  requires: [],",
      '  prepare: [{cwd: root, argv: [process.execPath, script, pidFile], timeoutMs: 30000}],',
      '  steps: [{cwd: root, argv: ["never-run"]}],',
      "}];",
      'const results = await runChecks({checks, mode: "complete", repoRoot: root, logDir, probes: {}, jobs: 1, killGraceMs: 500});',
      "for (const result of results) process.stdout.write(`${formatResult(result)}\\n`);",
      "const verdict = verdictFor(results);",
      "process.stdout.write(`Verdict: ${verdict.verdict} ${verdict.exitCode}\\n`);",
      "process.exitCode = verdict.exitCode;",
    ].join("\n"));
    let driverProcess = null;
    let pids = null;
    try {
      driverProcess = spawn(process.execPath, [driver, logDir, pidFile, script, root], {cwd: root, stdio: ["ignore", "pipe", "pipe"]});
      let stdout = "";
      let stderr = "";
      driverProcess.stdout.on("data", (chunk) => {
        stdout += chunk;
      });
      driverProcess.stderr.on("data", (chunk) => {
        stderr += chunk;
      });
      const exited = new Promise((resolve) => driverProcess.once("close", (code, closeSignal) => resolve({code, closeSignal})));
      await waitFor(() => {
        pids = readPids(pidFile);
        return pids !== null && !isAlive(pids.parent);
      }, {message: `${signal} driver to start its non-zero preparation`});
      driverProcess.kill(signal);
      const outcome = await withTimeout(exited, 5000, `${signal} driver exit`);
      assert.equal(outcome.code, 1, `driver stdout: ${stdout}\ndriver stderr: ${stderr}`);
      assert.equal(outcome.closeSignal, null);
      assert.match(stdout, /FAIL\s+tool:nonzero-prepare/);
      assert.match(stdout, new RegExp(`cancelled by ${signal} during preparation`));
      assert.match(stdout, /Verdict: failed 1/);
      await waitFor(() => !isAlive(pids.child), {message: `the cancelled ${signal} preparation descendant to die`});
    } finally {
      if (driverProcess && driverProcess.exitCode === null && driverProcess.signalCode === null) driverProcess.kill("SIGKILL");
      killPids([pids?.parent, pids?.child]);
      fs.rmSync(root, {recursive: true, force: true});
    }
  });
}

test("SIGTERM to the runner during a non-zero step's descendant wait fails the step as cancelled and kills its group", async () => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), "runner-cancel-nonzero-step-"));
  const logDir = path.join(root, "logs");
  const pidFile = path.join(root, "pids.json");
  const marker = path.join(root, "later-step-ran");
  const script = writeNonZeroExitFixture(root, pidFile);
  const driver = path.join(root, "driver.mjs");
  const runnerUrl = pathToFileURL(path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..", "checks", "runner.mjs")).href;
  fs.writeFileSync(driver, [
    `import {formatResult, runChecks, verdictFor} from ${JSON.stringify(runnerUrl)};`,
    "const [logDir, pidFile, script, root, marker] = process.argv.slice(2);",
    "const checks = [{",
    '  id: "tool:nonzero-step",',
    '  subsystem: "tool",',
    '  label: "nonzero step",',
    "  requires: [],",
    '  steps: [{cwd: root, argv: [process.execPath, script, pidFile], timeoutMs: 30000},',
    '    {cwd: root, argv: [process.execPath, "-e", `require("node:fs").writeFileSync(${JSON.stringify(marker)}, "")`]}],',
    "}];",
    'const results = await runChecks({checks, mode: "complete", repoRoot: root, logDir, probes: {}, jobs: 1, killGraceMs: 500});',
    "for (const result of results) process.stdout.write(`${formatResult(result)}\\n`);",
    "const verdict = verdictFor(results);",
    "process.stdout.write(`Verdict: ${verdict.verdict} ${verdict.exitCode}\\n`);",
    "process.exitCode = verdict.exitCode;",
  ].join("\n"));
  let driverProcess = null;
  let pids = null;
  try {
    driverProcess = spawn(process.execPath, [driver, logDir, pidFile, script, root, marker], {cwd: root, stdio: ["ignore", "pipe", "pipe"]});
    let stdout = "";
    let stderr = "";
    driverProcess.stdout.on("data", (chunk) => {
      stdout += chunk;
    });
    driverProcess.stderr.on("data", (chunk) => {
      stderr += chunk;
    });
    const exited = new Promise((resolve) => driverProcess.once("close", (code, closeSignal) => resolve({code, closeSignal})));
    await waitFor(() => {
      pids = readPids(pidFile);
      return pids !== null && !isAlive(pids.parent);
    }, {message: "the SIGTERM step driver to start its non-zero step"});
    driverProcess.kill("SIGTERM");
    const outcome = await withTimeout(exited, 5000, "SIGTERM step driver exit");
    assert.equal(outcome.code, 1, `driver stdout: ${stdout}\ndriver stderr: ${stderr}`);
    assert.equal(outcome.closeSignal, null);
    assert.match(stdout, /FAIL\s+tool:nonzero-step/);
    assert.match(stdout, /exited 143 \(cancelled by SIGTERM\)/);
    assert.match(stdout, /Verdict: failed 1/);
    assert.equal(fs.existsSync(marker), false, "a cancelled step stops the check's later steps");
    await waitFor(() => !isAlive(pids.child), {message: "the cancelled preparation-style step descendant to die"});
  } finally {
    if (driverProcess && driverProcess.exitCode === null && driverProcess.signalCode === null) driverProcess.kill("SIGKILL");
    killPids([pids?.parent, pids?.child]);
    fs.rmSync(root, {recursive: true, force: true});
  }
});

test("a plain non-zero exit with a lingering descendant is still reported as a timeout", async () => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), "runner-nonzero-timeout-"));
  const pidFile = path.join(root, "pids.json");
  const script = writeNonZeroExitFixture(root, pidFile);
  let pids = null;
  try {
    const checks = [{id: "tool:nonzero-timeout", subsystem: "tool", label: "nonzero timeout", requires: [], steps: [
      {cwd: root, argv: [process.execPath, script, pidFile], timeoutMs: 200},
    ]}];
    const results = await withTimeout(
      runChecks({checks, mode: "complete", repoRoot: root, logDir: path.join(root, "logs"), probes: {}, jobs: 1, killGraceMs: 400}),
      5000,
      "plain non-zero timeout result",
    );
    assert.equal(results[0].status, "failed");
    assert.match(results[0].reason, /^step 1 of 1 exited 124 \(timed out after 200ms\): /);
    assert.equal(verdictFor(results).exitCode, EXIT.failed);
    pids = readPids(pidFile);
    assert.ok(pids, "the non-zero fixture must record its process and child");
    await waitFor(() => !isAlive(pids.parent) && !isAlive(pids.child), {message: "the timed-out non-zero process group to die"});
  } finally {
    killPids([pids?.parent, pids?.child]);
    fs.rmSync(root, {recursive: true, force: true});
  }
});

test("a plain non-zero exit whose descendant ends before the timeout keeps the direct exit status", async () => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), "runner-nonzero-descendant-"));
  const pidFile = path.join(root, "pids.json");
  const script = writeNonZeroExitFixture(root, pidFile, {ignoreDescendantTerm: false});
  let pids = null;
  try {
    const checks = [{id: "tool:nonzero-descendant", subsystem: "tool", label: "nonzero descendant", requires: [], steps: [
      {cwd: root, argv: [process.execPath, script, pidFile], timeoutMs: 2000},
    ]}];
    const running = runChecks({checks, mode: "complete", repoRoot: root, logDir: path.join(root, "logs"), probes: {}, jobs: 1, killGraceMs: 100});
    await waitFor(() => {
      pids = readPids(pidFile);
      return pids !== null && !isAlive(pids.parent);
    }, {message: "the non-zero direct process to exit and leave its descendant"});
    process.kill(pids.child, "SIGTERM");
    const results = await withTimeout(running, 5000, "non-zero descendant result");
    assert.equal(results[0].status, "failed");
    assert.match(results[0].reason, /^step 1 of 1 exited 1: /);
    assert.doesNotMatch(results[0].reason, /timed out|exited 124/);
    assert.equal(verdictFor(results).exitCode, EXIT.failed);
    await waitFor(() => !isAlive(pids.child), {message: "the descendant to die"});
  } finally {
    killPids([pids?.parent, pids?.child]);
    fs.rmSync(root, {recursive: true, force: true});
  }
});

test("a check's clear removes stale generated output before its preparation and steps run, and its log names what was removed", async () => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), "runner-clear-"));
  const logDir = path.join(root, "logs");
  const stale = path.join(root, "app", ".next", "types", "app", "projects", "page.ts");
  try {
    fs.mkdirSync(path.dirname(stale), {recursive: true});
    fs.writeFileSync(stale, "import type * as removed from '../../../../app/projects/page.js';\n");
    const seen = [];
    const exec = async ({argv}) => {
      seen.push([argv[0], fs.existsSync(stale)]);
      return {status: 0, output: ""};
    };
    const lines = [];
    const checks = [{
      id: "tool:types",
      subsystem: "tool",
      label: "types",
      requires: [],
      clear: ["app/.next/types"],
      prepare: [{cwd: root, argv: ["regenerate"]}],
      steps: [{cwd: root, argv: ["typecheck"]}],
    }];
    const results = await runChecks({checks, mode: "complete", repoRoot: root, logDir, probes: {}, exec, log: (line) => lines.push(line)});
    assert.equal(results[0].status, "passed");
    assert.deepEqual(seen, [["regenerate", false], ["typecheck", false]], "the stale output is gone before the preparation and every step");
    assert.equal(fs.existsSync(path.join(root, "app", ".next", "types")), false);
    assert.ok(lines.includes("  removed generated output: app/.next/types"), "the run output names the cleared output");
    assert.match(fs.readFileSync(path.join(logDir, "tool--types.log"), "utf8"), /removed generated output: app\/\.next\/types/);
  } finally {
    fs.rmSync(root, {recursive: true, force: true});
  }
});

test("a clear path outside the repository is refused, the check is incomplete, and nothing outside the repository is removed", async () => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), "runner-clear-root-"));
  const outside = `${root}-outside`;
  try {
    fs.mkdirSync(outside, {recursive: true});
    fs.writeFileSync(path.join(outside, "keep.txt"), "keep\n");
    const checks = [{id: "tool:escape", subsystem: "tool", label: "escape", requires: [], clear: [`../${path.basename(outside)}`], steps: [{cwd: root, argv: ["never-run"]}]}];
    const {exec, calls} = recordingExec();
    const results = await runChecks({checks, mode: "complete", repoRoot: root, logDir: path.join(root, "logs"), probes: {}, exec});
    assert.equal(results[0].status, "incomplete");
    assert.match(results[0].reason, /^could not clear generated output \.\.\/.+: \.\.\/.+ is outside the repository \(log: /);
    assert.deepEqual(calls, [], "no step runs when a clear is refused");
    assert.equal(fs.readFileSync(path.join(outside, "keep.txt"), "utf8"), "keep\n");
  } finally {
    fs.rmSync(root, {recursive: true, force: true});
    fs.rmSync(outside, {recursive: true, force: true});
  }
});

test("clearGeneratedOutput refuses the repository itself and any path that leaves it, and reports whether anything was removed", () => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), "runner-clear-unit-"));
  try {
    assert.throws(() => clearGeneratedOutput(root, "."), /outside the repository/);
    assert.throws(() => clearGeneratedOutput(root, "../elsewhere"), /outside the repository/);
    assert.equal(clearGeneratedOutput(root, "absent/.next/types"), false);
    fs.mkdirSync(path.join(root, ".next", "types"), {recursive: true});
    assert.equal(clearGeneratedOutput(root, ".next/types"), true);
    assert.equal(fs.existsSync(path.join(root, ".next")), true, "only the named output is removed");
  } finally {
    fs.rmSync(root, {recursive: true, force: true});
  }
});

test("a Python step that writes bytecode under the check's cache prefix leaves no __pycache__ in the source tree", async (t) => {
  if (spawnSync("python3", ["--version"]).status !== 0) {
    t.skip("python3 is needed to run this step");
    return;
  }
  const root = fs.mkdtempSync(path.join(os.tmpdir(), "runner-pycache-"));
  try {
    fs.mkdirSync(path.join(root, "pkg"));
    fs.writeFileSync(path.join(root, "pkg", "mod.py"), "VALUE = 1\n");
    const prefix = path.join(root, ".cache", "checks", "pycache");
    const checks = [{
      id: "tool:python",
      subsystem: "tool",
      label: "python",
      requires: [],
      steps: [{cwd: root, argv: ["python3", "-c", "import pkg.mod"], env: {PYTHONPYCACHEPREFIX: prefix, PYTHONDONTWRITEBYTECODE: null}}],
    }];
    const results = await runChecks({checks, mode: "complete", repoRoot: root, logDir: path.join(root, ".cache", "checks"), probes: {}, jobs: 1});
    assert.equal(results[0].status, "passed", results[0].reason);
    assert.equal(fs.existsSync(path.join(root, "pkg", "__pycache__")), false, "no bytecode is written into the source tree");
    assert.ok(fs.readdirSync(prefix, {recursive: true}).some((name) => String(name).endsWith(".pyc")), "the bytecode is written under the prefix");
  } finally {
    fs.rmSync(root, {recursive: true, force: true});
  }
});
