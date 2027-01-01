import { createElement, type ComponentType, type ReactNode } from "react";
import { renderToStaticMarkup } from "react-dom/server";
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
import { ModalProfileMenu } from "@/components/modal-profile-selector";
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
  it("renders the Services drawer and 7 tabs without header Refresh or a Modal Profile selector on Settings", () => {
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
    expect(html).not.toContain("Modal Profile:");
    expect(html).not.toContain("All Profiles");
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

  it("renders the Modal Profile selector in the main toolbar only on /sandboxes and /snapshots", () => {
    const shell = () => renderWithDashboard(createElement(DashboardShell, null, "Body"), dashboardWith(true));
    const cases: [string, string][] = [
      ["/quotas", ""],
      ["/usage", ""],
      ["/skills", ""],
      ["/database", ""],
      ["/setup", ""],
      ["/providers", "provider=antigravity"],
      ["/settings", "section=general"],
      ["/settings", "section=connections&provider=antigravity"],
      ["/settings", "section=providers&provider=antigravity"],
      ["/settings", "section=providers&provider=opencode"],
      ["/settings", "section=providers&provider=codex"],
      ["/settings", "section=providers&provider=claude"],
      ["/settings", "section=providers"],
      ["/settings", "section=providers&provider=unknown"],
    ];
    for (const [pathname, search] of cases) {
      mocks.pathname = pathname;
      mocks.search = search;
      const html = shell();
      const header = html.slice(html.indexOf("<header"), html.indexOf("</header>"));
      expect(header, `${pathname}?${search}`).not.toContain("Modal Profile:");
      expect(html, `${pathname}?${search}`).not.toContain("Modal Profile:");
      expect(html, `${pathname}?${search}`).not.toContain("All Profiles");
    }
    for (const pathname of ["/sandboxes", "/snapshots"]) {
      mocks.pathname = pathname;
      mocks.search = "";
      const html = shell();
      const header = html.slice(html.indexOf("<header"), html.indexOf("</header>"));
      const main = html.slice(html.indexOf("<main"), html.indexOf("</main>"));
      expect(header, pathname).not.toContain("Modal Profile:");
      expect(main, pathname).toContain("Modal Profile:");
      expect(main, pathname).toContain("All Profiles");
    }
  });

  it("orders the main toolbar controls on /sandboxes and /snapshots", () => {
    mocks.search = "";
    mocks.pathname = "/sandboxes";
    const sandboxesHtml = renderWithDashboard(createElement(DashboardShell, null, "Body"), dashboardWith(true));
    const sandboxesMain = sandboxesHtml.slice(sandboxesHtml.indexOf("<main"), sandboxesHtml.indexOf("</main>"));
    const selectorAt = sandboxesMain.indexOf("Modal Profile:");
    const filterAt = sandboxesMain.indexOf("Filter apps, IDs, profiles...");
    const launchAt = sandboxesMain.indexOf("Launch Sandbox");
    expect(selectorAt).toBeGreaterThan(-1);
    expect(filterAt).toBeGreaterThan(selectorAt);
    expect(launchAt).toBeGreaterThan(filterAt);

    mocks.pathname = "/snapshots";
    const snapshotsHtml = renderWithDashboard(createElement(DashboardShell, null, "Body"), dashboardWith(true));
    const snapshotsMain = snapshotsHtml.slice(snapshotsHtml.indexOf("<main"), snapshotsHtml.indexOf("</main>"));
    const snapshotsSelectorAt = snapshotsMain.indexOf("Modal Profile:");
    const snapshotsFilterAt = snapshotsMain.indexOf("Filter apps, IDs, profiles...");
    expect(snapshotsSelectorAt).toBeGreaterThan(-1);
    expect(snapshotsFilterAt).toBeGreaterThan(snapshotsSelectorAt);
    expect(snapshotsMain).not.toContain("Launch Sandbox");
  });

  it("left-anchors the Modal Profile menu with a viewport-bounded width on /sandboxes and /snapshots", () => {
    for (const pathname of ["/sandboxes", "/snapshots"]) {
      mocks.pathname = pathname;
      mocks.search = "";
      const shellHtml = renderWithDashboard(
        createElement(DashboardShell, null, "Body"),
        dashboardWith(true),
      );
      const main = shellHtml.slice(shellHtml.indexOf("<main"), shellHtml.indexOf("</main>"));
      expect(main, pathname).toContain('aria-haspopup="menu"');

      const menuHtml = renderToStaticMarkup(
        createElement(ModalProfileMenu, {
          selectedProfile: "all",
          profiles,
          onSelect: () => undefined,
        }),
      );
      const menuTag = menuHtml.match(/<div[^>]*role="menu"[^>]*>/)?.[0] ?? "";
      const classes = (menuTag.match(/class="([^"]*)"/)?.[1] ?? "").split(/\s+/);
      expect(menuTag, pathname).not.toBe("");
      expect(classes, pathname).toContain("left-0");
      expect(classes, pathname).toContain("w-[min(18rem,calc(100vw-1.5rem))]");
      expect(classes, pathname).not.toContain("sm:left-auto");
      expect(classes, pathname).not.toContain("sm:right-0");
    }
  });

  it("appends the selected Modal Profile name to Sandboxes and Snapshots sidebar tooltips only when named", () => {
    const sandboxes = [
      { id: "sb-1", name: "Running", running: true, profile: "alpha" },
      { id: "sb-2", name: "Stopped", running: false, profile: "alpha" },
    ] as never;
    const snapshots = [
      { image_id: "im-1", name: "one", profile: "alpha" },
      { image_id: "im-2", name: "two", profile: "alpha" },
    ] as never;
    const render = (selected: string) => {
      mocks.pathname = "/quotas";
      mocks.search = "";
      return renderWithDashboard(
        createElement(DashboardShell, null, "Body"),
        createDashboard({
          initial: {
            modalProfile: { selected, profiles, loaded: true },
            inventory: { autoRefresh: true, sandboxes, snapshots },
          },
        }),
      );
    };
    const all = render("all");
    expect(all).toMatch(/id="nav-tab-sandboxes"[^>]*title="Sandboxes \(1\)"/);
    expect(all).toMatch(/id="nav-tab-snapshots"[^>]*title="Snapshots \(2\)"/);
    expect(all).toMatch(/id="nav-tab-quotas"[^>]*title="Quotas"/);

    const named = render("alpha");
    expect(named).toMatch(/id="nav-tab-sandboxes"[^>]*title="Sandboxes \(1\) — alpha"/);
    expect(named).toMatch(/id="nav-tab-snapshots"[^>]*title="Snapshots \(2\) — alpha"/);
    expect(named).toMatch(/id="nav-tab-quotas"[^>]*title="Quotas"/);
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
