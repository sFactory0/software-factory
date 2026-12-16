import { describe, expect, it } from "vitest";
import { FACTORY_DEFAULT_TIMEZONE } from "@dashboard/types";
import { formatTimeZoneShort } from "@/lib/dashboard/automation-draft";
import {
  AGENT_FEEDBACK_PAGE_SIZE,
  RESOLUTION_NOTE_MAX_LENGTH,
  agentFeedbackReportPath,
  agentFeedbackReportsPath,
  agentFeedbackTriagePath,
  checkResolutionNote,
  deleteAgentFeedbackReport,
  fetchAgentFeedbackPage,
  formatFactoryTime,
  pageAfterDelete,
  pageCount,
  pageRange,
  pullRequestHref,
  reloadPageAfterDelete,
  reportCategoryLabel,
  reportStatusLabel,
  reportTypeLabel,
  resolutionNoteLength,
  textOrDash,
  triageAgentFeedbackReport,
  uncommittedChangesLabel,
  valueOrUnknown,
  type AgentFeedbackFetch,
  type AgentFeedbackReport,
  type AgentFeedbackReportsPage,
} from "@/lib/dashboard/agent-feedback";

const REPORT_ID = "afr-0123456789ab";

function reportFixture(overrides: Partial<AgentFeedbackReport> = {}): AgentFeedbackReport {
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

function pageFixture(
  page: number,
  total: number,
  reports: AgentFeedbackReport[] = [],
): AgentFeedbackReportsPage {
  return { page, page_size: AGENT_FEEDBACK_PAGE_SIZE, total, pages: Math.ceil(total / AGENT_FEEDBACK_PAGE_SIZE), reports };
}

/** A fetch that answers each request with the next scripted response and records what was asked. */
function scripted(...responses: Response[]) {
  const requests: Array<{ url: string; init?: RequestInit }> = [];
  const fetchImpl: AgentFeedbackFetch = async (url, init) => {
    requests.push({ url, init });
    const next = responses.shift();
    if (!next) throw new Error(`Unexpected request to ${url}`);
    return next;
  };
  return { fetchImpl, requests };
}

describe("page arithmetic", () => {
  it("counts pages as ceil(total / 3), and zero when there are no reports", () => {
    expect(pageCount(0, 3)).toBe(0);
    expect(pageCount(1, 3)).toBe(1);
    expect(pageCount(3, 3)).toBe(1);
    expect(pageCount(4, 3)).toBe(2);
    expect(pageCount(7, 3)).toBe(3);
  });

  it("shows the span of reports a page covers, across all pages", () => {
    expect(pageRange(1, 3, 7)).toEqual({ first: 1, last: 3 });
    expect(pageRange(2, 3, 7)).toEqual({ first: 4, last: 6 });
    expect(pageRange(3, 3, 7)).toEqual({ first: 7, last: 7 });
  });

  it("shows no span when there are no reports or the page is past the end", () => {
    expect(pageRange(1, 3, 0)).toEqual({ first: 0, last: 0 });
    expect(pageRange(4, 3, 7)).toEqual({ first: 0, last: 0 });
  });

  it("stays on the same page after a delete while that page still exists", () => {
    expect(pageAfterDelete(2, 2)).toBe(2);
    expect(pageAfterDelete(1, 1)).toBe(1);
  });

  it("moves a page that is now past the last one to the last page", () => {
    expect(pageAfterDelete(2, 1)).toBe(1);
    expect(pageAfterDelete(5, 2)).toBe(2);
  });

  it("moves to page 1 when no reports remain", () => {
    expect(pageAfterDelete(2, 0)).toBe(1);
    expect(pageAfterDelete(5, 0)).toBe(1);
  });
});

describe("resolution note", () => {
  it("trims the note and keeps the trimmed text", () => {
    expect(checkResolutionNote("  Fixed in the sandbox image.  ")).toEqual({
      ok: true,
      note: "Fixed in the sandbox image.",
    });
  });

  it("requires a note that is not blank", () => {
    for (const blank of ["", "   ", "\n\t "]) {
      expect(checkResolutionNote(blank)).toEqual({
        ok: false,
        error: "Write a resolution note before saving.",
      });
    }
  });

  it("accepts exactly the maximum length and rejects one character more", () => {
    expect(checkResolutionNote("a".repeat(RESOLUTION_NOTE_MAX_LENGTH))).toMatchObject({ ok: true });
    const tooLong = checkResolutionNote("a".repeat(RESOLUTION_NOTE_MAX_LENGTH + 1));
    expect(tooLong).toEqual({
      ok: false,
      error: "The resolution note must be 2000 characters or fewer.",
    });
  });

  it("measures the length after trimming", () => {
    expect(checkResolutionNote(`  ${"a".repeat(RESOLUTION_NOTE_MAX_LENGTH)}  `)).toMatchObject({ ok: true });
    expect(resolutionNoteLength("  ab  ")).toBe(2);
  });

  it("counts characters the way the control plane does, not UTF-16 units", () => {
    expect(checkResolutionNote("😀".repeat(RESOLUTION_NOTE_MAX_LENGTH))).toMatchObject({ ok: true });
    expect(checkResolutionNote("😀".repeat(RESOLUTION_NOTE_MAX_LENGTH + 1))).toMatchObject({ ok: false });
    expect(resolutionNoteLength("😀😀")).toBe(2);
  });
});

describe("API paths", () => {
  it("builds the page path with its page number", () => {
    expect(agentFeedbackReportsPath(2)).toBe("/api/agent-feedback/reports?page=2");
  });

  it("encodes report ids in the report and triage paths", () => {
    expect(agentFeedbackReportPath(REPORT_ID)).toBe(`/api/agent-feedback/reports/${REPORT_ID}`);
    expect(agentFeedbackReportPath("a/b?c d")).toBe("/api/agent-feedback/reports/a%2Fb%3Fc%20d");
    expect(agentFeedbackTriagePath(REPORT_ID)).toBe(`/api/agent-feedback/reports/${REPORT_ID}/triage`);
  });
});

describe("factory-time formatting", () => {
  it("shows a UTC instant as wall-clock time in the factory zone, with that zone's short label", () => {
    // The factory zone is UTC+05:30 with no daylight saving, so 03:04:05 UTC reads 08:34:05.
    const instant = new Date("2026-12-16T03:04:05Z");
    const label = formatTimeZoneShort(FACTORY_DEFAULT_TIMEZONE, instant);
    expect(formatFactoryTime("2026-12-16T03:04:05Z")).toBe(`2026-12-16 08:34:05 ${label}`);
  });

  it("moves the date forward when the factory clock is past midnight", () => {
    expect(formatFactoryTime("2026-12-15T20:00:00Z")).toMatch(/^2026-12-16 01:30:00 /);
  });

  it("returns the missing text for absent or unreadable timestamps", () => {
    expect(formatFactoryTime(null)).toBe("—");
    expect(formatFactoryTime(undefined)).toBe("—");
    expect(formatFactoryTime("not a time")).toBe("—");
    expect(formatFactoryTime(null, "Unknown")).toBe("Unknown");
  });
});

describe("labels and fallbacks", () => {
  it("names report types, statuses and categories in words", () => {
    expect(reportTypeLabel("problem_report")).toBe("Problem report");
    expect(reportTypeLabel("improvement_proposal")).toBe("Improvement proposal");
    expect(reportStatusLabel("dismissed")).toBe("Dismissed");
    expect(reportCategoryLabel("agent_context")).toBe("Agent context");
  });

  it("shows unlisted values as written and missing values as Unknown", () => {
    expect(reportCategoryLabel("made_up_value")).toBe("made up value");
    expect(reportCategoryLabel("constructor")).toBe("constructor");
    expect(reportTypeLabel(null)).toBe("Unknown");
    expect(reportStatusLabel(undefined)).toBe("Unknown");
  });

  it("uses a dash for optional text and Unknown for required values", () => {
    expect(textOrDash(null)).toBe("—");
    expect(textOrDash("   ")).toBe("—");
    expect(textOrDash("line one\nline two")).toBe("line one\nline two");
    expect(valueOrUnknown(null)).toBe("Unknown");
    expect(valueOrUnknown("")).toBe("Unknown");
    expect(valueOrUnknown("main")).toBe("main");
  });

  it("answers uncommitted changes as yes, no, or unknown", () => {
    expect(uncommittedChangesLabel(true)).toBe("Yes");
    expect(uncommittedChangesLabel(false)).toBe("No");
    expect(uncommittedChangesLabel(null)).toBe("Unknown");
    expect(uncommittedChangesLabel(undefined)).toBe("Unknown");
  });

  it("links a pull request only when its URL starts with https://", () => {
    expect(pullRequestHref("https://github.com/owner/service/pull/7")).toBe(
      "https://github.com/owner/service/pull/7",
    );
    expect(pullRequestHref("http://example.com/pr")).toBeNull();
    expect(pullRequestHref("javascript:alert(1)")).toBeNull();
    expect(pullRequestHref(null)).toBeNull();
  });
});

describe("API calls with an injected fetch", () => {
  it("reads one page without the browser cache and returns the parsed page", async () => {
    const { fetchImpl, requests } = scripted(Response.json(pageFixture(2, 4, [reportFixture()])));
    const page = await fetchAgentFeedbackPage(fetchImpl, 2);
    expect(requests).toEqual([
      { url: "/api/agent-feedback/reports?page=2", init: { cache: "no-store" } },
    ]);
    expect(page.reports[0].id).toBe(REPORT_ID);
  });

  it("surfaces the control plane's detail when a page cannot be read", async () => {
    const { fetchImpl } = scripted(Response.json({ detail: "Factory State Store unavailable." }, { status: 502 }));
    await expect(fetchAgentFeedbackPage(fetchImpl, 1)).rejects.toThrow("Factory State Store unavailable.");
  });

  it("falls back to the status when an error carries no detail", async () => {
    const { fetchImpl } = scripted(new Response("boom", { status: 500 }));
    await expect(fetchAgentFeedbackPage(fetchImpl, 1)).rejects.toThrow("Server error (500)");
  });

  it("re-reads the same page after a delete when it still exists", async () => {
    const { fetchImpl, requests } = scripted(Response.json(pageFixture(2, 5, [reportFixture()])));
    const page = await reloadPageAfterDelete(fetchImpl, 2);
    expect(requests.map((request) => request.url)).toEqual(["/api/agent-feedback/reports?page=2"]);
    expect(page.page).toBe(2);
  });

  it("moves to the last page after a delete empties the current one", async () => {
    const { fetchImpl, requests } = scripted(
      Response.json(pageFixture(2, 3, [])),
      Response.json(pageFixture(1, 3, [reportFixture()])),
    );
    const page = await reloadPageAfterDelete(fetchImpl, 2);
    expect(requests.map((request) => request.url)).toEqual([
      "/api/agent-feedback/reports?page=2",
      "/api/agent-feedback/reports?page=1",
    ]);
    expect(page.page).toBe(1);
  });

  it("moves to page 1 when the last report is deleted", async () => {
    const { fetchImpl, requests } = scripted(
      Response.json(pageFixture(3, 0, [])),
      Response.json(pageFixture(1, 0, [])),
    );
    const page = await reloadPageAfterDelete(fetchImpl, 3);
    expect(requests.map((request) => request.url)).toEqual([
      "/api/agent-feedback/reports?page=3",
      "/api/agent-feedback/reports?page=1",
    ]);
    expect(page.reports).toEqual([]);
  });

  it("posts the trimmed note with the chosen status", async () => {
    const { fetchImpl, requests } = scripted(Response.json(reportFixture({ status: "resolved" })));
    const saved = await triageAgentFeedbackReport(fetchImpl, REPORT_ID, "resolved", "  Fixed in the image.  ");
    expect(saved.status).toBe("resolved");
    expect(requests).toHaveLength(1);
    expect(requests[0].url).toBe(`/api/agent-feedback/reports/${REPORT_ID}/triage`);
    expect(requests[0].init?.method).toBe("POST");
    expect(requests[0].init?.headers).toEqual({ "Content-Type": "application/json" });
    expect(JSON.parse(String(requests[0].init?.body))).toEqual({
      status: "resolved",
      resolution_note: "Fixed in the image.",
    });
  });

  it("refuses a blank note before any request is sent", async () => {
    const { fetchImpl, requests } = scripted();
    await expect(triageAgentFeedbackReport(fetchImpl, REPORT_ID, "dismissed", "   ")).rejects.toThrow(
      "Write a resolution note before saving.",
    );
    expect(requests).toHaveLength(0);
  });

  it("surfaces the conflict when the report is no longer open", async () => {
    const { fetchImpl } = scripted(Response.json({ detail: "Report is no longer open." }, { status: 409 }));
    await expect(triageAgentFeedbackReport(fetchImpl, REPORT_ID, "resolved", "Done.")).rejects.toThrow(
      "Report is no longer open.",
    );
  });

  it("deletes a report by its encoded id", async () => {
    const { fetchImpl, requests } = scripted(Response.json({ id: "a/odd id", deleted: true }));
    await deleteAgentFeedbackReport(fetchImpl, "a/odd id");
    expect(requests).toEqual([{ url: "/api/agent-feedback/reports/a%2Fodd%20id", init: { method: "DELETE" } }]);
  });

  it("reports a delete the control plane refused", async () => {
    const { fetchImpl } = scripted(Response.json({ detail: "Report not found." }, { status: 404 }));
    await expect(deleteAgentFeedbackReport(fetchImpl, REPORT_ID)).rejects.toThrow("Report not found.");
  });
});
