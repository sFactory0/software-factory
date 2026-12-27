import { createElement } from "react";
import { describe, expect, it, vi } from "vitest";

vi.mock("next/navigation", () => ({
  useSearchParams: () => new URLSearchParams("section=connections"),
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

describe("Modal Apps Connections card", () => {
  it("mounts with its id and title, an explicit Refresh Modal Apps button, and loading state", () => {
    const html = renderCard(appsState({ status: "idle" }));
    expect(html).toContain('id="settings-modal-apps"');
    expect(html).toContain("Modal Apps");
    expect(html).toContain("Refresh Modal Apps");
    expect(html).toContain("Loading Modal Apps");
    expect(html).not.toContain('id="modal-apps-retry"');
  });

  it("shows a load error with a retry, without rows", () => {
    const html = renderCard(appsState({ status: "unavailable", groups: [group()] }));
    expect(html).toContain("Modal Apps could not be loaded from the Factory Backend.");
    expect(control(html, "modal-apps-retry")).not.toBe("");
    expect(html).not.toContain("data-modal-apps-row");
  });

  it("renders groups with environment, refresh times, rows, counts, checkboxes, select-all, and stop controls", () => {
    const html = renderCard(appsState({ groups: [group("alpha", { environment: "dev", apps: [row("ap-1")] })] }));
    expect(html).toContain('data-modal-apps-profile="alpha"');
    expect(html).toContain('data-modal-apps-row="ap-1"');
    expect(html).toContain("dev");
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

  it("shows not-yet-refreshed, empty, failed-refresh-with-prior-rows, and per-App error states", () => {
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

  it("places the Modal Apps card immediately after Modal Profiles in the Connections section", () => {
    const html = renderWithDashboard(
      createElement(SettingsPage),
      createDashboard({
        initial: { hostConfig: hostConfig(), connections: connections(), modalApps: appsState({ groups: [group()] }) },
      }),
    );
    const profilesAt = html.indexOf('id="settings-modal-profiles"');
    const appsAt = html.indexOf('id="settings-modal-apps"');
    const githubAt = html.indexOf('id="settings-github-access"');
    expect(profilesAt).toBeGreaterThan(-1);
    expect(appsAt).toBeGreaterThan(profilesAt);
    expect(githubAt).toBeGreaterThan(appsAt);
  });
});
