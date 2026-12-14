import { afterEach, describe, expect, it, vi } from "vitest";
import {
  getDeploymentBlockers,
} from "../lib/deployment-controls";
import {
  DashboardDeployRecordSchema,
  DocsDeployRecordSchema,
  ResourcesDeployRecordSchema,
  StagingDeployRecordSchema,
  type DashboardDeployRecord,
  type DeployerStatusPayload,
  type DocsDeployRecord,
  type ResourcesDeployRecord,
  type StagingDeployRecord,
} from "../lib/deploy-types";
import { getWebMcpModelContext, registerDeploymentTools } from "../lib/webmcp/register";
import { buildDeploymentTools } from "../lib/webmcp/tools";
import type { WebMcpModelContext, WebMcpToolDefinition } from "../lib/webmcp/types";
import {
  buildDeployView,
  buildStatusView,
  tailLogs,
} from "../lib/webmcp/view";

const NOW = new Date("2026-12-05T10:00:00Z");

function dashboardRecord(
  overrides: Partial<DashboardDeployRecord> = {},
): DashboardDeployRecord {
  return DashboardDeployRecordSchema.parse({
    deploy_id: "dash-1",
    status: "ready",
    current_label: "Live at https://apps.example.com",
    target_url: "https://apps.example.com",
    commit: "a".repeat(40),
    commit_short: "aaaaaaa",
    logs: ["dashboard one", "dashboard two"],
    created_at: "2026-12-05T09:00:00Z",
    updated_at: "2026-12-05T09:05:00Z",
    ...overrides,
  });
}

function resourcesRecord(
  overrides: Partial<ResourcesDeployRecord> = {},
): ResourcesDeployRecord {
  return ResourcesDeployRecordSchema.parse({
    deploy_id: "res-1",
    status: "ready",
    current_label: "Live at https://resources.apps.example.com",
    target_url: "https://resources.apps.example.com",
    commit: "c".repeat(40),
    commit_short: "ccccccc",
    logs: ["resources one"],
    created_at: "2026-12-05T09:10:00Z",
    updated_at: "2026-12-05T09:15:00Z",
    ...overrides,
  });
}

function docsRecord(overrides: Partial<DocsDeployRecord> = {}): DocsDeployRecord {
  return DocsDeployRecordSchema.parse({
    deploy_id: "docs-1",
    status: "ready",
    current_label: "Published to Cloudflare Pages",
    target_url: "https://docs.apps.example.com",
    project_name: "modal-sandboxes-docs",
    branch: "main",
    commit: "d".repeat(40),
    commit_short: "ddddddd",
    logs: ["docs one"],
    created_at: "2026-12-05T09:20:00Z",
    updated_at: "2026-12-05T09:25:00Z",
    ...overrides,
  });
}

function stagingRecord(overrides: Partial<StagingDeployRecord> = {}): StagingDeployRecord {
  return StagingDeployRecordSchema.parse({
    deploy_id: "stg-1",
    status: "ready",
    current_label: "Live at https://staging.apps.example.com",
    target_url: "https://staging.apps.example.com",
    commit: "e".repeat(40),
    commit_short: "eeeeeee",
    with_testing_worker: false,
    logs: ["staging one"],
    created_at: "2026-12-05T09:30:00Z",
    updated_at: "2026-12-05T09:35:00Z",
    ...overrides,
  });
}

function status(
  overrides: Partial<DeployerStatusPayload> = {},
): DeployerStatusPayload {
  return {
    apps_base_domain: "apps.example.com",
    target_url: "https://apps.example.com",
    resources_target_url: "https://resources.apps.example.com",
    docs_target_url: "https://docs.apps.example.com",
    staging_target_url: "https://staging.apps.example.com",
    deployer_commit: "abcdef0",
    deployment_backend_configured: true,
    deployment_backend_error: null,
    control_plane_configured: true,
    control_plane_error: null,
    control_plane_version: {
      commit: "1".repeat(40),
      commit_short: "1111111",
      ref: "main",
      dirty: false,
    },
    live_dashboard_commit: "bbbbbbb",
    live_dashboard_reachable: true,
    live_resources_commit: "ccccccc",
    live_resources_reachable: true,
    live_docs_commit: "ddddddd",
    live_docs_reachable: true,
    live_staging_commit: "eeeeeee",
    live_staging_reachable: true,
    latest_deploy: dashboardRecord(),
    latest_resources_deploy: resourcesRecord(),
    latest_docs_deploy: docsRecord(),
    latest_staging_deploy: stagingRecord(),
    workers: null,
    disk_free_bytes: null,
    min_free_bytes: 8 * 1024 ** 3,
    ...overrides,
  };
}

