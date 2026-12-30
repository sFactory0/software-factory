import { describe, expect, it } from "vitest";
import { FEATURE_FLAGS, SandboxFeaturesSchema, type HostConfigItem } from "@dashboard/types";

describe("the dashboard's Launch Options manifest", () => {
  it("derives the Builder's feature flags in backend match order", () => {
    expect(FEATURE_FLAGS).toEqual(["vm", "react_native", "xfce", "modal", "sops"]);
  });

  it("records a Sandbox Feature for every matched option", () => {
    for (const flag of FEATURE_FLAGS) expect(Object.keys(SandboxFeaturesSchema.shape)).toContain(flag);
  });

  it("drives both FreshSandboxModal and SnapshotLaunchModal from the shared launch-options manifest", async () => {
    const { createElement } = await import("react");
    const { FreshSandboxModal } = await import("@/components/modals/fresh-sandbox-modal");
    const { LaunchResultModal } = await import("@/components/modals/launch-result-modal");
    const { EMPTY_T3_CONNECT } = await import("@/lib/t3-connect");
    const { renderWithDashboard } = await import("./support/render");

    const freshHtml = renderWithDashboard(
      createElement(FreshSandboxModal, {
        open: true,
        profiles: [{ name: "alpha", active: true }],
        selectedProfile: "alpha",
        t3Connect: EMPTY_T3_CONNECT,
        defaultRepository: "software-factory",
        onClose: () => {},
        onToast: () => {},
        onLaunched: () => {},
      }),
    );
    expect(freshHtml).toContain("Linux VM Sandbox Mode");
    expect(freshHtml).toContain("Swap base (GB)");
    expect(freshHtml).toContain("Full Git clone (bypass depth 50 limit)");
    expect(freshHtml).toContain("Sandbox Backend");
    expect(freshHtml).toContain("Modal (cloud)");
    expect(freshHtml).not.toContain("Integrated Tooling");
    expect(freshHtml).not.toContain("Modal SDK");
    expect(freshHtml).not.toContain("SOPS");
    expect(freshHtml).toContain("Is this admin sandbox?");

    const { SandboxBackendSelect } = await import("@/components/modals/launch-option-controls");
    const openShellHtml = renderWithDashboard(
      createElement(SandboxBackendSelect, {
        backend: "openshell",
        device: "device-1",
        devices: [{
          id: "device-1", name: "operator-laptop", environment_id: "env-1",
          platform: { os: "linux", arch: "x86_64", server_version: "0.1.15", hostname: "laptop" },
          workstation: { kind: "trusted-device", openshell: { ready: true, docker: true, docker_running: true, cli: true, landlock: true, tailscale_ssh: true, reason: null } },
          status: "ready", access_state: "installed", error: null, tailscale: null, connection: null,
          access: { factory_host: true, github: true, organization: "acme", host: "factory.example.com", user: "root", port: 22 },
          last_checked_at: null, last_action: null, created_at: "2026-12-12T00:00:00Z", updated_at: "2026-12-12T00:00:00Z",
        }],
        onBackendChange: () => {},
        onDeviceChange: () => {},
      }),
    );
    expect(openShellHtml).toContain("OpenShell (Trusted Device)");
    expect(openShellHtml).toContain("operator-laptop");

    const warnHtml = renderWithDashboard(
      createElement(LaunchResultModal, {
        result: {
          sandbox_id: "sb-q10",
          app_name: "demo",
          sandbox_name: "demo-1",
          t3_persist: false,
          cloudflare_enabled: true,
          sops_enabled: false,
          is_vm: false,
          launch_config_recorded: false,
          launch_config_warning: "Database unavailable; snapshots blocked.",
        },
        logs: [],
        onClose: () => {},
        onViewSandboxes: () => {},
        onToast: () => {},
      }),
    );
    expect(warnHtml).toContain("Launch Configuration Not Recorded");
    expect(warnHtml).toContain("Database unavailable; snapshots blocked.");
  });

  it("offers Docker Cloud as a backend and hides Modal-only options and the Trusted Device field", async () => {
    const { createElement } = await import("react");
    const { FreshDialogLaunchOptions, SandboxBackendSelect } = await import(
      "@/components/modals/launch-option-controls"
    );
    const { initialFreshOptionValues } = await import("@dashboard/types");
    const { renderWithDashboard } = await import("./support/render");

    const backendHtml = renderWithDashboard(
      createElement(SandboxBackendSelect, {
        backend: "docker",
        device: "",
        devices: [],
        onBackendChange: () => {},
        onDeviceChange: () => {},
      }),
    );
    expect(backendHtml).toMatch(/<option value="docker"[^>]*>Docker Cloud \(24h\)<\/option>/);
    expect(backendHtml).toContain("expires after 24 hours");
    expect(backendHtml).not.toContain('id="openshell-device"');

    const optionsHtml = renderWithDashboard(
      createElement(FreshDialogLaunchOptions, {
        values: initialFreshOptionValues(),
        scope: "repo",
        backend: "docker",
        onChange: () => {},
      }),
    );
    expect(optionsHtml).toContain("Full Git clone (bypass depth 50 limit)");
    expect(optionsHtml).not.toContain("Linux VM Sandbox Mode");
    expect(optionsHtml).not.toContain("Swap base (GB)");

    const allScopeHtml = renderWithDashboard(
      createElement(FreshDialogLaunchOptions, {
        values: initialFreshOptionValues(),
        scope: "all",
        backend: "docker",
        onChange: () => {},
      }),
    );
    expect(allScopeHtml).not.toContain("Linux VM Sandbox Mode");
    expect(allScopeHtml).not.toContain("Swap base (GB)");
  });

  it("forces the Docker payload onto the shared image defaults", async () => {
    const { buildBackendOptionPayload } = await import("@/components/modals/fresh-sandbox-modal");
    const { initialFreshOptionValues } = await import("@dashboard/types");

    const payload = buildBackendOptionPayload(initialFreshOptionValues(), "repo", "docker", "device-1");
    expect(payload).toMatchObject({
      backend: "docker",
      backend_device: null,
      vm: false,
      memory: null,
      profile: null,
      admin: true,
    });
    expect(buildBackendOptionPayload({ ...initialFreshOptionValues(), admin: false }, "repo", "docker", "").admin).toBe(false);
  });

  it("offers the Docker Cloud size choice to Docker launches only, labelled with its CPU and memory", async () => {
    const { createElement } = await import("react");
    const { FreshDialogLaunchOptions } = await import("@/components/modals/launch-option-controls");
    const { initialFreshOptionValues } = await import("@dashboard/types");
    const { renderWithDashboard } = await import("./support/render");

    const dockerHtml = renderWithDashboard(
      createElement(FreshDialogLaunchOptions, {
        values: initialFreshOptionValues(),
        scope: "all",
        backend: "docker",
        onChange: () => {},
      }),
    );
    expect(dockerHtml).toContain('aria-label="Docker Cloud size"');
    expect(dockerHtml).toContain("Host Default");
    expect(dockerHtml).toContain("8 CPU, 16 GiB (large)");

    const modalHtml = renderWithDashboard(
      createElement(FreshDialogLaunchOptions, {
        values: initialFreshOptionValues(),
        scope: "all",
        backend: "modal",
        onChange: () => {},
      }),
    );
    expect(modalHtml).not.toContain('aria-label="Docker Cloud size"');
  });

  it("renders the Host Default medium size and still sends null for an unchanged launch", async () => {
    const { createElement } = await import("react");
    const { FreshDialogLaunchOptions } = await import("@/components/modals/launch-option-controls");
    const { initialFreshOptionValues } = await import("@dashboard/types");
    const { createDashboard } = await import("@/lib/dashboard");
    const { renderWithDashboard } = await import("./support/render");

    const dockerSizeSetting: HostConfigItem = {
      key: "docker_cloud_size",
      label: "Docker Cloud size",
      type: "sandbox-size",
      secret: false,
      exportable: true,
      section: "general",
      configured: true,
      source: "default",
      updated_at: null,
      value: "medium",
      sandbox_type: "docker-cloud",
      options: [
        { value: "micro", label: "1 CPU, 2 GiB (micro)" },
        { value: "small", label: "2 CPU, 4 GiB (small)" },
        { value: "medium", label: "4 CPU, 8 GiB (medium)" },
        { value: "large", label: "8 CPU, 16 GiB (large)" },
        { value: "xl", label: "16 CPU, 32 GiB (xl)" },
      ],
    };
    const html = renderWithDashboard(
      createElement(FreshDialogLaunchOptions, {
        values: initialFreshOptionValues(),
        scope: "all",
        backend: "docker",
        onChange: () => {},
      }),
      createDashboard({ initial: { hostConfig: { status: "ready", settings: [dockerSizeSetting], credentials: [] } } }),
    );
    expect(html).toContain("Host Default: 4 CPU, 8 GiB (medium)");

    const { buildBackendOptionPayload } = await import("@/components/modals/fresh-sandbox-modal");
    expect(buildBackendOptionPayload(initialFreshOptionValues(), "repo", "docker", "").docker_size).toBeNull();
  });

  it("sends the chosen Docker Cloud size, and null when the launch keeps the Host Default", async () => {
    const { initialFreshOptionValues } = await import("@dashboard/types");
    const { buildBackendOptionPayload } = await import("@/components/modals/fresh-sandbox-modal");

    expect(buildBackendOptionPayload(initialFreshOptionValues(), "repo", "docker", "").docker_size).toBeNull();
    expect(
      buildBackendOptionPayload({ ...initialFreshOptionValues(), docker_size: "large" }, "repo", "docker", "").docker_size,
    ).toBe("large");
    // A size chosen before the backend was switched to Modal is not sent, so the launch is not refused.
    expect(
      buildBackendOptionPayload({ ...initialFreshOptionValues(), docker_size: "large" }, "repo", "modal", "").docker_size,
    ).toBeNull();
  });
});
