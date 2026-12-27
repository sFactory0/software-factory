import { createElement } from "react";
import { describe, expect, it, vi } from "vitest";
import { account, loadedSignIns } from "./support/sign-ins";

const nav = vi.hoisted(() => ({ search: "section=connections" }));
vi.mock("next/navigation", () => ({
  usePathname: () => "/settings",
  useSearchParams: () => new URLSearchParams(nav.search),
  useRouter: () => ({ replace: vi.fn(), push: vi.fn() }),
}));
import SettingsPage from "@/app/settings/page";
import { createDashboard } from "@/lib/dashboard";
import type { SignInAccountsState } from "@/lib/dashboard/sign-in-accounts";
import { renderWithDashboard } from "./support/render";

const render = (search: string, signInAccounts?: Partial<SignInAccountsState>) => {
  nav.search = search;
  return renderWithDashboard(createElement(SettingsPage), createDashboard({
    initial: {
      hostConfig: { status: "ready", settings: [], credentials: [] },
      connections: { profiles: [], defaultName: null, status: "ready", login: null },
      signInAccounts,
    },
  }));
};

describe("Factory Host connection card", () => {
  it("offers write-only activation controls before any saved connection", () => {
    const html = render("section=connections");
    expect(html).toContain("Factory Host");
    expect(html).toContain("Load from saved environment");
    expect(html).toContain('id="settings-factory-host-load"');
    expect(html).toContain("The private key stays on the backend");
    expect(html).toContain("Fetch host fingerprint");
    expect(html).toContain("Verify and activate");
    expect(html).toContain('id="settings-factory-host-key"');
    expect(html).toContain('id="settings-factory-host-key-file"');
    expect(html).toContain('id="settings-factory-host-probe"');
    expect(html).toContain('id="settings-factory-host-activate"');
    expect(html).not.toContain('id="settings-factory-host-test"');
  });
});

describe("Factory Host holds every Sign-in", () => {
  it("lists each Provider's Sign-ins under Providers, with no Factory Host Sign-in form", () => {
    const html = render("section=providers&provider=codex", loadedSignIns([account({ name: "Work" })]));
    expect(html).toContain('aria-label="Work account"');
    expect(html).not.toContain('id="host-provider"');
    expect(html).not.toContain('id="host-name"');
    expect(html).not.toContain("Factory Host Sign-ins");
  });
});
