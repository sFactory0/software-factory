// Tiers, bounded concurrency, change-based on-demand selection and the timing lines of a run (ADR 0187 amendment).
import {test} from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import {fileURLToPath} from "node:url";
import {developerChecks} from "./registry.mjs";
import {selectOnDemand, subsystemOf} from "./selection.mjs";
import {runChecks, tierSummary} from "./runner.mjs";
import {parseArguments, tiersFor} from "../check.mjs";

const repoRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..", "..");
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

test("arguments: flags, names, jobs and base are read, and usage mistakes are named", () => {
  const parsed = parseArguments(["--regular", "--on-demand", "--jobs", "2", "--base", "origin/main", "docs"]);
  assert.deepEqual(parsed.options, {regular: true, onDemand: true, list: false, jobs: 2, base: "origin/main"});
  assert.deepEqual(parsed.names, ["docs"]);
  assert.match(parseArguments(["--jobs", "0"]).error, /--jobs needs a whole number/);
  assert.match(parseArguments(["--base"]).error, /--base needs a value/);
  assert.match(parseArguments(["--nope"]).error, /Unknown option --nope/);
});

test("a tier flag picks its tiers, and no flag picks every tier", () => {
  assert.deepEqual(tiersFor({regular: true, onDemand: false}), ["regular"]);
  assert.deepEqual(tiersFor({regular: false, onDemand: true}), ["ondemand"]);
  assert.deepEqual(tiersFor({regular: true, onDemand: true}), ["regular", "ondemand"]);
  assert.equal(tiersFor({regular: false, onDemand: false}), null);
});

const fixture = [
  {id: "s:native", subsystem: "sandboxes", tier: "ondemand", paths: ["sandboxes/sandbox/t3", "sandboxes/tests/test_t3"]},
  {id: "s:docker", subsystem: "sandboxes", tier: "ondemand", paths: ["sandboxes/automation-runtime/"]},
  {id: "d:build", subsystem: "dashboard", tier: "ondemand", paths: ["dashboard/"]},
  {id: "s:pytest", subsystem: "sandboxes", tier: "regular"},
];

test("a file under a check's path selects only the checks that claim it", () => {
  const {selected, unowned, shared} = selectOnDemand(fixture, ["sandboxes/sandbox/t3_connect/client.py"]);
  assert.deepEqual([...selected.keys()], ["s:native"]);
  assert.deepEqual({unowned, shared}, {unowned: [], shared: []});
});

test("a sandboxes file that no section claims selects every on-demand check of its subsystem, never the dashboard", () => {
  const {selected} = selectOnDemand(fixture, ["sandboxes/sandbox/projects/cli.py"]);
  assert.deepEqual([...selected.keys()].sort(), ["s:docker", "s:native"]);
});

test("a dashboard file selects the dashboard build and nothing in sandboxes", () => {
  assert.deepEqual([...selectOnDemand(fixture, ["dashboard/apps/web/app/page.tsx"]).selected.keys()], ["d:build"]);
});

test("a shared file selects every on-demand check, and a file outside every subsystem is reported as unowned", () => {
  const shared = selectOnDemand(fixture, ["package.json"]);
  assert.deepEqual([...shared.selected.keys()].sort(), ["d:build", "s:docker", "s:native"]);
  assert.deepEqual(shared.shared, ["package.json"]);
  const docs = selectOnDemand(fixture, ["readme.md", "testing.md"]);
  assert.equal(docs.selected.size, 0);
  assert.deepEqual(docs.unowned, ["readme.md", "testing.md"]);
});

test("the regular tier is never selected by a change", () => {
  assert.equal(selectOnDemand(fixture, ["sandboxes/sandbox/t3.py", "dashboard/x.ts"]).selected.has("s:pytest"), false);
});

test("subsystemOf matches whole directory names, so dashboard-deployer is not dashboard", () => {
  assert.equal(subsystemOf("dashboard-deployer/app.tsx"), "dashboard-deployer");
  assert.equal(subsystemOf("dashboard/app.tsx"), "dashboard");
  assert.equal(subsystemOf("readme.md"), null);
});

test("every on-demand check of the real registry is selected by a shared change", () => {
  const checks = developerChecks(repoRoot);
  const onDemand = checks.filter((check) => check.tier === "ondemand").map((check) => check.id).sort();
  assert.deepEqual([...selectOnDemand(checks, ["pyproject.toml"]).selected.keys()].sort(), onDemand);
});
