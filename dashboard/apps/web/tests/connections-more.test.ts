import { createElement } from "react";
import { describe, expect, it, vi } from "vitest";

vi.mock("next/navigation", () => ({
  useSearchParams: () => new URLSearchParams("section=connections"),
  useRouter: () => ({ replace: vi.fn(), push: vi.fn() }),
}));
import type { HostConfigItem, ToolEntry } from "@dashboard/types";
import SetupPage from "@/app/setup/page";
import SettingsPage from "@/app/settings/page";
import { FreshSandboxModal } from "@/components/modals/fresh-sandbox-modal";
import { SnapshotLaunchModal } from "@/components/modals/snapshot-launch-modal";
import { createDashboard } from "@/lib/dashboard";
import { EMPTY_T3_CONNECT } from "@/lib/t3-connect";
import type { ModalProfilesState } from "@/lib/dashboard/connections";
import type { HostConfigState } from "@/lib/dashboard/host-config";
import { blockedReason, evaluateChecklist, type ChecklistFacts } from "@/lib/dashboard/setup-checklist";
import type { ToolsReportState } from "@/lib/dashboard/tools-report";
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
const secret = (key: string, configured: boolean, patch: Partial<HostConfigItem> = {}) =>
  item(key, { secret: true, exportable: false, configured, source: configured ? "saved" : null, hint: configured ? "…wxyz" : null, ...patch });
const SECRETS = ["gh_token", "tunnel_token", "age_private_key", "resource_plane_admin_token", "staging_age_private_key"] as const;

/** Everything configured except what `missing` names. */
function hostConfig(missing: readonly string[] = [], domain = true): HostConfigState {
  return {
    status: "ready",
    settings: [
      item("git_name", { configured: true, source: "saved", value: "Ada" }),
      item("git_email", { configured: true, source: "saved", value: "ada@example.com" }),
      item("timezone", { type: "timezone", configured: true, source: "saved", value: "UTC" }),
      item("ssh_public_key", { configured: true, source: "saved", value: "ssh-ed25519 AAAA you" }),
      item("gh_org_name", { configured: true, source: "saved", value: "acme" }),
      item("tunnel_domain", domain ? { configured: true, source: "saved", value: "box.example.com" } : {}),
      item("resource_plane_domain"),
    ],
    credentials: SECRETS.map((key) => secret(key, !missing.includes(key))),
  };
}
const modal: ModalProfilesState = {
  profiles: [{ name: "work", environment: "main", default: true, source: "saved", token_id_hint: "…a", token_secret_hint: "…b", updated_at: "x" }],
  defaultName: "work",
  status: "ready",
  login: null,
};
const tool = (name: string, status: ToolEntry["status"], patch: Partial<ToolEntry> = {}): ToolEntry => ({
  name,
  tier: "detected",
  status,
  detail: status === "ok" ? "1.0.0" : "not installed; its features are gated",
  ...patch,
});
const noTools: ToolsReportState = { tools: [], available: false, status: "idle" };
const facts = (host: HostConfigState, tools: ToolsReportState = noTools): ChecklistFacts => ({ hostConfig: host, modalProfiles: modal, toolsReport: tools });
const ids = (f: ChecklistFacts) => evaluateChecklist(f).map((entry) => entry.id);

describe("the new Connections in the Setup Checklist", () => {
  it("lists nothing when everything is saved", () => {
    expect(ids(facts(hostConfig()))).toEqual([]);
  });

  it("lists each missing Connection, with what it affects and where to fix it", () => {
    const entries = evaluateChecklist(facts(hostConfig(["tunnel_token", "age_private_key", "resource_plane_admin_token"], false)));
    expect(entries.map((e) => e.id)).toEqual(["tunnel-token", "age-key", "resource-plane"]);
    for (const entry of entries) {
      expect(entry.action.href).toBe("/settings?section=connections");
      expect(entry.blocks.length).toBeGreaterThan(0);
    }
    expect(blockedReason(entries, "central-config-store")).toMatch(/decryption key/);
    expect(blockedReason(entries, "cloudflare-tunnel")).toMatch(/tunnel token/);
  });

  it("asks for the tunnel domain only once a tunnel token is saved", () => {
    expect(ids(facts(hostConfig(["tunnel_token"], false)))).toEqual(["tunnel-token"]);
    expect(ids(facts(hostConfig([], false)))).toEqual(["tunnel-domain"]);
    expect(ids(facts(hostConfig([], true)))).toEqual([]);
  });

  it("says nothing while Host Configuration has not loaded", () => {
    expect(ids(facts({ status: "idle", settings: [], credentials: [] }))).toEqual([]);
    expect(ids(facts({ status: "unavailable", settings: [], credentials: [] }))).toEqual([]);
  });
});

