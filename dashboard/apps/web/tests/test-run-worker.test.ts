import {afterEach, beforeEach, describe, expect, it, vi} from "vitest";
import {mkdir, mkdtemp, rm, stat, symlink, writeFile} from "node:fs/promises";
import os from "node:os";
import path from "node:path";
import {workerApi, WorkerApiError} from "../scripts/test-run-worker/api.mjs";
import {suiteEnvironment, workerConfig, WorkerConfigError} from "../scripts/test-run-worker/config.mjs";
import {listArtifacts, runDirectory} from "../scripts/test-run-worker/artifacts.mjs";
import {executeRun} from "../scripts/test-run-worker/execute.mjs";

const RUN_ID = `trun_${"a".repeat(24)}`;
let roots: {state: string; reports: string};

beforeEach(async () => {
  const base = await mkdtemp(path.join(os.tmpdir(), "test-run-worker-"));
  roots = {state: path.join(base, "state"), reports: path.join(base, "reports")};
  await mkdir(roots.state, {recursive: true});
  await mkdir(roots.reports, {recursive: true});
});
afterEach(async () => {
  await rm(path.dirname(roots.state), {recursive: true, force: true});
});

const baseEnv = (): Record<string, string> => ({
  FACTORY_TESTING_BACKEND_URL: "http://127.0.0.1:9",
  WEB_UI_USERNAME: "operator",
  WEB_UI_PASSWORD: "secret",
  FACTORY_TESTING_RUNNER_IMAGE: "runner:v1",
  FACTORY_TESTING_STATE_DIR: roots.state,
  FACTORY_TESTING_REPORTS_DIR: roots.reports,
  FACTORY_TESTING_WORKER_ID: "worker-1",
  GH_ORG_NAME: "example",
});
const config = () => ({
  ...workerConfig(baseEnv(), {repoRoot: "/nonexistent"}),
  stateRoot: roots.state,
  reportsRoot: roots.reports,
  timeoutMinutes: 5,
});
const run = {id: RUN_ID, component: "automations", suite: "live-issues"};

