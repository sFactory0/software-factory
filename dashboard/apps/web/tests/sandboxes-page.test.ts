import { createElement } from "react";
import { describe, expect, it } from "vitest";
import type { T3ConnectView } from "@dashboard/types";

import SandboxesPage from "@/app/sandboxes/page";
import { createDashboard } from "@/lib/dashboard";
import { renderWithDashboard } from "./support/render";

const signedIn: T3ConnectView = {
  status: "signed_in",
  account: { user_id: "user-1", email: "operator@example.test" },
  attempt: null,
  links: [
    {
      sandbox_id: "sb-1",
      profile: "alpha",
      name: "Alpha",
      status: "linked",
      desired: true,
      error_code: null,
      error: null,
      updated_at: "2026-11-30T10:00:00Z",
    },
  ],
};

const sandboxes = [
  { id: "sb-1", name: "Alpha", running: true, profile: "alpha", app_name: "alpha-app" },
  { id: "sb-2", name: "Stopped", running: false, profile: "alpha" },
] as never;

describe("Sandboxes page", () => {
  const devices = {
    devices: [
      { environment_id: "factory-env", name: "Factory Host", linked_at: "2026-12-01T00:00:00Z", source: "factory_sandbox" as const, sandbox_id: "sb-1", profile: "alpha", link_status: "linked" as const },
      { environment_id: "external-env", name: "External Host", linked_at: null, source: "external_host" as const, sandbox_id: null, profile: null, link_status: null },
    ],
    capacity: { registered_count: 2, occupied_slots: null, max_slots: 3, plan: "free" as const, usage_known: false, limit_known: true },
    fetched_at: "2026-12-01T00:00:00Z",
  };

  it("renders signed-out and reauthentication device notices", () => {
    const signedOut = renderWithDashboard(createElement(SandboxesPage), createDashboard({path:"/sandboxes"}));
    expect(signedOut).toContain("Sign in to T3 Connect to view registered devices.");
    const reauth = renderWithDashboard(createElement(SandboxesPage), createDashboard({path:"/sandboxes",initial:{t3Connect:{view:{...signedIn,status:"reauth_required"},devices}}}));
    expect(reauth).toContain("Re-login is required to load or remove devices.");
  });

  it("renders account-wide factory and external devices with unknown usage and plan limit", () => {
    const html=renderWithDashboard(createElement(SandboxesPage),createDashboard({path:"/sandboxes",initial:{inventory:{sandboxes},t3Connect:{view:signedIn,devices}}}));
    expect(html).toContain("Factory sandbox"); expect(html).toContain("External host");
    expect(html).toContain("Occupied slots");
    expect(html).toContain("Unknown");
    expect(html).toContain("3 hosts (Free plan)"); expect(html).toContain("Last updated");
    expect(html.match(/Remove from T3 Connect/g)?.length).toBe(2);
  });

  it("renders a failed removal with an accessible alert and retry action", () => {
    const html=renderWithDashboard(createElement(SandboxesPage),createDashboard({path:"/sandboxes",initial:{inventory:{sandboxes},t3Connect:{view:signedIn,devices,deviceRemovalErrors:{"factory-env":"Removal failed"}}}}));
    expect(html).toContain('role="alert"'); expect(html).toContain("Removal failed"); expect(html).toContain("Retry");
  });
  it("lists only running sandboxes from Inventory", () => {
    const html = renderWithDashboard(
      createElement(SandboxesPage),
      createDashboard({ path: "/sandboxes", initial: { inventory: { sandboxes } } }),
    );
    expect(html).toContain("sb-1");
    expect(html).not.toContain("sb-2");
  });

  it("shows a stopped sandbox with lifetime reason and stop evidence", () => {
    const stopped = {
      id: "sb-lifetime",
      name: "Expired",
      running: false,
      profile: "alpha",
      app_name: "expired-app",
      backend: "modal",
      created_at: "2026-12-15T00:00:00Z",
      timeout_secs: 86400,
      exit_code: 0,
      termination: {
        sandbox_id: "sb-lifetime",
        backend: "modal",
        reason: "lifetime_reached",
        source: "observed",
        stopped_at: null,
        observed_at: "2026-12-16T00:05:00Z",
        exit_code: 0,
        timeout_secs: 86400,
        created_at: "2026-12-15T00:00:00Z",
      },
    };
    const html = renderWithDashboard(
      createElement(SandboxesPage),
      createDashboard({ path: "/sandboxes", initial: { inventory: { sandboxes: [stopped] as never } } }),
    );

    expect(html).toContain("STOPPED");
    expect(html).toContain("Lifetime reached");
    expect(html).toContain("Detected stopped 16 Dec 2026");
    expect(html).toContain("Exit code 0");
    expect(html).toContain("1 day timeout");
    expect(html).toContain("Observed from Modal");
    expect(html).toContain("Recently stopped:");
    expect(html).toMatch(/data-testid="sandbox-termination" data-reason="lifetime_reached"/);
  });

  it("shows Unknown without inventing a cause when only observed exit evidence exists", () => {
    const stopped = {
      id: "sb-unknown-reason",
      name: "Mystery",
      running: false,
      profile: "alpha",
      backend: "modal",
      created_at: "2026-12-15T00:00:00Z",
      timeout_secs: 86400,
      exit_code: 137,
      termination: {
        backend: "modal",
        reason: "unknown",
        source: "observed",
        stopped_at: null,
        observed_at: "2026-12-15T08:00:00Z",
        exit_code: 137,
        timeout_secs: 86400,
        created_at: "2026-12-15T00:00:00Z",
      },
    };
    const html = renderWithDashboard(
      createElement(SandboxesPage),
      createDashboard({ path: "/sandboxes", initial: { inventory: { sandboxes: [stopped] as never } } }),
    );

    expect(html).toContain("STOPPED (137)");
    expect(html).toContain("Unknown");
    expect(html).toContain("Exit code 137");
    expect(html).toContain("Detected stopped 15 Dec 2026");
    expect(html).toContain("Observed from Modal");
    expect(html).toContain("1 day timeout");
    expect(html).not.toContain("Terminated by operator");
    expect(html).not.toContain("Lifetime reached");
    expect(html).toMatch(/data-testid="sandbox-termination" data-reason="unknown"/);
  });

  it("shows operator termination with its recorded stop time and source", () => {
    const stopped = {
      id: "sb-operator",
      name: "Manual Stop",
      running: false,
      profile: "alpha",
      backend: "modal",
      created_at: "2026-12-16T08:00:00Z",
      timeout_secs: 86400,
      exit_code: 143,
      termination: {
        backend: "modal",
        reason: "operator_terminated",
        source: "factory",
        stopped_at: "2026-12-16T09:30:00Z",
        observed_at: "2026-12-16T09:30:00Z",
        exit_code: 143,
        timeout_secs: 86400,
        created_at: "2026-12-16T08:00:00Z",
      },
    };
    const html = renderWithDashboard(
      createElement(SandboxesPage),
      createDashboard({ path: "/sandboxes", initial: { inventory: { sandboxes: [stopped] as never } } }),
    );

    expect(html).toContain("Terminated by operator");
    expect(html).toContain("Stopped 16 Dec 2026");
    expect(html).toContain("Recorded by Factory Backend");
    expect(html).toContain("Exit code 143");
    expect(html).not.toContain("Detected stopped");
  });

  it("disables actions on a stopped row while keeping a running row's actions enabled", () => {
    const launchConfig = {
      vm: true,
      memory: 1,
      modal: false,
      sops: false,
      react_native: false,
      metro_port: 8081,
      no_cloudflare: false,
      xfce: false,
      xfce_port: 3000,
      xfce_password: null,
      testing: false,
      repo: "software-factory",
      github_branch: "main",
    };
    const running = {
      id: "sb-running",
      name: "Running",
      running: true,
      profile: "alpha",
      features: { sandbox_id: "sb-running", launch_config: launchConfig },
    };
    const stopped = {
      id: "sb-stopped-actions",
      name: "Stopped Actions",
      running: false,
      profile: "alpha",
      backend: "modal",
      termination: {
        reason: "operator_terminated",
        source: "factory",
        stopped_at: "2026-12-16T09:30:00Z",
        observed_at: "2026-12-16T09:30:00Z",
      },
    };
    const html = renderWithDashboard(
      createElement(SandboxesPage),
      createDashboard({
        path: "/sandboxes",
        initial: { inventory: { sandboxes: [running, stopped] as never }, t3Connect: { view: signedIn } },
      }),
    );
    const buttons = html.match(/<button\b[^>]*>[\s\S]*?<\/button>/g) ?? [];
    const terminateButtons = buttons.filter((button) => button.includes("Terminate"));
    expect(terminateButtons.some((button) => !/\sdisabled=""/.test(button))).toBe(true);

    const stoppedHtml = renderWithDashboard(
      createElement(SandboxesPage),
      createDashboard({
        path: "/sandboxes",
        initial: { inventory: { sandboxes: [stopped] as never }, t3Connect: { view: signedIn } },
      }),
    );
    const stoppedButtons = stoppedHtml.match(/<button\b[^>]*>[\s\S]*?<\/button>/g) ?? [];
    const stoppedActions = stoppedButtons.filter(
      (button) =>
        !button.includes("Factory Host") &&
        ["Snapshot", "Copy SSH", "Terminate", "T3Code"].some((label) => button.includes(label)),
    );
    expect(stoppedActions.length).toBeGreaterThanOrEqual(6);
    for (const button of stoppedActions) {
      expect(button).toMatch(/\sdisabled=""/);
    }
    expect(stoppedHtml).toMatch(/aria-label="Link sb-stopped-actions to T3 Connect"[^>]*disabled/);
    expect(stoppedHtml).not.toMatch(/<a[^>]*href="[^"]*"[^>]*>[\s\S]*?T3Code[\s\S]*?<\/a>/);
  });

  it("offers the Factory Host T3Code button below the sandbox list", () => {
    const html = renderWithDashboard(
      createElement(SandboxesPage),
      createDashboard({ path: "/sandboxes", initial: { inventory: { sandboxes } } }),
    );
    expect(html).toContain("Factory Host");
    expect(html).toContain("View or generate Factory Host T3 Code pairing links");
  });

  it("shows the T3 Connect account and each running sandbox's link from the module", () => {
    const html = renderWithDashboard(
      createElement(SandboxesPage),
      createDashboard({ path: "/sandboxes", initial: { inventory: { sandboxes }, t3Connect: { view: signedIn } } }),
    );
    expect(html).toContain("Connected as operator@example.test");
    expect(html).toContain("Link sb-1 to T3 Connect");
    expect(html).toMatch(/aria-label="Link sb-1 to T3 Connect"[^>]*aria-checked="true"/);
    expect(html).not.toContain("sb-2");
  });

  it("disables linking while an account action is in flight", () => {
    const html = renderWithDashboard(
      createElement(SandboxesPage),
      createDashboard({ path: "/sandboxes", initial: { inventory: { sandboxes }, t3Connect: { view: signedIn, busy: true } } }),
    );
    expect(html).toMatch(/aria-label="Link sb-1 to T3 Connect"[^>]*disabled/);
  });

  it("disables Snapshot on running sandboxes missing a recorded launch_config and enables it when present", () => {
    const recordedSandbox = {
      id: "sb-recorded",
      name: "Recorded",
      running: true,
      profile: "alpha",
      features: {
        sandbox_id: "sb-recorded",
        launch_config: {
          vm: true,
          memory: 1,
          modal: false,
          sops: false,
          react_native: false,
          metro_port: 8081,
          no_cloudflare: false,
          xfce: false,
          xfce_port: 3000,
          xfce_password: null,
          testing: false,
          repo: "software-factory",
          github_branch: "main",
        },
      },
    };
    const legacySandbox = {
      id: "sb-legacy",
      name: "Legacy",
      running: true,
      profile: "alpha",
      features: null,
    };
    const html = renderWithDashboard(
      createElement(SandboxesPage),
      createDashboard({
        path: "/sandboxes",
        initial: { inventory: { sandboxes: [recordedSandbox, legacySandbox] as never } },
      }),
    );
    const blockedBtns = html.match(/<button[^>]*disabled=""[^>]*title="Snapshot unavailable: sandbox lacks a recorded launch configuration[^"]*"[^>]*>/g) ?? [];
    const enabledBtns = html.match(/<button[^>]*title="Capture a filesystem snapshot"[^>]*>/g) ?? [];
    expect(blockedBtns.length).toBeGreaterThanOrEqual(2);
    expect(enabledBtns.length).toBeGreaterThanOrEqual(2);
    for (const btn of enabledBtns) expect(btn).not.toMatch(/\sdisabled=/);
  });

  it("shows Factory creation commit, behind count, link, unknown revision and refresh control on cards and rows", () => {
    const sha = `a1b2c3d${"0".repeat(33)}`;
    const html = renderWithDashboard(
      createElement(SandboxesPage),
      createDashboard({
        path: "/sandboxes",
        initial: {
          inventory: {
            sandboxes: [
              {
                id: "sb-commit",
                name: "Committed",
                running: true,
                profile: "alpha",
                app_name: "alpha-app",
                software_factory_commit: sha,
              },
              { id: "sb-unknown", name: "Unknown", running: true, profile: "alpha", software_factory_commit: null },
            ] as never,
            factoryCommitStatus: {
              sandboxes: {
                section: "sandboxes",
                configured: true,
                available: true,
                repository: "acme/software-factory",
                checked_at: "2026-12-16T10:00:00Z",
                attempted_at: "2026-12-16T10:00:00Z",
                error: null,
                revisions: {
                  [sha]: { state: "behind", behind_main: 5, ahead_of_main: 0, commit: null, error: null },
                },
              },
            } as never,
          },
        },
      }),
    );
    expect(html).toContain("a1b2c3d");
    expect(html).toContain("5 commits behind main");
    expect(html).toContain(`href="https://github.com/acme/software-factory/commit/${sha}"`);
    expect(html).toContain("Unknown revision");
    expect(html).toContain("Refresh commit status");
    expect(html).toContain("Last checked");
    expect(html.match(/data-testid="factory-commit-status"/g)?.length).toBeGreaterThanOrEqual(4);
  });

  it("renders a Docker Cloud sandbox with expiry, no SSH or snapshots, and a T3Code link", () => {
    const dockerSandbox = {
      id: "docker-1",
      name: "Docker One",
      running: true,
      backend: "docker",
      app_name: "docker-app",
      t3_url: "https://t3.docker.test",
      expires_at: "2027-01-02T12:00:00Z",
    } as never;
    const html = renderWithDashboard(
      createElement(SandboxesPage),
      createDashboard({ path: "/sandboxes", initial: { inventory: { sandboxes: [dockerSandbox] } } }),
    );

    expect(html).toContain("Docker Cloud");
    expect(html.match(/data-testid="docker-expiry"/g)?.length).toBeGreaterThanOrEqual(2);
    expect(html).toContain("Ends");
    expect(html).toContain('href="https://t3.docker.test"');
    expect(html).toContain("T3Code");

    expect(html).toMatch(/<button[^>]*disabled=""[^>]*title="Docker Cloud does not support filesystem snapshots"/);
    expect(html).toMatch(/<button[^>]*disabled=""[^>]*title="Docker Cloud sandboxes are reached through their T3 Code link"/);
    expect(html).not.toMatch(/<button[^>]*title="Capture a filesystem snapshot"[^>]*>/);
    expect(html).not.toMatch(/<button[^>]*title="Copy SSH command"[^>]*>/);
    expect(html).not.toContain("Link docker-1 to T3 Connect");
  });
});
