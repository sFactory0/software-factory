import { loadWorkspaceEnv } from "./env";
import {
  DashboardDeployStatusResponseSchema,
  DeploymentBackendStatusSchema,
  DocsDeployStatusResponseSchema,
  ResourcesDeployStatusResponseSchema,
  StagingDeployStatusResponseSchema,
  VersionInfoSchema,
  type DashboardDeployRecord,
  type DeploymentBackendStatus,
  type DeployerStatusPayload,
  type DocsDeployRecord,
  type ResourcesDeployRecord,
  type StagingDeployRecord,
  type VersionInfo,
} from "./deploy-types";

export class ControlPlaneConfigError extends Error {
  status: number;

  constructor(message: string, status = 500) {
    super(message);
    this.name = "ControlPlaneConfigError";
    this.status = status;
  }
}

export function normalizeBaseDomain(rawDomain: string | undefined): string | null {
  if (!rawDomain || !rawDomain.trim()) return null;
  let cleaned = rawDomain.trim();
  if (cleaned.includes("://")) {
    try {
      cleaned = new URL(cleaned).hostname;
    } catch {
      return null;
    }
  }
  cleaned = cleaned
    .split("/")[0]
    .split(":")[0]
    .trim()
    .toLowerCase()
    .replace(/^\*\./, "")
    .replace(/\.+$/, "");
  return cleaned || null;
}

export function isSubdomainOf(hostname: string, baseDomain: string): boolean {
  const cleanHost = hostname.trim().toLowerCase().replace(/\.+$/, "");
  const cleanBase = baseDomain.trim().toLowerCase().replace(/\.+$/, "");
  return cleanHost === cleanBase || cleanHost.endsWith(`.${cleanBase}`);
}

/** The exact host API origin a Vercel-hosted Deployment Dashboard is allowed to call. */
export function resolveConfiguredHostApiOrigin(
  env: NodeJS.ProcessEnv = process.env,
): string | null {
  const raw = (env.FACTORY_HOST_API_ORIGIN || env.HOST_API_ORIGIN || "").trim();
  if (!raw) return null;
  const candidate = raw.includes("://") ? raw : `https://${raw}`;
  try {
    const parsed = new URL(candidate);
    if (parsed.protocol !== "http:" && parsed.protocol !== "https:") return null;
    if ((parsed.pathname && parsed.pathname !== "/") || parsed.search || parsed.hash) return null;
    return `${parsed.protocol}//${parsed.host}`;
  } catch {
    return null;
  }
}

/** Optional path prefix on the shared host API origin (for example `/deployment-api`). */
export function resolveDeploymentBackendBasePath(
  env: NodeJS.ProcessEnv = process.env,
): string {
  const raw = (env.DEPLOYMENT_BACKEND_PATH_PREFIX || "").trim();
  if (!raw || raw === "/") return "";
  if (!raw.startsWith("/") || raw.endsWith("/") || raw.includes("?") || raw.includes("#")) {
    throw new ControlPlaneConfigError("DEPLOYMENT_BACKEND_PATH_PREFIX must be one path without a trailing slash.");
  }
  return raw;
}

export function resolveControlPlaneOrigin(env: NodeJS.ProcessEnv = process.env): string {
  const raw = env.SANDBOX_CONTROL_PLANE_URL?.trim() || env.SANDBOX_DASHBOARD_UPSTREAM?.trim();
  if (!raw) {
    throw new ControlPlaneConfigError(
      "SANDBOX_CONTROL_PLANE_URL is not configured for Deployment Dashboard.",
    );
  }

  const candidate = raw.includes("://") ? raw : `https://${raw}`;
  let parsed: URL;
  try {
    parsed = new URL(candidate);
  } catch {
    throw new ControlPlaneConfigError(`Invalid SANDBOX_CONTROL_PLANE_URL: '${raw}'.`);
  }

  if (parsed.protocol !== "http:" && parsed.protocol !== "https:") {
    throw new ControlPlaneConfigError(
      `Invalid SANDBOX_CONTROL_PLANE_URL scheme '${parsed.protocol}'; expected http or https.`,
    );
  }
  if ((parsed.pathname && parsed.pathname !== "/") || parsed.search || parsed.hash) {
    throw new ControlPlaneConfigError(
      `SANDBOX_CONTROL_PLANE_URL '${raw}' must be an origin without path, query, or hash.`,
    );
  }

  const baseDomain = normalizeBaseDomain(env.APPS_BASE_DOMAIN);
  const configuredOrigin = `${parsed.protocol}//${parsed.host}`;
  const hostApiOrigin = resolveConfiguredHostApiOrigin(env);
  if (baseDomain && isSubdomainOf(parsed.hostname, baseDomain) && configuredOrigin !== hostApiOrigin) {
    throw new ControlPlaneConfigError(
      `SANDBOX_CONTROL_PLANE_URL '${raw}' cannot target '${baseDomain}' or its subdomains (proxy loop guard).`,
    );
  }

  return configuredOrigin;
}

