import { readFileSync } from "node:fs";
import path from "node:path";
import { createElement } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { AUTOMATION_TIMEZONE } from "@dashboard/types";
import AutomationsPage from "@/components/automations-page";
import AutomationRunsPage from "@/app/automations/runs/page";
import { createDashboard } from "@/lib/dashboard";
import {
  addAutomationModel,
  automationDraft,
  createAutomations,
  formatNextExecution,
  formatTimeZoneShort,
  parseTaskDraftPayload,
  setAutomationReasoningOption,
  switchAutomationProvider,
} from "@/lib/dashboard/automations";
import { createRoute } from "@/lib/dashboard/route";
import { deferred, renderWithDashboard } from "./support/render";

const task = {
  id: "task-1",
  revision: 2,
  name: "Nightly",
  repo: "org/repo",
  branch: "main",
  skill: "Use /state/task-inputs/review/SKILL.md",
  prompt: "Fix bugs",
  files: {},
  dockerfile: "",
  required_tools: [],
  schedule_time: "09:00",
  timezone: "Asia/Kolkata" as const,
  grace_minutes: 30,
  deadline_minutes: 90,
  models: [{ provider: "codex" as const, sign_in_id: "s-work", model: "gpt-6.2-sol", options: { reasoningEffort: "high" } }],
  enabled: false,
};
const MODELS = [
  { provider: "codex" as const, model: "gpt-6.2-sol", label: "Codex · GPT-6.2 Sol", option_key: "reasoningEffort" as const, options: ["low", "medium", "high", "xhigh", "max", "ultra"], default_option: "low" },
  { provider: "claude" as const, model: "claude-opus-5-5", label: "Claude · Opus 5.5", option_key: "effort" as const, options: ["low", "medium", "high", "xhigh", "max", "ultrathink"], default_option: "medium" },
  { provider: "antigravity" as const, model: "gemini-4-hydrogen", label: "Antigravity · Gemini 4 Hydrogen", option_key: "thought_level" as const, options: ["low", "medium", "high", "xhigh"], default_option: "xhigh" },
];
const response = (data: unknown) => Response.json(data);
const RUN_STATUSES = [
  "queued", "preparing", "running", "checking", "publishing", "awaiting_input", "cancel_requested",
  "completed", "no_change", "needs_decision", "quota_blocked", "failed", "timed_out", "cancelled",
  "interrupted", "missed", "skipped", "needs_verification", "partial",
];
const CANCELLABLE_STATUSES = ["queued", "preparing", "running", "checking", "publishing"];
const RESUMABLE_STATUSES = ["quota_blocked", "interrupted", "failed", "timed_out", "needs_verification", "partial"];

afterEach(() => vi.unstubAllGlobals());

