// Tiers, bounded concurrency, change-based on-demand selection and the timing lines of a run (ADR 0187 amendment).
import {test} from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import {runChecks, tierSummary} from "../checks/runner.mjs";
import {listChecks, parseArguments, tiersFor} from "../check.mjs";

const delay = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

test("checks run up to `jobs` at once, and checks that share a group never overlap", async () => {
  const logDir = fs.mkdtempSync(path.join(os.tmpdir(), "check-tiers-"));
  try {
    const checks = [
      {id: "a:one", subsystem: "a", label: "a1", requires: [], group: "shared", steps: [{cwd: "/repo", argv: ["a1"]}]},
      {id: "a:two", subsystem: "a", label: "a2", requires: [], group: "shared", steps: [{cwd: "/repo", argv: ["a2"]}]},
      {id: "b:one", subsystem: "b", label: "b1", requires: [], steps: [{cwd: "/repo", argv: ["b1"]}]},
      {id: "c:one", subsystem: "c", label: "c1", requires: [], steps: [{cwd: "/repo", argv: ["c1"]}]},
    ];
    const intervals = new Map();
    let active = 0;
    let peak = 0;
    const exec = async ({argv}) => {
      const start = Date.now();
      active += 1;
      peak = Math.max(peak, active);
      await delay(30);
      active -= 1;
      intervals.set(argv[0], {start, end: Date.now()});
      return {status: 0, output: ""};
    };
    const results = await runChecks({checks, mode: "complete", repoRoot: "/repo", logDir, probes: {}, exec, jobs: 3});
    assert.deepEqual(results.map((result) => result.id), ["a:one", "a:two", "b:one", "c:one"], "results keep declaration order");
    assert.ok(peak <= 3, `at most jobs run at once, saw ${peak}`);
    assert.ok(peak >= 2, `checks without a shared group run together, saw ${peak}`);
    const first = intervals.get("a1");
    const second = intervals.get("a2");
    assert.ok(first.end <= second.start || second.end <= first.start, "checks in one group must not overlap");
  } finally {
    fs.rmSync(logDir, {recursive: true, force: true});
  }
});

test("a check that holds several groups does not overlap any check sharing one of them", async () => {
  const logDir = fs.mkdtempSync(path.join(os.tmpdir(), "check-tiers-"));
  try {
    const checks = [
      {id: "p:one", subsystem: "p", label: "p1", requires: [], group: ["sandboxes", "docker"], steps: [{cwd: "/repo", argv: ["p1"]}]},
      {id: "q:one", subsystem: "q", label: "q1", requires: [], group: "docker", steps: [{cwd: "/repo", argv: ["q1"]}]},
      {id: "r:one", subsystem: "r", label: "r1", requires: [], group: "sandboxes", steps: [{cwd: "/repo", argv: ["r1"]}]},
    ];
    const intervals = new Map();
    const exec = async ({argv}) => {
      const start = Date.now();
      await delay(25);
      intervals.set(argv[0], {start, end: Date.now()});
      return {status: 0, output: ""};
    };
    await runChecks({checks, mode: "complete", repoRoot: "/repo", logDir, probes: {}, exec, jobs: 3});
    const overlaps = (a, b) => !(intervals.get(a).end <= intervals.get(b).start || intervals.get(b).end <= intervals.get(a).start);
    assert.equal(overlaps("p1", "q1"), false, "docker is shared");
    assert.equal(overlaps("p1", "r1"), false, "sandboxes is shared");
  } finally {
    fs.rmSync(logDir, {recursive: true, force: true});
  }
});

test("with jobs 1 the checks run one at a time in declaration order", async () => {
  const logDir = fs.mkdtempSync(path.join(os.tmpdir(), "check-tiers-"));
  try {
    const calls = [];
    const checks = ["x", "y"].map((name) => ({id: `t:${name}`, subsystem: "t", label: name, requires: [], steps: [{cwd: "/repo", argv: [name]}]}));
    await runChecks({checks, mode: "complete", repoRoot: "/repo", logDir, probes: {}, exec: async ({argv}) => (calls.push(argv[0]), {status: 0, output: ""})});
    assert.deepEqual(calls, ["x", "y"]);
  } finally {
    fs.rmSync(logDir, {recursive: true, force: true});
  }
});

test("the on-demand tier says none (0s) when no on-demand check ran, and lists a required check that could not run", () => {
  assert.deepEqual(tierSummary([{tier: "ondemand", status: "covered", ran: false}], "ondemand"), ["On-demand tests: none (0s)."]);
  const lines = tierSummary([{id: "sandboxes:docker-daemon", tier: "ondemand", status: "incomplete", ran: false, reason: "missing docker: no daemon"}], "ondemand");
  assert.deepEqual(lines, ["On-demand tests: none (0s).", "  not run: sandboxes:docker-daemon (missing docker: no daemon)"]);
});