export function resolveDeploymentBackendOrigin(env: NodeJS.ProcessEnv = process.env): string {
  try {
    return resolveControlPlaneOrigin({ ...env,
      SANDBOX_CONTROL_PLANE_URL: env.DEPLOYMENT_BACKEND_URL,
      SANDBOX_DASHBOARD_UPSTREAM: undefined,
    });
  } catch (error) {
    throw new ControlPlaneConfigError(String(error instanceof Error ? error.message : error)
      .replaceAll("SANDBOX_CONTROL_PLANE_URL", "DEPLOYMENT_BACKEND_URL"));
  }
}

export function resolveControlPlaneAuthHeader(env: NodeJS.ProcessEnv = process.env): string {
  const user = env.WEB_UI_USERNAME?.trim();
  const pass = env.WEB_UI_PASSWORD?.trim();
  if (!user || !pass) {
    throw new ControlPlaneConfigError(
      "WEB_UI_USERNAME and WEB_UI_PASSWORD must be configured for Deployment Dashboard.",
    );
  }
  const encoded = Buffer.from(`${user}:${pass}`, "utf-8").toString("base64");
  return `Basic ${encoded}`;
}

export async function proxyControlPlaneRequest(
  path: string,
  options: {
    method?: "GET" | "POST";
    body?: string;
    fetchImpl?: typeof fetch;
    env?: NodeJS.ProcessEnv;
    signal?: AbortSignal;
    ifNoneMatch?: string | null;
  } = {},
): Promise<Response> {
  loadWorkspaceEnv();
  const env = options.env ?? process.env;
  const fetchImpl = options.fetchImpl ?? fetch;

  let targetUrl: string;
  let authHeader: string;
  try {
    const origin = resolveDeploymentBackendOrigin(env);
    const basePath = resolveDeploymentBackendBasePath(env);
    authHeader = resolveControlPlaneAuthHeader(env);
    targetUrl = `${origin}${basePath}${path}`;
  } catch (err) {
    const status = err instanceof ControlPlaneConfigError ? err.status : 500;
    const message = err instanceof Error ? err.message : "Invalid Control Plane configuration.";
    return Response.json({ detail: message }, { status });
  }

  const headers = new Headers();
  headers.set("Authorization", authHeader);
  headers.set("Accept", "application/json");
  if (options.body !== undefined) {
    headers.set("Content-Type", "application/json");
  }
  if (options.ifNoneMatch) {
    headers.set("If-None-Match", options.ifNoneMatch);
  }

  let upstream: Response;
  try {
    upstream = await fetchImpl(targetUrl, {
      method: options.method ?? "GET",
      headers,
      body: options.body,
      cache: "no-store",
      signal: options.signal,
    });
  } catch (err) {
    const detail = err instanceof Error ? err.message : String(err);
    return Response.json(
      { detail: `Failed connecting to Deployment Backend: ${detail}` },
      { status: 502 },
    );
  }

  // An unchanged conditional poll comes back as 304 with no body; keep its validator for the next poll.
  const etag = upstream.headers.get("etag");
  const validators: Record<string, string> = etag ? { ETag: etag } : {};
  if (upstream.status === 304) {
    return new Response(null, {
      status: 304,
      headers: { "Cache-Control": "no-store", ...validators },
    });
  }
  const upstreamType = upstream.headers.get("content-type") || "application/json; charset=utf-8";
  return new Response(upstream.body, {
    status: upstream.status,
    headers: {
      "Content-Type": upstreamType,
      "Cache-Control": "no-store",
      ...validators,
    },
  });
}