function toolsWithFetch(fetchImpl: typeof fetch) {
  return buildDeploymentTools({ fetchImpl, now: () => NOW });
}

async function call(
  tools: WebMcpToolDefinition[],
  name: string,
  input: unknown,
) {
  const tool = tools.find((candidate) => candidate.name === name);
  if (!tool) throw new Error(`Tool ${name} is not registered.`);
  return tool.execute(input, { signal: new AbortController().signal });
}

function fetchRecorder(
  routes: Record<string, () => Response | Promise<Response>>,
) {
  const calls: Array<{ url: string; method: string | undefined }> = [];
  const fetchImpl = (async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input);
    calls.push({ url, method: init?.method });
    const route = routes[url];
    if (!route) throw new Error(`Unexpected fetch: ${url}`);
    return route();
  }) as typeof fetch;
  return { fetchImpl, calls };
}

function fakeModelContext() {
  const registrations = new Map<
    string,
    { tool: WebMcpToolDefinition; signal?: AbortSignal }
  >();
  const context: WebMcpModelContext = {
    async registerTool(tool, options) {
      if (registrations.has(tool.name)) {
        throw new Error(`duplicate tool ${tool.name}`);
      }
      registrations.set(tool.name, { tool, signal: options?.signal });
      options?.signal?.addEventListener("abort", () => {
        registrations.delete(tool.name);
      });
    },
  };
  return { context, registrations };
}

afterEach(() => {
  vi.restoreAllMocks();
});

describe("deployment blockers", () => {
  const latest = (overrides: Partial<{
    dashboard: DashboardDeployRecord | null;
    resources: ResourcesDeployRecord | null;
    docs: DocsDeployRecord | null;
    staging: StagingDeployRecord | null;
  }> = {}) => ({
    dashboard: dashboardRecord(),
    resources: resourcesRecord(),
    docs: docsRecord(),
    staging: null as StagingDeployRecord | null,
    ...overrides,
  });

  it("blocks both VPS targets while either dashboard deploy is active", () => {
    const deployStatus = status();
    const active = latest({ dashboard: dashboardRecord({ status: "building" }) });

    expect(getDeploymentBlockers("dashboard", deployStatus, active)).toContain(
      "A Factory Dashboard deployment is already running.",
    );
    expect(getDeploymentBlockers("resources", deployStatus, active)).toContain(
      "A Factory Dashboard deployment is already running.",
    );
    expect(getDeploymentBlockers("docs", deployStatus, active)).toEqual([]);
  });

  it("blocks only the affected target on recovery", () => {
    const deployStatus = status();
    const recovering = latest({
      dashboard: dashboardRecord({ recovery_required: true }),
    });

    expect(getDeploymentBlockers("dashboard", deployStatus, recovering)).toContain(
      "Factory Dashboard deployment requires recovery.",
    );
    expect(getDeploymentBlockers("docs", deployStatus, recovering)).toEqual([]);
  });

  it("shares the VPS slot with the Staging Factory in both directions", () => {
    const deployStatus = status();
    const stagingActive = latest({ staging: stagingRecord({ status: "deploying" }) });
    expect(getDeploymentBlockers("dashboard", deployStatus, stagingActive)).toContain(
      "A Staging Factory deployment is already running.",
    );
    expect(getDeploymentBlockers("resources", deployStatus, stagingActive)).toContain(
      "A Staging Factory deployment is already running.",
    );
    expect(getDeploymentBlockers("staging", deployStatus, stagingActive)).toContain(
      "A Staging Factory deployment is already running.",
    );
    expect(getDeploymentBlockers("docs", deployStatus, stagingActive)).toEqual([]);

    const recovering = latest({ staging: stagingRecord({ recovery_required: true }) });
    expect(getDeploymentBlockers("dashboard", deployStatus, recovering)).toContain(
      "Staging Factory deployment requires recovery.",
    );
    expect(getDeploymentBlockers("staging", deployStatus, recovering)).toContain(
      "Staging Factory deployment requires recovery.",
    );
    expect(getDeploymentBlockers("docs", deployStatus, recovering)).toEqual([]);
  });

  it("blocks every target when Deployment Backend is not configured", () => {
    const deployStatus = status({ deployment_backend_configured: false });
    for (const target of ["dashboard", "resources", "docs", "staging"] as const) {
      expect(getDeploymentBlockers(target, deployStatus, latest())).toContain(
        "Deployment Backend is not configured.",
      );
    }
  });

  it("mirrors the UI's loading and submitting states", () => {
    const deployStatus = status();
    expect(
      getDeploymentBlockers("docs", deployStatus, latest(), { loading: true }),
    ).toContain("Deployment status is still loading.");
    expect(
      getDeploymentBlockers("dashboard", deployStatus, latest(), {
        submitting: { resources: true },
      }),
    ).toContain("A Resources Dashboard deployment is already running.");
    expect(
      getDeploymentBlockers("docs", deployStatus, latest(), {
        submitting: { resources: true },
      }),
    ).toEqual([]);
  });
});

