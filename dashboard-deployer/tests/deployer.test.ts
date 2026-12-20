import { afterEach, describe, expect, it, vi } from "vitest";
import { POST as submitStaging } from "../app/api/staging/deploy/route";
import {
  constantTimeEqual,
  extractBasicAuth,
  isExemptFromBasicAuth,
} from "../lib/auth";
import {
  fetchLiveDashboardHealth,
  fetchLiveDocsInfo,
  fetchLiveResourcesHealth,
  fetchLiveStagingHealth,
  gatherDeployerStatus,
  isSubdomainOf,
  normalizeBaseDomain,
  proxyControlPlaneRequest,
  proxyDeployRefresh,
  resolveControlPlaneAuthHeader,
  resolveControlPlaneOrigin,
  resolveDeploymentBackendBasePath,
} from "../lib/control-plane";
import {
  DashboardDeployRecordSchema,
  DocsDeployRecordSchema,
  ResourcesDeployRecordSchema,
  StagingDeployRecordSchema,
  isActiveDashboardDeploy,
  isActiveDocsDeploy,
  isActiveStagingDeploy,
  isActiveResourcesDeploy,
  waitingRefreshAction,
  waitingRefreshLabel,
} from "../lib/deploy-types";
import { getDeploymentBlockers, getHostHealthWarnings } from "../lib/deployment-controls";
import { buildStatusView } from "../lib/webmcp/view";

