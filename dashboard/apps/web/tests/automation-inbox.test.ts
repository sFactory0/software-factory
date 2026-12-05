import { createElement } from "react";
import { describe, expect, it, vi } from "vitest";
import AutomationInboxPage from "@/components/automation-inbox-page";
import { createDashboard } from "@/lib/dashboard";
import { createAutomationInbox, type AutomationIssue, type AutomationTaskSettings } from "@/lib/dashboard/automation-inbox";
import { createStore } from "@/lib/dashboard/store";
import type { AutomationRun } from "@/lib/dashboard/automations";
import { deferred, renderWithDashboard } from "./support/render";

const issue: AutomationIssue = {
  number: 12, title: "Add inbox", body: "## Problem\nA complete specification.", url: "https://github.com/org/repo/issues/12",
  updated_at: "2026-12-01T10:00:00Z", labels: ["ready-for-agent"], fingerprint: "fingerprint-1", blocked_by: [],
  status: "ready", run_id: null, pr_url: null,
};
const task: AutomationTaskSettings = {
  id: "task-1", revision: 3, name: "Issue worker", repo: "org/repo", branch: "main", prompt: "Implement the issue.",
  files: {}, dockerfile: "", required_tools: [], deadline_minutes: 90,
  models: [{ provider: "codex", sign_in_id: "sign-in", model: "gpt-6-luna", options: { reasoningEffort: "medium" } }],
  readiness: { ready: true, detail: "Runtime verified" },
};
const response = (data: unknown) => Response.json(data);
const page = (issues: AutomationIssue[] = [issue], next_cursor: string | null = null) => response({ repo: "org/repo", issues, next_cursor });