describe("doctor results in the Setup Checklist", () => {
  const report = (tools: ToolEntry[], patch: Partial<ToolsReportState> = {}): ToolsReportState => ({ tools, available: true, status: "ready", ...patch });

  it("lists each missing provider CLI with its detail, hint, and what it blocks", () => {
    const entries = evaluateChecklist(
      facts(hostConfig(), report([tool("codex", "ok"), tool("opencode", "missing", { hint: "Install it with the script." }), tool("antigravity", "unsupported", { detail: "Linux x64 only" })])),
    );
    expect(entries.map((e) => e.id)).toEqual(["tool-antigravity", "tool-opencode"]);
    const opencode = entries.find((e) => e.id === "tool-opencode")!;
    expect(opencode.message).toContain("not installed; its features are gated");
    expect(opencode.message).toContain("Install it with the script.");
    expect(opencode.blocks.map((b) => b.label)).toEqual(["OpenCode models"]);
  });

  it("treats a failed sops download as missing, but a pinned-version warning on codex as working", () => {
    const entries = evaluateChecklist(facts(hostConfig(), report([tool("sops", "warn", { detail: "download failed: offline" }), tool("codex", "warn", { detail: "0.1.0 (pinned 0.2.0)" })])));
    expect(entries.map((e) => e.id)).toEqual(["tool-sops"]);
  });

  it("shows nothing on a Factory Host, before the report loads, or when it cannot be read", () => {
    const missing = [tool("opencode", "missing")];
    expect(ids(facts(hostConfig(), report(missing, { available: false })))).toEqual([]);
    expect(ids(facts(hostConfig(), report(missing, { status: "idle" })))).toEqual([]);
    expect(ids(facts(hostConfig(), report(missing, { status: "unavailable" })))).toEqual([]);
  });
});

const render = (page: () => unknown, host: HostConfigState, tools: Partial<ToolsReportState> = {}) =>
  renderWithDashboard(createElement(page as never), createDashboard({ initial: { hostConfig: host, connections: modal, toolsReport: tools } }));
const control = (html: string, id: string) => html.match(new RegExp(`<(?:input|textarea|button)[^>]*id="${id}"[^>]*>`))?.[0] ?? "";

describe("the new Connections cards", () => {
  it("offer write-only password fields that start empty and cannot be saved empty", () => {
    const html = render(SettingsPage, hostConfig(["tunnel_token", "age_private_key", "resource_plane_admin_token", "staging_age_private_key"]));
    for (const id of ["settings-tunnel-token", "settings-age-private-key", "settings-resource-plane-admin-token", "settings-staging-age-private-key"]) {
      expect(control(html, id)).toContain('type="password"');
      expect(control(html, id)).toContain('value=""');
      expect(control(html, `${id}-save`)).toContain('disabled=""');
      expect(control(html, `${id}-remove`)).toBe("");
    }
    expect(html).toContain("Cloudflare tunnel");
    expect(html).toContain("Configuration store");
    expect(html).toContain("Resource Plane");
    expect(html).toContain("Staging key");
  });

  it("show a saved Connection only as its hint, with a way to remove it", () => {
    const html = render(SettingsPage, hostConfig());
    expect(html).toContain("…wxyz");
    expect(control(html, "settings-age-private-key-remove")).not.toBe("");
    expect(control(html, "settings-age-private-key")).toContain('value=""');
  });

  it("show the derived public key for each saved age private key", () => {
    const host = hostConfig();
    const withPublic = {
      ...host,
      credentials: host.credentials.map((entry) =>
        entry.key === "age_private_key"
          ? { ...entry, public_key: "age1configuration" }
          : entry.key === "staging_age_private_key"
            ? { ...entry, public_key: "age1staging" }
            : entry,
      ),
    };
    const html = render(SettingsPage, withPublic);
    expect(html).toContain("Configuration-store public key");
    expect(html).toContain("age1configuration");
    expect(html).toContain("Staging public key");
    expect(html).toContain("age1staging");
  });

  it("list the tunnel domain and Resource Plane domain with their Connection, not under General", () => {
    const html = render(SettingsPage, hostConfig());
    expect(control(html, "settings-tunnel-domain")).toContain('value="box.example.com"');
    expect(control(html, "settings-resource-plane-domain")).not.toBe("");
    expect(html).not.toContain('id="settings-host-tunnel_domain"');
    expect(html).not.toContain('id="settings-host-resource_plane_domain"');
  });
});

