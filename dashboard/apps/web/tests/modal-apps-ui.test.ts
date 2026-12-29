import { createElement } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";

const nav = vi.hoisted(() => ({ search: "section=modal" }));
vi.mock("next/navigation", () => ({
  useSearchParams: () => new URLSearchParams(nav.search),
  useRouter: () => ({ replace: vi.fn(), push: vi.fn() }),
}));
import type { HostConfigItem, ModalAppRow, ModalAppsGroup } from "@dashboard/types";
import SettingsPage from "@/app/settings/page";
import { ModalAppsCard } from "@/components/settings/modal-apps-card";
import { createDashboard } from "@/lib/dashboard";
import type { ModalAppsState } from "@/lib/dashboard/modal-apps";
import type { ModalProfilesState } from "@/lib/dashboard/connections";
import type { HostConfigState } from "@/lib/dashboard/host-config";
import { renderWithDashboard } from "./support/render";

const row = (appId = "ap-1", patch: Partial<ModalAppRow> = {}): ModalAppRow => ({
  app_id: appId,
  name: `Billing ${appId}`,
  state: "deployed",
  created_at: "2026-12-01T10:00:00Z",
  deployed_at: "2026-12-02T10:00:00Z",
  functions_count: 3,
  servers_count: 2,
  error: null,
  ...patch,
});

const group = (profile = "alpha", patch: Partial<ModalAppsGroup> = {}): ModalAppsGroup => ({
  profile,
  environment: "main",
  available: true,
  apps: [row()],
  refreshed_at: "2026-12-27T10:00:00Z",
  attempted_at: "2026-12-27T10:00:00Z",
  error: null,
  ...patch,
});

const appsState = (patch: Partial<ModalAppsState> = {}): ModalAppsState => ({
  groups: [],
  status: "ready",
  refreshing: false,
  stopping: null,
  ...patch,
});

const hostItem = (key: string): HostConfigItem => ({
  key,
  label: key,
  type: "text",
  secret: false,
  exportable: true,
  configured: false,
  source: null,
  updated_at: null,
  value: null,
});

const hostConfig = (): HostConfigState => ({ status: "ready", settings: [hostItem("git_name")], credentials: [] });
const connections = (): ModalProfilesState => ({ profiles: [], defaultName: null, status: "ready", login: null });

const renderCard = (state: ModalAppsState) =>
  renderWithDashboard(
    createElement(ModalAppsCard),
    createDashboard({ initial: { modalApps: state } }),
  );
const control = (html: string, id: string) =>
  html.match(new RegExp(`<(?:input|textarea|button|select|summary|a)[^>]*id="${id}"[^>]*>`))?.[0] ?? "";
const summary = (html: string, profile: string) =>
  html.match(
    new RegExp(`<details[^>]*data-modal-apps-profile="${profile}"[^>]*>[\\s\\S]*?<summary[^>]*>([\\s\\S]*?)</summary>`),
  )?.[1] ?? "";

afterEach(() => vi.unstubAllGlobals());