describe("dashboard-deployer", () => {
  it("validates Basic Auth exemptions and extraction", () => {
    expect(isExemptFromBasicAuth("/api/health")).toBe(true);
    expect(isExemptFromBasicAuth("/_next/static/chunk.js")).toBe(true);
    expect(isExemptFromBasicAuth("/")).toBe(false);
    expect(isExemptFromBasicAuth("/api/deploy")).toBe(false);
    expect(isExemptFromBasicAuth("/api/resources/deploy")).toBe(false);
    expect(isExemptFromBasicAuth("/api/docs/deploy")).toBe(false);
    expect(isExemptFromBasicAuth("/api/staging/deploy")).toBe(false);

    const token = Buffer.from("admin:s3cr3t").toString("base64");
    expect(extractBasicAuth(`Basic ${token}`)).toEqual({ user: "admin", pass: "s3cr3t" });
    expect(extractBasicAuth("Bearer foo")).toBeNull();
    expect(constantTimeEqual("abc", "abc")).toBe(true);
    expect(constantTimeEqual("abc", "abd")).toBe(false);
  });

  it("enforces Control Plane origin validation and loop guard", () => {
    expect(normalizeBaseDomain("https://Deploy.Apps.Example.com/")).toBe("deploy.apps.example.com");
    expect(isSubdomainOf("deploy.apps.example.com", "apps.example.com")).toBe(true);
    expect(isSubdomainOf("apps.example.com", "apps.example.com")).toBe(true);

    expect(
      resolveControlPlaneOrigin({
        NODE_ENV: "test",
        SANDBOX_CONTROL_PLANE_URL: "https://ws--sandbox-control-plane-fastapi-app.modal.run",
        APPS_BASE_DOMAIN: "apps.example.com",
      }),
    ).toBe("https://ws--sandbox-control-plane-fastapi-app.modal.run");

    expect(() =>
      resolveControlPlaneOrigin({
        NODE_ENV: "test",
        SANDBOX_CONTROL_PLANE_URL: "https://apps.example.com",
        APPS_BASE_DOMAIN: "apps.example.com",
      }),
    ).toThrow(/loop guard/i);

    expect(
      resolveControlPlaneOrigin({
        NODE_ENV: "test",
        SANDBOX_CONTROL_PLANE_URL: "https://api.apps.example.com",
        FACTORY_HOST_API_ORIGIN: "https://api.apps.example.com",
        APPS_BASE_DOMAIN: "apps.example.com",
      }),
    ).toBe("https://api.apps.example.com");

    expect(resolveDeploymentBackendBasePath({
      NODE_ENV: "test", DEPLOYMENT_BACKEND_PATH_PREFIX: "/deployment-api",
    })).toBe("/deployment-api");
    expect(() => resolveDeploymentBackendBasePath({
      NODE_ENV: "test", DEPLOYMENT_BACKEND_PATH_PREFIX: "/deployment-api/",
    })).toThrow(/trailing slash/);

    expect(
      resolveControlPlaneAuthHeader({
        NODE_ENV: "test",
        WEB_UI_USERNAME: "admin",
        WEB_UI_PASSWORD: "secret",
      }),
    ).toBe(`Basic ${Buffer.from("admin:secret").toString("base64")}`);
  });

  it("proxies dashboard and docs deploy triggers and gathers live status", async () => {
    const mockFetch: typeof fetch = async (input, init) => {
      const url = String(input);
      if (url === "https://cp.modal.run/api/version") {
        return Response.json({
          commit: "1234567890abcdef",
          commit_short: "1234567",
          ref: "main",
          dirty: false,
        });
      }
      if (url === "https://deployment.modal.run/api/dashboard/deploy" && (!init?.method || init.method === "GET")) {
        return Response.json({
          deploy: {
            deploy_id: "dash-1",
            target: "apex",
            status: "ready",
            current_label: "Live at https://apps.example.com",
            target_url: "https://apps.example.com",
            commit_short: "1234567",
            logs: ["Deployed"],
            created_at: "2026-11-27T12:00:00Z",
            updated_at: "2026-11-27T12:01:00Z",
          },
        });
      }
      if (url === "https://deployment.modal.run/api/dashboard/deploy" && init?.method === "POST") {
        return Response.json(
          {
            deploy_id: "dash-2",
            target: "apex",
            status: "queued",
            current_label: "Queued production deploy (App Base Domain)",
            created_at: "2026-11-27T12:05:00Z",
            updated_at: "2026-11-27T12:05:00Z",
          },
          { status: 202 },
        );
      }
      if (url === "https://deployment.modal.run/api/resources/deploy" && (!init?.method || init.method === "GET")) {
        return Response.json({
          deploy: {
            deploy_id: "res-1",
            status: "ready",
            current_label: "Live at https://resources.apps.example.com",
            target_url: "https://resources.apps.example.com",
            commit: "5566778899aabbcc",
            commit_short: "5566778",
            logs: ["Resources deployed"],
            created_at: "2026-11-27T12:08:00Z",
            updated_at: "2026-11-27T12:09:00Z",
          },
        });
      }
      if (url === "https://deployment.modal.run/api/resources/deploy" && init?.method === "POST") {
        return Response.json(
          {
            deploy_id: "res-2",
            status: "queued",
            current_label: "Queued Resources Dashboard deployment",
            commit_short: "abc1234",
            created_at: "2026-11-27T12:12:00Z",
            updated_at: "2026-11-27T12:12:00Z",
          },
          { status: 202 },
        );
      }
      if (url === "https://deployment.modal.run/api/docs/deploy" && (!init?.method || init.method === "GET")) {
        return Response.json({
          deploy: {
            deploy_id: "docs-1",
            status: "ready",
            current_label: "Live at https://docs.apps.example.com",
            target_url: "https://docs.apps.example.com",
            project_name: "modal-sandboxes-docs",
            branch: "main",
            commit: "9988776655443322",
            commit_short: "9988776",
            logs: ["Published to Vercel"],
            created_at: "2026-11-27T12:10:00Z",
            updated_at: "2026-11-27T12:11:00Z",
          },
        });
      }
      if (url === "https://deployment.modal.run/api/docs/deploy" && init?.method === "POST") {
        return Response.json(
          {
            deploy_id: "docs-2",
            status: "building",
            current_label: "Building documentation (abc1234)",
            commit_short: "abc1234",
            created_at: "2026-11-27T12:15:00Z",
            updated_at: "2026-11-27T12:15:00Z",
          },
          { status: 202 },
        );
      }
      if (url === "https://deployment.modal.run/api/staging/deploy" && (!init?.method || init.method === "GET")) {
        return Response.json({
          deploy: {
            deploy_id: "stg-1",
            status: "ready",
            current_label: "Live at https://staging.apps.example.com",
            target_url: "https://staging.apps.example.com",
            commit: "7788990011223344",
            commit_short: "7788990",
            logs: ["Staging Factory live"],
            created_at: "2026-11-27T12:20:00Z",
            updated_at: "2026-11-27T12:21:00Z",
          },
        });
      }
      if (url === "https://deployment.modal.run/api/staging/deploy" && init?.method === "POST") {
        return Response.json(
          {
            deploy_id: "stg-2",
            status: "queued",
            current_label: "Queued Staging Factory deployment",
            commit: "abc1234abc1234abc1234abc1234abc1234abc1",
            commit_short: "abc1234",
            created_at: "2026-11-27T12:25:00Z",
            updated_at: "2026-11-27T12:25:00Z",
          },
          { status: 202 },
        );
      }
      if (url === "https://deployment.modal.run/api/status") {
        return Response.json({
          enabled: true,
          submissions: true,
          maintenance_owner: null,
          workers: {
            dashboard: { alive: true, pid: "pid-dash", last_seen: "2026-12-13T12:00:00Z", free_bytes: 40 * 1024 ** 3 },
            resources: { alive: false, pid: "pid-res", last_seen: "2026-12-13T11:00:00Z", free_bytes: 2 * 1024 ** 3 },
            docs: { alive: true, pid: "pid-docs", last_seen: "2026-12-13T12:00:00Z", free_bytes: 40 * 1024 ** 3 },
          },
          disk_free_bytes: 40 * 1024 ** 3,
          min_free_bytes: 8 * 1024 ** 3,
        });
      }
      if (url === "https://apps.example.com/api/health") {
        return Response.json({ status: "ok", dashboard_commit: "deadbee" });
      }
      if (url === "https://resources.apps.example.com/api/health") {
        return Response.json({
          postgres: { status: "healthy" },
          seaweedfs: { status: "healthy" },
          resources_commit: "5566778899aabbcc",
        });
      }
      if (url === "https://docs.apps.example.com/deploy-info.json") {
        return Response.json({
          commit: "99887766554433221100",
          commit_short: "9988776",
          deployed_at: "2026-11-27T12:11:00Z",
        });
      }
      if (url === "https://staging.apps.example.com/api/health") {
        return Response.json({ status: "ok", instance_role: "staging", dashboard_commit: "7788990011223344" });
      }
      return new Response("Not Found", { status: 404 });
    };

    const env: NodeJS.ProcessEnv = {
      NODE_ENV: "test",
      SANDBOX_CONTROL_PLANE_URL: "https://cp.modal.run",
      DEPLOYMENT_BACKEND_URL: "https://deployment.modal.run",
      APPS_BASE_DOMAIN: "apps.example.com",
      WEB_UI_USERNAME: "admin",
      WEB_UI_PASSWORD: "secret",
      NEXT_PUBLIC_DASHBOARD_COMMIT: "faceb00",
    };

    const status = await gatherDeployerStatus({ fetchImpl: mockFetch, env });
    expect(status.target_url).toBe("https://apps.example.com");
    expect(status.resources_target_url).toBe("https://resources.apps.example.com");
    expect(status.docs_target_url).toBe("https://docs.apps.example.com");
    expect(status.control_plane_version?.commit_short).toBe("1234567");
    expect(status.live_dashboard_commit).toBe("deadbee");
    expect(status.live_dashboard_reachable).toBe(true);
    expect(status.live_resources_commit).toBe("5566778899aabbcc");
    expect(status.live_resources_reachable).toBe(true);
    expect(status.live_docs_commit).toBe("99887766554433221100");
    expect(status.live_docs_reachable).toBe(true);
    expect(status.staging_target_url).toBe("https://staging.apps.example.com");
    expect(status.live_staging_commit).toBe("7788990011223344");
    expect(status.live_staging_reachable).toBe(true);
    expect(status.latest_deploy?.deploy_id).toBe("dash-1");
    expect(status.latest_staging_deploy?.deploy_id).toBe("stg-1");
    expect(status.latest_resources_deploy?.deploy_id).toBe("res-1");
    expect(status.latest_docs_deploy?.deploy_id).toBe("docs-1");
    expect(status.deployer_commit).toBe("faceb00");
    expect(status.workers?.dashboard.alive).toBe(true);
    expect(status.workers?.resources.alive).toBe(false);
    expect(status.disk_free_bytes).toBe(40 * 1024 ** 3);
    expect(status.min_free_bytes).toBe(8 * 1024 ** 3);

    const postDashRes = await proxyControlPlaneRequest("/api/dashboard/deploy", {
      method: "POST",
      body: JSON.stringify({ target: "apex" }),
      fetchImpl: mockFetch,
      env,
    });
    expect(postDashRes.status).toBe(202);
    const createdDash = DashboardDeployRecordSchema.parse(await postDashRes.json());
    expect(isActiveDashboardDeploy(createdDash)).toBe(true);
    const buildingDash = DashboardDeployRecordSchema.parse({
      deploy_id: "dash-build",
      status: "building",
      current_label: "Preparing GHCR images (abcdef1)",
      commit: "a".repeat(40),
      commit_short: "aaaaaaa",
      created_at: "2026-11-27T12:05:00Z",
      updated_at: "2026-11-27T12:05:30Z",
    });
    expect(isActiveDashboardDeploy(buildingDash)).toBe(true);

    const postResourcesRes = await proxyControlPlaneRequest("/api/resources/deploy", {
      method: "POST",
      fetchImpl: mockFetch,
      env,
    });
    expect(postResourcesRes.status).toBe(202);
    const createdResources = ResourcesDeployRecordSchema.parse(await postResourcesRes.json());
    expect(isActiveResourcesDeploy(createdResources)).toBe(true);

    const postDocsRes = await proxyControlPlaneRequest("/api/docs/deploy", {
      method: "POST",
      fetchImpl: mockFetch,
      env,
    });
    expect(postDocsRes.status).toBe(202);
    const createdDocs = DocsDeployRecordSchema.parse(await postDocsRes.json());
    expect(isActiveDocsDeploy(createdDocs)).toBe(true);

    const postStagingRes = await proxyControlPlaneRequest("/api/staging/deploy", {
      method: "POST",
      fetchImpl: mockFetch,
      env,
    });
    expect(postStagingRes.status).toBe(202);
    const createdStaging = StagingDeployRecordSchema.parse(await postStagingRes.json());
    expect(isActiveStagingDeploy(createdStaging)).toBe(true);

    const unreachableStaging = await fetchLiveStagingHealth("https://staging.apps.example.com", async () => {
      throw new Error("timeout");
    });
    expect(unreachableStaging).toEqual({ commit: null, reachable: false });

    const unreachableDash = await fetchLiveDashboardHealth("https://apps.example.com", async () => {
      throw new Error("timeout");
    });
    expect(unreachableDash).toEqual({ commit: null, reachable: false });

    const unreachableResources = await fetchLiveResourcesHealth("https://resources.apps.example.com", async () => {
      throw new Error("timeout");
    });
    expect(unreachableResources).toEqual({ commit: null, reachable: false });

    const unreachableDocs = await fetchLiveDocsInfo("https://docs.apps.example.com", async () => {
      return new Response("Not Found", { status: 404 });
    });
    expect(unreachableDocs).toEqual({ commit: null, reachable: false });
  });
});