describe("Testing Worker configuration", () => {
  it("requires the backend, credentials, runner image and directories", () => {
    for (const name of ["FACTORY_TESTING_BACKEND_URL", "WEB_UI_PASSWORD", "FACTORY_TESTING_RUNNER_IMAGE", "FACTORY_TESTING_REPORTS_DIR"]) {
      const env = baseEnv();
      delete env[name];
      expect(() => workerConfig(env, {repoRoot: "/x"})).toThrow(new RegExp(name));
    }
  });

  it("refuses overlapping state and report directories", () => {
    const env = {...baseEnv(), FACTORY_TESTING_REPORTS_DIR: path.join(roots.state, "reports")};
    expect(() => workerConfig(env, {repoRoot: "/x"})).toThrow(WorkerConfigError);
  });

  it("bounds the poll interval and the timeout", () => {
    expect(() => workerConfig({...baseEnv(), FACTORY_TESTING_POLL_SECONDS: "0"}, {repoRoot: "/x"})).toThrow(/between 1 and 300/);
    expect(() => workerConfig({...baseEnv(), FACTORY_TESTING_TIMEOUT_MINUTES: "181"}, {repoRoot: "/x"})).toThrow(/between 1 and 180/);
  });

  it("never inherits the OpenCode key from the host; only the claim supplies it", () => {
    const suiteEnv = suiteEnvironment({...baseEnv(), OPENCODE_GO_API_KEY: "host-value-must-not-pass", GH_TOKEN: "synthetic"});
    expect(suiteEnv).not.toHaveProperty("OPENCODE_GO_API_KEY");
    expect(suiteEnv).toHaveProperty("GH_TOKEN", "synthetic");
  });

  it("passes the claim's run-scoped key and the chosen selection to the suite", async () => {
    const {runEnvironment, suiteOptions} = await import("../scripts/test-run-worker/execute.mjs");
    const claimed = {id: RUN_ID, selection: {provider: "opencode", model: "opencode-go/deepseek-v4.1-flash", thought_level: "high"}, runtime_secrets: {OPENCODE_GO_API_KEY: "claim-key"}};
    expect(runEnvironment({env: {PATH: "/usr/bin"}, run: claimed})).toMatchObject({OPENCODE_GO_API_KEY: "claim-key"});
    expect(runEnvironment({env: {PATH: "/usr/bin"}, run: {id: RUN_ID}})).not.toHaveProperty("OPENCODE_GO_API_KEY");
    const options = suiteOptions({config: config(), run: claimed, env: {GH_ORG_NAME: "example"}});
    expect(options.selection).toEqual({model: "opencode-go/deepseek-v4.1-flash", thoughtLevel: "high"});
  });

  it("passes the suite only the allowlisted live credentials, never the factory login", () => {
    const env = {...baseEnv(), GH_TOKEN: "synthetic-token", PATH: "/usr/bin", UNRELATED: "x"};
    const suiteEnv = suiteEnvironment(env);
    expect(suiteEnv).toMatchObject({GH_TOKEN: "synthetic-token", PATH: "/usr/bin"});
    expect(suiteEnv).not.toHaveProperty("WEB_UI_PASSWORD");
    expect(suiteEnv).not.toHaveProperty("FACTORY_TESTING_BACKEND_URL");
    expect(suiteEnv).not.toHaveProperty("UNRELATED");
  });

  it("keeps the factory instance role so a staging run's runtime containers stay staging-scoped", () => {
    const suiteEnv = suiteEnvironment({...baseEnv(), FACTORY_INSTANCE_ROLE: "staging"});
    expect(suiteEnv).toHaveProperty("FACTORY_INSTANCE_ROLE", "staging");
    expect(suiteEnvironment(baseEnv())).not.toHaveProperty("FACTORY_INSTANCE_ROLE");
  });
});

describe("Testing Worker backend client", () => {
  it("authenticates every call and returns null when no run is queued", async () => {
    const seen: Array<{url: string; headers: Record<string, string>; body: unknown}> = [];
    const api = workerApi({
      baseUrl: "http://backend.test",
      username: "operator",
      password: "secret",
      fetchImpl: (async (url: URL | string, init?: RequestInit) => {
        seen.push({url: String(url), headers: init?.headers as Record<string, string>, body: JSON.parse(String(init?.body))});
        return new Response("null", {status: 200});
      }) as unknown as typeof fetch,
    });
    await expect(api.claim({workerId: "worker-1", leaseSeconds: 60, runnerImage: "runner:v1"})).resolves.toBeNull();
    expect(seen[0].url).toBe("http://backend.test/api/testing/worker/claim");
    expect(seen[0].headers.Authorization).toBe(`Basic ${Buffer.from("operator:secret").toString("base64")}`);
    expect(seen[0].body).toEqual({worker_id: "worker-1", lease_seconds: 60, runner_image: "runner:v1"});
  });

  it("surfaces a stale owner as a 409 error and sends a null report when none is given", async () => {
    const bodies: unknown[] = [];
    const api = workerApi({
      baseUrl: "http://backend.test",
      username: "operator",
      password: "secret",
      fetchImpl: (async (_url: URL | string, init?: RequestInit) => {
        bodies.push(JSON.parse(String(init?.body)));
        return new Response(JSON.stringify({detail: "Stale worker"}), {status: 409});
      }) as unknown as typeof fetch,
    });
    const error = await api.finish(RUN_ID, {workerId: "worker-1", outcome: "error", artifacts: []} as never).catch((caught: unknown) => caught);
    expect(error).toBeInstanceOf(WorkerApiError);
    expect(error).toMatchObject({status: 409});
    expect(bodies[0]).toMatchObject({worker_id: "worker-1", outcome: "error", report: null, artifacts: []});
  });
});

