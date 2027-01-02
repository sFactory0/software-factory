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
  resolveSettingsLocation,
  resolveSettingsSection,
  searchSettings,
  settingsHashParams,
  settingsSectionHref,
  settingsSubTabParams,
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
      source: "saved",
      managed: true,
      exportable: false,
      fingerprint: "SHA256:repo-key",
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
  it("defines the ten sections under Workspace, Integrations, and Data", () => {
    expect(SETTINGS_GROUPS.map((g) => g.label)).toEqual(["Workspace", "Integrations", "Data"]);
    expect(SETTINGS_SECTIONS.map((s) => [s.group, s.id, s.label])).toEqual([
      ["workspace", "general", "General"],
      ["workspace", "orchestration", "Orchestration"],
      ["workspace", "opencode", "OpenCode"],
      ["workspace", "host-defaults", "Host Defaults"],
      ["integrations", "connections", "Connections"],
      ["integrations", "modal", "Modal"],
      ["integrations", "devices", "Devices"],
      ["integrations", "providers", "Providers"],
      ["integrations", "quota-refresher", "Quota Refresher"],
      ["data", "backup-transfer", "Backup & Transfer"],
    ]);
  });

  it("resolves ?section=, legacy ?schema=, and legacy #settings-* hashes to the owning section", () => {
    expect(resolveSettingsSection(null)).toBe("general");
    expect(resolveSettingsSection("unknown")).toBe("general");
    expect(resolveSettingsSection("prompts")).toBe("general");
    expect(resolveSettingsSection("factory-test-user")).toBe("general");
    expect(resolveSettingsSection(null, "#settings-factory-test-user")).toBe("general");
    expect(resolveSettingsSection(null, "#settings-factory-test-user-password")).toBe("general");
    expect(resolveSettingsSection("opencode")).toBe("opencode");
    expect(resolveSettingsSection("providers")).toBe("providers");
    expect(resolveSettingsSection(null, "#settings-writing-model")).toBe("general");
    expect(resolveSettingsSection(null, "#settings-writing-catalog")).toBe("general");
    expect(resolveSettingsSection(null, "#settings-subagent-model")).toBe("general");
    expect(resolveSettingsSection(null, "#settings-connections")).toBe("connections");
    expect(resolveSettingsSection(null, "#settings-trusted-devices")).toBe("devices");
    expect(resolveSettingsSection(null, "#settings-providers")).toBe("providers");
    expect(resolveSettingsSection(null, "#settings-providers-codex")).toBe("providers");
    expect(resolveSettingsSection(null, "#settings-opencode")).toBe("connections");
    expect(resolveSettingsSection(null, "#settings-opencode-go")).toBe("connections");
    expect(resolveSettingsSection(null, "#settings-opencode-settings")).toBe("opencode");
    expect(resolveSettingsSection(null, "#settings-exa")).toBe("connections");
    expect(resolveSettingsSection(null, "#settings-context7")).toBe("connections");
    expect(resolveSettingsSection(null, "#settings-modal")).toBe("modal");
    expect(resolveSettingsSection(null, "#settings-modal-profiles")).toBe("modal");
    expect(resolveSettingsSection(null, "#settings-modal-apps")).toBe("modal");
    expect(resolveSettingsSection(null, "#settings-quota-refresher")).toBe("quota-refresher");
    expect(resolveSettingsSection(null, "#settings-host-defaults")).toBe("host-defaults");
    expect(resolveSettingsSection(null, "#settings-host-ssh_public_key")).toBe("host-defaults");
    expect(resolveSettingsSection(null, "#settings-issue-improvement")).toBe("general");
    expect(resolveSettingsSection(null, "#settings-prompts")).toBe("general");
    expect(resolveSettingsSection(null, "#settings-backup-transfer")).toBe("backup-transfer");
    expect(resolveSettingsSection(null, "#settings-orchestration-schema-models")).toBe("general");
    expect(resolveSettingsSection(null, "#settings-orchestration-schema-writing_model")).toBe("general");
    expect(resolveSettingsSection(null, "#settings-orchestration-schema-prompts")).toBe("general");
    expect(resolveSettingsSection(null, "#settings-orchestration-schema-opencode")).toBe("opencode");
    expect(resolveSettingsSection(null, "#settings-orchestration-schema-t3")).toBe("orchestration");
    expect(resolveSettingsSection(null, "#settings-orchestration-apply")).toBe("general");
    expect(resolveSectionFromHash("#settings-credentials-transfer")).toBeNull();
    expect(resolveSectionFromHash("#unrecognized")).toBeNull();
    expect(settingsSectionHref("general", "settings-writing-catalog")).toBe(
      "/settings?section=general#settings-writing-catalog",
    );
  });

  it("maps legacy ?schema= links and anchors to owning sections and real anchors for URL rewriting", () => {
    expect(resolveSettingsLocation({ section: "orchestration", schema: "models", hash: "#settings-orchestration-schema-models" }))
      .toEqual({ sectionId: "general", targetId: "settings-writing-catalog", rewrite: true });
    expect(resolveSettingsLocation({ section: "orchestration", schema: "writing_model", hash: "#settings-orchestration-schema-writing_model" }))
      .toEqual({ sectionId: "general", targetId: "settings-writing-model", rewrite: true });
    expect(resolveSettingsLocation({ section: "orchestration", schema: "prompts", hash: "#settings-orchestration-schema-prompts" }))
      .toEqual({ sectionId: "general", targetId: "settings-general", rewrite: true });
    expect(resolveSettingsLocation({ section: "prompts" }))
      .toEqual({ sectionId: "general", targetId: null, rewrite: true });
    expect(resolveSettingsLocation({ section: "factory-test-user" }))
      .toEqual({ sectionId: "general", targetId: null, rewrite: true });
    expect(resolveSettingsLocation({ hash: "#settings-factory-test-user-email" }))
      .toEqual({ sectionId: "general", targetId: "settings-general", rewrite: true });
    expect(resolveSettingsLocation({ section: "general", hash: "#settings-factory-test-user" }))
      .toEqual({ sectionId: "general", targetId: "settings-general", rewrite: true });
    expect(resolveSettingsLocation({ section: "prompts", hash: "#settings-issue-improvement" }))
      .toEqual({ sectionId: "general", targetId: "settings-general", rewrite: true });
    expect(resolveSettingsLocation({ hash: "#settings-prompts" }))
      .toEqual({ sectionId: "general", targetId: "settings-general", rewrite: true });
    expect(resolveSettingsLocation({ hash: "#settings-issue-improvement" }))
      .toEqual({ sectionId: "general", targetId: "settings-general", rewrite: true });
    expect(resolveSettingsLocation({ schema: "prompts" }))
      .toEqual({ sectionId: "general", targetId: null, rewrite: true });
    expect(resolveSettingsLocation({ section: "orchestration", schema: "opencode", hash: "#settings-orchestration-schema-opencode" }))
      .toEqual({ sectionId: "opencode", targetId: "settings-opencode-settings", rewrite: true });
    expect(resolveSettingsLocation({ section: "orchestration", schema: "t3", hash: "#settings-orchestration-schema-t3" }))
      .toEqual({ sectionId: "orchestration", targetId: "settings-orchestration-structured", rewrite: true });
    expect(resolveSettingsLocation({ section: "orchestration", hash: "#settings-orchestration-apply" }))
      .toEqual({ sectionId: "general", targetId: "settings-apply-btn", rewrite: true });
    expect(resolveSettingsLocation({ section: "providers", schema: "models" }))
      .toEqual({ sectionId: "providers", targetId: null, rewrite: true });
    expect(resolveSettingsLocation({ hash: "#settings-opencode" }))
      .toEqual({ sectionId: "connections", targetId: "settings-opencode", rewrite: true });
    expect(resolveSettingsLocation({ hash: "#settings-writing-model" }))
      .toEqual({ sectionId: "general", targetId: "settings-writing-model", rewrite: true });
    expect(resolveSettingsLocation({ section: "general", hash: "#settings-writing-model" }).rewrite).toBe(false);
    expect(resolveSettingsLocation({ section: "connections", hash: "#settings-modal-profiles" }))
      .toEqual({ sectionId: "modal", targetId: "settings-modal-profiles", rewrite: true });
    expect(resolveSettingsLocation({ section: "connections", hash: "#settings-modal-apps" }))
      .toEqual({ sectionId: "modal", targetId: "settings-modal-apps", rewrite: true });
    expect(resolveSettingsLocation({ hash: "#settings-modal-profiles" }))
      .toEqual({ sectionId: "modal", targetId: "settings-modal-profiles", rewrite: true });
    expect(resolveSettingsLocation({ section: "modal", hash: "#settings-modal-apps" }))
      .toEqual({ sectionId: "modal", targetId: "settings-modal-apps", rewrite: false });
  });

  it("filters sections and sub-entries by keywords", () => {
    expect(filterSettingsSections("")).toHaveLength(10);
    const ssh = filterSettingsSections("ssh key");
    expect(ssh.map((r) => r.section.id)).toEqual(["host-defaults", "connections"]);
    expect(ssh[0].matchingEntries.map((e) => e.id)).toEqual(["settings-host-ssh_public_key"]);
    // The Factory Host card is also an SSH host that takes a private key.
    expect(ssh[1].matchingEntries.map((e) => e.id)).toEqual(["settings-factory-host"]);

    const tunnel = filterSettingsSections("tunnel");
    expect(tunnel.map((r) => r.section.id)).toEqual(["connections"]);
    expect(tunnel[0].matchingEntries.map((e) => e.id)).toEqual(["settings-cloudflare-tunnel"]);

    const exa = filterSettingsSections("exa");
    expect(exa.map((r) => r.section.id)).toEqual(["connections"]);
    expect(exa[0].matchingEntries.map((e) => e.id)).toEqual(["settings-opencode", "settings-exa"]);

    const context7 = filterSettingsSections("context7");
    expect(context7.map((r) => r.section.id)).toEqual(["connections"]);
    expect(context7[0].matchingEntries.map((e) => e.id)).toEqual(["settings-opencode", "settings-context7"]);

    // Model Fallback is retired (ADR 0239): no section, entry or Orchestration tab still answers to its name.
    expect(filterSettingsSections("fallback")).toEqual([]);
    // Credentials Transfer is retired (ADR 0245): no section, entry or hash still answers to it.
    expect(filterSettingsSections("credentials transfer")).toEqual([]);
    // Prompts and Scratchpad are retired: nothing still answers to their names.
    expect(filterSettingsSections("issue improvement")).toEqual([]);
    expect(filterSettingsSections("scratchpad")).toEqual([]);

    const modalApps = filterSettingsSections("modal apps");
    expect(modalApps.map((r) => r.section.id)).toEqual(["modal"]);
    expect(modalApps[0].matchingEntries.map((e) => e.id)).toEqual([
      "settings-modal-profiles",
      "settings-modal-apps",
    ]);
    expect(searchSettings("modal apps").map((result) => result.href)).toEqual([
      "/settings?section=modal#settings-modal-profiles",
      "/settings?section=modal#settings-modal-apps",
    ]);
    expect(searchSettings("modal profiles").map((result) => result.href)).toEqual([
      "/settings?section=modal#settings-modal-profiles",
      "/settings?section=modal#settings-modal-apps",
    ]);

    const rawYaml = filterSettingsSections("raw yaml");
    expect(rawYaml.map((r) => r.section.id)).toEqual(["orchestration"]);
    expect(rawYaml[0].matchingEntries.map((entry) => entry.id)).toContain("settings-orchestration-yaml");

    const integrations = filterSettingsSections("integrations");
    expect(integrations.map((r) => r.section.id)).toEqual(["connections", "modal", "devices", "providers", "quota-refresher"]);
    expect(integrations.every((r) => r.matchingEntries.length === 0)).toBe(true);

    const signIns = filterSettingsSections("device sign-in");
    expect(signIns.map((r) => r.section.id)).toEqual(["providers"]);
    expect(signIns[0].matchingEntries.map((e) => e.id)).toEqual(["provider-tab-codex"]);

    const workspace = filterSettingsSections("workspace");
    expect(workspace.map((r) => r.section.id)).toEqual([
      "general",
      "orchestration",
      "opencode",
      "host-defaults",
      "modal",
    ]);
    expect(workspace[4].matchingEntries.map((e) => e.id)).toEqual(["settings-modal-profiles"]);
    expect(filterSettingsSections("test user")).toEqual([]);
    expect(filterSettingsSections("Factory Test User")).toEqual([]);

    const combined = filterSettingsSections("host ssh");
    expect(combined.map((r) => r.section.id)).toEqual(["host-defaults", "connections", "devices"]);
    expect(combined[0].matchingEntries.map((e) => e.id)).toEqual(["settings-host-ssh_public_key"]);
    expect(combined[1].matchingEntries.map((e) => e.id)).toEqual(["settings-factory-host"]);

    expect(filterSettingsSections("nonexistent-xyz")).toEqual([]);
  });
});

