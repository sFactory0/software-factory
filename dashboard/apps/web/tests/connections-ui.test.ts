import { createElement } from "react";
import { describe, expect, it, vi } from "vitest";

const nav = vi.hoisted(() => ({ search: "section=connections" }));
vi.mock("next/navigation", () => ({
  useSearchParams: () => new URLSearchParams(nav.search),
  useRouter: () => ({ replace: vi.fn(), push: vi.fn() }),
}));
import type { GitHubConnectionView, HostConfigItem, ModalLoginAttempt, StoredModalProfile } from "@dashboard/types";
import SettingsPage from "@/app/settings/page";
import SetupPage from "@/app/setup/page";
import { createDashboard } from "@/lib/dashboard";
import type { ModalProfilesState } from "@/lib/dashboard/connections";
import type { HostConfigState } from "@/lib/dashboard/host-config";
import type { GithubConnectionState } from "@/lib/dashboard/github-connection";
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
const profile = (name: string, patch: Partial<StoredModalProfile> = {}): StoredModalProfile => ({
  name,
  environment: "main",
  default: false,
  source: "saved",
  token_id_hint: "…a1b2",
  token_secret_hint: "…c3d4",
  updated_at: "2026-12-01T10:00:00Z",
  ...patch,
});

const empty = (): HostConfigState => ({
  status: "ready",
  settings: [item("git_name", { label: "Git name" })],
  credentials: [],
});
const connected = (): HostConfigState => ({
  status: "ready",
  settings: [item("git_name")],
  credentials: [],
});
const githubView = (state: GitHubConnectionView["state"]): GitHubConnectionView => ({
  configured: state === "connected",
  state,
  connection: {
    state,
    organization: state === "connected" ? "acme" : null,
    app_id: state === "connected" ? "123" : null,
    app_slug: state === "connected" ? "sf-app" : null,
    installation_id: state === "connected" ? "456" : null,
    repository_selection: state === "connected" ? "selected" : null,
    permissions: state === "connected"
      ? { metadata: "read", contents: "write", actions: "write", workflows: "write", issues: "write", pull_requests: "write" }
      : {},
    repositories_count: state === "connected" ? 5 : null,
    verified_at: state === "connected" ? "2026-12-16T10:00:00Z" : null,
    error: state === "error" ? "Reconnect the GitHub App." : null,
    updated_at: null,
  },
  pending_flow: null,
  pending_cleanup: [],
  error: state === "error" ? "Reconnect the GitHub App." : null,
  settings: [],
  private_key: { ...item("github_app_private_key", { secret: true, exportable: false }), label: "GitHub App private key", type: "github-app-private-key" },
});
const githubState = (state: GitHubConnectionView["state"] = "not_connected") => ({
  status: "ready" as const,
  view: githubView(state),
  manifestForm: null,
  notice: "",
});
const modal = (patch: Partial<ModalProfilesState> = {}): ModalProfilesState => ({ profiles: [], defaultName: null, status: "ready", login: null, ...patch });
const login = (patch: Partial<ModalLoginAttempt> = {}): ModalLoginAttempt => ({
  id: "attempt-1",
  name: "work",
  mode: "add",
  status: "waiting",
  url: "https://modal.com/token-flow/tf-test",
  error: null,
  expires_at: "2026-12-08T11:00:00Z",
  workspace: null,
  user_code: null,
  ...patch,
});

const render = (
  page: () => unknown,
  hostConfig: HostConfigState,
  connections: ModalProfilesState,
  github: Partial<GithubConnectionState> = githubState(),
  section = "connections",
) => {
  nav.search = page === SettingsPage ? `section=${section}` : "";
  return renderWithDashboard(createElement(page as never), createDashboard({ initial: {
    hostConfig,
    connections,
    githubConnection: github,
    factorySettings: {
      settings: { writing_model: "codex-luna", default_repository: null, org: "acme", updated_at: null, options: [] },
      catalog: { org: "acme", refreshed_at: null, repos: [] },
    },
  } }));
};
const control = (html: string, id: string) =>
  html.match(new RegExp(`<(?:input|textarea|button|select|summary|a)[^>]*id="${id}"[^>]*>`))?.[0] ?? "";

