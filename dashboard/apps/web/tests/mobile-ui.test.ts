import { createElement, type ComponentType, type ReactNode } from "react";
import { describe, expect, it, vi } from "vitest";
import type { ProfileInfo } from "@dashboard/types";
import type { FactoryExternalLink } from "@/lib/factory-links";

const mocks = vi.hoisted(() => ({
  pathname: "/settings",
  search: "section=providers&provider=codex",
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

import SettingsPage from "@/app/settings/page";
import { DashboardShell } from "@/components/dashboard-shell";
import { InstanceRoleProvider } from "@/components/instance-role";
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

describe("mobile-friendly Factory Dashboard UI", () => {
  it("renders labeled Modal Profile switcher, Services drawer, and 7 tabs without header Refresh", () => {
    mocks.pathname = "/settings";
    mocks.search = "section=general";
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
    expect(html).not.toContain("nav-tab-projects");
    expect(html).not.toContain("nav-tab-providers");
    expect(html).not.toContain("nav-tab-automations");
    expect(html).not.toContain("nav-tab-testing");
    expect(html).not.toContain("Decisions");
    expect(html).not.toContain("nav-tab-decisions");
    expect(html).toContain("Quotas");
    expect(html).not.toContain("nav-tab-builder");
    expect(html).toContain("Sandboxes");
    expect(html).toContain("Snapshots");
    expect(html).not.toContain("Scratchpad");
    expect(html).not.toContain("nav-tab-scratchpad");
    expect(html).toContain("Skills");
    expect(html).toContain("nav-tab-skills");
    expect(html).toContain("Settings");
    expect(html).toContain("nav-tab-settings");
    expect(html).toContain("overflow-x-clip");
    expect(html).not.toContain("overflow-x-hidden");
    expect(html).not.toContain("Refresh All");
    expect(html.match(/id="nav-tab-/g)).toHaveLength(7);
  });

  it("marks a Preview Factory and renders its service links", () => {
    const Shell = DashboardShell as unknown as ComponentType<{
      externalLinks?: FactoryExternalLink[];
      children?: ReactNode;
    }>;
    const Provider = InstanceRoleProvider as unknown as ComponentType<{ role: "staging" }>;
    const html = renderWithDashboard(
      createElement(
        Provider,
        { role: "staging" },
        createElement(
          Shell,
          {
            externalLinks: [
              { id: "resources", label: "Resources", title: "Resources Dashboard", href: "https://resources.example" },
              { id: "docs", label: "Docs", title: "Factory Docs", href: "https://docs.example" },
            ],
          },
          createElement("div", null, "Page body"),
        ),
      ),
      dashboardWith(true),
    );
    expect(html).toContain(">Preview<");
    expect(html).toContain("Preview Factory notice");
    expect(html).toContain("disabled in the Preview Factory");
    expect(html).toContain("Resources");
    expect(html).toContain("Docs");
  });

  it("has no top-level Providers nav item and keeps the retired per-provider routes out of the shell", () => {    const html = renderWithDashboard(createElement(DashboardShell, null, "Body"), dashboardWith(true));
    expect(html).not.toContain('id="nav-tab-providers"');
    expect(html).not.toContain('href="/providers"');
    for (const retired of ["Codex Profiles", "Claude Profiles", "Antigravity Profiles", "nav-tab-codex-profiles",
      "nav-tab-claude-profiles", "nav-tab-antigravity-profiles", "/codex-profiles", "/claude-profiles", "/antigravity-profiles"]) {
      expect(html).not.toContain(retired);
    }
  });

  it("keeps the Settings nav item highlighted on every Providers section tab", () => {
    for (const search of ["section=providers", "section=providers&provider=claude", "section=providers&provider=antigravity", "section=providers&provider=opencode", "section=providers&provider=unknown&x=1"]) {
      mocks.pathname = "/settings";
      mocks.search = search;
      const html = renderWithDashboard(createElement(DashboardShell, null, "Body"), dashboardWith(true));
      expect(html).toMatch(/id="nav-tab-settings"[^>]*class="[^"]*bg-primary text-on-primary/);
      expect(html).not.toMatch(/id="nav-tab-quotas"[^>]*class="[^"]*bg-primary text-on-primary/);
    }
  });

  it("hides the header Modal Profile selector on every Providers tab, and shows it everywhere else", () => {
    const shell = () => renderWithDashboard(createElement(DashboardShell, null, "Body"), dashboardWith(true));
    const cases: [string, string, boolean][] = [
      ["/settings", "section=providers&provider=antigravity", false],
      ["/settings", "section=providers&provider=opencode", false],
      ["/settings", "section=providers&provider=codex", false],
      ["/settings", "section=providers&provider=claude", false],
      ["/settings", "section=providers", false],
      ["/settings", "section=providers&provider=unknown", false],
      ["/settings", "section=connections&provider=antigravity", true],
      ["/providers", "provider=antigravity", false],
      ["/sandboxes", "provider=antigravity", true],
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

  it("renders each Provider's accounts with no inline Modal Profile selector, whether or not profiles have loaded", () => {
    const providers = (provider: string, loaded: boolean) => {
      mocks.pathname = "/settings";
      mocks.search = `section=providers&provider=${provider}`;
      return renderWithDashboard(createElement(SettingsPage), dashboardWith(loaded));
    };
    const loadingHtml = providers("codex", false);
    expect(loadingHtml).toContain("Loading Codex accounts");
    expect(loadingHtml).not.toContain("codex-modal-profile");
    expect(loadingHtml).not.toContain("Choose one Modal Profile");

    const claudeReadyHtml = providers("claude", true);
    expect(claudeReadyHtml).toContain("Loading Claude accounts");
    expect(claudeReadyHtml).not.toContain('id="claude-modal-profile"');
    expect(claudeReadyHtml).not.toContain("Testing volumes");
  });
});