/** Status poll for one deploy job. A client that sends its last ETag gets 304 while the record is unchanged. */
export async function proxyDeployStatusById(
  upstreamPrefix: string,
  deployId: string,
  request: Request,
): Promise<Response> {
  if (!deployId || !/^[A-Za-z0-9_-]+$/.test(deployId)) {
    return Response.json({ detail: "Invalid deploy ID." }, { status: 400 });
  }
  return proxyControlPlaneRequest(`${upstreamPrefix}/${encodeURIComponent(deployId)}`, {
    method: "GET",
    signal: request.signal,
    ifNoneMatch: request.headers.get("if-none-match"),
  });
}

/** Reads only the explicit supersede flag from an optional deploy body. */
export async function readSupersedeFlag(request: Request): Promise<boolean> {
  try {
    const body = (await request.json()) as { supersede?: unknown } | null;
    return body?.supersede === true;
  } catch {
    return false;
  }
}

/** One explicit kind-scoped Refresh build/deployment status continuation. */
export async function proxyDeployRefresh(
  upstreamPrefix: string,
  deployId: string,
  request: Request,
  options: { fetchImpl?: typeof fetch; env?: NodeJS.ProcessEnv } = {},
): Promise<Response> {
  if (!deployId || !/^[A-Za-z0-9_-]+$/.test(deployId)) {
    return Response.json({ detail: "Invalid deploy ID." }, { status: 400 });
  }
  let action: unknown;
  try {
    action = ((await request.json()) as { action?: unknown })?.action;
  } catch {
    return Response.json({ detail: "A Refresh action is required." }, { status: 400 });
  }
  if (action !== "build" && action !== "deployment") {
    return Response.json({ detail: "Refresh action must be build or deployment." }, { status: 422 });
  }
  return proxyControlPlaneRequest(`${upstreamPrefix}/${encodeURIComponent(deployId)}/refresh`, {
    method: "POST",
    body: JSON.stringify({ action }),
    signal: request.signal,
    fetchImpl: options.fetchImpl,
    env: options.env,
  });
}

async function fetchLiveCommitProbe(
  probeUrl: string | null,
  extractCommit: (payload: Record<string, unknown>) => string | null,
  fetchImpl: typeof fetch = fetch,
): Promise<{ commit: string | null; reachable: boolean }> {
  if (!probeUrl) return { commit: null, reachable: false };
  try {
    const res = await fetchImpl(probeUrl, {
      cache: "no-store",
      signal: AbortSignal.timeout(3000),
    });
    if (!res.ok) return { commit: null, reachable: false };
    const data = (await res.json()) as Record<string, unknown>;
    return { commit: extractCommit(data), reachable: true };
  } catch {
    return { commit: null, reachable: false };
  }
}

export async function fetchLiveDashboardHealth(
  targetUrl: string | null,
  fetchImpl: typeof fetch = fetch,
): Promise<{ commit: string | null; reachable: boolean }> {
  return fetchLiveCommitProbe(
    targetUrl ? `${targetUrl}/api/health` : null,
    (data) =>
      typeof data.dashboard_commit === "string" && data.dashboard_commit.trim()
        ? data.dashboard_commit.trim()
        : null,
    fetchImpl,
  );
}

export async function fetchLiveResourcesHealth(
  resourcesTargetUrl: string | null,
  fetchImpl: typeof fetch = fetch,
): Promise<{ commit: string | null; reachable: boolean }> {
  return fetchLiveCommitProbe(
    resourcesTargetUrl ? `${resourcesTargetUrl}/api/health` : null,
    (data) =>
      typeof data.resources_commit === "string" && data.resources_commit.trim()
        ? data.resources_commit.trim()
        : null,
    fetchImpl,
  );
}

/**
 * The Preview Factory reports the same `dashboard_commit` on /api/health as the Production Factory, so its
 * probe is the Factory Dashboard probe pointed at the Preview Factory origin.
 */
export function fetchLiveStagingHealth(
  stagingTargetUrl: string | null,
  fetchImpl: typeof fetch = fetch,
): Promise<{ commit: string | null; reachable: boolean }> {
  return fetchLiveDashboardHealth(stagingTargetUrl, fetchImpl);
}

