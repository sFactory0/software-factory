import { createElement, type ComponentProps, type ComponentType, type ReactNode } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, describe, expect, it, vi } from "vitest";
import { FACTORY_DEFAULT_TIMEZONE } from "@dashboard/types";
import { AgentFeedbackPage, AgentFeedbackView } from "@/components/agent-feedback-page";
import { TriageDialog } from "@/components/agent-feedback/triage-dialog";
import { DashboardShell } from "@/components/dashboard-shell";
import { createDashboard } from "@/lib/dashboard";
import {
  fetchAgentFeedbackPage,
  type AgentFeedbackReport,
  type AgentFeedbackReportsPage,
} from "@/lib/dashboard/agent-feedback";
import { formatTimeZoneShort } from "@/lib/dashboard/automation-draft";
import { renderWithDashboard } from "./support/render";

const mocks = vi.hoisted(() => ({
  pathname: "/agent-feedback",
  search: "",
  quotas: {
    state: null,
    error: null,
    busy: false,
    refreshing: false,
    reload: vi.fn(),
    run: vi.fn(),
  },
}));

vi.mock("next/navigation", () => ({
  usePathname: () => mocks.pathname,
  useSearchParams: () => new URLSearchParams(mocks.search),
  useRouter: () => ({ replace: vi.fn(), push: vi.fn() }),
}));
vi.mock("@/components/quota-provider", () => ({ useQuotas: () => mocks.quotas }));

const REPORT_ID = "afr-0123456789ab";
const factoryZone = formatTimeZoneShort(FACTORY_DEFAULT_TIMEZONE, new Date("2026-12-16T03:04:05Z"));

function report(overrides: Partial<AgentFeedbackReport> = {}): AgentFeedbackReport {
  return {
    id: REPORT_ID,
    type: "problem_report",
    category: "test_performance",
    title: "Unit tests are slow",
    status: "open",
    observation: "The suite took eight minutes.",
    expected_behavior: null,
    impact: "Every change waits for the suite.",
    suspected_cause: null,
    evidence: null,
    recommendation: null,
    observed_at: null,
    provenance: {
      implementation_summary: "Add the feedback inbox",
      target_repository: "owner/service",
      branch: "t3/feedback",
      source_revision: "abcdef1",
      uncommitted_changes: false,
      pull_request_url: "https://github.com/owner/service/pull/7",
      merge_commit: null,
      sandbox_id: "sb-01",
    },
    credential_id: "cred_public_1",
    created_at: "2026-12-16T03:04:05Z",
    triaged_at: null,
    resolution_note: null,
    ...overrides,
  };
}

function page(pageNumber: number, total: number, reports: AgentFeedbackReport[]): AgentFeedbackReportsPage {
  return { page: pageNumber, page_size: 3, total, pages: Math.ceil(total / 3), reports };
}

const handlers = {
  onPage: vi.fn(),
  onRefresh: vi.fn(),
  onResolve: vi.fn(),
  onDismiss: vi.fn(),
  onDelete: vi.fn(),
};

function renderView(props: Partial<ComponentProps<typeof AgentFeedbackView>> = {}): string {
  return renderToStaticMarkup(
    createElement(AgentFeedbackView, { data: null, loading: false, error: null, ...handlers, ...props }),
  );
}

afterEach(() => vi.unstubAllGlobals());

