import { describe, it, expect } from "vitest";
import {
  CreateAppPayloadSchema,
  FactoryAppViewSchema,
  FreshLaunchStreamEventSchema,
  FreshSandboxLaunchPayloadSchema,
  LaunchResponseSchema,
  ProviderPlanPreviewSchema,
  SnapshotLaunchPayloadSchema,
  LaunchStatusResponseSchema,
  RepositoryCatalogCacheSchema,
  SandboxCostSchema,
  SandboxCostsResponseSchema,
  SandboxSummarySchema,
  SandboxContextResponseSchema,
  SandboxT3FavoritesResponseSchema,
  SandboxT3LinksResponseSchema,
  ToolsReportSchema,
  FactorySettingsViewSchema,
  ApplyWritingModelResponseSchema,
  launchRepositoryName,
  SnapshotSummarySchema,
  SandboxLaunchConfigSchema,
  isSnapshotRestorable,
  FRESH_DIALOG_OPTIONS,
  SNAPSHOT_READONLY_OPTIONS,
  SNAPSHOT_EDITABLE_OPTIONS,
  RETAINED_LAUNCH_OPTION_NAMES,
  initialFreshOptionValues,
  buildFreshOptionPayload,
  HostConfigRemoveResponseSchema,
  HostConfigViewSchema,
  StoredModalProfilesViewSchema,
  ModalLoginAttemptSchema,
  T3PairingLinkEntrySchema,
  SandboxSshConnectionsResponseSchema,
  SshConnectionDeleteResponseSchema,
  SshConnectionEntrySchema,
} from "../src/index";

