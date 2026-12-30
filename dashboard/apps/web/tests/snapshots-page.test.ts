import { createElement } from "react";
import { describe, expect, it } from "vitest";

import SnapshotsPage from "@/app/snapshots/page";
import { createDashboard } from "@/lib/dashboard";
import { renderWithDashboard } from "./support/render";

const snapshot = (image_id: string, sandbox_name: string) =>
  ({
    image_id,
    sandbox_id: "sb-1",
    sandbox_name,
    profile: "alpha",
    created_at: "2026-11-30T10:00:00Z",
    expires_at: "2026-12-30T10:00:00Z",
  }) as never;

describe("Snapshots page", () => {
  it("lists the snapshots Inventory holds and disables nothing while idle", () => {
    const html = renderWithDashboard(
      createElement(SnapshotsPage),
      createDashboard({
        path: "/snapshots",
        initial: { inventory: { snapshots: [snapshot("im-AAA", "first"), snapshot("im-BBB", "second")] } },
      }),
    );
    expect(html).toContain("im-AAA");
    expect(html).toContain("im-BBB");
    expect(html).not.toMatch(/<button[^>]*disabled=""[^>]*>[^<]*Refresh/);
  });

  it("shows an empty state when there are no snapshots", () => {
    const html = renderWithDashboard(createElement(SnapshotsPage), createDashboard({ path: "/snapshots" }));
    expect(html).not.toContain("im-AAA");
  });

  it("shows Factory creation commit, behind count, ahead and diverged labels, error and refresh control", () => {
    const behind = `b1b2c3d${"0".repeat(33)}`;
    const ahead = `c1c2c3d${"0".repeat(33)}`;
    const diverged = `d1d2c3d${"0".repeat(33)}`;
    const html = renderWithDashboard(
      createElement(SnapshotsPage),
      createDashboard({
        path: "/snapshots",
        initial: {
          inventory: {
            snapshots: [
              { image_id: "im-behind", name: "behind", software_factory_commit: behind },
              { image_id: "im-ahead", name: "ahead", software_factory_commit: ahead },
              { image_id: "im-diverged", name: "diverged", software_factory_commit: diverged },
              { image_id: "im-unknown", name: "unknown", software_factory_commit: null },
            ] as never,
            factoryCommitStatus: {
              snapshots: {
                section: "snapshots",
                configured: true,
                available: true,
                repository: "acme/software-factory",
                checked_at: "2026-12-16T10:00:00Z",
                attempted_at: "2026-12-16T10:05:00Z",
                error: "GitHub rate limit reached.",
                revisions: {
                  [behind]: { state: "behind", behind_main: 4, ahead_of_main: 0, commit: null, error: null },
                  [ahead]: { state: "ahead", behind_main: 0, ahead_of_main: 2, commit: null, error: null },
                  [diverged]: { state: "diverged", behind_main: 1, ahead_of_main: 3, commit: null, error: null },
                },
              },
            } as never,
          },
        },
      }),
    );
    expect(html).toContain("4 commits behind main");
    expect(html).toContain("Ahead of main by 2 commits");
    expect(html).toContain("Diverged: 1 behind, 3 ahead");
    expect(html).toContain("Unknown revision");
    expect(html).toContain(`href="https://github.com/acme/software-factory/commit/${behind}"`);
    expect(html).toContain('role="alert"');
    expect(html).toContain("GitHub rate limit reached.");
    expect(html).toContain("Showing saved commit status from");
    expect(html).toContain("Refresh commit status");
    expect(html.match(/data-testid="factory-commit-status"/g)?.length).toBeGreaterThanOrEqual(8);
  });

  it("disables Launch Sandbox on frozen legacy snapshots while keeping Delete enabled", () => {
    const validSnap = {
      image_id: "im-valid",
      sandbox_id: "sb-1",
      name: "valid-snap",
      profile: "alpha",
      restorable: true,
      launch_config: {
        vm: true,
        memory: 2,
        admin: true,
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
        repo: "software-factory",
        github_branch: "main",
      },
    };
    const frozenSnap = {
      image_id: "im-frozen",
      sandbox_id: "sb-0",
      name: "legacy-snap",
      profile: "alpha",
      restorable: false,
      launch_config: null,
    };
    const html = renderWithDashboard(
      createElement(SnapshotsPage),
      createDashboard({
        path: "/snapshots",
        initial: { inventory: { snapshots: [validSnap, frozenSnap] as never } },
      }),
    );
    expect(html).toContain("Frozen");
    const frozenLaunchButtons = html.match(/<button[^>]*disabled=""[^>]*>[^<]*(?:<svg[\s\S]*?<\/svg>)?[^<]*Launch Sandbox/g) ?? [];
    expect(frozenLaunchButtons.length).toBeGreaterThanOrEqual(2);
    const deleteFrozen = html.match(/<button[^>]*aria-label="Delete snapshot im-frozen"[^>]*>/g) ?? [];
    expect(deleteFrozen.length).toBeGreaterThanOrEqual(2);
    for (const btn of deleteFrozen) expect(btn).not.toMatch(/\sdisabled=/);
  });
});