describe("Automations module", () => {
  it("loads tasks, runs, nextRuns, credentials and sign-in choices from their endpoints", async () => {
    const request = vi.fn(async (url: string) => {
      if (url === "/api/automations") return response({ tasks: [task], runs: [], next_runs: { "task-1": "2026-12-04T09:00:00+05:30" } });
      if (url === "/api/automations/credentials") return response({ credentials: [{ id: "cred-1", repositories: ["org/repo"], revoked: false }] });
      if (url === "/api/sign-ins/eligibility?provider=codex") return response({ sign_ins: [{ id: "s-work", account_id: "a-work", name: "Work", eligible: true, reason: "eligible", state: "ready" }] });
      if (url === "/api/sign-ins/eligibility?provider=antigravity") return response({ sign_ins: [{ id: "s-google", account_id: "a-google", name: "Google", eligible: false, reason: "all_in_use", state: "ready" }] });
      return response({ sign_ins: [] });
    });
    const automations = createAutomations({ request: request as typeof fetch });
    await automations.load();
    expect(automations.snapshot().tasks).toEqual([task]);
    expect(automations.snapshot().nextRuns).toEqual({ "task-1": "2026-12-04T09:00:00+05:30" });
    expect(automations.snapshot().credentials).toHaveLength(1);
    expect(automations.snapshot().signIns.map((s) => [s.provider, s.id, s.eligible, s.reason])).toEqual([
      ["codex", "s-work", true, "eligible"],
      ["antigravity", "s-google", false, "all_in_use"],
    ]);
    const urls = request.mock.calls.map((call) => String(call[0]));
    expect(urls).toEqual(expect.arrayContaining(["/api/sign-ins/eligibility?provider=claude", "/api/sign-ins/eligibility?provider=opencode"]));
    expect(urls.some((url) => /host-sign-ins|antigravity-admin|opencode-admin/.test(url))).toBe(false);
  });

  it("offers the saved OpenCode Go Sign-in and its variant choices without exposing the key", async () => {
    const opencodeModel = {
      provider: "opencode" as const,
      model: "opencode-go/deepseek-v4.1-flash",
      label: "OpenCode Go · DeepSeek V4.1 Flash 1214",
      option_key: "variant" as const,
      options: ["low", "high", "max"],
      default_option: "high",
    };
    const request = vi.fn(async (url: string) => {
      if (url === "/api/automations") {
        return response({ tasks: [], runs: [], models: [opencodeModel] });
      }
      if (url === "/api/automations/credentials") return response({ credentials: [] });
      if (url === "/api/sign-ins/eligibility?provider=opencode") {
        return response({ sign_ins: [{ id: "s-go", account_id: "a-go", name: "Go key", eligible: true, reason: "eligible", state: "ready" }] });
      }
      return response({ sign_ins: [] });
    });
    const automations = createAutomations({ request: request as typeof fetch });
    await automations.load();

    expect(automations.snapshot().models).toEqual([opencodeModel]);
    const opencode = automations.snapshot().signIns.find(
      (signIn) => signIn.provider === "opencode",
    );
    expect(opencode).toMatchObject({ id: "s-go", eligible: true, name: "Go key" });
    expect(JSON.stringify(automations.snapshot())).not.toMatch(/sk-|api_key|key_hint/);
    expect(request).toHaveBeenCalledWith("/api/sign-ins/eligibility?provider=opencode", expect.anything());
  });

  it("scopes polling to /automations and refreshes immediately after mutations even during a poll", async () => {
    const route = createRoute("/sandboxes");
    const pendingPoll = deferred<Response>();
    let pollCalls = 0;
    const request = vi.fn(async (url: string, init?: RequestInit) => {
      if (url === "/api/automations" && !init?.method) {
        pollCalls += 1;
        if (pollCalls === 1) return pendingPoll.promise;
        return response({ tasks: [{ ...task, enabled: true }], runs: [] });
      }
      if (url === "/api/automations/task-1/enable") return response({ ...task, enabled: true });
      return response({ sign_ins: [], accounts: [], credentials: [] });
    });
    const notify = vi.fn();
    const automations = createAutomations({ route, notify, request: request as typeof fetch });
    const stop = automations.start();
    expect(request).not.toHaveBeenCalled();

    route.set("/automations");
    await vi.waitFor(() => expect(pollCalls).toBe(1));
    await automations.enable("task-1", true);
    expect(pollCalls).toBe(2);
    expect(automations.snapshot().tasks[0]?.enabled).toBe(true);
    expect(notify).toHaveBeenCalledWith("Automation enabled.", "success");

    pendingPoll.resolve(response({ tasks: [task], runs: [] }));
    await new Promise((resolve) => setTimeout(resolve, 10));
    expect(automations.snapshot().tasks[0]?.enabled).toBe(true);
    stop();
  });

  it("sends revision guards, validates JSON drafts, and issues/revokes credentials", async () => {
    const request = vi.fn(async (url: string, init?: RequestInit) => {
      if (url === "/api/automations/task-1" && init?.method === "PUT") return response(task);
      if (url === "/api/automations/credentials" && init?.method === "POST") {
        return response({ id: "cred-9", credential: "secret-val", repositories: ["org/repo"] });
      }
      if (url === "/api/automations") return response({ tasks: [task], runs: [] });
      if (url === "/api/automations/credentials") return response({ credentials: [] });
      return response({ accounts: [] });
    });
    const automations = createAutomations({ request: request as typeof fetch });
    const bad = await automations.saveDraft("task-1", task, "[]", "[]", "l1", 2);
    expect(bad.error).toContain("Files must be an object");

    const ok = await automations.saveDraft("task-1", task, '{"a":"b"}', "[]", "l1, l2", 2, '[["pytest", "-q"]]');
    expect(ok.error).toBe("");
    const putBody = JSON.parse(String(request.mock.calls[0][1]?.body));
    expect(putBody).toMatchObject({ files: { a: "b" }, issue_labels: ["l1", "l2"], required_checks: [["pytest", "-q"]], enabled: false, expected_revision: 2 });

    const badChecks = await automations.saveDraft("task-1", task, "{}", "[]", "", 2, "[[\"\"]]");
    expect(badChecks.error).toContain("Required checks");

    await automations.runNow("task-1");
    expect(request.mock.calls.some(([url]) => url === "/api/automations/task-1/run")).toBe(true);

    await automations.issueCredential(["org/repo"]);
    expect(automations.snapshot().issuedCredential?.id).toBe("cred-9");
    await automations.revokeCredential("cred-9");
    expect(automations.snapshot().issuedCredential).toBeNull();
  });

  it("selects the first Provider with a usable Sign-in on Automatic, and uses provider-specific reasoning keys", () => {
    const signIns = [
      { id: "s-codex", account_id: "a-codex", provider: "codex" as const, name: "Codex A", eligible: true, reason: "eligible", state: "ready", account_name: "Codex A", account_reason: "eligible" },
      { id: "s-claude", account_id: "a-claude", provider: "claude" as const, name: "Claude A", eligible: true, reason: "eligible", state: "ready", account_name: "Claude A", account_reason: "eligible" },
    ];
    const added = addAutomationModel([], MODELS, signIns);
    expect(added).toEqual([
      { provider: "codex", sign_in_id: null, model: "gpt-6.2-sol", options: { reasoningEffort: "low" } },
    ]);

    const switched = switchAutomationProvider("claude", MODELS);
    expect(switched).toEqual({
      provider: "claude",
      sign_in_id: null,
      model: "claude-opus-5-5",
      options: { effort: "medium" },
    });

    const agyChoice = MODELS.find((m) => m.provider === "antigravity");
    expect(setAutomationReasoningOption(added[0], agyChoice, "high")).toEqual({ thought_level: "high" });
    expect(setAutomationReasoningOption(added[0], agyChoice, "")).toEqual({});
  });

  it("starts without a shipped catalog and adopts the backend's effective catalog, including an empty one", async () => {
    let served = [MODELS[0]];
    const request = vi.fn(async (url: string) => {
      if (url === "/api/automations") return response({ tasks: [], runs: [], models: served });
      return response({ sign_ins: [], accounts: [], credentials: [] });
    });
    const automations = createAutomations({ request: request as typeof fetch });

    expect(automations.snapshot().models).toEqual([]);
    expect(automations.snapshot().modelsLoaded).toBe(false);
    await automations.load();
    expect(automations.snapshot().models).toEqual([MODELS[0]]);
    expect(automations.snapshot().modelsLoaded).toBe(true);
    served = [];
    await automations.load();
    expect(automations.snapshot().models).toEqual([]);
    expect(automations.snapshot().modelsLoaded).toBe(true);
  });

  it("reports unavailable automation API without inventing successful readiness", async () => {
    const automations = createAutomations({
      request: vi.fn(async () => Response.json({ detail: "checker not wired" }, { status: 503 })) as typeof fetch,
    });
    await automations.load();
    expect(automations.snapshot().error).toContain("checker not wired");
    expect(automations.snapshot().tasks).toEqual([]);
  });

  it("refreshes selected run details after cancellation is requested", async () => {
    let status = "running";
    const run = () => ({ id: "run-1", task_id: task.id, task_revision: 2, source: "manual", status });
    const request = vi.fn(async (url: string) => {
      if (url.endsWith("/cancel")) {
        status = "cancel_requested";
        return response(run());
      }
      if (url === "/api/automation-runs/run-1") return response(run());
      if (url === "/api/automations") return response({ tasks: [task], runs: [run()] });
      return response({ sign_ins: [], accounts: [], credentials: [] });
    });
    const automations = createAutomations({ request: request as typeof fetch });
    await automations.inspect("run-1");
    await automations.cancel("run-1");
    expect(automations.snapshot().selectedRun?.status).toBe("cancel_requested");
  });

  it("defaults timezone to AUTOMATION_TIMEZONE and adopts timezone from GET /api/automations", async () => {
    const request = vi.fn(async (url: string, init?: RequestInit) => {
      if (url === "/api/automations" && init?.method === "POST") return response({ ...task, id: "task-new", timezone: "UTC" });
      if (url === "/api/automations") return response({ tasks: [{ ...task, timezone: "UTC" }], runs: [], timezone: "UTC" });
      return response({ sign_ins: [], accounts: [], credentials: [] });
    });
    const automations = createAutomations({ request: request as typeof fetch });
    expect(automations.snapshot().timezone).toBe(AUTOMATION_TIMEZONE);
    expect(automationDraft().timezone).toBe(AUTOMATION_TIMEZONE);
    expect(automationDraft(undefined, "UTC").timezone).toBe("UTC");

    await automations.load();
    expect(automations.snapshot().timezone).toBe("UTC");

    await automations.saveDraft(null, { name: "New UTC task", repo: "org/repo", prompt: "Work" }, "{}", "[]", "", undefined, "[]");
    const postCall = request.mock.calls.find(([url, init]) => url === "/api/automations" && init?.method === "POST");
    expect(JSON.parse(String(postCall?.[1]?.body)).timezone).toBe("UTC");

    expect(parseTaskDraftPayload({ name: "Draft" }, "{}", "[]", "", "[]", "UTC").timezone).toBe("UTC");
  });

  it("formats short timezone names and next scheduled execution times for default and non-default zones", () => {
    const sample = new Date("2026-12-04T09:00:00Z");
    expect(formatTimeZoneShort("Asia/Kolkata", sample)).toBe("IST");
    expect(formatTimeZoneShort("UTC", sample)).toBe("UTC");
    expect(formatTimeZoneShort("Mars/Olympus", sample)).toBe("Mars/Olympus");

    expect(formatNextExecution(task, {})).toBe("Paused");
    const istWithNext = formatNextExecution({ ...task, enabled: true }, { "task-1": "2026-12-04T09:00:00+05:30" });
    expect(istWithNext).toContain("IST");
    expect(formatNextExecution({ ...task, enabled: true }, {})).toBe("09:00 IST (daily)");

    const utcWithNext = formatNextExecution(
      { ...task, enabled: true, timezone: "UTC" },
      { "task-1": "2026-12-04T09:00:00Z" },
    );
    expect(utcWithNext).toContain("UTC");
    expect(utcWithNext).not.toContain("IST");
    expect(formatNextExecution({ ...task, enabled: true, timezone: "UTC" }, {})).toBe("09:00 UTC (daily)");
    expect(formatNextExecution({ ...task, enabled: true, timezone: "" }, {}, "UTC")).toBe("09:00 UTC (daily)");
  });
});