describe("Connections section", () => {
  it("names the factory dashboard and docs in the Vercel Connection card", () => {
    const html = render(SettingsPage, empty(), modal());
    expect(html).toContain("Factory Dashboard and Factory Docs releases");
  });

  it("with nothing configured, Modal offers to add a profile and Connections offers GitHub Organization Connection, with no secret", () => {
    const modalHtml = render(SettingsPage, empty(), modal(), githubState(), "modal");
    expect(modalHtml).toContain("No Modal Profile yet");
    expect(control(modalHtml, "modal-profile-connect")).toContain('disabled=""');
    expect(modalHtml).toContain("Advanced: paste a token instead");
    expect(control(modalHtml, "modal-profile-new-save")).toContain('disabled=""');
    expect(control(modalHtml, "modal-profile-new-token-secret")).toContain('type="password"');
    expect(modalHtml).not.toContain("GitHub Organization Connection");

    const html = render(SettingsPage, empty(), modal());
    expect(html).not.toContain("No Modal Profile yet");
    expect(html).toContain("GitHub Organization Connection");
    expect(html).toContain('data-github-connection-state="not_connected"');
    expect(control(html, "github-connection-account-type")).not.toBe("");
    expect(control(html, "github-connection-organization")).not.toBe("");
    expect(control(html, "github-connection-connect")).toContain('disabled=""');
    expect(html).not.toContain('id="settings-github-token"');
    expect(html).not.toContain("gh_token");
    expect(html).toContain("Advanced: import existing GitHub App credentials");
  });

  it("lists stored profiles with the default marked, masked hints, and per-profile actions", () => {
    const html = render(
      SettingsPage,
      connected(),
      modal({ defaultName: "work", profiles: [profile("work", { default: true }), profile("play", { source: "imported" })] }),
      githubState(),
      "modal",
    );
    expect(html).toContain('data-modal-profile="work"');
    expect(html).toContain("…a1b2");
    expect(html).toContain("…c3d4");
    expect(html).toContain("Imported from the environment");
    expect(control(html, "modal-profile-work-default")).toBe("");
    expect(control(html, "modal-profile-play-default")).not.toBe("");
    expect(control(html, "modal-profile-play-replace")).not.toBe("");
    expect(control(html, "modal-profile-play-remove")).not.toBe("");
    expect(control(html, "modal-profile-play-reconnect")).not.toBe("");
  });

  it("shows a live modal.com sign-in with its link and cancel, and disables starting another", () => {
    const html = render(
      SettingsPage,
      connected(),
      modal({ login: login(), defaultName: "work", profiles: [profile("work", { default: true })] }),
      githubState(),
      "modal",
    );
    expect(html).toContain('data-modal-login="waiting"');
    expect(control(html, "modal-login-url")).toContain('href="https://modal.com/token-flow/tf-test"');
    expect(control(html, "modal-login-cancel")).not.toBe("");
    expect(control(html, "modal-profile-connect")).toContain('disabled=""');
    expect(control(html, "modal-profile-work-reconnect")).toContain('disabled=""');
  });

  it("shows the Modal sign-in code beside the link, so the operator can match it on modal.com", () => {
    const html = render(
      SettingsPage,
      connected(),
      modal({ login: login({ user_code: "ABCD-1234" }), defaultName: "work", profiles: [profile("work", { default: true })] }),
      githubState(),
      "modal",
    );
    expect(html).toContain("Enter this code on modal.com:");
    expect(html).toMatch(/<code[^>]*id="modal-login-code"[^>]*>ABCD-1234<\/code>/);
    expect(html.match(/<code[^>]*id="modal-login-code"[^>]*>/)?.[0]).toContain("font-mono");
    expect(control(html, "modal-login-url")).toContain('href="https://modal.com/token-flow/tf-test"');
    expect(control(html, "modal-login-cancel")).not.toBe("");
  });

  it("omits the code when the attempt carries none", () => {
    const html = render(
      SettingsPage,
      connected(),
      modal({ login: login({ user_code: null }), defaultName: "work", profiles: [profile("work", { default: true })] }),
      githubState(),
      "modal",
    );
    expect(html).not.toContain("Enter this code");
    expect(html).not.toContain('id="modal-login-code"');
    expect(control(html, "modal-login-url")).not.toBe("");
  });

  it("shows a replace sign-in banner inside the matching profile row, not above the list", () => {
    const html = render(
      SettingsPage,
      connected(),
      modal({
        login: login({ mode: "replace", name: "work", user_code: "ABCD-1234" }),
        defaultName: "work",
        profiles: [profile("work", { default: true }), profile("play")],
      }),
      githubState(),
      "modal",
    );
    const rowStart = html.indexOf('data-modal-profile="work"');
    const rowEnd = html.indexOf("</li>", rowStart);
    const banner = html.indexOf('data-modal-login="waiting"');
    expect(html.match(/data-modal-login=/g)).toHaveLength(1);
    expect(rowStart).toBeGreaterThan(-1);
    expect(banner).toBeGreaterThan(rowStart);
    expect(banner).toBeLessThan(rowEnd);
    expect(html.indexOf('id="modal-login-code"')).toBeGreaterThan(banner);
  });

  it("shows an add sign-in banner inside AddProfileForm after Connect Modal, not above the list", () => {
    const html = render(
      SettingsPage,
      connected(),
      modal({
        login: login({ mode: "add", name: "play", user_code: "WXYZ-5678" }),
        defaultName: "work",
        profiles: [profile("work", { default: true })],
      }),
      githubState(),
      "modal",
    );
    const connectTag = control(html, "modal-profile-connect");
    const connectAt = html.indexOf(connectTag);
    const connectEnd = html.indexOf("</button>", connectAt);
    const banner = html.indexOf('data-modal-login="waiting"');
    const formStart = html.indexOf("Connect a Modal Profile");
    expect(html.match(/data-modal-login=/g)).toHaveLength(1);
    expect(formStart).toBeGreaterThan(-1);
    expect(html.indexOf('data-modal-profile="work"')).toBeLessThan(formStart);
    expect(banner).toBeGreaterThan(connectEnd);
    expect(banner).toBeLessThan(html.indexOf("Advanced: paste a token instead"));
  });

  it("keeps one fallback banner at the top when a replace attempt's profile is gone", () => {
    const html = render(
      SettingsPage,
      connected(),
      modal({
        login: login({ mode: "replace", name: "removed", user_code: "GONE-0000" }),
        defaultName: "work",
        profiles: [profile("work", { default: true })],
      }),
      githubState(),
      "modal",
    );
    expect(html.match(/data-modal-login=/g)).toHaveLength(1);
    const banner = html.indexOf('data-modal-login="waiting"');
    expect(banner).toBeGreaterThan(-1);
    expect(banner).toBeLessThan(html.indexOf('data-modal-profile="work"'));
    expect(control(html, "modal-login-cancel")).not.toBe("");
  });

  it("keeps one fallback banner at the top for an add attempt while profiles are not ready", () => {
    const html = render(
      SettingsPage,
      connected(),
      modal({ status: "idle", login: login({ mode: "add", name: "play", user_code: "WAIT-0000" }), profiles: [] }),
      githubState(),
      "modal",
    );
    expect(html.match(/data-modal-login=/g)).toHaveLength(1);
    const banner = html.indexOf('data-modal-login="waiting"');
    expect(banner).toBeGreaterThan(-1);
    expect(banner).toBeLessThan(html.indexOf("Loading Modal Profiles"));
    expect(html).not.toContain('id="modal-profile-connect"');
    expect(control(html, "modal-login-cancel")).not.toBe("");
  });

  it("shows a failed sign-in with its fixed error and a dismiss action", () => {
    const html = render(
      SettingsPage,
      connected(),
      modal({ login: login({ status: "error", url: null, error: "Modal rejected this token ID and secret." }), defaultName: "work", profiles: [profile("work", { default: true })] }),
      githubState(),
      "modal",
    );
    expect(html).toContain('data-modal-login="error"');
    expect(html).toContain("Modal rejected this token ID and secret.");
    expect(control(html, "modal-login-dismiss")).not.toBe("");
    expect(control(html, "modal-login-cancel")).toBe("");
  });

  it("shows the connected organization, repository selection, permissions, and verify/reconnect/remove actions", () => {
    const html = render(SettingsPage, connected(), modal(), githubState("connected"));
    expect(html).toContain("Connected organization");
    expect(html).toContain('data-github-connection-state="connected"');
    expect(html).toContain('data-github-connection-org="acme"');
    expect(html).toContain("Selected repositories (5 repositories)");
    expect(html).toContain("Contents: Read and write");
    expect(html).toContain("Actions: Read and write");
    expect(html).toContain("Actions write is used only for manual workflow dispatch");
    expect(control(html, "github-connection-verify")).not.toBe("");
    expect(control(html, "github-connection-reconnect")).not.toBe("");
    expect(control(html, "github-connection-remove")).not.toBe("");
    expect(html).toContain('id="settings-github-app-id"');
    expect(html).toContain('id="settings-github-app-installation"');
    expect(html).toContain('id="settings-github-app-key"');
    expect(html).not.toContain("Saved token");
  });

  it("shows connection errors and cleanup pending warnings without returning credentials", () => {
    const disconnected = githubState("error");
    disconnected.view = { ...disconnected.view!, pending_cleanup: [{
      id: "cred-1", repository: "acme/private", sandbox_id: "sb-1", backend: "modal",
      expires_at: "2026-12-20T00:00:00Z", revoked: true, cleanup_pending: true, created_at: "2026-12-16T00:00:00Z",
    }] };
    const html = render(SettingsPage, connected(), modal(), disconnected);
    expect(html).toContain("Needs attention");
    expect(html).toContain("Reconnect the GitHub App.");
    expect(html).toContain('id="github-connection-cleanup"');
    expect(html).toContain("acme/private");
  });

  it("says so, and offers a retry, when Modal Profiles cannot be loaded", () => {
    const html = render(SettingsPage, empty(), modal({ status: "unavailable" }), githubState(), "modal");
    expect(html).toContain("Modal Profiles could not be loaded");
    expect(html).toContain("Try again");
  });
});

