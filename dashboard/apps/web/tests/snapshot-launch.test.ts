import { createElement } from "react";
import { describe, expect, it, vi } from "vitest";
import type { SandboxLaunchConfig } from "@dashboard/types";
import {
  SnapshotLaunchModal,
  type SnapshotLaunchTarget,
} from "@/components/modals/snapshot-launch-modal";
import { renderWithDashboard } from "./support/render";

const sampleConfig: SandboxLaunchConfig = {
  vm: true,
  memory: 2,
  admin: true,
  modal: false,
  sops: true,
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
};

describe("snapshot launch name", () => {
  it.each([
    [{ source_sandbox_name: "original-deadbeef", name: "golden-image" }, "original-deadbeef"],
    [{ source_sandbox_name: "resumed-original", name: "other" }, "resumed-original"],
    [{ source_sandbox_name: "app-snapshot", name: "other" }, "app-snapshot"],
    [{ name: "original-deadbeef-snapshot" }, "original-deadbeef"],
    [{ name: "resumed-original-snapshot" }, "resumed-original"],
    [{ source_sandbox_name: " ", name: "custom-label" }, "custom-label"],
    [{ name: "Unnamed Snapshot" }, "12345678"],
    [{ name: null }, "12345678"],
    [{ name: "snapshot" }, "12345678"],
  ] satisfies [Partial<SnapshotLaunchTarget>, string][])(
    "prefills an editable name from %j",
    (metadata, expected) => {
      const html = renderWithDashboard(createElement(SnapshotLaunchModal, {
        target: { image_id: "im-1234567890", launch_config: sampleConfig, ...metadata },
        profiles: [], selectedProfile: "all",
        onClose: vi.fn(), onToast: vi.fn(), onLaunched: vi.fn(),
      }));
      const input = html.match(/<input[^>]*placeholder="sandbox-name"[^>]*>/)?.[0];
      expect(input).toContain(`value="${expected}"`);
      expect(input).not.toMatch(/disabled|readonly/);
    },
  );
});

describe("snapshot launch controls", () => {
  it("does not offer T3 or Integrated Tooling checkboxes and shows retained settings read-only", () => {
    const html = renderWithDashboard(createElement(SnapshotLaunchModal, {
      target: { image_id: "im-1234567890", name: "golden", launch_config: sampleConfig },
      profiles: [], selectedProfile: "all",
      onClose: vi.fn(), onToast: vi.fn(), onLaunched: vi.fn(),
    }));
    expect(html).not.toContain("T3 Code Server");
    expect(html).not.toContain('"t3":');
    expect(html).not.toContain("Integrated Tooling");
    expect(html).not.toContain('type="checkbox"');
    expect(html).toContain("Retained Launch Configuration (read-only)");
    expect(html).toContain("software-factory");
    expect(html).toContain("2 GB");
    expect(html).toContain("Is this admin sandbox?");
    expect(html).toContain("Enabled");
  });

  it("shows admin read-only as disabled for a non-admin snapshot and accepts a legacy config without the field", () => {
    const legacyConfig = { ...sampleConfig } as unknown as SandboxLaunchConfig;
    delete (legacyConfig as { admin?: boolean }).admin;
    const html = renderWithDashboard(createElement(SnapshotLaunchModal, {
      target: { image_id: "im-legacy-admin", name: "legacy", launch_config: legacyConfig },
      profiles: [], selectedProfile: "all",
      onClose: vi.fn(), onToast: vi.fn(), onLaunched: vi.fn(),
    }));
    expect(html).toContain("Is this admin sandbox?");
    expect(html).toContain("Disabled");
    expect(html).not.toContain("Frozen Legacy Snapshot");
    expect(html).toContain("Launch Sandbox");
  });

  it("blocks launch on frozen legacy snapshots lacking launch_config", () => {
    const html = renderWithDashboard(createElement(SnapshotLaunchModal, {
      target: { image_id: "im-frozen", name: "legacy" },
      profiles: [{ name: "dev", active: true }], selectedProfile: "dev",
      onClose: vi.fn(), onToast: vi.fn(), onLaunched: vi.fn(),
    }));
    expect(html).toContain("Frozen Legacy Snapshot");
    expect(html).toMatch(/<button[^>]*disabled[^>]*>.*Launch Sandbox/s);
  });
});

describe("snapshot launch Sign-ins", () => {
  it("offers Automatic radios for Exclusive Providers and direct checkboxes for Shared Providers, beside the Modal Profile", () => {
    const html = renderWithDashboard(createElement(SnapshotLaunchModal, {
      target: { image_id: "im-1234567890", name: "golden", launch_config: sampleConfig },
      profiles: [{ name: "dev", active: true }], selectedProfile: "dev",
      onClose: vi.fn(), onToast: vi.fn(), onLaunched: vi.fn(),
    }));
    expect(html).toContain('<option value="dev"');
    for (const provider of ["codex", "claude", "antigravity", "opencode"]) {
      expect(html).toContain(`id="launch-sign-in-${provider}"`);
    }
    for (const provider of ["codex", "claude"]) {
      expect(html).toMatch(new RegExp(`<fieldset[^>]*id="launch-sign-in-${provider}"[\\s\\S]*?<input(?=[^>]*type="radio")(?=[^>]*value="automatic")(?=[^>]*checked="")`));
    }
    for (const provider of ["antigravity", "opencode"]) {
      const control = html.match(new RegExp(`<fieldset[^>]*id="launch-sign-in-${provider}"[\\s\\S]*?</fieldset>`))?.[0] ?? "";
      expect(control).not.toContain('type="radio"');
      expect(control).not.toContain('type="checkbox"');
      expect(control).toContain("Checking Sign-ins…");
    }
  });

  it("disables Launch Sandbox while sign-in eligibility is loading", () => {
    const html = renderWithDashboard(createElement(SnapshotLaunchModal, {
      target: { image_id: "im-1234567890", name: "golden", launch_config: sampleConfig },
      profiles: [{ name: "dev", active: true }], selectedProfile: "dev",
      onClose: vi.fn(), onToast: vi.fn(), onLaunched: vi.fn(),
    }));
    const launchButton = html.match(/<button[^>]*>(?:(?!<\/button>).)*Launch Sandbox<\/button>/s)?.[0] ?? "";
    expect(launchButton.slice(0, launchButton.indexOf(">"))).toContain('disabled=""');
  });
});