export async function fetchLiveDocsInfo(
  docsTargetUrl: string | null,
  fetchImpl: typeof fetch = fetch,
): Promise<{ commit: string | null; reachable: boolean }> {
  return fetchLiveCommitProbe(
    docsTargetUrl ? `${docsTargetUrl}/deploy-info.json` : null,
    (data) => {
      if (typeof data.commit === "string" && data.commit.trim()) {
        return data.commit.trim();
      }
      if (typeof data.commit_short === "string" && data.commit_short.trim()) {
        return data.commit_short.trim();
      }
      return null;
    },
    fetchImpl,
  );
}

/**
 * The only path that makes Deployment Backend contact GitHub. The browser asks for a
 * refresh; the live deploy commits are read here, not trusted from the client.
 */
export async function refreshCommitComparison(
  options: { fetchImpl?: typeof fetch; env?: NodeJS.ProcessEnv; signal?: AbortSignal } = {},
): Promise<Response> {
  loadWorkspaceEnv();
  const env = options.env ?? process.env;
  const fetchImpl = options.fetchImpl ?? fetch;
  const baseDomain = normalizeBaseDomain(env.APPS_BASE_DOMAIN);
  const [dashboard, resources, docs, staging] = await Promise.all([
    fetchLiveDashboardHealth(baseDomain ? `https://${baseDomain}` : null, fetchImpl),
    fetchLiveResourcesHealth(baseDomain ? `https://resources.${baseDomain}` : null, fetchImpl),
    fetchLiveDocsInfo(baseDomain ? `https://docs.${baseDomain}` : null, fetchImpl),
    fetchLiveStagingHealth(baseDomain ? `https://staging.${baseDomain}` : null, fetchImpl),
  ]);
  return proxyControlPlaneRequest("/api/commits/refresh", {
    method: "POST",
    body: JSON.stringify({
      live_commit: dashboard.commit,
      live_commits: {
        dashboard: dashboard.commit,
        resources: resources.commit,
        docs: docs.commit,
        staging: staging.commit,
      },
    }),
    fetchImpl: options.fetchImpl,
    env,
    signal: options.signal,
  });
}

