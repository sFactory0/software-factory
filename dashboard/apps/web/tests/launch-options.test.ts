import { describe, expect, it } from "vitest";
import { FEATURE_FLAGS, SandboxFeaturesSchema } from "@dashboard/types";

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

  it("warns before launch when Docker Cloud has no valid public Docker Hub mirror", async () => {
    const { createElement } = await import("react");
    const { SandboxBackendSelect } = await import("@/components/modals/launch-option-controls");
    const { createDashboard } = await import("@/lib/dashboard");
    const { renderWithDashboard } = await import("./support/render");
    const repositoryItem = (value: string | null) => ({
      key: "docker_image_repository",
      label: "Docker image repository",
      type: "text",
      secret: false,
      exportable: true,
      section: "connections" as const,
      configured: Boolean(value),
      source: value ? ("saved" as const) : null,
      updated_at: null,
      value,
    });
    const render = (
      backend: string,
      status: "idle" | "ready" | "unavailable",
      settings: ReturnType<typeof repositoryItem>[] = [],
    ) =>
      renderWithDashboard(
        createElement(SandboxBackendSelect, {
          backend,
          device: "",
          devices: [],
          onBackendChange: () => {},
          onDeviceChange: () => {},
        }),
        createDashboard({
          initial: { hostConfig: { status, credentials: [], settings } },
        }),
      );
    const notice = (html: string) => {
      const match = html.match(/<p[^>]*id="docker-image-repository-notice"[^>]*>[\s\S]*?<\/p>/);
      return match?.[0] ?? "";
    };

    const missing = render("docker", "ready");
    expect(notice(missing)).toContain("Docker Cloud needs the sandbox image in a public Docker Hub repository.");
    expect(notice(missing)).toContain('href="/settings?section=connections#settings-docker"');
    expect(notice(missing)).toContain("Publish sandbox image in Connections → Docker");

    expect(notice(render("docker", "ready", [repositoryItem("ghcr.io/sfactory0/software-factory-environment")])))
      .toContain("public Docker Hub repository");
    expect(notice(render("docker", "ready", [repositoryItem("docker.io/example-owner/software-factory-environment")])))
      .toBe("");
    expect(notice(render("docker", "ready", [repositoryItem("index.docker.io/example-owner/software-factory-environment")])))
      .toBe("");
    expect(notice(render("docker", "idle"))).toBe("");
    expect(notice(render("docker", "unavailable"))).toBe("");
    expect(notice(render("modal", "ready"))).toBe("");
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
    });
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