describe("independent deployment status and recovery", () => {
  const env: NodeJS.ProcessEnv = {
    NODE_ENV: "test", SANDBOX_CONTROL_PLANE_URL: "https://backend.modal.run",
    DEPLOYMENT_BACKEND_URL: "https://deployment.modal.run", APPS_BASE_DOMAIN: "apps.example.com",
    WEB_UI_USERNAME: "operator", WEB_UI_PASSWORD: "password",
  };

  it("continues reporting jobs while Factory Backend is unavailable", async () => {
    const fetchImpl: typeof fetch = async (input) => {
      const url = String(input);
      if (url.startsWith("https://backend.modal.run")) return new Response(null, { status: 503 });
      if (url === "https://deployment.modal.run/api/dashboard/deploy") {
        return Response.json({ deploy: { deploy_id: "dash-1", status: "backend", current_label: "Replacing backend",
          commit: "a".repeat(40), logs: ["Old backend drained"], created_at: "now", updated_at: "now" } });
      }
      if (url === "https://deployment.modal.run/api/resources/deploy") return Response.json({ deploy: null });
      if (url === "https://deployment.modal.run/api/docs/deploy") return Response.json({ deploy: null });
      if (url === "https://deployment.modal.run/api/status") return new Response(null, { status: 404 });
      return Response.json({ status: "ok", dashboard_commit: "old" });
    };
    const status = await gatherDeployerStatus({ env, fetchImpl });
    expect(status.deployment_backend_configured).toBe(true);
    expect(status.deployment_backend_error).toBeNull();
    expect(status.control_plane_error).toMatch(/maintenance/);
    expect(status.latest_deploy?.logs).toEqual(["Old backend drained"]);
    expect(status.latest_deploy?.commit).toBe("a".repeat(40));
    expect(isActiveDashboardDeploy(status.latest_deploy)).toBe(true);
  });

  it("blocks and explains a stale worker or a host below the disk minimum", async () => {
    const fetchImpl: typeof fetch = async (input) => {
      const url = String(input);
      if (url === "https://deployment.modal.run/api/dashboard/deploy") return Response.json({ deploy: null });
      if (url === "https://deployment.modal.run/api/resources/deploy") return Response.json({ deploy: null });
      if (url === "https://deployment.modal.run/api/docs/deploy") return Response.json({ deploy: null });
      if (url === "https://deployment.modal.run/api/staging/deploy") return Response.json({ deploy: null });
      if (url === "https://deployment.modal.run/api/status") {
        return Response.json({
          enabled: true,
          submissions: true,
          workers: {
            dashboard: { alive: false, last_seen: "2026-12-13T09:23:42Z", free_bytes: null },
            resources: { alive: true, last_seen: "2026-12-13T12:00:00Z", free_bytes: 2 * 1024 ** 3 },
            docs: { alive: true, last_seen: "2026-12-13T12:00:00Z", free_bytes: null },
            staging: { alive: false, last_seen: "2026-12-13T09:00:00Z", free_bytes: null },
          },
          disk_free_bytes: 2 * 1024 ** 3,
          min_free_bytes: 8 * 1024 ** 3,
        });
      }
      if (url.startsWith("https://backend.modal.run")) return new Response(null, { status: 503 });
      return new Response(null, { status: 404 });
    };

    const status = await gatherDeployerStatus({ env, fetchImpl });

    expect(getHostHealthWarnings(status, "dashboard")).toEqual([
      expect.stringContaining("Core Factory Stack worker is not running"),
      expect.stringContaining("2.0 GiB free"),
    ]);
    expect(getHostHealthWarnings(status, "resources")).toEqual([
      expect.stringContaining("2.0 GiB free"),
    ]);
    expect(getHostHealthWarnings(status, "docs")).toEqual([]);
    expect(getHostHealthWarnings(status, "staging")).toEqual([
      expect.stringContaining("Staging Factory worker is not running"),
      expect.stringContaining("2.0 GiB free"),
    ]);

    const blockers = getDeploymentBlockers("dashboard", status, {
      dashboard: null, resources: null, docs: null, staging: null,
    });
    expect(blockers).toContainEqual(expect.stringContaining("Core Factory Stack worker is not running"));
    expect(blockers).toContainEqual(expect.stringContaining("2.0 GiB free"));

    const docsBlockers = getDeploymentBlockers("docs", status, {
      dashboard: null, resources: null, docs: null, staging: null,
    });
    expect(docsBlockers).toEqual([]);
  });

  it("requires an independent origin instead of deploying through Factory Backend", async () => {
    const missing = { ...env, DEPLOYMENT_BACKEND_URL: undefined };
    const fetchImpl = async () => { throw new Error("Must not call Factory Backend"); };
    const response = await proxyControlPlaneRequest("/api/dashboard/deploy", { env: missing, fetchImpl });
    expect(response.status).toBe(500);
    expect(await response.json()).toMatchObject({ detail: expect.stringContaining("DEPLOYMENT_BACKEND_URL") });
  });

  it("uses the shared host API origin with the deployment path prefix", async () => {
    let target = "";
    await proxyControlPlaneRequest("/api/status", {
      env: { ...env, DEPLOYMENT_BACKEND_URL: "https://api.apps.example.com",
        FACTORY_HOST_API_ORIGIN: "https://api.apps.example.com",
        DEPLOYMENT_BACKEND_PATH_PREFIX: "/deployment-api" },
      fetchImpl: async (input) => {
        target = String(input);
        return Response.json({ ok: true });
      },
    });
    expect(target).toBe("https://api.apps.example.com/deployment-api/api/status");
  });

  it("treats a partial deployment as terminal and retains its pinned revision", () => {
    const partial = DashboardDeployRecordSchema.parse({ deploy_id: "dash-1", status: "partial",
      current_label: "Dashboard failed", commit: "a".repeat(40), backend_verified: true,
      created_at: "now", updated_at: "now" });
    expect(isActiveDashboardDeploy(partial)).toBe(false);
    expect(partial.backend_verified).toBe(true);
    expect(partial.commit).toBe("a".repeat(40));
  });

  it("treats waiting as a durable checkpoint, not an active provider poll or blocker", () => {
    const checkpoint = {
      wait_kind: "deployment", kind: "dashboard", stack: "core-factory", commit: "a".repeat(40),
      plan: {}, deployment_ids: { dashboard: "dpl-1" }, deployment_states: { dashboard: "BUILDING" },
      provider_state: "BUILDING", started_at: "now", updated_at: "now",
    };
    const waiting = DashboardDeployRecordSchema.parse({
      deploy_id: "dash-1", status: "waiting", current_label: "Waiting", commit: "a".repeat(40),
      waiting_checkpoint: checkpoint, backend_verified: true, created_at: "now", updated_at: "now",
    });
    expect(isActiveDashboardDeploy(waiting)).toBe(false);
    expect(waitingRefreshAction(waiting)).toBe("deployment");
    expect(waitingRefreshLabel("deployment")).toBe("Refresh deployment status");
    expect(waitingRefreshLabel("build")).toBe("Refresh build status");
    expect(waiting.waiting_checkpoint?.deployment_ids.dashboard).toBe("dpl-1");
    const status = {
      apps_base_domain: "apps.example.com", target_url: null, resources_target_url: null,
      docs_target_url: null, deployer_commit: null, deployment_backend_configured: true,
      deployment_backend_error: null, control_plane_configured: true, control_plane_error: null,
      control_plane_version: null, live_dashboard_commit: null, live_dashboard_reachable: false,
      live_resources_commit: null, live_resources_reachable: false, live_docs_commit: null,
      live_docs_reachable: false, staging_target_url: null, live_staging_commit: null,
      live_staging_reachable: false, latest_deploy: waiting, latest_resources_deploy: null,
      latest_docs_deploy: null, latest_staging_deploy: null, workers: null, disk_free_bytes: null,
      min_free_bytes: 8 * 1024 ** 3,
    };
    // Waiting never blocks unrelated kinds in the VPS slot.
    expect(getDeploymentBlockers("resources", status, {
      dashboard: waiting, resources: null, docs: null, staging: null,
    })).toEqual([]);
    expect(getDeploymentBlockers("staging", status, {
      dashboard: waiting, resources: null, docs: null, staging: null,
    })).toEqual([]);
    // Waiting is not an active poll, and WebMCP reports no active poll delay for it.
    const view = buildStatusView(status);
    expect(view.poll_after_ms).toBeNull();
    expect(view.targets.dashboard.latest?.waiting_checkpoint?.deployment_ids.dashboard).toBe("dpl-1");
  });

  it("proxies explicit kind-scoped Refresh once to the Deployment Backend", async () => {
    const calls: Array<{ url: string; method?: string; body?: string }> = [];
    const env: NodeJS.ProcessEnv = {
      NODE_ENV: "test",
      DEPLOYMENT_BACKEND_URL: "https://deployment.modal.run",
      WEB_UI_USERNAME: "operator",
      WEB_UI_PASSWORD: "password",
    };
    const res = await proxyDeployRefresh(
      "/api/docs/deploy",
      "docs-1",
      new Request("http://localhost/api/docs/deploy/docs-1/refresh", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ action: "deployment" }),
      }),
      {
        env,
        fetchImpl: (async (input, init) => {
          calls.push({ url: String(input), method: init?.method, body: init?.body as string | undefined });
          return Response.json({ deploy_id: "docs-1", status: "queued" }, { status: 202 });
        }) as typeof fetch,
      },
    );
    expect(res.status).toBe(202);
    expect(calls).toEqual([{
      url: "https://deployment.modal.run/api/docs/deploy/docs-1/refresh",
      method: "POST",
      body: JSON.stringify({ action: "deployment" }),
    }]);
    const invalid = await proxyDeployRefresh(
      "/api/docs/deploy",
      "docs-1",
      new Request("http://localhost/api/docs/deploy/docs-1/refresh", {
        method: "POST", body: JSON.stringify({ action: "other" }),
      }),
      { env },
    );
    expect(invalid.status).toBe(422);
  });
});