describe("@dashboard/types Zod contracts", () => {
  it("parses FactoryAppView, a SandboxSummary with its features, and LaunchStatusResponse", () => {
    const app = FactoryAppViewSchema.parse({
      app_id: "app-1",
      slug: "habit-tracker",
      title: "Habit Tracker",
      prompt: "Build a habit tracker",
      status: "ready",
      runtime_status: "running",
      created_at: "2026-11-26T10:00:00Z",
      updated_at: "2026-11-26T10:01:00Z",
    });
    expect(app.template).toBe("nextjs");
    expect(app.runtime_status).toBe("running");

    const sandbox = SandboxSummarySchema.parse({
      id: "sb-1",
      running: true,
      workspace_count: 2,
      features: { sandbox_id: "sb-1", t3: true, vm: true, origin: "builder" },
    });
    expect(sandbox.workspace_count).toBe(2);
    expect(sandbox.booting).toBeFalsy();
    expect(sandbox.features).toMatchObject({ vm: true, status: "ready", react_native: false });
    expect(SandboxSummarySchema.parse({ id: "sb-2", running: true }).features).toBeUndefined();
    expect(CreateAppPayloadSchema.parse({ prompt: "x", sandbox_id: "sb-1" }).sandbox_id).toBe("sb-1");

    const status = LaunchStatusResponseSchema.parse({
      request: {
        request_id: "req-1",
        app_id: "app-1",
        status: "waiting_t3",
        current_label: "Waiting for T3 Code Server",
        steps: [
          { key: "launching_sandbox", label: "Provisioning Modal sandbox", status: "done" },
          { key: "waiting_t3", label: "Waiting for T3 Code Server", status: "active" },
        ],
        logs: ["Booted sandbox"],
        created_at: "2026-11-26T10:00:00Z",
        updated_at: "2026-11-26T10:00:30Z",
      },
      app: null,
    });
    expect(status.request.status).toBe("waiting_t3");
  });

  it("parses RepositoryCatalogCache", () => {
    const repos = RepositoryCatalogCacheSchema.parse({
      org: "sFactory0",
      refreshed_at: "2026-11-26T10:00:00Z",
      repos: [
        { full_name: "sFactory0/demo", name: "demo", owner: "sFactory0", private: true },
      ],
    });
    expect(repos.repos[0].default_branch).toBe("main");
  });

  it("parses SandboxSummary, SnapshotSummary, and SSE launch stream events", () => {
    const sb = SandboxSummarySchema.parse({
      id: "sb-1",
      name: "demo-box",
      running: true,
      exit_code: null,
      profile: "work",
    });
    expect(sb.running).toBe(true);

    const snap = SnapshotSummarySchema.parse({
      image_id: "im-123",
      name: "snap-1",
      source_sandbox_name: "original-sandbox-12345678",
      ttl_days: 30,
      is_vm: true,
      rootfs_bytes: 1073741824,
    });
    expect(snap.is_vm).toBe(true);
    expect(snap.source_sandbox_name).toBe("original-sandbox-12345678");
    expect(SnapshotSummarySchema.parse({ image_id: "im-old" }).source_sandbox_name).toBeUndefined();
    expect(snap.rootfs_bytes).toBe(1073741824);

    const createDefaults = CreateAppPayloadSchema.parse({ prompt: "Build CRM" });
    expect(createDefaults.vm).toBe(true);
    expect(createDefaults.memory).toBe(1);
    expect(createDefaults.modal).toBe(true);
    expect(createDefaults.sops).toBe(true);
    expect(createDefaults.no_cloudflare).toBe(true);

    const freshDefaults = FreshSandboxLaunchPayloadSchema.parse({});
    expect(freshDefaults.vm).toBe(true);
    expect(freshDefaults.modal).toBe(false);
    expect(freshDefaults.sops).toBe(false);
    expect(freshDefaults.t3_connect).toBe(false);
    expect(FreshSandboxLaunchPayloadSchema.parse({ t3_connect: true }).t3_connect).toBe(true);
    const legacyFreshPayload = FreshSandboxLaunchPayloadSchema.parse({ t3: false, browser: false });
    expect(legacyFreshPayload).not.toHaveProperty("t3");
    expect(legacyFreshPayload).not.toHaveProperty("browser");
    expect("t3_connect" in SnapshotLaunchPayloadSchema.shape).toBe(false);
    const legacySnapshotPayload = SnapshotLaunchPayloadSchema.parse({ t3: false });
    expect(legacySnapshotPayload).not.toHaveProperty("t3");

    const logEvt = FreshLaunchStreamEventSchema.parse({ type: "log", message: "Starting..." });
    const errEvt = FreshLaunchStreamEventSchema.parse({ type: "error", detail: "Boom" });
    const doneEvt = FreshLaunchStreamEventSchema.parse({
      type: "done",
      response: {
        sandbox_id: "sb-1",
        app_name: "software-factory",
        sandbox_name: "software-factory-1",
        sign_ins: [{ provider: "codex", sign_in_id: "si-1", name: "Sign-in 1", reason: null, account_name: "Work" }],
      },
    });
    expect(logEvt.type).toBe("log");
    expect(errEvt.type).toBe("error");
    expect(doneEvt.type).toBe("done");
    if (doneEvt.type === "done") {
      expect(doneEvt.response.sign_ins?.[0]?.account_name).toBe("Work");
    }
    expect(() => FreshLaunchStreamEventSchema.parse({ type: "unknown" })).toThrow();

    const providerPlan = ProviderPlanPreviewSchema.parse({
      providers: {
        antigravity: { attachment: "host-accounts", accounts: 2 },
        opencode: { attachment: "host-key" },
        codex: { attachment: "host-sign-in", name: "Work" },
        claude: { attachment: "manual" },
      },
    });
    expect(providerPlan.providers.codex.name).toBe("Work");
    const response = LaunchResponseSchema.parse({
      sandbox_id: "sb-1",
      app_name: "app",
      sandbox_name: "box-1",
      providers: { codex: "host-sign-in" },
      sign_ins: [{ provider: "codex", sign_in_id: "sign-in-1", name: "Work", reason: null }],
    });
    expect(response.providers?.codex).toBe("host-sign-in");
    expect(response.sign_ins?.[0].sign_in_id).toBe("sign-in-1");

    const cost = SandboxCostSchema.parse({
      sandbox_id: "sb-1",
      profile: "maheshghamand",
      cost_usd: 0.929423,
      cost_by_resource_usd: { CPU: 0.3091, Memory: 0.6203 },
      duration_seconds: 35412,
      source: "sandbox_stats",
    });
    expect(cost.cost_usd).toBeCloseTo(0.929423);
    expect(cost.cached).toBe(false);

    const costsResponse = SandboxCostsResponseSchema.parse({
      fetched_at: "2026-11-26T13:02:00Z",
      costs: {
        "sb-1": cost,
        "sb-2": { sandbox_id: "sb-2", cost_usd: null, source: "sandbox_stats" },
      },
    });
    expect(costsResponse.costs["sb-2"].cost_usd).toBeNull();
    expect(costsResponse.costs["sb-2"].cost_by_resource_usd).toEqual({});

    const dockerSandbox = SandboxSummarySchema.parse({
      id: "docker-1",
      running: true,
      backend: "docker",
      expires_at: "2026-12-15T10:00:00Z",
      features: {
        sandbox_id: "docker-1",
        backend: "docker",
        expires_at: "2026-12-15T10:00:00Z",
      },
    });
    expect(dockerSandbox.backend).toBe("docker");
    expect(dockerSandbox.expires_at).toBe("2026-12-15T10:00:00Z");
    expect(dockerSandbox.features?.backend).toBe("docker");
    expect(SandboxSummarySchema.safeParse({ id: "sb-1", running: true, backend: "unknown" }).success).toBe(false);

    const dockerResponse = LaunchResponseSchema.parse({
      sandbox_id: "docker-1",
      app_name: "app",
      sandbox_name: "docker-1",
      backend: "docker",
      expires_at: "2026-12-15T10:00:00Z",
    });
    expect(dockerResponse.backend).toBe("docker");
    expect(dockerResponse.expires_at).toBe("2026-12-15T10:00:00Z");

    const startedEvt = FreshLaunchStreamEventSchema.parse({
      type: "started",
      launch_id: "launch-1",
      launch_api: "/api/docker-launches",
    });
    expect(startedEvt.type).toBe("started");
    if (startedEvt.type === "started") {
      expect(startedEvt.launch_api).toBe("/api/docker-launches");
    }

    const linkEntry = T3PairingLinkEntrySchema.parse({
      id: "link-1",
      url: "https://t3.modal.host/pair#token=ABC123",
      status: "active",
      label: "Dashboard Pairing",
      created_at: "2026-11-27T09:00:00Z",
      expires_at: "2026-11-28T09:00:00Z",
    });
    expect(linkEntry.status).toBe("active");

    const linksResponse = SandboxT3LinksResponseSchema.parse({
      sandbox_id: "sb-1",
      available: true,
      t3_url: "https://t3.modal.host",
      links: [
        linkEntry,
        { url: "https://t3.modal.host/pair#token=USED", status: "used" },
        { url: "https://t3.modal.host/pair#token=EXP", status: "expired" },
      ],
    });
    expect(linksResponse.links).toHaveLength(3);
    expect(() =>
      T3PairingLinkEntrySchema.parse({ url: "https://t3.modal.host", status: "revoked" }),
    ).toThrow();
  });

  it("parses SSH Connection entries, list availability, and delete acknowledgement", () => {
    const entry = SshConnectionEntrySchema.parse({
      username: "sf-a1b2c3d4",
      host: "modal.host",
      port: 22,
      password: "pw-32-char-url-safe-value",
      created_at: null,
      command: "ssh sf-a1b2c3d4@modal.host -p 22",
    });
    expect(entry.command).toBe("ssh sf-a1b2c3d4@modal.host -p 22");

    const response = SandboxSshConnectionsResponseSchema.parse({
      sandbox_id: "sb-1",
      available: true,
      reason: null,
      connections: [entry],
    });
    expect(response.connections).toHaveLength(1);

    expect(
      SshConnectionDeleteResponseSchema.parse({ deleted: true, username: entry.username }),
    ).toEqual({ deleted: true, username: entry.username });
    expect(() =>
      SshConnectionEntrySchema.parse({ username: "sf-a1b2c3d4", host: "modal.host", port: 22 }),
    ).toThrow();
    expect(
      SandboxSshConnectionsResponseSchema.parse({ sandbox_id: "sb-1", available: false }).connections,
    ).toEqual([]);
  });

  it("parses a sandbox's View context and rejects an instruction-copy state the viewer does not know", () => {
    const parsed = SandboxContextResponseSchema.parse({
      sandbox_id: "sb-1",
      available: true,
      observed_at: "2026-12-15T10:00:00Z",
      workstation: { document: { kind: "modal-vm-sandbox" }, markdown: "## Workstation Context\n", error: null },
      orientation: { report: { schema: 1, unknown_future_field: true }, error: null },
    });
    expect(parsed.instructions).toEqual([]);
    expect(parsed.orientation?.report).toEqual({ schema: 1, unknown_future_field: true });

    expect(() =>
      SandboxContextResponseSchema.parse({
        sandbox_id: "sb-1",
        available: true,
        instructions: [{ agent: "claude", path: "/etc/claude-code/CLAUDE.md", state: "stale" }],
      }),
    ).toThrow();
  });

  it("parses a sandbox's T3Code favorites diff and rejects a non-string provider", () => {
    const parsed = SandboxT3FavoritesResponseSchema.parse({
      sandbox_id: "sb-1",
      available: true,
      favorites: [{ provider: "codex", model: "gpt-6.1-sol" }],
      saved: [],
      diff: { removed: [], added: [{ provider: "codex", model: "gpt-6.1-sol" }], reordered: false, identical: false },
    });
    expect(parsed.diff.added).toHaveLength(1);
    expect(parsed.diff.reordered).toBe(false);

    const offline = SandboxT3FavoritesResponseSchema.parse({
      sandbox_id: "sb-1",
      available: false,
      reason: "Sandbox is not running.",
      diff: {},
    });
    expect(offline.saved).toEqual([]);
    expect(offline.diff.identical).toBe(true);

    expect(() =>
      SandboxT3FavoritesResponseSchema.parse({
        sandbox_id: "sb-1",
        available: true,
        favorites: [{ provider: 7, model: "gpt-6.1-sol" }],
        diff: {},
      }),
    ).toThrow();
  });

  it("parses Factory Settings, Apply results, and Launch form repository names", () => {
    const settings = FactorySettingsViewSchema.parse({
      writing_model: "claude-haiku",
      default_repository: "sFactory0/software-factory",
      org: "sFactory0",
      updated_at: null,
      options: [
        { id: "antigravity-hydrogen-low", provider: "antigravity", model: "gemini-4-hydrogen-low", label: "Antigravity" },
        { id: "claude-haiku", provider: "claudeAgent", model: "claude-haiku-5-5", label: "Claude", provider_ready: false, provider_detail: "B signed out" },
      ],
    });
    expect(settings.options[0].provider_ready).toBe(true);
    expect(settings.options[0].provider_detail).toBe("");
    expect(settings.options[1].provider_ready).toBe(false);
    expect(settings.options[1].provider_detail).toBe("B signed out");
    expect(settings).not.toHaveProperty("issue_improvement_prompt");
    expect(settings).not.toHaveProperty("issue_improvement_default");
    expect(settings.updated_at).toBeNull();

    const applied = ApplyWritingModelResponseSchema.parse({
      results: [{ sandbox_id: "sb-1", name: "app", status: "applied", message: "done" }],
    });
    expect(applied.results[0].status).toBe("applied");
    expect(ApplyWritingModelResponseSchema.safeParse({ results: [{ sandbox_id: "x", name: "y", status: "bogus" }] }).success).toBe(false);

    expect(launchRepositoryName("sFactory0/software-factory", "sfactory0")).toBe("software-factory");
    expect(launchRepositoryName("sFactory0/software-factory", null)).toBe("sFactory0/software-factory");
    expect(launchRepositoryName("other/app", "sFactory0")).toBe("other/app");
    expect(launchRepositoryName(null, "sFactory0")).toBe("");
  });

  it("parses the Host Configuration view: a setting carries its value, a Connection only a masked hint", () => {
    const view = HostConfigViewSchema.parse({
      settings: [
        { key: "timezone", label: "Timezone", type: "timezone", secret: false, exportable: true, configured: false, source: null, updated_at: null, value: null },
        { key: "ssh_public_key", label: "Sandbox SSH public key", type: "ssh-public-key", secret: false, exportable: true, configured: true, source: "default", updated_at: null, value: "ssh-ed25519 AAAA k" },
      ],
      credentials: [
        { key: "github_token", label: "GitHub token", type: "text", secret: true, exportable: false, configured: true, source: "saved", updated_at: "2026-12-01T10:00:00Z", hint: "…wxyz" },
      ],
    });
    expect(view.settings[1].source).toBe("default");
    expect(view.credentials[0].hint).toBe("…wxyz");
    expect(view.credentials[0]).not.toHaveProperty("value");
    expect(HostConfigViewSchema.safeParse({ settings: [{ key: "x" }], credentials: [] }).success).toBe(false);
    expect(
      HostConfigRemoveResponseSchema.parse({ removed: false, item: view.settings[0] }).item.configured,
    ).toBe(false);
  });

  it("parses the Factory Test User rows under the workspace section, and its password carries no hint", () => {
    const view = HostConfigViewSchema.parse({
      settings: [
        { key: "factory_test_user_enabled", label: "Factory Test User enabled", type: "boolean", secret: false, exportable: true, section: "workspace", configured: true, source: "default", updated_at: null, value: "false" },
      ],
      credentials: [
        { key: "factory_test_user_password", label: "Factory Test User password", type: "text", secret: true, exportable: false, section: "workspace", configured: true, source: "saved", updated_at: "2026-12-22T10:00:00Z" },
      ],
    });
    expect(view.settings[0].section).toBe("workspace");
    expect(view.credentials[0]).not.toHaveProperty("hint");
    expect(view.credentials[0]).not.toHaveProperty("value");
    expect(
      HostConfigViewSchema.safeParse({ settings: [{ ...view.settings[0], section: "elsewhere" }], credentials: [] }).success,
    ).toBe(false);
  });

  it("parses the stored Modal Profiles: only masked hints, never a token", () => {
    const view = StoredModalProfilesViewSchema.parse({
      profiles: [
        { name: "work", environment: "main", default: true, source: "saved", token_id_hint: "…a1b2", token_secret_hint: "…c3d4", updated_at: "2026-12-01T10:00:00Z" },
      ],
      default: "work",
    });
    expect(view.profiles[0].token_secret_hint).toBe("…c3d4");
    expect(view.profiles[0]).not.toHaveProperty("token_secret");
    expect(StoredModalProfilesViewSchema.parse({ profiles: [], default: null }).default).toBeNull();
    expect(StoredModalProfilesViewSchema.safeParse({ profiles: [{ name: "work" }], default: null }).success).toBe(false);
  });

  it("parses a Modal browser sign-in attempt and refuses an unknown status", () => {
    const attempt = ModalLoginAttemptSchema.parse({
      id: "attempt-1",
      name: "work",
      mode: "replace",
      status: "waiting",
      url: "https://modal.com/token-flow/tf-test",
      error: null,
      expires_at: "2026-12-08T11:00:00Z",
      workspace: null,
    });
    expect(attempt.status).toBe("waiting");
    expect(attempt).not.toHaveProperty("token_secret");
    expect(ModalLoginAttemptSchema.safeParse({ ...attempt, status: "odd" }).success).toBe(false);
  });

  it("reads the Modal sign-in code as a string, or as null when the attempt carries none", () => {
    const base = {
      id: "attempt-1",
      name: "work",
      mode: "add",
      status: "waiting",
      url: "https://modal.com/token-flow/tf-test",
      error: null,
      expires_at: "2026-12-08T11:00:00Z",
      workspace: null,
    };
    expect(ModalLoginAttemptSchema.parse({ ...base, user_code: "ABCD-1234" }).user_code).toBe("ABCD-1234");
    expect(ModalLoginAttemptSchema.parse({ ...base, user_code: null }).user_code).toBeNull();
    expect(ModalLoginAttemptSchema.parse(base).user_code).toBeNull();
    expect(ModalLoginAttemptSchema.safeParse({ ...base, user_code: 1234 }).success).toBe(false);
  });

  it("parses the Local Factory tool report and refuses an unknown status", () => {
    const report = ToolsReportSchema.parse({
      available: true,
      generated_at: "2026-12-01T10:00:00Z",
      tools: [{ name: "opencode", tier: "detected", status: "missing", detail: "not installed", hint: "Install it." }],
    });
    expect(report.tools[0].hint).toBe("Install it.");
    expect(ToolsReportSchema.parse({ available: false, generated_at: null, tools: [] }).tools).toEqual([]);
    expect(ToolsReportSchema.safeParse({ available: true, generated_at: null, tools: [{ name: "x", tier: "detected", status: "odd", detail: "" }] }).success).toBe(false);
  });

  it("derives fresh and snapshot dialog options and validates SnapshotLaunchConfig restorability", () => {
    expect(FRESH_DIALOG_OPTIONS.map((o) => o.name)).toEqual(["backend", "backend_device", "docker_size", "profile", "admin", "full_clone", "vm", "memory"]);
    expect(SNAPSHOT_EDITABLE_OPTIONS.map((o) => o.name)).toEqual(["profile"]);
    expect(SNAPSHOT_READONLY_OPTIONS.map((o) => o.name)).toEqual(RETAINED_LAUNCH_OPTION_NAMES);
    expect(SNAPSHOT_READONLY_OPTIONS.map((o) => o.name)).toContain("modal");
    expect(SNAPSHOT_READONLY_OPTIONS.map((o) => o.name)).toContain("sops");

    const init = initialFreshOptionValues();
    expect(init.admin).toBe(true);
    const repoPayload = buildFreshOptionPayload({ ...init, full_clone: true, profile: "work" }, "repo");
    expect(repoPayload.admin).toBe(true);
    expect(repoPayload).not.toHaveProperty("modal");
    expect(repoPayload).not.toHaveProperty("sops");
    expect(repoPayload.vm).toBe(true);
    expect(repoPayload.memory).toBe(1);
    expect(repoPayload.full_clone).toBe(true);
    expect(repoPayload.backend).toBe("modal");
    expect(repoPayload.backend_device).toBeNull();

    const standalonePayload = buildFreshOptionPayload({ ...init, vm: false, full_clone: true }, "standalone");
    expect(standalonePayload.full_clone).toBe(false);
    expect(standalonePayload.memory).toBeNull();

    const validConfig = SandboxLaunchConfigSchema.parse({
      vm: true,
      memory: 2,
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
    });
    expect(isSnapshotRestorable({ launch_config: validConfig, restorable: true })).toBe(true);
    const legacyConfig = { ...validConfig } as Record<string, unknown>;
    delete legacyConfig.admin;
    expect(SandboxLaunchConfigSchema.parse(legacyConfig).admin).toBe(false);
    expect(isSnapshotRestorable({ launch_config: legacyConfig, restorable: true })).toBe(true);
    expect(isSnapshotRestorable({ launch_config: null, restorable: false })).toBe(false);
    expect(isSnapshotRestorable({ launch_config: validConfig, restorable: false })).toBe(false);
    expect(isSnapshotRestorable({})).toBe(false);
  });
});