describe("the inbox list", () => {
  it("renders every field of a report with its provenance and factory-time stamps", () => {
    const html = renderView({
      data: page(1, 1, [
        report({
          type: "improvement_proposal",
          category: "agent_context",
          title: "Context too long",
          observation: "The skill is 900 lines.",
          expected_behavior: "Short skills",
          impact: "Slow starts",
          suspected_cause: "No size budget",
          evidence: "line 1\nline 2",
          recommendation: "Split the skill",
          observed_at: "2026-12-15T10:00:00Z",
        }),
      ]),
    });

    expect(html).toContain("Improvement proposal");
    expect(html).toContain("Agent context");
    expect(html).toContain("Context too long");
    expect(html).toContain("The skill is 900 lines.");
    expect(html).toContain("Short skills");
    expect(html).toContain("Slow starts");
    expect(html).toContain("No size budget");
    expect(html).toContain("Split the skill");
    expect(html).toMatch(/<pre[^>]*>line 1\nline 2<\/pre>/);
    expect(html).toContain(`${REPORT_ID} · created 2026-12-16 08:34:05 ${factoryZone}`);
    expect(html).toContain(`2026-12-15 15:30:00 ${factoryZone}`);
    expect(html).toContain("owner/service");
    expect(html).toContain("t3/feedback");
    expect(html).toContain("abcdef1");
    expect(html).toContain("sb-01");
    expect(html).toContain("cred_public_1");
    expect(html).toMatch(/Uncommitted changes<\/dt><dd[^>]*>No<\/dd>/);
    expect(html).toMatch(/Merge commit<\/dt><dd[^>]*>Unknown<\/dd>/);
    expect(html).toContain('href="https://github.com/owner/service/pull/7"');
  });

  it("shows a dash for optional text and Unknown for missing values", () => {
    const html = renderView({
      data: page(1, 1, [
        report({
          provenance: {
            implementation_summary: null,
            target_repository: null,
            branch: null,
            source_revision: null,
            uncommitted_changes: null,
            pull_request_url: null,
            merge_commit: null,
            sandbox_id: null,
          },
        }),
      ]),
    });

    expect(html).toMatch(/Expected behaviour<\/dt><dd[^>]*>—<\/dd>/);
    expect(html).toMatch(/Suspected cause<\/dt><dd[^>]*>—<\/dd>/);
    expect(html).toMatch(/Evidence<\/dt><dd[^>]*>—<\/dd>/);
    expect(html).toMatch(/Observed<\/dt><dd[^>]*>Unknown<\/dd>/);
    expect(html).toMatch(/Branch<\/dt><dd[^>]*>Unknown<\/dd>/);
    expect(html).toMatch(/Uncommitted changes<\/dt><dd[^>]*>Unknown<\/dd>/);
    expect(html).not.toContain("<a ");
  });

  it("renders report text as escaped text, never as markup", () => {
    const html = renderView({
      data: page(1, 1, [
        report({
          title: "<img src=x onerror=alert(1)>",
          observation: "<script>alert(1)</script> **bold**",
        }),
      ]),
    });

    expect(html).toContain("&lt;img src=x onerror=alert(1)&gt;");
    expect(html).toContain("&lt;script&gt;alert(1)&lt;/script&gt; **bold**");
    expect(html).not.toContain("<img src=x");
    expect(html).not.toContain("<script>");
    expect(html).not.toContain("<strong>");
  });

  it("links a pull request only when its URL is https", () => {
    const html = renderView({
      data: page(1, 1, [
        report({
          provenance: {
            implementation_summary: "Work",
            target_repository: null,
            branch: null,
            source_revision: null,
            uncommitted_changes: null,
            pull_request_url: "http://example.com/pr",
            merge_commit: null,
            sandbox_id: null,
          },
        }),
      ]),
    });

    expect(html).not.toContain('href="http://example.com/pr"');
    expect(html).toContain("http://example.com/pr");
  });

  it("offers Resolve and Dismiss only on open reports, and shows the note once triaged", () => {
    const open = renderView({ data: page(1, 1, [report()]) });
    expect(open).toContain(">Resolve</button>");
    expect(open).toContain(">Dismiss</button>");
    expect(open).toContain(">Delete</button>");
    expect(open).not.toContain("Triaged");

    const triaged = renderView({
      data: page(1, 1, [
        report({
          status: "resolved",
          triaged_at: "2026-12-16T05:00:00Z",
          resolution_note: "Fixed in image rev 4.",
        }),
      ]),
    });
    expect(triaged).not.toContain(">Resolve</button>");
    expect(triaged).not.toContain(">Dismiss</button>");
    expect(triaged).toContain(">Delete</button>");
    expect(triaged).toContain("Triaged");
    expect(triaged).toContain("Fixed in image rev 4.");
    expect(triaged).toContain(`2026-12-16 10:30:00 ${factoryZone}`);
  });

  it("marks the report that is being deleted", () => {
    const html = renderView({ data: page(1, 1, [report()]), deletingId: REPORT_ID });
    expect(html).toContain("Deleting...");
  });

  it("renders the loading, empty and error states", () => {
    expect(renderView({ loading: true })).toContain("Loading agent feedback...");

    const empty = renderView({ data: page(1, 0, []) });
    expect(empty).toContain("No agent feedback yet.");
    expect(empty).not.toContain('aria-label="Agent feedback pagination"');

    const failed = renderView({ error: "Server error (502)" });
    expect(failed).toContain('role="alert"');
    expect(failed).toContain("Agent feedback could not be loaded: Server error (502)");
  });
});

