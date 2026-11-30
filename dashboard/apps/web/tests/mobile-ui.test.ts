import { createElement, type ComponentType, type ReactNode } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";
import type { FactoryAppView, ProfileInfo } from "@dashboard/types";
import type { FactoryExternalLink } from "@/lib/factory-links";

const mocks = vi.hoisted(() => ({
  pathname: "/codex-profiles",
  dashboard: {
    autoRefresh: true,
    setAutoRefresh: vi.fn(),
    searchQuery: "",
    setSearchQuery: vi.fn(),
    selectedProfile: "all",
    selectProfile: vi.fn(),
    profiles: [
      { name: "alpha", active: false },
      { name: "beta", active: true },
    ] as ProfileInfo[],
    profilesLoaded: true,
    version: { commit: "1234567abcdef", commit_short: "1234567", ref: "main", dirty: false },
    dashboardCommit: "abcdef1234567",
    apps: [] as FactoryAppView[],
    sandboxes: [] as { running: boolean }[],
    snapshots: [] as unknown[],
    scratchpadCatalog: { raw: [] },
    openFreshLaunchModal: vi.fn(),
  },
  quotas: {
    state: null,
    error: null,
    busy: false,
    refreshing: false,
    reload: vi.fn(),
    run: vi.fn(),
    setEnabled: vi.fn(),
  },
}));

vi.mock("next/navigation", () => ({ usePathname: () => mocks.pathname }));
vi.mock("@/components/dashboard-provider", () => ({ useDashboard: () => mocks.dashboard }));
vi.mock("@/components/quota-provider", () => ({ useQuotas: () => mocks.quotas }));

import CodexProfilesPage from "@/app/codex-profiles/page";
import ClaudeProfilesPage from "@/app/claude-profiles/page";
import { FactoryAppGrid } from "@/components/builder/factory-app-grid";
import { DashboardShell } from "@/components/dashboard-shell";

const baseApp: FactoryAppView = {
  app_id: "app-1",
  slug: "my-app",
  title: "My App",
  prompt: "Build app",
  repo: null,
  branch: null,
  worktree_branch: null,
  workspace_path: "/root/my-app",
  repo_base_path: null,
  template: "nextjs",
  web_app: true,
  mobile_app: false,
  vm: true,
  memory: null,
  testing: false,
  full_clone: false,
  t3: true,
  no_t3_persist: false,
  modal: true,
  sops: true,
  browser: false,
  react_native: false,
  no_cloudflare: true,
  xfce: false,
  profile: "beta",
  provider: "antigravity",
  model: "gemini-4-hydrogen",
  status: "ready",
  workspace_ready: true,
  created_at: "2026-11-28T00:00:00Z",
  updated_at: "2026-11-28T00:00:00Z",
  runtime_status: "stopped",
};

describe("mobile-friendly Factory Dashboard UI", () => {
  it("renders labeled Modal Profile switcher, Services drawer, and 8 tabs without header Refresh", () => {
    mocks.pathname = "/codex-profiles";
    mocks.dashboard.selectedProfile = "all";
    const Shell = DashboardShell as unknown as ComponentType<{
      externalLinks?: FactoryExternalLink[];
      children?: ReactNode;
    }>;
    const html = renderToStaticMarkup(
      createElement(
        Shell,
        {
          externalLinks: [
            { id: "docs", label: "Docs", title: "Factory Docs", href: "https://docs.example" },
          ],
        },
        createElement("div", null, "Page body"),
      ),
    );
    expect(html).toContain("Modal Profile:");
    expect(html).toContain("All Profiles");
    expect(html).toContain("Services");
    expect(html).toContain("Codex Profiles");
    expect(html).toContain("Claude Profiles");
    expect(html).toContain("Quotas");
    expect(html).toContain("Builder");
    expect(html).toContain("Sandboxes");
    expect(html).toContain("Snapshots");
    expect(html).toContain("Scratchpad");
    expect(html).toContain("Settings");
    expect(html).toContain("nav-tab-settings");
    expect(html).toContain("overflow-x-clip");
    expect(html).not.toContain("overflow-x-hidden");
    expect(html).not.toContain("Refresh All");
  });

  it("renders inline Modal Profile selector and waits cleanly while profiles load on Codex and Claude Profiles", () => {
    mocks.dashboard.selectedProfile = "all";
    mocks.dashboard.profilesLoaded = false;
    const loadingHtml = renderToStaticMarkup(createElement(CodexProfilesPage));
    expect(loadingHtml).toContain("Loading Codex Profiles");
    expect(loadingHtml).not.toContain("Choose one Modal Profile");
    const claudeLoadingHtml = renderToStaticMarkup(createElement(ClaudeProfilesPage));
    expect(claudeLoadingHtml).toContain("Loading Claude Profiles");

    mocks.dashboard.profilesLoaded = true;
    const readyHtml = renderToStaticMarkup(createElement(CodexProfilesPage));
    expect(readyHtml).toContain('id="codex-modal-profile"');
    expect(readyHtml).toContain('<option value="beta" selected="">beta (active)</option>');
    expect(readyHtml).toContain("Refresh");
    expect(readyHtml).not.toContain("Choose one Modal Profile");

    const claudeReadyHtml = renderToStaticMarkup(createElement(ClaudeProfilesPage));
    expect(claudeReadyHtml).toContain('id="claude-modal-profile"');
    expect(claudeReadyHtml).toContain('for="claude-modal-profile"');
    expect(claudeReadyHtml).toContain('<option value="beta" selected="">beta (active)</option>');
  });

  it("wires section Refresh and Delete actions on FactoryAppGrid while disabling Delete during provisioning", () => {
    const html = renderToStaticMarkup(
      createElement(FactoryAppGrid, {
        apps: [
          { ...baseApp, app_id: "app-stopped", title: "Stopped App", runtime_status: "stopped" },
          {
            ...baseApp,
            app_id: "app-prov",
            title: "Busy App",
            status: "provisioning",
            runtime_status: "provisioning",
          },
        ],
        onRefresh: vi.fn(),
        onOpen: vi.fn(),
        onSnapshot: vi.fn(),
        onTrackProgress: vi.fn(),
        onRelaunch: vi.fn(),
        onResumeSnapshot: vi.fn(),
        onDelete: vi.fn(),
      }),
    );
    expect(html).toContain('aria-label="Refresh Factory Apps"');
    expect(html).toContain('aria-label="Delete Stopped App"');
    expect(html).toContain(
      'disabled="" title="Cannot delete while provisioning" aria-label="Delete Busy App"',
    );
  });
});