describe("Testing Worker artifacts", () => {
  it("contains each run in its own directory and rejects malformed ids", () => {
    expect(runDirectory(roots.reports, RUN_ID)).toBe(path.join(roots.reports, RUN_ID));
    expect(() => runDirectory(roots.reports, "../escape")).toThrow(/Invalid/);
    expect(() => runDirectory(roots.reports, `trun_${"0".repeat(23)}/`)).toThrow(/Invalid/);
  });

  it("lists only registered regular files and refuses symbolic links", async () => {
    const directory = runDirectory(roots.reports, RUN_ID);
    await mkdir(path.join(directory, "screenshots"), {recursive: true});
    await writeFile(path.join(directory, "report.json"), "{}");
    await writeFile(path.join(directory, "video.mp4"), "video");
    await writeFile(path.join(directory, "unregistered.txt"), "secret");
    await writeFile(path.join(directory, "target.png"), "png");
    await symlink(path.join(directory, "target.png"), path.join(directory, "screenshots", "desktop.png"));
    const listed = (await listArtifacts(directory)) as {names: string[]; bytes: Record<string, number>};
    expect(listed.names).toEqual(["report.json", "video.mp4"]);
    expect(listed.bytes["video.mp4"]).toBe(5);
  });
});

type Api = Parameters<typeof executeRun>[0]["api"];
type Call = (id: string, body: unknown) => Promise<unknown>;
function fakeApi(overrides: Partial<Record<"heartbeat" | "finish", Call>> = {}) {
  const calls: {heartbeat: unknown[]; finish: unknown[]} = {heartbeat: [], finish: []};
  const api = {
    heartbeat: overrides.heartbeat ?? (async (_id: string, body: unknown) => { calls.heartbeat.push(body); return {cancel_requested: false}; }),
    finish: overrides.finish ?? (async (_id: string, body: unknown) => { calls.finish.push(body); return {}; }),
    claim: async () => null,
  } as unknown as Api;
  return {api, calls};
}

// A fake suite that writes its artifacts into the durable report directory it was given, as the real suite does.
// The fake returns a partial report, as a test double may; the executor only reads outcome, unwound and failures.
type RunSuite = NonNullable<Parameters<typeof executeRun>[0]["runSuite"]>;
function fakeSuite(outcome: string, files: string[], {unwound = true, waitForAbort = false, onWaiting = () => {}} = {}): RunSuite {
  return (async (args: unknown) => {
    const {options, signal} = args as {options: {reportDir: string}; signal: AbortSignal};
    await mkdir(options.reportDir, {recursive: true});
    for (const file of files) await writeFile(path.join(options.reportDir, file), "data");
    if (waitForAbort) {
      await new Promise<void>((resolve) => {
        onWaiting();
        if (signal.aborted) resolve();
        else signal.addEventListener("abort", () => resolve(), {once: true});
      });
    }
    const finalOutcome = signal.aborted ? "cancelled" : outcome;
    return {outcome: finalOutcome, unwound, report: {outcome: finalOutcome, stages: [{id: "browser-journey", status: "passed"}], failures: []}};
  }) as unknown as RunSuite;
}

