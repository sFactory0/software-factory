import {
  DeploymentStackRunSchema,
  DeploymentStackStatusSchema,
  type DeploymentStackRun,
  type DeploymentStackStatus,
} from "@dashboard/types";
import { extractApiError } from "@/lib/format";

export const DEPLOYMENT_STACK_PATH = "/api/deployment-stack";
export const DEPLOYMENT_STACK_POLL_INTERVAL_MS = 2500;

async function request<T>(
  path: string,
  schema: { parse(value: unknown): T },
  init: RequestInit = {},
): Promise<T> {
  const response = await fetch(path, { cache: "no-store", ...init });
  if (!response.ok) throw new Error((await extractApiError(response)).message);
  return schema.parse(await response.json());
}

/** Read the Core Deployment Stack state and the latest/active deployment run. */
export function loadDeploymentStack(signal?: AbortSignal): Promise<DeploymentStackStatus> {
  return request(DEPLOYMENT_STACK_PATH, DeploymentStackStatusSchema, { signal });
}

/** Deploy the latest pinned `main` commit of the Core Deployment Stack. */
export function deployCoreDeploymentStack(): Promise<DeploymentStackRun> {
  return request(`${DEPLOYMENT_STACK_PATH}/deploy`, DeploymentStackRunSchema, { method: "POST" });
}

/** Retry only the Vercel Deployment Dashboard release of a partial run. */
export function retryDeploymentStackRun(runId: string): Promise<DeploymentStackRun> {
  return request(
    `${DEPLOYMENT_STACK_PATH}/${encodeURIComponent(runId)}/retry`,
    DeploymentStackRunSchema,
    { method: "POST" },
  );
}

/** Fold a run returned by a deploy or retry action into the current status snapshot. */
export function applyDeploymentStackRun(
  status: DeploymentStackStatus | null,
  run: DeploymentStackRun,
): DeploymentStackStatus | null {
  if (!status) return status;
  return {
    ...status,
    active_run: run.status === "running" ? run : null,
    latest_run: run,
  };
}