describe("staging submission route", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
    vi.unstubAllEnvs();
  });

  it("submits a Staging deploy with no client body", async () => {
    const seen: { url: string; method?: string; body?: string }[] = [];
    vi.stubGlobal("fetch", async (input: RequestInfo | URL, init?: RequestInit) => {
      seen.push({ url: String(input), method: init?.method, body: init?.body as string | undefined });
      return Response.json(
        { deploy_id: "stg-9", status: "queued", current_label: "Queued", created_at: "now", updated_at: "now" },
        { status: 202 },
      );
    });
    vi.stubEnv("DEPLOYMENT_BACKEND_URL", "https://deployment.modal.run");
    vi.stubEnv("WEB_UI_USERNAME", "operator");
    vi.stubEnv("WEB_UI_PASSWORD", "password");

    const response = await submitStaging(
      new Request("http://localhost/api/staging/deploy", { method: "POST" }),
    );

    expect(response.status).toBe(202);
    expect(seen).toEqual([
      { url: "https://deployment.modal.run/api/staging/deploy", method: "POST", body: undefined },
    ]);
  });

  it("forwards only the explicit supersede option and never with_testing_worker", async () => {
    const seen: { url: string; method?: string; body?: string }[] = [];
    vi.stubGlobal("fetch", async (input: RequestInfo | URL, init?: RequestInit) => {
      seen.push({ url: String(input), method: init?.method, body: init?.body as string | undefined });
      return Response.json(
        { deploy_id: "stg-10", status: "queued", current_label: "Queued", created_at: "now", updated_at: "now" },
        { status: 202 },
      );
    });
    vi.stubEnv("DEPLOYMENT_BACKEND_URL", "https://deployment.modal.run");
    vi.stubEnv("WEB_UI_USERNAME", "operator");
    vi.stubEnv("WEB_UI_PASSWORD", "password");

    const response = await submitStaging(
      new Request("http://localhost/api/staging/deploy", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ supersede: true, with_testing_worker: true, commit: "f".repeat(40) }),
      }),
    );

    expect(response.status).toBe(202);
    expect(seen).toEqual([
      { url: "https://deployment.modal.run/api/staging/deploy", method: "POST", body: JSON.stringify({ supersede: true }) },
    ]);
  });
});
