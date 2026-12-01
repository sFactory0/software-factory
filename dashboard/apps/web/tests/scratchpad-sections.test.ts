import { createElement } from "react";
import { beforeAll, describe, expect, it, vi } from "vitest";

vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn() }) }));

import ScratchpadPage from "@/app/scratchpad/page";
import { createDashboard } from "@/lib/dashboard";
import { IssueEditor } from "@/lib/issue-editor";
import { renderWithDashboard } from "./support/render";
import { IssuesSection } from "@/components/scratchpad/issues-section";
import { OpenIssuesPanel } from "@/components/scratchpad/open-issues-panel";

const catalog = {
  org: "sFactory0",
  refreshed_at: null,
  repos: [
    { full_name: "sFactory0/app", name: "app", owner: "sFactory0" },
    { full_name: "sFactory0/software-factory", name: "software-factory", owner: "sFactory0" },
  ],
} as never;

// A real Issue Draft editor that has loaded an empty list, as it would after the section opens.
const issueEditor = new IssueEditor(async () => []);
beforeAll(() => issueEditor.start());

function dashboardWithDefaultRepository(default_repository: string | null) {
  return createDashboard({
    issueEditor,
    initial: {
      factorySettings: { settings: { default_repository } as never, catalog },
      scratchpadNotes: {
        catalog: { config_repo: "sFactory0/config", refreshed_at: null, raw_directory: "raw", raw: [{}, {}] as never },
      },
    },
  });
}

describe("Scratchpad sections", () => {
  it("opens on Issues with Raw one click away and no Ideas section", () => {
    const html = renderWithDashboard(createElement(ScratchpadPage), dashboardWithDefaultRepository("sFactory0/software-factory"));
    expect(html).toContain("scratchpad-subtab-issues");
    expect(html).toContain("scratchpad-subtab-raw");
    expect(html).toMatch(/id="scratchpad-subtab-issues"[^>]*aria-current="page"/);
    expect(html).toContain("Writing Model");
    expect(html).not.toMatch(/scratchpad-subtab-ideas|scratchpad-ideas-composer|Free AI Model|Saved Ideas/);
  });

  it("starts a new Issue Draft on the Default Repository", () => {
    const html = renderWithDashboard(
      createElement(IssuesSection),
      dashboardWithDefaultRepository("sFactory0/software-factory"),
    );
    expect(html).toMatch(/<option value="sFactory0\/software-factory" selected/);
    expect(html).not.toMatch(/<option value="" selected/);
    expect(html).not.toMatch(/<button[^>]*disabled=""[^>]*>New issue draft/);
  });

  it("keeps the repository choice empty when no Default Repository is set", () => {
    const html = renderWithDashboard(createElement(IssuesSection), dashboardWithDefaultRepository(null));
    expect(html).toMatch(/<option value="" selected/);
    expect(html).toMatch(/<button[^>]*disabled=""[^>]*>New issue draft/);
  });

  it("offers Drafts and Open on GitHub over one repository picker", () => {
    const html = renderWithDashboard(createElement(IssuesSection), dashboardWithDefaultRepository("sFactory0/app"));
    expect(html).toMatch(/id="issues-mode-drafts"[^>]*aria-pressed="true"/);
    expect(html).toMatch(/id="issues-mode-open"[^>]*aria-pressed="false"[^>]*>Open on GitHub/);
  });
});

describe("Open on GitHub", () => {
  const issue = (number: number, labels: string[] = []) => ({
    number,
    title: `Issue ${number}`,
    url: `https://github.com/sFactory0/app/issues/${number}`,
    labels,
    updated_at: "2026-11-30T10:00:00Z",
  });

  function renderPanel(repo: string, openIssues: Record<string, unknown>) {
    return renderWithDashboard(
      createElement(OpenIssuesPanel, { repo }),
      createDashboard({ issueEditor, initial: { openIssues } }),
    );
  }

  it("asks for one repository when none is chosen", () => {
    expect(renderPanel("", {})).toContain("Choose a repository above to list its open issues.");
  });

  it("lists issues with read-only labels, Load more, and Open in Builder disabled until one is selected", () => {
    const html = renderPanel("sFactory0/app", {
      repo: "sFactory0/app",
      loaded: true,
      issues: [issue(12, ["bug", "ready-for-agent"]), issue(9)],
      nextCursor: "c1",
    });
    expect(html).toContain("Open issues in sFactory0/app");
    expect(html).toMatch(/id="open-issue-12"/);
    expect(html).toContain("ready-for-agent");
    expect(html).toContain('href="https://github.com/sFactory0/app/issues/12"');
    expect(html).toContain("Load more");
    expect(html).toContain("0 selected");
    expect(html).toMatch(/id="open-issues-open-in-builder"[^>]*disabled=""/);
    expect(html).not.toMatch(/search|filter by label/i);
  });

  it("counts the selection, offers Clear and enables Open in Builder", () => {
    const html = renderPanel("sFactory0/app", {
      repo: "sFactory0/app",
      loaded: true,
      issues: [issue(12), issue(9)],
      selected: [issue(9)],
    });
    expect(html).toMatch(/id="open-issue-9"[^>]*checked/);
    expect(html).toContain("1 selected");
    expect(html).toContain(">Clear<");
    expect(html).not.toMatch(/id="open-issues-open-in-builder"[^>]*disabled=""/);
    expect(html).not.toContain("Load more");
  });

  it("says when a repository has no open issues", () => {
    expect(renderPanel("sFactory0/app", { repo: "sFactory0/app", loaded: true, issues: [] })).toContain(
      "No open issues in this repository.",
    );
  });
});