describe("Automation Inbox domain module", () => {
  it("does not fetch issues at construction, default seeding, or repository switch", async () => {
    const request = vi.fn(async (url: string) => url.startsWith("/api/automation-repository-settings") ? response({ repo: "org/repo", task }) : page());
    const inbox = createAutomationInbox({ request: request as typeof fetch });
    expect(request).not.toHaveBeenCalled();
    inbox.seedDefaultRepository("org/repo");
    await vi.waitFor(() => expect(request).toHaveBeenCalledTimes(1));
    inbox.selectRepository("org/other");
    await vi.waitFor(() => expect(request).toHaveBeenCalledTimes(2));
    expect(request.mock.calls.every(([url]) => !url.startsWith("/api/automation-issues"))).toBe(true);
  });

  it("fetches and paginates only on explicit inbox actions", async () => {
    const request = vi.fn(async (url: string) => {
      if (url.startsWith("/api/automation-repository-settings")) return response({ repo: "org/repo", task });
      if (url.includes("cursor=page-2")) return page([{ ...issue, number: 13, title: "Second issue" }]);
      return page([issue], "page-2");
    });
    const inbox = createAutomationInbox({ request: request as typeof fetch });
    inbox.selectRepository("org/repo");
    await vi.waitFor(() => expect(inbox.snapshot().settings).toEqual(task));
    expect(request.mock.calls.some(([url]) => url.startsWith("/api/automation-issues"))).toBe(false);
    await inbox.fetchIssues();
    expect(inbox.snapshot()).toMatchObject({ fetched: true, issues: [issue], nextCursor: "page-2", selectedNumber: null });
    await inbox.loadMore();
    expect(inbox.snapshot().issues.map((row) => row.number)).toEqual([12, 13]);
    expect(request.mock.calls.filter(([url]) => url.startsWith("/api/automation-issues"))).toHaveLength(2);
  });

  it("fences an older issue response after switching repositories", async () => {
    const stalePage = deferred<Response>();
    const request = vi.fn(async (url: string) => {
      if (url.includes("repo=org%2Fold")) return stalePage.promise;
      if (url.startsWith("/api/automation-repository-settings")) return response({ repo: "org/new", task: null });
      return page();
    });
    const inbox = createAutomationInbox({ request: request as typeof fetch }, { repo: "org/old" });
    const pending = inbox.fetchIssues();
    inbox.selectRepository("org/new");
    stalePage.resolve(page([issue]));
    await pending;
    expect(inbox.snapshot()).toMatchObject({ repo: "org/new", issues: [], fetched: false, selectedNumber: null });
  });

  it("saves repository settings and checks the existing versioned task without fetching issues", async () => {
    const request = vi.fn(async (url: string, init?: RequestInit) => {
      if (url.startsWith("/api/automation-repository-settings") && init?.method === "PUT") return response({ repo: "org/repo", task });
      if (url.startsWith("/api/automation-repository-settings")) return response({ repo: "org/repo", task });
      if (url === "/api/automations/task-1/check") return response({ status: "queued" });
      return page();
    });
    const inbox = createAutomationInbox({ request: request as typeof fetch }, { repo: "org/repo", settings: task });
    await inbox.saveSettings({ ...task, repo: "org/repo" });
    await inbox.checkSettings();
    expect(request.mock.calls.find(([url, init]) => url.includes("automation-repository-settings") && init?.method === "PUT")?.[1]?.body).toBeDefined();
    expect(request.mock.calls.some(([url]) => url === "/api/automations/task-1/check")).toBe(true);
    expect(request.mock.calls.some(([url]) => url.startsWith("/api/automation-issues"))).toBe(false);
  });

  it("requires a ready saved task and blocks duplicates and blocked issues before POST", async () => {
    const request = vi.fn(async () => page());
    const inbox = createAutomationInbox({ request: request as typeof fetch }, { repo: "org/repo" });
    expect(await inbox.runIssue(issue)).toBe("error");
    expect(inbox.snapshot().error).toContain("No saved run settings");
    expect(await inbox.runIssue({ ...issue, blocked_by: [{ number: 4, title: "Blocker", url: "https://github.com/org/repo/issues/4", state: "open" }] })).toBe("blocked");
    expect(await inbox.runIssue({ ...issue, status: "running", run_id: "run-1" })).toBe("existing");
    expect(request).not.toHaveBeenCalled();
  });

  it("requires an explicit second action after a changed-spec review result", async () => {
    let calls = 0;
    const refreshed = { ...issue, body: "Updated specification", fingerprint: "fingerprint-2" };
    const request = vi.fn(async (url: string) => {
      if (url === "/api/automation-issues/run") {
        calls += 1;
        return calls === 1
          ? response({ status: "review_required", issue: refreshed, run: null, detail: "The issue changed." })
          : response({ status: "queued", issue: { ...refreshed, status: "queued", run_id: "run-2" }, run: { id: "run-2" }, detail: null });
      }
      return response({ repo: "org/repo", task });
    });
    const inbox = createAutomationInbox({ request: request as typeof fetch }, { repo: "org/repo", settings: task, issues: [issue] });
    expect(await inbox.runIssue(issue)).toBe("review_required");
    expect(calls).toBe(1);
    expect(inbox.snapshot().issues[0]).toMatchObject({ body: "Updated specification", fingerprint: "fingerprint-2", status: "review_required" });
    expect(calls).toBe(1);
    expect(await inbox.runIssue(inbox.snapshot().issues[0])).toBe("queued");
    expect(calls).toBe(2);
  });

  it("reflects saved local run state and posts answers to a pending question", async () => {
    const run: AutomationRun = { id: "run-1", task_id: "task-1", task_revision: 3, source: "issue", status: "awaiting_input", issue: { repo: "org/repo", number: 12, title: issue.title } };
    const runs = createStore({ runs: [run] });
    const request = vi.fn(async (url: string, init?: RequestInit) => {
      void init;
      if (url === "/api/automation-runs/run-1") return response({ ...run, pending_inputs: [{ id: "choice-1", question: "Choose a path", options: [{ label: "Keep", description: "Keep existing behavior" }] }] });
      if (url.endsWith("/answer")) return response({ ...run, status: "queued", pending_inputs: [] });
      return page();
    });
    const inbox = createAutomationInbox({ request: request as typeof fetch, runs }, { repo: "org/repo" });
    await inbox.inspectRun("run-1");
    await inbox.answerRun("run-1", "choice-1", { "choice-1": "Keep" });
    expect(inbox.snapshot().runs[0]).toMatchObject({ status: "queued", issue: { number: 12 } });
    expect(request.mock.calls.find(([url]) => url.endsWith("/answer"))?.[1]?.body).toBe(JSON.stringify({ request_id: "choice-1", answers: { "choice-1": "Keep" } }));
    expect(inbox.snapshot().runDetails["run-1"]?.status).toBe("queued");
  });

  it("allows an issue whose explicitly recorded blockers are all closed", async () => {
    const request = vi.fn(async () => response({ status: "queued", issue, run: null, detail: null }));
    const inbox = createAutomationInbox({ request: request as typeof fetch }, { repo: "org/repo", settings: task });
    expect(await inbox.runIssue({ ...issue, blocked_by: [{ number: 4, title: "Done", url: "https://example.invalid/4", state: "closed" }] })).toBe("queued");
    expect(request).toHaveBeenCalledTimes(1);
  });

  it("does not apply a run response to a different repository's issue with the same number", async () => {
    const reply = deferred<Response>();
    const request = vi.fn(async (url: string) => url === "/api/automation-issues/run" ? reply.promise : response({ repo: "org/other", task: null }));
    const inbox = createAutomationInbox({ request: request as typeof fetch }, { repo: "org/repo", settings: task, issues: [issue] });
    const running = inbox.runIssue(issue);
    inbox.selectRepository("org/other");
    reply.resolve(response({ status: "review_required", issue: { ...issue, body: "Old repository spec" }, run: null, detail: "Changed" }));
    await running;
    expect(inbox.snapshot()).toMatchObject({ repo: "org/other", issues: [], selectedNumber: null, error: "" });
  });

  it("does not apply a settings save from the previous repository", async () => {
    const reply = deferred<Response>();
    const request = vi.fn(async (_url: string, init?: RequestInit) => init?.method === "PUT" ? reply.promise : response({ repo: "org/other", task: null }));
    const inbox = createAutomationInbox({ request: request as typeof fetch }, { repo: "org/repo", settings: task });
    const saving = inbox.saveSettings(task as unknown as Record<string, unknown>);
    inbox.selectRepository("org/other");
    reply.resolve(response({ repo: "org/repo", task }));
    await saving;
    expect(inbox.snapshot()).toMatchObject({ repo: "org/other", settings: null, settingsSaving: false });
  });

  it("updates a second question round from Factory polling without fetching GitHub", async () => {
    const first = { id: "run-1", task_id: "task-1", task_revision: 3, source: "manual", status: "awaiting_input", issue: { repo: "org/repo", number: 12 }, pending_inputs: [{ id: "first", question_id: "choice", question: "First?", state: "pending" }] };
    const runs = createStore<{ runs: AutomationRun[] }>({ runs: [first] });
    const request = vi.fn(async (url: string) => { expect(url).toBe("/api/automation-runs/run-1"); return response(first); });
    const inbox = createAutomationInbox({ request: request as typeof fetch, runs }, { repo: "org/repo" });
    await inbox.inspectRun(first.id);
    const second = { ...first, pending_inputs: [{ id: "second", question_id: "scope", question: "Second?", state: "pending" }] };
    runs.set({ runs: [second] });
    expect(inbox.snapshot().runDetails[first.id]?.pending_inputs?.[0].question).toBe("Second?");
    expect(request.mock.calls.every(([url]) => !String(url).startsWith("/api/automation-issues"))).toBe(true);
  });
});

describe("Automation Inbox page", () => {
  it("shows the fetched specification and a pending operator question from saved run state", () => {
    const run: AutomationRun = { id: "run-1", task_id: "task-1", task_revision: 3, source: "issue", status: "awaiting_input", issue: { repo: "org/repo", number: 12, title: issue.title } };
    const html = renderWithDashboard(createElement(AutomationInboxPage), createDashboard({
      path: "/automations",
      initial: {
        automationInbox: {
          repo: "org/repo", issues: [issue], fetched: true, selectedNumber: issue.number, fetchedAt: "2026-12-01T12:00:00Z",
          settings: task, runs: [run],
          runDetails: { "run-1": { ...run, pending_inputs: [{ id: "choice-1", header: "Decision", question: "Which behavior should the agent keep?", options: [{ label: "Keep", description: "Preserve current behavior" }] }] } },
        },
      },
    }));
    expect(html).toContain("Ready for an agent");
    expect(html).toContain("A complete specification.");
    expect(html).toContain("Which behavior should the agent keep?");
    expect(html).toContain("Preserve current behavior");
    expect(html).toContain("deadline is paused");
    expect(html).toContain("Open run");
  });
});