describe("Testing Worker run execution", () => {
  it("reports a passed run with its video and removes the temporary state", async () => {
    const {api, calls} = fakeApi();
    await mkdir(path.join(roots.state, RUN_ID), {recursive: true});
    const result = await executeRun({run, config: config(), api, env: {GH_ORG_NAME: "example"}, repoRoot: "/x", runSuite: fakeSuite("passed", ["report.json", "video.mp4"]), heartbeatSeconds: 60});
    expect(result).toMatchObject({outcome: "passed", finished: true, unwound: true});
    expect(calls.finish[0]).toMatchObject({workerId: "worker-1", outcome: "passed", artifacts: ["report.json", "video.mp4"], error: null});
    await expect(stat(path.join(roots.state, RUN_ID))).rejects.toThrow();
  });

  it("never reports passed without the recording that the backend requires", async () => {
    const {api, calls} = fakeApi();
    const result = await executeRun({run, config: config(), api, env: {GH_ORG_NAME: "example"}, repoRoot: "/x", runSuite: fakeSuite("passed", ["report.json"]), heartbeatSeconds: 60});
    expect(result.outcome).toBe("error");
    expect(calls.finish[0]).toMatchObject({outcome: "error", error: expect.stringContaining("recording")});
  });

  it("cancels the suite when a heartbeat reports a cancellation request", async () => {
    let beats = 0;
    const {api, calls} = fakeApi({
      heartbeat: async (_id: string, body: unknown) => {
        calls.heartbeat.push(body);
        beats += 1;
        return {cancel_requested: beats >= 1};
      },
    });
    let suiteWaiting!: () => void;
    const waiting = new Promise<void>((resolve) => { suiteWaiting = resolve; });
    vi.useFakeTimers();
    try {
      const pending = executeRun({run, config: config(), api, env: {GH_ORG_NAME: "example"}, repoRoot: "/x", runSuite: fakeSuite("passed", ["report.json"], {waitForAbort: true, onWaiting: suiteWaiting}), heartbeatSeconds: 0.01});
      await waiting;
      await vi.advanceTimersByTimeAsync(10);
      const result = await pending;
      expect(result.outcome).toBe("cancelled");
      expect(calls.finish[0]).toMatchObject({outcome: "cancelled"});
    } finally {
      vi.useRealTimers();
    }
  });

  it("stops and reports nothing when the lease has been taken by another owner", async () => {
    const {api, calls} = fakeApi({
      heartbeat: async () => {
        const error = new WorkerApiError("POST", "/heartbeat", 409, "Stale worker");
        throw error;
      },
    });
    let suiteWaiting!: () => void;
    const waiting = new Promise<void>((resolve) => { suiteWaiting = resolve; });
    vi.useFakeTimers();
    try {
      const pending = executeRun({run, config: config(), api, env: {GH_ORG_NAME: "example"}, repoRoot: "/x", runSuite: fakeSuite("passed", ["report.json", "video.mp4"], {waitForAbort: true, onWaiting: suiteWaiting}), heartbeatSeconds: 0.01});
      await waiting;
      await vi.advanceTimersByTimeAsync(10);
      const result = await pending;
      expect(result.finished).toBe(false);
      expect(calls.finish).toHaveLength(0);
    } finally {
      vi.useRealTimers();
    }
  });

  it("keeps the temporary state when the suite could not be confirmed unwound", async () => {
    const {api} = fakeApi();
    await mkdir(path.join(roots.state, RUN_ID), {recursive: true});
    const result = await executeRun({run, config: config(), api, env: {GH_ORG_NAME: "example"}, repoRoot: "/x", runSuite: fakeSuite("error", ["report.json"], {unwound: false}), heartbeatSeconds: 60});
    expect(result.unwound).toBe(false);
    await expect(stat(path.join(roots.state, RUN_ID))).resolves.toBeTruthy();
  });

  it("records a refused pass as an error rather than losing the outcome", async () => {
    let attempts = 0;
    const {api, calls} = fakeApi({
      finish: async (_id: string, body: unknown) => {
        attempts += 1;
        calls.finish.push(body);
        if (attempts === 1) throw new WorkerApiError("POST", "/finish", 422, "Passed runs require all required stages and artifacts");
        return {};
      },
    });
    const result = await executeRun({run, config: config(), api, env: {GH_ORG_NAME: "example"}, repoRoot: "/x", runSuite: fakeSuite("passed", ["report.json", "video.mp4"]), heartbeatSeconds: 60});
    expect(result.outcome).toBe("error");
    expect(calls.finish[1]).toMatchObject({outcome: "error"});
  });
});