describe("gating the new features", () => {
  it("keeps T3 mandatory, omits integrated tooling, and always reviews provider sign-ins", () => {
    const html = renderWithDashboard(
      createElement(FreshSandboxModal, {
        open: true,
        profiles: [],
        selectedProfile: "all",
        t3Connect: EMPTY_T3_CONNECT,
        onClose: vi.fn(),
        onToast: vi.fn(),
        onLaunched: vi.fn(),
      }),
      createDashboard({ initial: { hostConfig: hostConfig(), connections: modal } }),
    );
    expect(html).not.toContain("T3 Code Server");
    expect(html).not.toContain("Integrated Tooling");
    expect(html).not.toContain("Modal SDK");
    expect(html).not.toContain("SOPS");
    expect(html).toContain("Sign-ins for this sandbox");
  });

  it("the Setup page lists the missing items, and the launch dialog says what a missing key limits", () => {
    const missing = hostConfig(["tunnel_token", "age_private_key"], false);
    expect(render(SetupPage, missing)).toContain('data-checklist-item="age-key"');
    const dialog = (host: HostConfigState) =>
      renderWithDashboard(
        createElement(FreshSandboxModal, {
          open: true,
          profiles: [],
          selectedProfile: "all",
          t3Connect: EMPTY_T3_CONNECT,
          onClose: vi.fn(),
          onToast: vi.fn(),
          onLaunched: vi.fn(),
        }),
        createDashboard({ initial: { hostConfig: host, connections: modal } }),
      );
    expect(dialog(missing)).toContain('data-blocked-feature="central-config-store"');
    expect(dialog(missing)).toMatch(/<a[^>]*href="\/settings\?section=connections"[^>]*>Open Connections<\/a>/);
    expect(dialog(hostConfig())).not.toContain("data-blocked-feature");
  });

  it("the snapshot launch is disabled, with the reason, until a Modal Profile exists", () => {
    const launch = (profiles: ModalProfilesState) =>
      renderWithDashboard(
        createElement(SnapshotLaunchModal, {
          target: {
            image_id: "im-1234567890",
            name: "golden",
            launch_config: {
              vm: false,
              memory: null,
              admin: false,
              modal: true,
              sops: false,
              react_native: false,
              metro_port: 8081,
              no_cloudflare: false,
              xfce: false,
              xfce_port: 3000,
              xfce_password: null,
              xfce_password_configured: false,
              testing: false,
              repo: null,
              github_branch: null,
            },
          },
          profiles: [],
          selectedProfile: "all",
          onClose: vi.fn(),
          onToast: vi.fn(),
          onLaunched: vi.fn(),
        }),
        createDashboard({ initial: { hostConfig: hostConfig(), connections: profiles } }),
      );
    const button = (html: string) => html.match(/<button[^>]*>(?:(?!<\/button>).)*Launch Sandbox<\/button>/s)?.[0] ?? "";
    const blocked = launch({ profiles: [], defaultName: null, status: "ready", login: null });
    expect(button(blocked)).toContain('disabled=""');
    expect(blocked).toContain('data-blocked-feature="launch-sandbox"');
    expect(blocked).toMatch(/<a[^>]*href="\/settings\?section=modal"[^>]*>Open Modal<\/a>/);
    expect(blocked).not.toContain('href="/settings?section=connections"');
    const open = launch(modal);
    expect(open).not.toContain("data-blocked-feature");
    expect(open).not.toContain('href="/settings?section=modal"');
  });
});