describe("gated features with nothing configured", () => {
  it("the Setup page shows the Setup Checklist items and says what is missing", () => {
    const html = render(SetupPage, empty(), modal(), githubState("not_connected"));
    expect(html).toContain('data-checklist-item="modal-profile"');
    expect(html).toContain('data-checklist-item="github"');
    expect(html).toContain("Add a Modal Profile");
    expect(html).toContain("Connect GitHub");
    expect(html).toContain('href="/settings?section=modal"');
    expect(html).toContain('href="/settings?section=connections"');
  });

  it("General says the Repository Catalog is blocked until GitHub is connected", () => {
    const html = render(SettingsPage, empty(), modal({ profiles: [profile("work", { default: true })] }), githubState("not_connected"), "general");
    expect(html).toContain('data-blocked-feature="repository-catalog"');
    expect(html).toMatch(/GitHub Organization Connection/);
    expect(html).toContain('href="/settings?section=connections"');
  });

  it("nothing is gated, and no checklist item shows, once both Connections exist", () => {
    const html = render(SetupPage, connected(), modal({ defaultName: "work", profiles: [profile("work", { default: true })] }), githubState("connected"));
    expect(html).not.toContain("data-blocked-feature");
    expect(html).not.toContain('data-checklist-item="modal-profile"');
    expect(html).not.toContain('data-checklist-item="github"');
  });

  it("nothing is gated while the facts have not loaded", () => {
    const html = render(SettingsPage, { status: "idle", settings: [], credentials: [] }, modal({ status: "idle" }), { status: "idle", view: null, manifestForm: null, notice: "" }, "general");
    expect(html).not.toContain("data-blocked-feature");
  });
});
