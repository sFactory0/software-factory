import { createElement } from "react";
import { describe, expect, it, vi } from "vitest";
import type { HostConfigItem, StoredModalProfile } from "@dashboard/types";

// Providers reads its selected tab from the query string, so render it with a navigation stub like the
// Settings tests do. The Setup page itself does not read search params.
const nav = vi.hoisted(() => ({ search: "", replace: vi.fn(), push: vi.fn() }));
vi.mock("next/navigation", () => ({
  usePathname: () => "/setup",
  useSearchParams: () => new URLSearchParams(nav.search),
  useRouter: () => ({ replace: nav.replace, push: nav.push }),
}));

import SetupPage from "@/app/setup/page";
import { createDashboard } from "@/lib/dashboard";
import type { HostConfigState } from "@/lib/dashboard/host-config";
import { renderWithDashboard } from "./support/render";

const item = (key: string, patch: Partial<HostConfigItem> = {}): HostConfigItem => ({
  key,
  label: key,
  type: "text",
  secret: false,
  exportable: true,
  configured: false,
  source: null,
  updated_at: null,
  value: null,
  ...patch,
});
const saved = (key: string, patch: Partial<HostConfigItem> = {}) =>
  item(key, { configured: true, source: "saved", value: "saved", ...patch });

/** A fresh install: the GitHub Connection is listed but not saved, and no Modal Profile exists yet. */
const missingConnections = (): HostConfigState => ({
  status: "ready",
  settings: [],
  credentials: [],
});

/** Every Checklist item is answered, so the Checklist renders nothing. */
const readyHost = (): HostConfigState => ({
  status: "ready",
  settings: [
    saved("git_name", { value: "Ada" }),
    saved("git_email", { value: "ada@example.com" }),
    saved("timezone", { type: "timezone", value: "Europe/Berlin" }),
    saved("ssh_public_key", { value: "ssh-ed25519 AAAA" }),
  ],
  credentials: [],
});

const profile: StoredModalProfile = {
  name: "work",
  environment: "main",
  default: true,
  source: "saved",
  token_id_hint: "…a1b2",
  token_secret_hint: "…c3d4",
  updated_at: "2026-12-01T10:00:00Z",
};

describe("Setup page", () => {
  it("welcomes the operator, shows the three steps, and links to Sandboxes and to Settings", () => {
    const html = renderWithDashboard(createElement(SetupPage), createDashboard());

    expect(html.match(/<h1\b/g)).toHaveLength(1);
    expect(html).toContain("Welcome to your Factory");
    expect(html).toContain("This Factory runs on this computer");
    expect(html).toContain("Connect the accounts you already use");
    expect(html).toContain("sandboxes run on Modal");

    for (const step of ["Connect Modal", "Connect a GitHub organization and providers", "Open Sandboxes"]) {
      expect(html).toContain(step);
    }
    expect(html).not.toContain("Builder");
    expect(html).toMatch(/<a[^>]*href="\/sandboxes"[^>]*>Open Sandboxes<\/a>/);
    expect(html).toMatch(/<a[^>]*href="\/sandboxes"[^>]*>Skip to Sandboxes<\/a>/);
    expect(html).toMatch(/<a[^>]*href="\/settings"[^>]*>All settings<\/a>/);
  });

  it("reuses the Modal, GitHub and Provider cards instead of its own forms", () => {
    const html = renderWithDashboard(
      createElement(SetupPage),
      createDashboard({ initial: { hostConfig: missingConnections() } }),
    );

    expect(html).toContain(">Modal and GitHub Organization</h3>");
    expect(html).toContain("Modal Profiles");
    expect(html).toContain("GitHub Organization Connection");
    expect(html).not.toContain('id="settings-cloudflare-tunnel"');
    expect(html).not.toContain('id="settings-resource-plane"');

    expect(html).toContain('id="settings-providers"');
    expect(html).toContain(">Providers</h2>");
    expect(html).toContain('role="tablist"');
    expect(html).toContain("Codex accounts");
  });

  it("shows the Setup Checklist while a required connection is missing", () => {
    const html = renderWithDashboard(
      createElement(SetupPage),
      createDashboard({
        initial: {
          hostConfig: missingConnections(),
          connections: { profiles: [], defaultName: null, status: "ready" },
          githubConnection: { status: "ready", view: null },
        },
      }),
    );

    expect(html).toContain("Setup Checklist");
    expect(html).toContain('data-checklist-item="modal-profile"');
    expect(html).toContain('data-checklist-item="github"');
  });

  it("renders no Setup Checklist once the required connections are ready", () => {
    const html = renderWithDashboard(
      createElement(SetupPage),
      createDashboard({
        initial: {
          hostConfig: readyHost(),
          connections: { profiles: [profile], defaultName: "work", status: "ready" },
          githubConnection: { status: "ready", view: {
            configured: true, state: "connected",
            connection: { state: "connected", organization: "acme", app_id: "1", app_slug: "sf", installation_id: "2",
              repository_selection: "selected", permissions: {}, repositories_count: 1, verified_at: null, error: null, updated_at: null },
            pending_flow: null, pending_cleanup: [], error: null, settings: [], private_key: null,
          } as never },
        },
      }),
    );

    expect(html).not.toContain("Setup Checklist");
    expect(html).not.toContain("data-checklist-item");
  });
});