describe("Factory Settings single-section layout", () => {
  const SECTION_MARKERS: Record<string, string> = {
    general: 'id="settings-general"',
    orchestration: 'id="settings-orchestration-structured"',
    opencode: 'id="settings-opencode-settings"',
    "host-defaults": 'id="settings-host-defaults"',
    connections: 'id="settings-connections"',
    modal: 'id="settings-modal"',
    providers: 'id="settings-providers"',
    "quota-refresher": 'id="settings-quota-refresher"',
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
    expect(navHtml).not.toContain('id="settings-nav-prompts"');
    expect(html).toContain('id="settings-search"');
    expect(html).toContain('id="settings-mobile-section"');
    expect(html).toMatch(/id="settings-nav-general"[^>]*aria-current="page"/);
    expect(html).toContain('id="settings-general"');
    const connectionsAt = navHtml.indexOf('id="settings-nav-connections"');
    const modalAt = navHtml.indexOf('id="settings-nav-modal"');
    const devicesAt = navHtml.indexOf('id="settings-nav-devices"');
    expect(connectionsAt).toBeGreaterThan(-1);
    expect(modalAt).toBeGreaterThan(connectionsAt);
    expect(devicesAt).toBeGreaterThan(modalAt);
    expect(navHtml).toMatch(/id="settings-nav-modal"[^>]*>[\s\S]*?Modal/);
  });

  it.each(Object.entries(SECTION_MARKERS))("mounts only %s when ?section=%s is active", (id, marker) => {
    const html = render(freshHost(), { section: id });
    expect(html).toContain(marker);
    for (const [otherId, otherMarker] of Object.entries(SECTION_MARKERS)) {
      if (otherId !== id) expect(html).not.toContain(otherMarker);
    }
  });

  it("routes legacy ?section=prompts to General and renders no Prompts section", () => {
    const html = render(freshHost(), { section: "prompts" });
    expect(html).toContain('id="settings-general"');
    expect(html).not.toContain('id="settings-prompts"');
  });

  it("routes legacy ?section=factory-test-user to General and renders no Factory Test User section", () => {
    const html = render(freshHost(), { section: "factory-test-user" });
    expect(html).toContain('id="settings-general"');
    expect(html).not.toContain('id="settings-factory-test-user"');
    expect(html).not.toContain("Factory Test User");
  });

  it("renders the OpenCode section and keeps ownership in the registry entries", () => {
    const openHtml = render(freshHost(), { section: "opencode" });
    expect(openHtml).toContain('id="settings-opencode-settings"');
    expect(openHtml).toContain("Loading OpenCode settings…");
    expect(openHtml).not.toContain('id="settings-orchestration-yaml"');

    const orchestration = SETTINGS_SECTIONS.find((section) => section.id === "orchestration");
    expect(orchestration?.description).not.toMatch(/Agent roles/i);
    expect(orchestration?.entries.map((entry) => entry.id)).toEqual([
      "settings-orchestration-structured",
      "settings-orchestration-yaml",
    ]);
    expect(orchestration?.entries.some((entry) => entry.params?.schema !== undefined)).toBe(false);

    const general = SETTINGS_SECTIONS.find((section) => section.id === "general");
    expect(general?.entries.map((entry) => entry.id)).toEqual([
      "settings-writing-model",
      "settings-writing-catalog",
      "settings-default-repository",
      "settings-apply-btn",
    ]);
    const opencode = SETTINGS_SECTIONS.find((section) => section.id === "opencode");
    expect(opencode?.entries.map((entry) => entry.id)).toEqual(["settings-opencode-settings"]);
    expect(SETTINGS_SECTIONS.map((section) => String(section.id))).not.toContain("prompts");
  });

  it("shows unsaved indicators in sidebar and mobile picker, and handles search sub-entry jumps", () => {
    const onSelect = vi.fn();
    const onSearchChange = vi.fn();
    const dirty = {
      general: false,
      orchestration: true,
      opencode: false,
      "host-defaults": false,
      connections: false,
      modal: false,
      devices: false,
      providers: false,
      "quota-refresher": false,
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
    expect(unfiltered).toContain('data-unsaved-section="orchestration"');
    expect(unfiltered).toContain("Workspace · Orchestration (unsaved)");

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
    expect(filtered).not.toContain('id="settings-nav-orchestration"');
    expect(filtered).not.toContain('data-unsaved-section="orchestration"');
    expect(filtered).toContain('id="settings-nav-connections"');
    expect(filtered).toContain("Factory Host");
    expect(filtered).toContain("Workspace · General");

    const tree = SettingsSidebar({
      activeId: "general",
      searchQuery: "ssh",
      lastSavedText: "Dec 3",
      dirtySections: {
        general: false,
        orchestration: false,
        opencode: false,
        "host-defaults": false,
        connections: false,
        modal: false,
        devices: false,
        providers: false,
        "quota-refresher": false,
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

  it("shows the generated SSH public key read-only with its fingerprint and Rotate action", () => {
    const html = render(freshHost());
    expect(html).toMatch(/<textarea[^>]*id="settings-host-ssh_public_key"[^>]*>ssh-ed25519 AAAAC3Nza repo-key<\/textarea>/);
    expect(html).toContain("SHA256:repo-key");
    expect(html).toContain("Stored in Host Defaults");
    expect(control(html, "settings-host-ssh_public_key-rotate")).toContain('id="settings-host-ssh_public_key-rotate"');
    expect(html).toContain("Rotate SSH key");
    expect(control(html, "settings-host-ssh_public_key-remove")).toBe("");
    expect(control(html, "settings-host-ssh_public_key-save")).toBe("");
  });

  it("says so, and offers a retry, when the Factory Backend cannot supply host defaults", () => {
    const html = render({ status: "unavailable", settings: [], credentials: [] });
    expect(html).toContain("Host defaults could not be loaded");
    expect(html).toContain("Try again");
  });

  it("keeps Provider Sign-ins in their own Settings section and no Credentials Transfer on Backup & Transfer", () => {
    const connectionsHtml = render(freshHost(), { section: "connections" });
    expect(connectionsHtml).toContain('href="/settings?section=providers"');
    const providersHtml = render(freshHost(), { section: "providers" });
    expect(providersHtml).toContain('id="settings-providers"');
    expect(providersHtml).toContain(">Codex accounts</h2>");
    const backupHtml = render(freshHost(), { section: "backup-transfer" });
    expect(backupHtml).toContain('id="settings-backup-transfer"');
    expect(backupHtml).toContain('id="settings-export"');
    expect(backupHtml).toContain('id="settings-import"');
    expect(backupHtml).not.toContain("Google Drive");
    expect(backupHtml).not.toContain("Restore T3 usage");
    expect(backupHtml).not.toContain('id="settings-credentials-transfer"');
    expect(backupHtml).not.toContain("Credentials Transfer");
    expect(backupHtml).not.toContain("Re-enter dashboard password");
    expect(SETTINGS_SECTIONS.find((s) => s.id === "backup-transfer")?.entries.map((entry) => entry.id)).toEqual([
      "settings-export",
      "settings-import",
    ]);
  });

  it("puts Modal Profiles and Modal Apps in their own Modal section and not Connections", () => {
    const connectionsHtml = render(freshHost(), { section: "connections" });
    expect(connectionsHtml).toContain('id="settings-connections"');
    expect(connectionsHtml).not.toContain('id="settings-modal-profiles"');
    expect(connectionsHtml).not.toContain('id="settings-modal-apps"');
    expect(connectionsHtml).not.toContain("Modal Profiles");
    const modalHtml = render(freshHost(), { section: "modal" });
    expect(modalHtml).toContain('id="settings-modal"');
    expect(modalHtml).toContain("Modal Profiles");
    expect(modalHtml).toContain("Modal Apps");
    const profilesAt = modalHtml.indexOf('id="settings-modal-profiles"');
    const appsAt = modalHtml.indexOf('id="settings-modal-apps"');
    expect(profilesAt).toBeGreaterThan(-1);
    expect(appsAt).toBeGreaterThan(profilesAt);
    expect(modalHtml).toContain("Not refreshed yet. Use Refresh Modal Apps to list live Apps for every Modal Profile.");
    expect(modalHtml).not.toContain('data-modal-apps-row');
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

describe("Factory Settings search: deep links and index completeness", () => {
  const entries = () => SETTINGS_SECTIONS.flatMap((section) => section.entries);

  it("opens Provider, General catalog, and OpenCode entries through their real anchors", () => {
    const claude = entries().find((entry) => entry.id === "provider-tab-claude");
    expect(settingsSectionHref("providers", claude?.id, claude?.params)).toBe(
      "/settings?section=providers&provider=claude#provider-tab-claude",
    );
    const catalog = entries().find((entry) => entry.id === "settings-writing-catalog");
    expect(settingsSectionHref("general", catalog?.id, catalog?.params)).toBe(
      "/settings?section=general#settings-writing-catalog",
    );
    const opencode = entries().find((entry) => entry.id === "settings-opencode-settings");
    expect(settingsSectionHref("opencode", opencode?.id, opencode?.params)).toBe(
      "/settings?section=opencode#settings-opencode-settings",
    );
    expect(settingsSubTabParams(new URLSearchParams("section=providers&provider=claude&schema=models"))).toEqual({
      provider: "claude",
    });
    expect(settingsHashParams("settings-orchestration-schema-fallback")).toBeUndefined();
    expect(settingsHashParams("settings-orchestration-schema-models")).toBeUndefined();
  });

  it("gives every Provider tab the parameter that selects it and keeps no Orchestration schema tabs", () => {
    for (const entry of entries()) {
      const provider = entry.id.match(/^provider-tab-(.+)$/)?.[1];
      if (provider) expect(entry.params).toEqual({ provider });
    }
    expect(entries().some((entry) => entry.params?.schema !== undefined)).toBe(false);
  });

  it("finds Factory Host and Staging key under Connections and links to their cards", () => {
    expect(resolveSectionFromHash("#settings-factory-host")).toBe("connections");
    expect(resolveSectionFromHash("#settings-staging-key")).toBe("connections");
    expect(searchSettings("staging key").map((result) => result.href)).toEqual([
      "/settings?section=connections#settings-staging-key",
    ]);
    expect(searchSettings("factory host").map((result) => result.href)).toContain(
      "/settings?section=connections#settings-factory-host",
    );
  });

  it("returns a Provider tab with its tab link, and section-level results for a matched group", () => {
    expect(searchSettings("claude").map((result) => result.href)).toContain(
      "/settings?section=providers&provider=claude#provider-tab-claude",
    );
    expect(searchSettings("integrations").map((result) => [result.sectionId, result.entry])).toEqual([
      ["connections", null],
      ["modal", null],
      ["devices", null],
      ["providers", null],
      ["quota-refresher", null],
    ]);
    expect(searchSettings("integrations")[0]).toMatchObject({ href: "/settings?section=connections" });
    expect(searchSettings("credentials transfer")).toEqual([]);
    expect(searchSettings("   ")).toEqual([]);
  });

  it("indexes every settings container the page renders, or reaches it as a section", () => {
    // Section roots open their section; the page layout and read-only status panels are not search targets.
    const sectionRoots = new Set([
      "settings-general",
      "settings-orchestration-structured",
      "settings-opencode-settings",
      "settings-host-defaults",
      "settings-connections",
      "settings-modal",
      "settings-devices",
      "settings-providers",
      "settings-quota-refresher",
      "settings-backup-transfer",
    ]);
    // Layout wrappers, read-only status panels, and the OpenCode Go pointer inside its card (the card's entry leads there).
    const notSearchable = new Set(["settings-panel", "settings-apply-results", "settings-opencode-go"]);
    const indexed = new Set(entries().map((entry) => entry.id));
    const unindexed: string[] = [];
    for (const section of SETTINGS_SECTIONS) {
      const html = render(freshHost(), { section: section.id });
      for (const match of html.matchAll(/<(?:section|div)\b[^>]*\sid="(settings-[\w-]+)"/g)) {
        const id = match[1];
        if (!indexed.has(id) && !sectionRoots.has(id) && !notSearchable.has(id)) unindexed.push(`${section.id}: ${id}`);
      }
    }
    expect(unindexed).toEqual([]);
  });
});