describe("log tails", () => {
  it("returns the last 40 lines by default", () => {
    const logs = Array.from({ length: 100 }, (_, index) => `line ${index + 1}`);
    expect(tailLogs(logs)).toEqual({
      lines: logs.slice(60),
      total_lines: 100,
      truncated: true,
    });
  });

  it("clamps the requested tail to 1..200", () => {
    const logs = Array.from({ length: 250 }, (_, index) => `line ${index + 1}`);
    expect(tailLogs(logs, 0).lines).toEqual([logs[249]]);
    expect(tailLogs(logs, 500).lines).toHaveLength(200);
    expect(tailLogs(logs, 500).truncated).toBe(true);
    expect(tailLogs([], 20)).toEqual({
      lines: [],
      total_lines: 0,
      truncated: false,
    });
  });
});

describe("status view", () => {
  it("reports live state, summaries, and polling without logs", () => {
    const view = buildStatusView(status(), NOW);
    expect(view.generated_at).toBe("2026-12-05T10:00:00.000Z");
    expect(view.targets.dashboard.live_commit).toBe("bbbbbbb");
    expect(view.targets.dashboard.latest).toMatchObject({
      deploy_id: "dash-1",
      status: "ready",
      commit_short: "aaaaaaa",
    });
    expect(view.targets.dashboard.latest).not.toHaveProperty("logs");
    expect(view.targets.docs.latest).toMatchObject({
      deploy_id: "docs-1",
      status: "ready",
    });
    expect(view.poll_after_ms).toBeNull();
  });

  it("asks the agent to poll while a deployment is active", () => {
    const view = buildStatusView(
      status({ latest_deploy: dashboardRecord({ status: "draining" }) }),
      NOW,
    );
    expect(view.poll_after_ms).toBe(2500);
    expect(view.targets.dashboard.deployable).toBe(false);
    expect(view.targets.dashboard.blocked_reasons).toContain(
      "A Factory Dashboard deployment is already running.",
    );
    expect(view.targets.docs.deployable).toBe(true);
    expect(view.targets.staging.deployable).toBe(false);
  });

  it("reports the Staging Factory target beside the others", () => {
    const view = buildStatusView(status(), NOW);
    expect(view.targets.staging).toMatchObject({
      target: "staging",
      target_url: "https://staging.apps.example.com",
      live_commit: "eeeeeee",
      reachable: true,
      latest: { deploy_id: "stg-1", status: "ready" },
      deployable: true,
    });
  });

  it("preserves backend errors and configuration flags", () => {
    const view = buildStatusView(
      status({
        deployment_backend_configured: false,
        deployment_backend_error: "backend down",
        control_plane_error: "control plane down",
      }),
      NOW,
    );
    expect(view.configured.deployment_backend).toBe(false);
    expect(view.errors).toEqual({
      control_plane: "control plane down",
      deployment_backend: "backend down",
    });
  });
});