export async function gatherDeployerStatus(
  options: { fetchImpl?: typeof fetch; env?: NodeJS.ProcessEnv } = {},
): Promise<DeployerStatusPayload> {
  loadWorkspaceEnv();
  const env = options.env ?? process.env;
  const fetchImpl = options.fetchImpl ?? fetch;

  const baseDomain = normalizeBaseDomain(env.APPS_BASE_DOMAIN);
  const targetUrl = baseDomain ? `https://${baseDomain}` : null;
  const resourcesTargetUrl = baseDomain ? `https://resources.${baseDomain}` : null;
  const docsTargetUrl = baseDomain ? `https://docs.${baseDomain}` : null;
  const stagingTargetUrl = baseDomain ? `https://staging.${baseDomain}` : null;
  const deployerCommit =
    env.FACTORY_RELEASE_COMMIT?.trim() || env.NEXT_PUBLIC_DASHBOARD_COMMIT?.trim() || null;

  let backendOrigin: string | null = null;
  let deployOrigin: string | null = null;
  let deployBasePath = "";
  let authHeader: string | null = null;
  let backendError: string | null = null;
  let deploymentError: string | null = null;
  try { backendOrigin = resolveControlPlaneOrigin(env); }
  catch (error) { backendError = String(error instanceof Error ? error.message : error); }
  try {
    deployOrigin = resolveDeploymentBackendOrigin(env);
    deployBasePath = resolveDeploymentBackendBasePath(env);
    authHeader = resolveControlPlaneAuthHeader(env);
  } catch (error) { deploymentError = String(error instanceof Error ? error.message : error); }

  const headers = { Authorization: authHeader ?? "", Accept: "application/json" };
  async function probe(origin: string | null, path: string): Promise<Response | null> {
    if (!origin || !authHeader) return null;
    return fetchImpl(`${origin}${path}`, { headers, cache: "no-store", signal: AbortSignal.timeout(5000) });
  }
  const [versionResult, deploymentResult, resourcesResult, docsResult, stagingResult, backendStatusResult, liveHealth, liveResources, liveDocs, liveStaging] = await Promise.all([
    probe(backendOrigin, "/api/version").catch(() => null),
    probe(deployOrigin, `${deployBasePath}/api/dashboard/deploy`).catch(() => null),
    probe(deployOrigin, `${deployBasePath}/api/resources/deploy`).catch(() => null),
    probe(deployOrigin, `${deployBasePath}/api/docs/deploy`).catch(() => null),
    probe(deployOrigin, `${deployBasePath}/api/staging/deploy`).catch(() => null),
    probe(deployOrigin, `${deployBasePath}/api/status`).catch(() => null),
    fetchLiveDashboardHealth(targetUrl, fetchImpl),
    fetchLiveResourcesHealth(resourcesTargetUrl, fetchImpl),
    fetchLiveDocsInfo(docsTargetUrl, fetchImpl),
    fetchLiveStagingHealth(stagingTargetUrl, fetchImpl),
  ]);
  let controlPlaneVersion: VersionInfo | null = null;
  let latestDeploy: DashboardDeployRecord | null = null;
  let latestResourcesDeploy: ResourcesDeployRecord | null = null;
  let latestDocsDeploy: DocsDeployRecord | null = null;
  let latestStagingDeploy: StagingDeployRecord | null = null;
  let backendStatus: DeploymentBackendStatus | null = null;
  if (versionResult?.ok) {
    controlPlaneVersion = VersionInfoSchema.safeParse(await versionResult.json().catch(() => null)).data ?? null;
  } else if (backendOrigin) { backendError ??= "Factory Backend is unavailable or in maintenance."; }
  if (deploymentResult?.ok) {
    latestDeploy = DashboardDeployStatusResponseSchema.safeParse(await deploymentResult.json().catch(() => null)).data?.deploy ?? null;
  } else if (deployOrigin) { deploymentError ??= "Deployment Backend is unavailable."; }
  if (resourcesResult?.ok) {
    latestResourcesDeploy = ResourcesDeployStatusResponseSchema.safeParse(await resourcesResult.json().catch(() => null)).data?.deploy ?? null;
  } else if (deployOrigin) { deploymentError ??= "Deployment Backend resources status is unavailable."; }
  if (docsResult?.ok) {
    latestDocsDeploy = DocsDeployStatusResponseSchema.safeParse(await docsResult.json().catch(() => null)).data?.deploy ?? null;
  } else if (deployOrigin) { deploymentError ??= "Deployment Backend documentation status is unavailable."; }
  // A 404 means a Deployment Backend that predates the Preview Factory kind; nothing is deployable there.
  if (stagingResult?.ok) {
    latestStagingDeploy = StagingDeployStatusResponseSchema.safeParse(await stagingResult.json().catch(() => null)).data?.deploy ?? null;
  }
  // A 404 means an older Deployment Backend: worker health is simply unknown, not an error.
  if (backendStatusResult?.ok) {
    backendStatus = DeploymentBackendStatusSchema.safeParse(await backendStatusResult.json().catch(() => null)).data ?? null;
  }
  return {
    apps_base_domain: baseDomain, target_url: targetUrl, resources_target_url: resourcesTargetUrl, docs_target_url: docsTargetUrl,
    staging_target_url: stagingTargetUrl,
    deployer_commit: deployerCommit,
    control_plane_configured: Boolean(backendOrigin && authHeader), control_plane_error: backendError,
    control_plane_version: controlPlaneVersion,
    deployment_backend_configured: Boolean(deployOrigin && authHeader), deployment_backend_error: deploymentError,
    live_dashboard_commit: liveHealth.commit, live_dashboard_reachable: liveHealth.reachable,
    live_resources_commit: liveResources.commit, live_resources_reachable: liveResources.reachable,
    live_docs_commit: liveDocs.commit, live_docs_reachable: liveDocs.reachable,
    live_staging_commit: liveStaging.commit, live_staging_reachable: liveStaging.reachable,
    latest_deploy: latestDeploy, latest_resources_deploy: latestResourcesDeploy, latest_docs_deploy: latestDocsDeploy,
    latest_staging_deploy: latestStagingDeploy,
    workers: backendStatus?.workers ?? null,
    disk_free_bytes: backendStatus?.disk_free_bytes ?? null,
    min_free_bytes: backendStatus?.min_free_bytes ?? 8 * 1024 ** 3,
  };
}
