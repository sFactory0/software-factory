import { createElement } from "react";
import { describe, expect, it, vi } from "vitest";

const mocks = vi.hoisted(() => ({
  pathname: "/quotas",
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

import { DashboardShell } from "@/components/dashboard-shell";
import { createDashboard } from "@/lib/dashboard";
import { renderWithDashboard } from "./support/render";

function shellHtml(pathname: string): string {
  mocks.pathname = pathname;
  mocks.search = "";
  return renderWithDashboard(
    createElement(DashboardShell, null, createElement("div", null, "Page body")),
    createDashboard(),
  );
}

describe("Factory Dashboard section sidebar", () => {
  it("places the seven sections in one sidebar before the scrolling page, not inside it", () => {
    const html = shellHtml("/quotas");
    const navStart = html.indexOf('<nav id="dashboard-nav"');
    const navEnd = html.indexOf("</nav>", navStart);
    const mainStart = html.indexOf("<main");

    expect(navStart).toBeGreaterThan(-1);
    expect(navEnd).toBeGreaterThan(navStart);
    expect(navEnd).toBeLessThan(mainStart);

    const navHtml = html.slice(navStart, navEnd);
    expect(navHtml.match(/id="nav-tab-/g)).toHaveLength(7);
    expect(navHtml).toContain('id="nav-tab-skills"');
    expect(navHtml).toContain('href="/skills"');
    expect(navHtml).toContain('id="nav-tab-database"');
    expect(navHtml).not.toContain('id="nav-tab-builder"');
    expect(navHtml).not.toContain('id="nav-tab-scratchpad"');
    expect(navHtml).not.toContain("Scratchpad");
    expect(html.slice(mainStart).match(/id="nav-tab-/g)).toBeNull();
  });

  it("keeps a single copy of each section, so the mobile drawer and the sidebar share one set of links", () => {
    const html = shellHtml("/quotas");
    expect(html.match(/id="nav-tab-/g)).toHaveLength(7);
    expect(html.match(/id="dashboard-nav"/g)).toHaveLength(1);
  });

  it("marks the Skills section active on /skills", () => {
    const html = shellHtml("/skills");
    expect(html).toMatch(/id="nav-tab-skills"[^>]*aria-current="page"/);
    expect(html.match(/aria-current="page"/g)).toHaveLength(1);
  });

  it("connects the header menu button to the navigation it opens, closed by default", () => {
    const html = shellHtml("/quotas");
    expect(html).toMatch(/<button[^>]*aria-controls="dashboard-nav"[^>]*>/);
    expect(html).toMatch(/<button[^>]*aria-label="Open navigation"[^>]*aria-expanded="false"/);
  });

  it("marks only the current section as the current page, and gives every section a name for the icon-only rail", () => {
    const html = shellHtml("/usage");
    expect(html).toMatch(/id="nav-tab-usage"[^>]*aria-current="page"/);
    expect(html.match(/aria-current="page"/g)).toHaveLength(1);
    expect(html).toMatch(/id="nav-tab-quotas"[^>]*title="Quotas"/);
    expect(html).toMatch(/id="nav-tab-usage"[^>]*title="Usage"/);
  });
});