describe("deployment detail view", () => {
  it("includes a bounded log tail only when asked", () => {
    const record = dashboardRecord({
      logs: ["one", "two", "three", "four"],
    });
    expect(buildDeployView("dashboard", record).logs).toBeUndefined();
    expect(
      buildDeployView("dashboard", record, {
        include_logs: true,
        log_tail: 2,
      }).logs,
    ).toEqual({
      lines: ["three", "four"],
      total_lines: 4,
      truncated: true,
    });
  });

  it("keeps target-specific fields", () => {
    expect(buildDeployView("dashboard", dashboardRecord())).toMatchObject({
      backend_verified: false,
      dashboard_only: false,
    });
    expect(buildDeployView("docs", docsRecord())).toMatchObject({
      project_name: "modal-sandboxes-docs",
      branch: "main",
    });
  });
});

describe("WebMCP tools", () => {
  it("reads status and strips logs from the summary", async () => {
    const { fetchImpl, calls } = fetchRecorder({
      "/api/status": () => Response.json(status()),
    });
    const result = await call(
      toolsWithFetch(fetchImpl),
      "get_deployment_status",
      {},
    );
    if (!result.ok) throw new Error(result.error.message);
    expect(calls).toEqual([{ url: "/api/status", method: undefined }]);
    expect(result.data).toMatchObject({
      apps_base_domain: "apps.example.com",
      targets: {
        dashboard: { live_commit: "bbbbbbb" },
      },
    });
  });

  it("reads the latest deployment without logs by default", async () => {
    const { fetchImpl } = fetchRecorder({
      "/api/status": () => Response.json(status()),
    });
    const result = await call(toolsWithFetch(fetchImpl), "get_deployment", {
      target: "dashboard",
    });
    if (!result.ok) throw new Error(result.error.message);
    expect(result.data).toMatchObject({
      target: "dashboard",
      deploy: { deploy_id: "dash-1", status: "ready" },
    });
    expect((result.data as { deploy: { logs?: unknown } }).deploy.logs).toBeUndefined();
  });

  it.each([
    ["dashboard", "/api/deploy/dash-1"],
    ["resources", "/api/resources/deploy/res-1"],
    ["docs", "/api/docs/deploy/docs-1"],
    ["staging", "/api/staging/deploy/stg-1"],
  ] as const)("reads a specific %s deployment by ID", async (target, path) => {
    const record =
      target === "dashboard"
        ? dashboardRecord({ deploy_id: "dash-1" })
        : target === "resources"
          ? resourcesRecord({ deploy_id: "res-1" })
          : target === "staging"
            ? stagingRecord({ deploy_id: "stg-1" })
            : docsRecord({ deploy_id: "docs-1" });
    const { fetchImpl, calls } = fetchRecorder({
      [path]: () => Response.json(record),
    });
    const result = await call(toolsWithFetch(fetchImpl), "get_deployment", {
      target,
      deploy_id: record.deploy_id,
      include_logs: true,
      log_tail: 1,
    });
    if (!result.ok) throw new Error(result.error.message);
    expect(calls[0].url).toBe(path);
    expect(result.data).toMatchObject({
      target,
      deploy: { deploy_id: record.deploy_id },
    });
  });

  it("rejects invalid input before fetching", async () => {
    const { fetchImpl, calls } = fetchRecorder({});
    const tools = toolsWithFetch(fetchImpl);

    for (const input of [
      { target: "unknown" },
      { target: "docs", log_tail: 0 },
      { target: "docs", log_tail: 201 },
      { target: "docs", extra: true },
    ]) {
      const result = await call(tools, "get_deployment", input);
      expect(result.ok).toBe(false);
      if (!result.ok) expect(result.error.code).toBe("invalid_input");
    }
    expect(calls).toEqual([]);
  });

  it("maps HTTP and network failures to stable error codes", async () => {
    const conflict = await call(
      toolsWithFetch(
        fetchRecorder({
          "/api/status": () =>
            Response.json({ detail: "A deployment is already running." }, { status: 409 }),
        }).fetchImpl,
      ),
      "get_deployment_status",
      {},
    );
    expect(conflict).toMatchObject({
      ok: false,
      error: { code: "conflict", retryable: false },
    });

    const unavailable = await call(
      toolsWithFetch(async () => {
        throw new TypeError("Failed to fetch");
      }),
      "get_deployment_status",
      {},
    );
    expect(unavailable).toMatchObject({
      ok: false,
      error: { code: "unavailable", retryable: true },
    });
  });

  it("reads the saved commit comparison without posting", async () => {
    const comparison = {
      repository: "acme/software-factory",
      configured: true,
      last_success_at: "2026-12-05T09:00:00Z",
      last_attempt_at: "2026-12-05T09:00:00Z",
      last_failure: null,
      main: null,
      targets: {
        dashboard: { deployed: null, comparison: null },
        resources: {
          deployed: { requested: "c".repeat(40), dirty: false, commit: null, failure: null },
          comparison: { state: "behind", deployed_sha: "c".repeat(40), main_sha: "d".repeat(40), behind_main: 4, ahead_of_main: 0 },
        },
        docs: { deployed: null, comparison: null },
      },
      deployed: null,
      comparison: null,
    };
    const { fetchImpl, calls } = fetchRecorder({
      "/api/commits": () => Response.json(comparison),
    });
    const result = await call(
      toolsWithFetch(fetchImpl),
      "get_commit_comparison",
      {},
    );
    if (!result.ok) throw new Error(result.error.message);
    expect(result.data).toMatchObject({
      repository: "acme/software-factory",
      targets: {
        dashboard: { deployed: null },
        resources: { comparison: { state: "behind", behind_main: 4 } },
        docs: { deployed: null },
      },
    });
    expect(calls).toEqual([{ url: "/api/commits", method: undefined }]);
  });
});

