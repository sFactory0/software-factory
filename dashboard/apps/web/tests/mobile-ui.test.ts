import { createElement, type ComponentType, type ReactNode } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";
import type { FactoryAppView, ProfileInfo } from "@dashboard/types";
import type { FactoryExternalLink } from "@/lib/factory-links";

const mocks = vi.hoisted(() => ({
  pathname: "/providers",
  search: "provider=codex",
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

import ProvidersRoute from "@/app/providers/page";
import { FactoryAppGrid } from "@/components/builder/factory-app-grid";
import { DashboardShell } from "@/components/dashboard-shell";
import { createDashboard } from "@/lib/dashboard";
import { renderWithDashboard } from "./support/render";

const profiles: ProfileInfo[] = [
  { name: "alpha", active: false },
  { name: "beta", active: true },
];
const dashboardWith = (loaded: boolean) =>
  createDashboard({
    initial: {
      modalProfile: { selected: "all", profiles, loaded },
      inventory: { autoRefresh: true },
    },
  });

const baseApp: FactoryAppView = {
  fallback: { mode: "off", sequence: [] },
  fallback_sequence: [],
  imported: false,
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
  grill_with_docs: false,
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
  it("renders labeled Modal Profile switcher, Services drawer, and 9 tabs without header Refresh", () => {
    mocks.pathname = "/providers";
    mocks.search = "provider=codex";
    const Shell = DashboardShell as unknown as ComponentType<{
      externalLinks?: FactoryExternalLink[];
      children?: ReactNode;
    }>;
    const html = renderWithDashboard(
      createElement(
        Shell,
        {
          externalLinks: [
            { id: "docs", label: "Docs", title: "Factory Docs", href: "https://docs.example" },
          ],
        },
        createElement("div", null, "Page body"),
      ),
      dashboardWith(true),
    );
    expect(html).toContain("Modal Profile:");
    expect(html).toContain("All Profiles");
    expect(html).toContain("Services");
    expect(html).toContain("Providers");
    expect(html).toContain("nav-tab-projects");
    expect(html).toContain("nav-tab-providers");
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
    expect(html.match(/id="nav-tab-/g)).toHaveLength(9);
  });

  it("shows one Providers nav item in place of the three per-provider Profiles items", () => {
    const html = renderWithDashboard(createElement(DashboardShell, null, "Body"), dashboardWith(true));
    expect(html).toMatch(/id="nav-tab-providers"[^>]*href="\/providers"/);
    for (const retired of ["Codex Profiles", "Claude Profiles", "Antigravity Profiles", "nav-tab-codex-profiles",
      "nav-tab-claude-profiles", "nav-tab-antigravity-profiles", "/codex-profiles", "/claude-profiles", "/antigravity-profiles"]) {
      expect(html).not.toContain(retired);
    }
  });

  it("keeps the Providers nav item highlighted for every provider query", () => {
    for (const search of ["", "provider=claude", "provider=antigravity", "provider=opencode", "provider=unknown&x=1"]) {
      mocks.pathname = "/providers";
      mocks.search = search;
      const html = renderWithDashboard(createElement(DashboardShell, null, "Body"), dashboardWith(true));
      expect(html).toMatch(/id="nav-tab-providers"[^>]*class="[^"]*bg-primary text-on-primary/);
      expect(html).not.toMatch(/id="nav-tab-quotas"[^>]*class="[^"]*bg-primary text-on-primary/);
    }
  });

  it("hides the header Modal Profile selector only while Providers shows a host-wide Antigravity or OpenCode tab", () => {
    const shell = () => renderWithDashboard(createElement(DashboardShell, null, "Body"), dashboardWith(true));
    const cases: [string, string, boolean][] = [
      ["/providers", "provider=antigravity", false],
      ["/providers", "provider=opencode", false],
      ["/providers", "provider=codex", true],
      ["/providers", "provider=claude", true],
      ["/providers", "", true],
      ["/providers", "provider=unknown", true],
      ["/sandboxes", "provider=antigravity", true],
      ["/sandboxes", "provider=opencode", true],
      ["/quotas", "", true],
    ];
    for (const [pathname, search, shown] of cases) {
      mocks.pathname = pathname;
      mocks.search = search;
      const html = shell();
      expect(html.includes("Modal Profile:"), `${pathname}?${search}`).toBe(shown);
      expect(html.includes("All Profiles"), `${pathname}?${search}`).toBe(shown);
    }
  });

  it("keeps the Settings tab active on /settings and hides the global app filter input", () => {
    mocks.pathname = "/settings";
    mocks.search = "section=general";
    const html = renderWithDashboard(createElement(DashboardShell, null, "Settings body"), dashboardWith(true));
    expect(html).toMatch(/id="nav-tab-settings"[^>]*class="[^"]*bg-primary text-on-primary/);
    expect(html).not.toContain("Filter apps, IDs, profiles...");
  });

  it("renders inline Modal Profile selector and waits cleanly while profiles load on the Codex and Claude tabs", () => {
    const providers = (provider: string, loaded: boolean) => {
      mocks.pathname = "/providers";
      mocks.search = `provider=${provider}`;
      return renderWithDashboard(createElement(ProvidersRoute), dashboardWith(loaded));
    };
    const loadingHtml = providers("codex", false);
    expect(loadingHtml).toContain("Loading Codex Sign-ins");
    expect(loadingHtml).not.toContain("Choose one Modal Profile");
    const claudeLoadingHtml = providers("claude", false);
    expect(claudeLoadingHtml).toContain("Loading Claude Sign-ins");

    const readyHtml = providers("codex", true);
    expect(readyHtml).toContain('id="codex-modal-profile"');
    expect(readyHtml).toContain('<option value="beta" selected="">beta (active)</option>');
    expect(readyHtml).toContain("Refresh");
    expect(readyHtml).not.toContain("Choose one Modal Profile");
    expect(readyHtml).not.toContain("Testing volumes");

    const claudeReadyHtml = providers("claude", true);
    expect(claudeReadyHtml).toContain('id="claude-modal-profile"');
    expect(claudeReadyHtml).toContain('for="claude-modal-profile"');
    expect(claudeReadyHtml).toContain('<option value="beta" selected="">beta (active)</option>');
    expect(claudeReadyHtml).not.toContain("Testing volumes");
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
