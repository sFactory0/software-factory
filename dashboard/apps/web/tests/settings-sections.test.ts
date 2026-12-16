import { createElement, isValidElement, type ReactElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { HostConfigItem } from "@dashboard/types";

const nav = vi.hoisted(() => ({ search: "", replace: vi.fn() }));
vi.mock("next/navigation", () => ({
  useSearchParams: () => new URLSearchParams(nav.search),
  useRouter: () => ({ replace: nav.replace, push: vi.fn() }),
}));

import SettingsPage from "@/app/settings/page";
import {
  SETTINGS_GROUPS,
  SETTINGS_SECTIONS,
  filterSettingsSections,
  resolveSectionFromHash,
  resolveSettingsSection,
  settingsSectionHref,
} from "@/components/settings/sections";
import { SettingsSidebar } from "@/components/settings/settings-sidebar";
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

function render(
  hostConfig: Partial<HostConfigState>,
  {
    section = "host-defaults",
    timezone = () => "Europe/Berlin",
  }: { section?: string; timezone?: () => string | null } = {},
) {
  nav.search = section ? `section=${section}` : "";
  return renderWithDashboard(
    createElement(SettingsPage),
    createDashboard({ timezone, initial: { hostConfig } }),
  );
}

const control = (html: string, id: string) => html.match(new RegExp(`<(?:input|textarea|button)[^>]*id="${id}"[^>]*>`))?.[0] ?? "";

type Element = ReactElement<Record<string, unknown>>;
function findAll(node: unknown, match: (element: Element) => boolean): Element[] {
  if (Array.isArray(node)) return node.flatMap((child) => findAll(child, match));
  if (!isValidElement<Record<string, unknown>>(node)) return [];
  return [...(match(node) ? [node] : []), ...findAll(node.props.children, match)];
}

beforeEach(() => {
  nav.search = "";
  nav.replace.mockClear();
});

describe("Factory Settings section registry, routing, and search", () => {
  it("defines the eleven sections under Workspace, Integrations, and Data", () => {
    expect(SETTINGS_GROUPS.map((g) => g.label)).toEqual(["Workspace", "Integrations", "Data"]);
    expect(SETTINGS_SECTIONS.map((s) => [s.group, s.id, s.label])).toEqual([
      ["workspace", "general", "General"],
      ["workspace", "prompts", "Prompts"],
      ["workspace", "orchestration", "Orchestration"],
      ["workspace", "host-defaults", "Host Defaults"],
      ["integrations", "connections", "Connections"],
      ["integrations", "devices", "Devices"],
      ["integrations", "providers", "Providers"],
      ["integrations", "model-fallback", "Model Fallback"],
      ["integrations", "quota-refresher", "Quota Refresher"],
      ["data", "deployment", "Deployment"],
      ["data", "backup-transfer", "Backup & Transfer"],
    ]);
  });

  it("resolves ?section= and legacy #settings-* hashes to the owning section", () => {
    expect(resolveSettingsSection(null)).toBe("general");
    expect(resolveSettingsSection("unknown")).toBe("general");
    expect(resolveSettingsSection("prompts")).toBe("prompts");
    expect(resolveSettingsSection("providers")).toBe("providers");
    expect(resolveSettingsSection("model-fallback")).toBe("model-fallback");
    expect(resolveSettingsSection(null, "#settings-writing-model")).toBe("general");
    expect(resolveSettingsSection(null, "#settings-subagent-model")).toBe("general");
    expect(resolveSettingsSection(null, "#settings-connections")).toBe("connections");
    expect(resolveSettingsSection(null, "#settings-trusted-devices")).toBe("devices");
    expect(resolveSettingsSection(null, "#settings-providers")).toBe("providers");
    expect(resolveSettingsSection(null, "#settings-providers-codex")).toBe("providers");
    expect(resolveSettingsSection(null, "#settings-opencode")).toBe("connections");
    expect(resolveSettingsSection(null, "#settings-opencode-go")).toBe("connections");
    expect(resolveSettingsSection(null, "#settings-exa")).toBe("connections");
    expect(resolveSettingsSection(null, "#settings-context7")).toBe("connections");
    expect(resolveSettingsSection(null, "#settings-modal-profiles")).toBe("connections");
    expect(resolveSettingsSection(null, "#settings-model-fallback")).toBe("model-fallback");
    expect(resolveSettingsSection(null, "#settings-quota-refresher")).toBe("quota-refresher");
    expect(resolveSettingsSection(null, "#settings-host-defaults")).toBe("host-defaults");
    expect(resolveSettingsSection(null, "#settings-host-ssh_public_key")).toBe("host-defaults");
    expect(resolveSettingsSection(null, "#settings-issue-improvement")).toBe("prompts");
    expect(resolveSettingsSection(null, "#settings-work-on-issues")).toBe("prompts");
    expect(resolveSettingsSection(null, "#settings-backup-transfer")).toBe("backup-transfer");
    expect(resolveSettingsSection(null, "#settings-deployment")).toBe("deployment");
    expect(resolveSettingsSection(null, "#settings-deployment-stack")).toBe("deployment");
    expect(resolveSectionFromHash("#unrecognized")).toBeNull();
    expect(settingsSectionHref("prompts", "settings-issue-improvement")).toBe(
      "/settings?section=prompts#settings-issue-improvement",
    );
  });

  it("filters sections and sub-entries by keywords", () => {
    expect(filterSettingsSections("")).toHaveLength(11);
    const ssh = filterSettingsSections("ssh key");
    expect(ssh.map((r) => r.section.id)).toEqual(["host-defaults"]);
    expect(ssh[0].matchingEntries.map((e) => e.id)).toEqual(["settings-host-ssh_public_key"]);

    const tunnel = filterSettingsSections("tunnel");
    expect(tunnel.map((r) => r.section.id)).toEqual(["connections"]);
    expect(tunnel[0].matchingEntries.map((e) => e.id)).toEqual(["settings-cloudflare-tunnel"]);

    const exa = filterSettingsSections("exa");
    expect(exa.map((r) => r.section.id)).toEqual(["connections"]);
    expect(exa[0].matchingEntries.map((e) => e.id)).toEqual(["settings-opencode", "settings-exa"]);

    const context7 = filterSettingsSections("context7");
    expect(context7.map((r) => r.section.id)).toEqual(["connections"]);
    expect(context7[0].matchingEntries.map((e) => e.id)).toEqual(["settings-opencode", "settings-context7"]);

    const fallback = filterSettingsSections("fallback");
    expect(fallback.map((r) => r.section.id)).toEqual(["orchestration", "model-fallback", "backup-transfer"]);
    expect(fallback[0].matchingEntries.map((e) => e.id)).toContain("settings-orchestration-schema-fallback");
    expect(fallback[1].matchingEntries.map((e) => e.id)).toEqual(["settings-model-fallback"]);

    const rawYaml = filterSettingsSections("raw yaml");
    expect(rawYaml.map((r) => r.section.id)).toEqual(["orchestration"]);
    expect(rawYaml[0].matchingEntries.map((entry) => entry.id)).toContain("settings-orchestration-yaml");

    const integrations = filterSettingsSections("integrations");
    expect(integrations.map((r) => r.section.id)).toEqual(["connections", "devices", "providers", "model-fallback", "quota-refresher"]);
    expect(integrations.every((r) => r.matchingEntries.length === 0)).toBe(true);

    const signIns = filterSettingsSections("device sign-in");
    expect(signIns.map((r) => r.section.id)).toEqual(["providers"]);
    expect(signIns[0].matchingEntries.map((e) => e.id)).toEqual(["provider-tab-codex"]);

    const workspace = filterSettingsSections("workspace");
    expect(workspace.map((r) => r.section.id)).toEqual(["general", "prompts", "orchestration", "host-defaults", "connections"]);
    expect(workspace[4].matchingEntries.map((e) => e.id)).toEqual(["settings-modal-profiles"]);

    const combined = filterSettingsSections("host ssh");
    expect(combined.map((r) => r.section.id)).toEqual(["host-defaults", "devices"]);
    expect(combined[0].matchingEntries.map((e) => e.id)).toEqual(["settings-host-ssh_public_key"]);

    expect(filterSettingsSections("nonexistent-xyz")).toEqual([]);
  });
});

describe("Factory Settings single-section layout", () => {
  const SECTION_MARKERS: Record<string, string> = {
    general: 'id="settings-general"',
    prompts: 'id="settings-prompts"',
    "host-defaults": 'id="settings-host-defaults"',
    connections: 'id="settings-connections"',
    providers: 'id="settings-providers"',
    "model-fallback": 'id="settings-model-fallback"',
    "quota-refresher": 'id="settings-quota-refresher"',
    deployment: 'id="settings-deployment"',
    "backup-transfer": 'id="settings-backup-transfer"',
  };

  it("renders the grouped sidebar, search input, mobile section picker, and defaults to General", () => {
    const html = render(freshHost(), { section: "" });
    const navHtml = html.match(/<nav[^>]*aria-label="Factory Settings sections"[\s\S]*?<\/nav>/)?.[0] ?? "";
    expect(navHtml).toContain("Workspace");
    expect(navHtml).toContain("Integrations");
    expect(navHtml).toContain("Data");
    for (const section of SETTINGS_SECTIONS) {
      expect(navHtml).toContain(`id="settings-nav-${section.id}"`);
    }
    expect(html).toContain('id="settings-search"');
    expect(html).toContain('id="settings-mobile-section"');
    expect(html).toMatch(/id="settings-nav-general"[^>]*aria-current="page"/);
    expect(html).toContain('id="settings-general"');
  });

  it.each(Object.entries(SECTION_MARKERS))("mounts only %s when ?section=%s is active", (id, marker) => {
    const html = render(freshHost(), { section: id });
    expect(html).toContain(marker);
    for (const [otherId, otherMarker] of Object.entries(SECTION_MARKERS)) {
      if (otherId !== id) expect(html).not.toContain(otherMarker);
    }
  });

  it("shows unsaved indicators in sidebar and mobile picker, and handles search sub-entry jumps", () => {
    const onSelect = vi.fn();
    const onSearchChange = vi.fn();
    const dirty = {
      general: false,
      orchestration: false,
      prompts: true,
      "host-defaults": false,
      connections: false,
      devices: false,
      providers: false,
      "model-fallback": false,
      "quota-refresher": false,
      deployment: false,
      "backup-transfer": false,
    };
    const unfiltered = renderToStaticMarkup(
      createElement(SettingsSidebar, {
        activeId: "general",
        searchQuery: "",
        lastSavedText: "Dec 3",
        dirtySections: dirty,
        onSearchChange,
        onSelect,
      }),
    );
    expect(unfiltered).toContain('data-unsaved-section="prompts"');
    expect(unfiltered).toContain("Workspace · Prompts (unsaved)");

    const filtered = renderToStaticMarkup(
      createElement(SettingsSidebar, {
        activeId: "general",
        searchQuery: "ssh",
        lastSavedText: "Dec 3",
        dirtySections: dirty,
        onSearchChange,
        onSelect,
      }),
    );
    expect(filtered).toContain("Sandbox SSH public key");
    expect(filtered).not.toContain('id="settings-nav-connections"');
    expect(filtered).toContain("Workspace · General");

    const tree = SettingsSidebar({
      activeId: "general",
      searchQuery: "ssh",
      lastSavedText: "Dec 3",
      dirtySections: {
        general: false,
        orchestration: false,
        prompts: false,
        "host-defaults": false,
        connections: false,
        devices: false,
        providers: false,
        "model-fallback": false,
        "quota-refresher": false,
        deployment: false,
        "backup-transfer": false,
      },
      onSearchChange,
      onSelect,
    });
    const jumpButton = findAll(tree, (el) => el.type === "button" && el.props.children === "Sandbox SSH public key")[0];
    (jumpButton.props.onClick as () => void)();
    expect(onSelect).toHaveBeenCalledWith("host-defaults", "settings-host-ssh_public_key");
  });
});

describe("Host Defaults section", () => {
  it("shows the host defaults without waiting for Factory Settings", () => {
    const html = render(freshHost());
    expect(html).toContain('id="settings-host-defaults"');
    for (const label of ["Git name", "Git email", "Timezone", "Sandbox SSH public key"]) {
      expect(html).toContain(`>${label}</label>`);
    }
    expect(html).not.toContain(">Tunnel domain</label>");
  });

  it("starts the timezone from the browser while none is stored, and leaves Save available", () => {
    const html = render(freshHost());
    expect(control(html, "settings-host-timezone")).toContain('value="Europe/Berlin"');
    expect(html).toContain("Suggested from your browser, not saved yet");
    expect(control(html, "settings-host-timezone-save")).not.toContain('disabled=""');
    expect(control(html, "settings-host-timezone-remove")).toBe("");
    expect(control(html, "settings-host-git_name")).toContain('value=""');
    expect(control(html, "settings-host-git_name-save")).toContain('disabled=""');
  });

  it("starts empty, with Save disabled, when the browser cannot name a timezone", () => {
    const html = render(freshHost(), { timezone: () => null });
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
  });

  it("keeps Provider Sign-ins in their own Settings section and encrypted Credentials Transfer on Backup & Transfer", () => {
    const connectionsHtml = render(freshHost(), { section: "connections" });
    expect(connectionsHtml).toContain('href="/settings?section=providers"');
    const providersHtml = render(freshHost(), { section: "providers" });
    expect(providersHtml).toContain('id="settings-providers"');
    expect(providersHtml).toContain(">Codex accounts</h2>");
    const backupHtml = render(freshHost(), { section: "backup-transfer" });
    expect(backupHtml).toMatch(/id="settings-backup-transfer"[\s\S]*Re-enter dashboard password/);
  });

  it("manages OpenCode, Exa, and Context7 under Connections", () => {
    const html = render(freshHost(), { section: "connections" });
    expect(html).toContain('id="settings-opencode"');
    expect(html).toContain("OpenCode, Exa, and Context7");
    expect(html).toContain('id="settings-exa-api-key"');
    expect(html).toContain('id="settings-context7-api-key"');
    expect(html).toContain("Connect Context7");
    // The OpenCode Go key is a Sign-in, managed under Providers rather than in this card.
    expect(html).not.toContain('id="opencode-key"');
    expect(html).toContain('href="/settings?section=providers&amp;provider=opencode"');
    expect(html).toContain("Open Exa API keys");
    expect(html).toContain("Open Context7 dashboard");
  });
});
