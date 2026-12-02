import { createElement } from "react";
import { describe, expect, it } from "vitest";
import type { HostConfigItem } from "@dashboard/types";
import SettingsPage from "@/app/settings/page";
import { createDashboard } from "@/lib/dashboard";
import type { HostConfigState } from "@/lib/dashboard/host-config";
import { renderWithDashboard } from "./support/render";

const item = (key: string, label: string, patch: Partial<HostConfigItem> = {}): HostConfigItem => ({
  key,
  label,
  type: "text",
  secret: false,
  exportable: true,
  configured: false,
  source: null,
  updated_at: null,
  value: null,
  ...patch,
});

const freshHost = (): HostConfigState => ({
  status: "ready",
  credentials: [],
  settings: [
    item("git_name", "Git name"),
    item("git_email", "Git email", { type: "email" }),
    item("timezone", "Timezone", { type: "timezone" }),
    item("tunnel_domain", "Tunnel domain", { type: "domain" }),
    item("ssh_public_key", "Sandbox SSH public key", {
      type: "ssh-public-key",
      configured: true,
      source: "default",
      value: "ssh-ed25519 AAAAC3Nza repo-key",
    }),
  ],
});

function render(hostConfig: Partial<HostConfigState>, timezone: () => string | null = () => "Europe/Berlin") {
  return renderWithDashboard(
    createElement(SettingsPage),
    createDashboard({ timezone, initial: { hostConfig } }),
  );
}
const control = (html: string, id: string) => html.match(new RegExp(`<(?:input|textarea|button)[^>]*id="${id}"[^>]*>`))?.[0] ?? "";

describe("Factory Settings sections", () => {
  it("lists categories and individual Connections in the desktop menu", () => {
    const html = render(freshHost());
    const nav = html.match(/<nav[^>]*aria-label="Factory Settings sections"[\s\S]*?<\/nav>/)?.[0] ?? "";
    expect([...nav.matchAll(/>([^<]+)<\/a>/g)].map((m) => m[1])).toEqual([
      "General",
      "Issue prompts",
      "Host defaults",
      "Connections",
      "Modal Profiles",
      "GitHub access",
      "Cloudflare tunnel",
      "Configuration store",
      "Resource Plane",
      "Quota Refresher",
      "Backup and Transfer",
    ]);
    const ids = ["settings-general", "settings-connections", "settings-quota-refresher", "settings-backup-transfer"];
    const positions = ids.map((id) => html.indexOf(`id="${id}"`));
    expect(positions.every((p) => p > -1)).toBe(true);
    expect(positions).toEqual([...positions].sort((a, b) => a - b));
    for (const id of ids) expect(nav).toContain(`href="#${id}"`);
  });

  it("keeps inactive panels mounted but only General visible on first entry", () => {
    const html = render(freshHost());
    const panels = [...html.matchAll(/<div( hidden="")? data-settings-panel="([^"]+)"/g)];
    expect(panels).toHaveLength(10);
    expect(panels.filter((p) => !p[1]).map((p) => p[2])).toEqual(["settings-general"]);
    expect(html).toContain('aria-label="Settings category"');
    expect(html).toContain('<optgroup label="Connections">');
  });

  it("gives Host defaults their own retained panel before Connections", () => {
    const html = render(freshHost());
    const general = html.indexOf('id="settings-general"');
    const connections = html.indexOf('id="settings-connections"');
    for (const id of ["settings-host-defaults"]) {
      expect(html.indexOf(`id="${id}"`)).toBeGreaterThan(general);
      expect(html.indexOf(`id="${id}"`)).toBeLessThan(connections);
    }
  });

  it("shows the host defaults without waiting for Factory Settings", () => {
    const html = render(freshHost());
    expect(html).toContain("Loading settings");
    for (const label of ["Git name", "Git email", "Timezone", "Tunnel domain", "Sandbox SSH public key"]) {
      expect(html).toContain(`>${label}</label>`);
    }
  });

  it("starts the timezone from the browser while none is stored, and leaves Save available", () => {
    const html = render(freshHost());
    expect(control(html, "settings-host-timezone")).toContain('value="Europe/Berlin"');
    expect(html).toContain("Suggested from your browser, not saved yet");
    expect(control(html, "settings-host-timezone-save")).not.toContain('disabled=""');
    expect(control(html, "settings-host-timezone-remove")).toBe("");
    // Nothing is proposed or typed for the other fields, so there is nothing to save yet.
    expect(control(html, "settings-host-git_name")).toContain('value=""');
    expect(control(html, "settings-host-git_name-save")).toContain('disabled=""');
  });

  it("starts empty, with Save disabled, when the browser cannot name a timezone", () => {
    const html = render(freshHost(), () => null);
    expect(control(html, "settings-host-timezone")).toContain('value=""');
    expect(control(html, "settings-host-timezone-save")).toContain('disabled=""');
  });

  it("shows a stored timezone, where it came from, and offers to remove it", () => {
    const state = freshHost();
    state.settings = state.settings.map((i) =>
      i.key === "timezone"
        ? { ...i, configured: true, source: "imported", value: "Asia/Kolkata", updated_at: "2026-11-30T10:00:00Z" }
        : i,
    );
    const html = render(state);
    expect(control(html, "settings-host-timezone")).toContain('value="Asia/Kolkata"');
    expect(html).toContain("Imported from the environment");
    expect(html).not.toContain("Suggested from your browser");
    expect(control(html, "settings-host-timezone-save")).toContain('disabled=""');
    expect(control(html, "settings-host-timezone-remove")).not.toBe("");
  });

  it("labels the SSH public key's built-in default and offers no removal for it", () => {
    const html = render(freshHost());
    expect(html).toContain("Built-in default");
    expect(html).toMatch(/<textarea[^>]*id="settings-host-ssh_public_key"[^>]*>ssh-ed25519 AAAAC3Nza repo-key<\/textarea>/);
    expect(control(html, "settings-host-ssh_public_key-remove")).toBe("");
  });

  it("says so, and offers a retry, when the Factory Backend cannot supply host defaults", () => {
    const html = render({ status: "unavailable", settings: [], credentials: [] });
    expect(html).toContain("Host defaults could not be loaded");
    expect(html).toContain("Try again");
    expect(html).toContain('id="settings-quota-refresher"');
  });

  it("keeps Provider Sign-ins on Providers and encrypted Credentials Transfer controls", () => {
    const html = render(freshHost());
    expect(html).toContain('href="/providers"');
    expect(html).toMatch(/id="settings-backup-transfer"[\s\S]*Re-enter dashboard password/);
  });
});
