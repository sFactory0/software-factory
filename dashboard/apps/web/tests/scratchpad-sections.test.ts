import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";

const mocks = vi.hoisted(() => {
  const view = { drafts: [], loaded: true, busy: null, saving: false, error: "", conflict: false, current: null, fields: null };
  return {
    dashboard: {
      searchQuery: "",
      scratchpadCatalog: { config_repo: "sFactory0/config", refreshed_at: null, raw_directory: "raw", raw: [{}, {}] },
      scratchpadLoading: false,
      selectedNotes: { raw: null },
      setSelectedNotes: vi.fn(),
      rawDraft: { title: "", content: "" },
      setRawDraft: vi.fn(),
      fetchScratchpadNotes: vi.fn(),
      refreshScratchpadNotes: vi.fn(),
      selectScratchpadNote: vi.fn(),
      deleteScratchpadNote: vi.fn(),
      loadNoteIntoBuilder: vi.fn(),
      showToast: vi.fn(),
      refreshGithubRepos: vi.fn(),
      factorySettings: { default_repository: "sFactory0/software-factory" } as { default_repository: string | null } | null,
      repoCatalog: {
        org: "sFactory0",
        refreshed_at: null,
        repos: [
          { full_name: "sFactory0/app", name: "app", owner: "sFactory0" },
          { full_name: "sFactory0/software-factory", name: "software-factory", owner: "sFactory0" },
        ],
      },
      issueEditor: {
        subscribe: () => () => undefined,
        snapshot: () => view,
        start: vi.fn(async () => undefined),
        dirty: false,
      },
    },
  };
});
vi.mock("@/components/dashboard-provider", () => ({ useDashboard: () => mocks.dashboard }));

import ScratchpadPage from "@/app/scratchpad/page";
import { IssuesSection } from "@/components/scratchpad/issues-section";

describe("Scratchpad sections", () => {
  it("opens on Issues with Raw one click away and no Ideas section", () => {
    const html = renderToStaticMarkup(createElement(ScratchpadPage));
    expect(html).toContain("scratchpad-subtab-issues");
    expect(html).toContain("scratchpad-subtab-raw");
    expect(html).toMatch(/id="scratchpad-subtab-issues"[^>]*aria-current="page"/);
    expect(html).toContain("Writing Model");
    expect(html).not.toMatch(/scratchpad-subtab-ideas|scratchpad-ideas-composer|Free AI Model|Saved Ideas/);
  });

  it("starts a new Issue Draft on the Default Repository", () => {
    const html = renderToStaticMarkup(createElement(IssuesSection));
    expect(html).toMatch(/<option value="sFactory0\/software-factory" selected/);
    expect(html).not.toMatch(/<option value="" selected/);
    expect(html).not.toMatch(/<button[^>]*disabled=""[^>]*>New issue draft/);
  });

  it("keeps the repository choice empty when no Default Repository is set", () => {
    mocks.dashboard.factorySettings = { default_repository: null };
    const html = renderToStaticMarkup(createElement(IssuesSection));
    expect(html).toMatch(/<option value="" selected/);
    expect(html).toMatch(/<button[^>]*disabled=""[^>]*>New issue draft/);
  });
});
