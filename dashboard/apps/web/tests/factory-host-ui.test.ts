import { createElement } from "react";
import { describe, expect, it, vi } from "vitest";

vi.mock("next/navigation", () => ({
  useSearchParams: () => new URLSearchParams("section=connections"),
  useRouter: () => ({ replace: vi.fn(), push: vi.fn() }),
}));
import SettingsPage from "@/app/settings/page";
import { createDashboard } from "@/lib/dashboard";
import { renderWithDashboard } from "./support/render";

const render = () =>
  renderWithDashboard(createElement(SettingsPage), createDashboard({
    initial: {
      hostConfig: { status: "ready", settings: [], credentials: [] },
      connections: { profiles: [], defaultName: null, status: "ready", login: null },
    },
  }));

describe("Factory Host connection card", () => {
  it("offers write-only activation controls before any saved connection", () => {
    const html = render();
    expect(html).toContain("Factory Host");
    expect(html).toContain("Load from Project Store");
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