test("the on-demand tier reports each check that ran with its elapsed and summed time", () => {
  const rows = [
    {id: "docs:build", tier: "ondemand", status: "passed", ran: true, startedAt: 1_000, finishedAt: 5_000, durationMs: 4_000},
    {id: "dashboard:build", tier: "ondemand", status: "passed", ran: true, startedAt: 2_000, finishedAt: 9_000, durationMs: 7_000},
  ];
  const [summary, ...details] = tierSummary(rows, "ondemand");
  assert.equal(summary, "On-demand tests: 2 checks ran in 8s elapsed, 11s summed over checks.");
  assert.equal(details.length, 2);
  assert.match(details[0], /^ {2}PASSED\s+docs:build\s+4s$/);
  assert.match(details[1], /^ {2}PASSED\s+dashboard:build\s+7s$/);
});

test("the regular tier names its budget and prints nothing when no regular check was selected", () => {
  assert.deepEqual(tierSummary([], "regular"), []);
  const [summary] = tierSummary([{id: "dashboard:test", tier: "regular", status: "passed", ran: true, startedAt: 0, finishedAt: 23_000, durationMs: 23_000}], "regular");
  assert.match(summary, /^Regular tests: 1 check ran in 23s elapsed, 23s summed over checks \(budget 60s\)\.$/);
});

test("the regular tier reports the 1-minute load and CPU count sampled at start, beside the unchanged budget label", () => {
  const rows = [{id: "dashboard:test", tier: "regular", status: "passed", ran: true, startedAt: 0, finishedAt: 23_000, durationMs: 23_000}];
  const [summary] = tierSummary(rows, "regular", {oneMinute: 1.76, cpus: 8});
  assert.equal(summary, "Regular tests: 1 check ran in 23s elapsed, 23s summed over checks, 1-minute load 1.76 on 8 CPUs at start (budget 60s).");
  assert.match(summary, /\(budget 60s\)\.$/, "the budget label still ends the line");
  const onDemand = [{id: "docs:build", tier: "ondemand", status: "passed", ran: true, startedAt: 0, finishedAt: 4_000, durationMs: 4_000}];
  assert.equal(tierSummary(onDemand, "ondemand", {oneMinute: 1.76, cpus: 8})[0], "On-demand tests: 1 check ran in 4s elapsed, 4s summed over checks.");
});

test("arguments: flags, names, jobs, timeouts and base are read, and usage mistakes are named", () => {
  const parsed = parseArguments(["--regular", "--on-demand", "--jobs", "2", "--base", "origin/main", "--step-timeout", "30", "--prepare-timeout", "15", "docs"]);
  assert.deepEqual(parsed.options, {
    all: false,
    regular: true,
    onDemand: true,
    list: false,
    jobs: 2,
    base: "origin/main",
    stepTimeout: 30,
    prepareTimeout: 15,
  });
  assert.deepEqual(parsed.names, ["docs"]);
  assert.equal(parseArguments(["--all"]).options.all, true);
  assert.equal(parseArguments(["--all"]).options.stepTimeout, null);
  assert.match(parseArguments(["--jobs", "0"]).error, /--jobs needs a whole number/);
  assert.match(parseArguments(["--base"]).error, /--base needs a value/);
  assert.match(parseArguments(["--step-timeout", "0"]).error, /--step-timeout needs a whole number of seconds/);
  assert.match(parseArguments(["--prepare-timeout", "1.5"]).error, /--prepare-timeout needs a whole number of seconds/);
  assert.match(parseArguments(["--nope"]).error, /Unknown option --nope/);
});

test("a tier flag picks its tiers, and no flag picks every tier", () => {
  assert.deepEqual(tiersFor({regular: true, onDemand: false}), ["regular"]);
  assert.deepEqual(tiersFor({regular: false, onDemand: true}), ["ondemand"]);
  assert.deepEqual(tiersFor({regular: true, onDemand: true}), ["regular", "ondemand"]);
  assert.equal(tiersFor({regular: false, onDemand: false}), null);
});

test("check --list names the exact setup command for each missing prerequisite", () => {
  const checks = [
    {id: "sandboxes:pytest", subsystem: "sandboxes", tier: "regular", label: "sandbox", requires: ["python-venv"], steps: [{cwd: "/repo", argv: ["pytest"]}], unitTests: {kind: "pytest", marker: null}},
    {id: "dashboard:test", subsystem: "dashboard", tier: "regular", label: "dashboard", requires: ["dashboard-dependencies"], steps: [{cwd: "/repo", argv: ["dashboard-test"]}], paths: ["dashboard/"]},
  ];
  const lines = [];
  listChecks(checks, {
    probes: {"python-venv": () => ({ok: false, detail: ".venv/bin/python is missing"}), "dashboard-dependencies": () => ({ok: false, detail: "dashboard/apps/web/node_modules/next/package.json"})},
    root: "/repo",
    write: (line = "") => lines.push(line),
  });
  const text = lines.join("\n");
  assert.match(text, /missing python-venv: .*repo-bootstrap --include python/);
  assert.match(text, /missing dashboard-dependencies: .*`pnpm install` at the repository root/);
});
