import { createElement } from "react";
import { describe, expect, it, vi } from "vitest";
import AutomationInboxPage from "@/components/automation-inbox-page";
import { createDashboard } from "@/lib/dashboard";
import {
  createAutomationGraph,
  cycleLabels,
  type DependencyGraph,
} from "@/lib/dashboard/automation-dependency-graph";
import { deferred, renderWithDashboard } from "./support/render";

const graph: DependencyGraph = {
  repo: "org/repo",
  nodes: [
    {
      key: "org/repo#1", repo: "org/repo", number: 1, title: "First",
      url: "https://github.com/org/repo/issues/1", state: "open",
      ready: true, blocked: false, context: false, in_cycle: false,
    },
    {
      key: "org/repo#2", repo: "org/repo", number: 2, title: "Second",
      url: "https://github.com/org/repo/issues/2", state: "open",
      ready: true, blocked: true, context: false, in_cycle: false,
    },
  ],
  edges: [{ blocker: "org/repo#1", dependent: "org/repo#2", in_cycle: false }],
  cycles: [],
  mermaid: "flowchart LR\n  n0 --> n1",
  open_issues: 2,
  refreshed_at: "2026-12-01T12:00:00Z",
};

const response = (data: unknown) => Response.json(data);

describe("Automation dependency graph domain module", () => {
  it("reads the retained snapshot only when the page asks for it", async () => {
    const request = vi.fn(async (url: string) => {
      void url;
      return response({ repo: "org/repo", graph });
    });
    const subject = createAutomationGraph({ request: request as typeof fetch });
    expect(request).not.toHaveBeenCalled();

    await subject.load("org/repo");
    expect(request.mock.calls[0]?.[0]).toBe("/api/automation-issue-graph?repo=org%2Frepo");
    expect(subject.snapshot()).toMatchObject({ repo: "org/repo", graph, loading: false, error: "" });

    await subject.load("org/repo");
    expect(request).toHaveBeenCalledTimes(1);
  });

  it("does not contact GitHub for the saved snapshot or an empty selection", async () => {
    const request = vi.fn(async (url: string) => {
      void url;
      return response({ repo: "org/repo", graph: null });
    });
    const subject = createAutomationGraph({ request: request as typeof fetch });
    await subject.load("org/repo");
    expect(subject.snapshot()).toMatchObject({ graph: null, error: "" });
    expect(request.mock.calls.some(([url]) => String(url).includes("refresh"))).toBe(false);

    await subject.load("");
    expect(subject.snapshot()).toMatchObject({ repo: "", graph: null, loading: false });
  });

  it("retains the last successful snapshot and timestamp when Refresh fails", async () => {
    const request = vi.fn(async (_url: string, init?: RequestInit) => {
      if (init?.method === "POST") throw new Error("GitHub request failed with HTTP 500");
      return response({ repo: "org/repo", graph });
    });
    const subject = createAutomationGraph({ request: request as typeof fetch });
    await subject.load("org/repo");
    await subject.refresh();

    expect(request.mock.calls.find(([, init]) => init?.method === "POST")?.[0]).toBe(
      "/api/automation-issue-graph/refresh",
    );
    expect(subject.snapshot()).toMatchObject({
      graph,
      error: "GitHub request failed with HTTP 500",
      refreshing: false,
    });
    expect(subject.snapshot().graph?.refreshed_at).toBe("2026-12-01T12:00:00Z");
  });

  it("replaces the saved snapshot after a successful Refresh", async () => {
    const fresh = { ...graph, refreshed_at: "2026-12-07T08:00:00Z", open_issues: 2 };
    const request = vi.fn(async (_url: string, init?: RequestInit) => init?.method === "POST"
      ? response({ repo: "org/repo", graph: fresh })
      : response({ repo: "org/repo", graph }));
    const subject = createAutomationGraph({ request: request as typeof fetch });
    await subject.load("org/repo");
    await subject.refresh();

    expect(subject.snapshot().graph?.refreshed_at).toBe("2026-12-07T08:00:00Z");
    expect(subject.snapshot().error).toBe("");
  });

  it("ignores a saved snapshot that resolves after switching repositories", async () => {
    const stale = deferred<Response>();
    const request = vi.fn(async (url: string) => {
      if (String(url).includes("repo=org%2Fold")) return stale.promise;
      return response({ repo: "org/new", graph: null });
    });
    const subject = createAutomationGraph({ request: request as typeof fetch });
    const pending = subject.load("org/old");
    await subject.load("org/new");
    stale.resolve(response({ repo: "org/old", graph }));
    await pending;

    expect(subject.snapshot()).toMatchObject({ repo: "org/new", graph: null, loading: false });
  });

  it("labels cycles with issue numbers and external repositories", () => {
    expect(cycleLabels({
      ...graph,
      cycles: [["org/repo#1", "org/repo#2"], ["org/other#7", "org/repo#2"]],
      nodes: [...graph.nodes, { ...graph.nodes[0], key: "org/other#7", repo: "org/other", number: 7 }],
    })).toEqual(["#1 → #2", "org/other#7 → #2"]);
  });
});

describe("Automation dependency graph panel", () => {
  it("shows the saved-graph prompt and its own Refresh action above the inbox", () => {
    const html = renderWithDashboard(createElement(AutomationInboxPage), createDashboard({
      path: "/automations",
      initial: {
        automationInbox: { repo: "org/repo", fetched: false },
        automationGraph: { repo: "org/repo", graph: null },
      },
    }));

    expect(html).toContain("Issue dependency graph");
    expect(html).toContain("No saved graph—click Refresh.");
    expect(html).toContain("Refresh graph");
    expect(html).toContain("not execution readiness");
  });

  it("shows the saved timestamp, legend and preserved cycle warning", () => {
    const cyclic = {
      ...graph,
      cycles: [["org/repo#1", "org/repo#2"]],
      nodes: graph.nodes.map((node) => ({ ...node, in_cycle: true })),
    };
    const html = renderWithDashboard(createElement(AutomationInboxPage), createDashboard({
      path: "/automations",
      initial: {
        automationInbox: { repo: "org/repo", fetched: false },
        automationGraph: { repo: "org/repo", graph: cyclic },
      },
    }));

    expect(html).toContain("Refreshed Dec 1, 2026");
    expect(html).toContain("Arrow: blocker → dependent");
    expect(html).toContain("Dependency cycle preserved: #1 → #2");
    expect(html).toContain("2 open issues");
  });
});