describe("registration", () => {
  it("detects the current Document API and the legacy Navigator API", () => {
    const context = fakeModelContext().context;
    expect(
      getWebMcpModelContext(
        { modelContext: context } as unknown as Document,
        {} as Navigator,
      ),
    ).toBe(context);
    expect(
      getWebMcpModelContext(
        {} as Document,
        { modelContext: context } as unknown as Navigator,
      ),
    ).toBe(context);
    expect(getWebMcpModelContext({} as Document, {} as Navigator)).toBeNull();
  });

  it("registers three read-only tools and unregisters them on abort", () => {
    const { context, registrations } = fakeModelContext();
    const tools = buildDeploymentTools({
      fetchImpl: (async () => {
        throw new Error("not called");
      }) as typeof fetch,
      now: () => NOW,
    });
    const controller = registerDeploymentTools(context, tools);

    expect([...registrations.keys()]).toEqual([
      "get_deployment_status",
      "get_deployment",
      "get_commit_comparison",
    ]);
    for (const { tool } of registrations.values()) {
      expect(tool.annotations?.readOnlyHint).toBe(true);
      expect(tool.description.length).toBeGreaterThan(0);
      expect(tool.inputSchema).toMatchObject({ type: "object" });
    }

    controller.abort();
    expect(registrations.size).toBe(0);
  });

  it("keeps registration failures from breaking the page", async () => {
    const error = vi.spyOn(console, "error").mockImplementation(() => {});
    const context: WebMcpModelContext = {
      async registerTool() {
        throw new Error("duplicate tool");
      },
    };

    expect(() =>
      registerDeploymentTools(context, buildDeploymentTools()),
    ).not.toThrow();
    await Promise.resolve();
    expect(error).toHaveBeenCalled();
  });
});