describe("pagination", () => {
  const three = [
    report({ id: "afr-000000000001" }),
    report({ id: "afr-000000000002" }),
    report({ id: "afr-000000000003" }),
  ];

  it("shows the span, the page and the disabled ends on the first page", () => {
    const html = renderView({ data: page(1, 7, three) });
    expect(html).toContain('aria-label="Agent feedback pagination"');
    expect(html).toContain("Showing 1–3 of 7 · Page 1 of 3");
    expect(html).toMatch(/<button[^>]*disabled=""[^>]*>Previous<\/button>/);
    expect(html).not.toMatch(/<button[^>]*disabled=""[^>]*>Next<\/button>/);
  });

  it("enables both controls on a middle page", () => {
    const html = renderView({ data: page(2, 7, three) });
    expect(html).toContain("Showing 4–6 of 7 · Page 2 of 3");
    expect(html).not.toMatch(/<button[^>]*disabled=""[^>]*>Previous<\/button>/);
    expect(html).not.toMatch(/<button[^>]*disabled=""[^>]*>Next<\/button>/);
  });

  it("disables Next on the last page", () => {
    const html = renderView({ data: page(3, 7, [report()]) });
    expect(html).toContain("Showing 7–7 of 7 · Page 3 of 3");
    expect(html).toMatch(/<button[^>]*disabled=""[^>]*>Next<\/button>/);
  });

  it("disables both controls while a page is loading", () => {
    const html = renderView({ data: page(2, 7, three), loading: true });
    expect(html).toMatch(/<button[^>]*disabled=""[^>]*>Previous<\/button>/);
    expect(html).toMatch(/<button[^>]*disabled=""[^>]*>Next<\/button>/);
  });

  it("says so when a page holds no reports although some exist", () => {
    expect(renderView({ data: page(4, 7, []) })).toContain("No reports on this page.");
  });
});

describe("the triage note dialog", () => {
  function dialog(status: "resolved" | "dismissed"): string {
    return renderToStaticMarkup(
      createElement(TriageDialog, {
        report: report(),
        status,
        onSubmit: vi.fn(async () => null),
        onCancel: vi.fn(),
      }),
    );
  }

  it("asks for a required resolution note with a live count", () => {
    const html = dialog("resolved");
    expect(html).toContain('role="dialog"');
    expect(html).toContain("Resolve report");
    expect(html).toContain("Resolution note");
    expect(html).toContain("<textarea");
    expect(html).toContain("0 / 2000");
    expect(html).toContain("What changed, or where the fix lives.");
  });

  it("words the dismiss variant for dismissing", () => {
    const html = dialog("dismissed");
    expect(html).toContain("Dismiss report");
    expect(html).toContain("Why no change is needed.");
  });
});

describe("the page", () => {
  it("renders the inbox in the dashboard and shows loading before its first page arrives", () => {
    const html = renderWithDashboard(createElement(AgentFeedbackPage));
    expect(html).toContain("Agent Feedback Inbox");
    expect(html).toContain("Loading agent feedback...");
  });

  it("renders the reports that a stubbed fetch returns", async () => {
    const fetchMock = vi.fn(async () => Response.json(page(1, 1, [report({ title: "Stubbed report" })])));
    vi.stubGlobal("fetch", fetchMock);

    const data = await fetchAgentFeedbackPage((input, init) => fetch(input, init), 1);
    const html = renderView({ data });

    expect(fetchMock).toHaveBeenCalledWith("/api/agent-feedback/reports?page=1", { cache: "no-store" });
    expect(html).toContain("Stubbed report");
    expect(html).toContain("Showing 1–1 of 1 · Page 1 of 1");
  });

  it("lists Agent Feedback after Decisions in the dashboard navigation", () => {
    const Shell = DashboardShell as unknown as ComponentType<{ children?: ReactNode }>;
    const html = renderWithDashboard(
      createElement(Shell, null, createElement("div", null, "Body")),
      createDashboard(),
    );
    expect(html).toContain('id="nav-tab-agent-feedback"');
    expect(html).toContain('href="/agent-feedback"');
    expect(html).toContain("Agent Feedback");
    expect(html.indexOf("nav-tab-decisions")).toBeLessThan(html.indexOf("nav-tab-agent-feedback"));
  });
});