describe("Automations page", () => {
  it("offers Cancel and Resume only for their declared run statuses", () => {
    for (const status of RUN_STATUSES) {
      const run = { id: "run-1", task_id: task.id, task_revision: 2, source: "manual", status };
      const html = renderWithDashboard(
        createElement(AutomationsPage),
        createDashboard({ initial: { automations: { tasks: [], runs: [run], selectedRun: run } } }),
      );
      expect(html.includes(">Cancel<"), `Cancel for ${status}`).toBe(CANCELLABLE_STATUSES.includes(status));
      expect(html.includes(">Resume<"), `Resume for ${status}`).toBe(RESUMABLE_STATUSES.includes(status));
    }
  });

  it("loads supporting files, checks, and skill for the initially selected task", () => {
    const configured = {
      ...task,
      files: { "review/SKILL.md": "Preserved task instructions" },
      required_tools: [{ name: "git", command: ["git", "--version"] }],
      required_checks: [["pytest", "-q"]],
    };
    const html = renderWithDashboard(
      createElement(AutomationsPage),
      createDashboard({ initial: { automations: { tasks: [configured], runs: [] } } }),
    );
    expect(html).toContain("review/SKILL.md");
    expect(html).toContain("Preserved task instructions");
    expect(html).toContain("--version");
    expect(html).toContain("pytest");
    expect(html).toContain("Invoked skill");
    expect(html).not.toContain("claudeAgent");
  });

  it("lists saved Runs history with links to the Issue and optional run canvas", () => {
    const run = {
      id: "run-1",
      task_id: "task-1",
      task_revision: 1,
      source: "manual",
      status: "completed",
      summary: "Published the reviewed implementation.",
      issue: { repo: "org/repo", number: 12, title: "Add Issues" },
      started_at: "2026-12-07T04:00:00Z",
      pr_url: "https://github.com/org/repo/pull/30",
    };
    const html = renderWithDashboard(
      createElement(AutomationRunsPage),
      createDashboard({ initial: { automations: { runs: [run] } } }),
    );

    expect(html).toContain("Runs");
    expect(html).toContain("#12 Add Issues");
    expect(html).toContain("Completed");
    expect(html).toContain("Published the reviewed implementation.");
    expect(html).toContain('href="/automations/issues/12?repo=org%2Frepo"');
    expect(html).toContain('href="/automations/runs/run-1"');
    expect(html).toContain('href="https://github.com/org/repo/pull/30"');
  });

  it("renders task creation, provider options, next run time, and empty history without pretending tasks are ready", () => {
    const html = renderWithDashboard(
      createElement(AutomationsPage),
      createDashboard({ initial: { automations: { tasks: [{ ...task, enabled: true }], runs: [], models: MODELS, nextRuns: { "task-1": "2026-12-04T09:00:00+05:30" } } } }),
    );
    expect(html).toContain("Reusable manual and scheduled work.");
    expect(html).toContain("org/repo · 09:00 IST · r2");
    expect(html).toContain("Daily time (Asia/Kolkata)");
    expect(html).toContain("Check / Rebuild");
    expect(html).toContain("Not checked or blocked");
    expect(html).toContain("Run history");
    expect(html).toContain("Next scheduled run:");
    expect(html).toContain("Reasoning effort");
    expect(html).toContain("GPT-6.2 Sol");
  });

  it("renders a non-default configured automation timezone across subtitle, task row, next run, and time input label", () => {
    const utcTask = { ...task, enabled: true, timezone: "UTC" };
    const html = renderWithDashboard(
      createElement(AutomationsPage),
      createDashboard({
        initial: {
          automations: {
            timezone: "UTC",
            tasks: [utcTask],
            runs: [],
            nextRuns: { "task-1": "2026-12-04T09:00:00Z" },
          },
        },
      }),
    );
    expect(html).toContain("Reusable manual and scheduled work.");
    expect(html).toContain("org/repo · 09:00 UTC · r2");
    expect(html).toContain("Daily time (UTC)");
    expect(html).toContain("Next run:");
    expect(html).not.toContain("Asia/Kolkata");
    expect(html).not.toContain("IST");
  });

  it("contains no hardcoded Asia/Kolkata or IST string literals in timezone-derived dashboard files", () => {
    const webRoot = path.resolve(import.meta.dirname, "..");
    for (const relPath of [
      "lib/quota-policy.ts",
      "lib/dashboard/automations.ts",
      "components/automations-page.tsx",
      "components/automation-inbox-page.tsx",
    ]) {
      const source = readFileSync(path.join(webRoot, relPath), "utf8");
      expect(source, `unexpected hardcoded timezone literal in ${relPath}`).not.toMatch(/["'`](?:Asia\/Kolkata|IST)["'`]/);
    }
  });
});