describe("Modal Apps card", () => {
  it("mounts with its id, title, an explicit Refresh Modal Apps button, and not-yet-refreshed prompt", () => {
    const html = renderCard(appsState({ status: "idle" }));
    expect(html).toContain('id="settings-modal-apps"');
    expect(html).toContain("Modal Apps");
    expect(html).toContain("Refresh Modal Apps");
    expect(html).toContain("Not refreshed yet. Use Refresh Modal Apps to list live Apps for every Modal Profile.");
    expect(html).not.toContain("Loading Modal Apps");
    expect(html).not.toContain("No Modal Profiles configured.");
    expect(html).not.toContain('id="modal-apps-retry"');
    expect(html).not.toContain("data-modal-apps-row");
  });

  it("shows no App rows or GET retry before the first refresh, even when groups are seeded", () => {
    const html = renderCard(appsState({ status: "idle", groups: [group()] }));
    expect(html).toContain("Not refreshed yet");
    expect(html).not.toContain("data-modal-apps-row");
    expect(html).not.toContain("data-modal-apps-profile");
    expect(html).not.toContain('id="modal-apps-retry"');
    expect(html).not.toContain("Modal Apps could not be loaded");
  });

  it("renders each Profile as a collapsed details disclosure with name, environment, and live-App count", () => {
    const html = renderCard(appsState({
      groups: [
        group("alpha", { environment: "dev", apps: [row("ap-1"), row("ap-2")] }),
        group("beta", { available: false, apps: [], refreshed_at: null, attempted_at: null, error: null }),
      ],
    }));
    const alphaTag = html.match(/<details[^>]*data-modal-apps-profile="alpha"[^>]*>/)?.[0] ?? "";
    expect(alphaTag).not.toBe("");
    expect(alphaTag).not.toMatch(/\sopen\b/);
    const betaTag = html.match(/<details[^>]*data-modal-apps-profile="beta"[^>]*>/)?.[0] ?? "";
    expect(betaTag).not.toMatch(/\sopen\b/);

    const alphaSummary = summary(html, "alpha");
    expect(alphaSummary).toContain("alpha");
    expect(alphaSummary).toContain("dev");
    expect(alphaSummary).toContain("2 live Apps");
    expect(alphaSummary).not.toContain("Last successful refresh");
    expect(alphaSummary).not.toContain("Select all");
    expect(alphaSummary).not.toContain("Stop selected");

    const betaSummary = summary(html, "beta");
    expect(betaSummary).toContain("beta");
    expect(betaSummary).toContain("Environment");
    expect(betaSummary).not.toMatch(/live Apps?/);
    expect(html).toContain("Not refreshed yet. Use Refresh Modal Apps to list live Apps for this Profile.");
    expect(html).toContain("Stop selected (0)");
  });

  it("expands to refresh status, rows, counts, checkboxes, select-all, and stop controls", () => {
    const html = renderCard(appsState({ groups: [group("alpha", { environment: "dev", apps: [row("ap-1")] })] }));
    expect(summary(html, "alpha")).toContain("1 live App");
    expect(html).toContain('data-modal-apps-row="ap-1"');
    expect(html).toContain("Last successful refresh");
    expect(html).toContain("Billing ap-1");
    expect(html).toContain("ap-1");
    expect(html).toContain("deployed");
    expect(html).toContain("Functions");
    expect(html).toContain(">3<");
    expect(html).toContain("Servers");
    expect(html).toContain(">2<");
    expect(html).toContain('type="checkbox"');
    expect(html).toContain("Select all live Apps in alpha");
    expect(html).toContain("Stop App");
    expect(html).toContain("Stop selected (0)");
    expect(html).toContain("disabled");
  });

  it("shows not-yet-refreshed, empty, failed-refresh-with-prior-rows, and per-App error states inside the disclosure", () => {
    const html = renderCard(appsState({
      groups: [
        group("fresh", { available: false, apps: [], refreshed_at: null, attempted_at: null, error: null }),
        group("empty", { apps: [] }),
        group("stale", {
          apps: [row("ap-2", { error: "The App could not be stopped. Try again." })],
          error: "Modal Apps could not be refreshed. Try again.",
          attempted_at: "2026-12-27T10:05:00Z",
        }),
        group("failed", { available: false, apps: [], refreshed_at: null, error: "Modal Apps could not be refreshed. Try again." }),
      ],
    }));
    expect(html).toContain("Not refreshed yet. Use Refresh Modal Apps to list live Apps for this Profile.");
    expect(html).toContain("No live Apps in this Profile.");
    expect(html).toContain("Last attempt");
    expect(html).toContain("Modal Apps could not be refreshed. Try again.");
    expect(html).toContain("The App could not be stopped. Try again.");
    expect(html).toContain('data-modal-apps-profile="stale"');
    expect(html).toContain('data-modal-apps-row="ap-2"');
    expect(summary(html, "empty")).toContain("0 live Apps");
    expect(summary(html, "stale")).toContain("1 live App");
    expect(summary(html, "failed")).not.toMatch(/live Apps?/);
  });

  it("says when no Modal Profiles are configured and shows busy labels while refreshing or stopping", () => {
    expect(renderCard(appsState({ groups: [] }))).toContain("No Modal Profiles configured.");

    const refreshing = renderCard(appsState({ groups: [group()], refreshing: true }));
    expect(refreshing).toContain("Refreshing Modal Apps…");
    expect(control(refreshing, "modal-apps-refresh")).toContain("disabled");

    const stopping = renderCard(appsState({ groups: [group()], stopping: "alpha" }));
    expect(control(stopping, "modal-app-alpha-ap-1-stop")).toContain("disabled");
    expect(control(stopping, "modal-apps-stop-selected-alpha")).toContain("disabled");
  });

  it("renders Modal Profiles then Modal Apps in the Modal section and neither in Connections", () => {
    nav.search = "section=modal";
    const dashboard = createDashboard({
      initial: { hostConfig: hostConfig(), connections: connections(), modalApps: appsState({ groups: [group()] }) },
    });
    const html = renderWithDashboard(createElement(SettingsPage), dashboard);
    expect(html).toContain('id="settings-modal"');
    const profilesAt = html.indexOf('id="settings-modal-profiles"');
    const appsAt = html.indexOf('id="settings-modal-apps"');
    const githubAt = html.indexOf('id="settings-github-access"');
    expect(profilesAt).toBeGreaterThan(-1);
    expect(appsAt).toBeGreaterThan(profilesAt);
    expect(githubAt).toBe(-1);

    nav.search = "section=connections";
    const connectionsHtml = renderWithDashboard(createElement(SettingsPage), dashboard);
    expect(connectionsHtml).not.toContain('id="settings-modal-profiles"');
    expect(connectionsHtml).not.toContain('id="settings-modal-apps"');
  });

  it("starts unrefreshed on a fresh page load, refreshes with one POST, and keeps the list for the same page load", async () => {
    const fetchMock = vi.fn(async (_url: string, _init?: RequestInit) => Response.json({ groups: [group()] }));
    vi.stubGlobal("fetch", fetchMock);
    nav.search = "section=modal";
    const initial = { hostConfig: hostConfig(), connections: connections() };
    const dashboard = createDashboard({ initial });
    const fresh = renderWithDashboard(createElement(SettingsPage), dashboard);
    expect(fresh).toContain("Not refreshed yet. Use Refresh Modal Apps to list live Apps for every Modal Profile.");
    expect(fresh).not.toContain("data-modal-apps-row");
    expect(fetchMock).not.toHaveBeenCalled();

    await dashboard.modalApps.refresh();
    expect(fetchMock).toHaveBeenCalledTimes(1);
    expect(fetchMock.mock.calls[0][0]).toBe("/api/modal-apps/refresh");
    expect(fetchMock.mock.calls[0][1]).toMatchObject({ method: "POST" });

    const samePageLoad = renderWithDashboard(createElement(SettingsPage), dashboard);
    expect(samePageLoad).toContain('data-modal-apps-profile="alpha"');
    expect(samePageLoad).toContain('data-modal-apps-row="ap-1"');
    expect(summary(samePageLoad, "alpha")).toContain("1 live App");
    expect(samePageLoad).not.toContain("Not refreshed yet. Use Refresh Modal Apps to list live Apps for every Modal Profile.");

    const reloaded = createDashboard({ initial });
    const afterReload = renderWithDashboard(createElement(SettingsPage), reloaded);
    expect(afterReload).toContain("Not refreshed yet. Use Refresh Modal Apps to list live Apps for every Modal Profile.");
    expect(afterReload).not.toContain('data-modal-apps-profile="alpha"');
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });
});
