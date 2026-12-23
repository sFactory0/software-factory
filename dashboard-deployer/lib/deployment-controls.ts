import { z } from "zod";
import {
  isActiveDashboardDeploy,
  isActiveDocsDeploy,
  isActiveResourcesDeploy,
  isActiveStagingDeploy,
  type DashboardDeployRecord,
  type DeployerStatusPayload,
  type DocsDeployRecord,
  type ResourcesDeployRecord,
  type StagingDeployRecord,
} from "./deploy-types";
import type { DeploymentTargetSchema } from "./webmcp/schema";

export type DeploymentTarget = z.infer<typeof DeploymentTargetSchema>;

export interface LatestDeployments {
  dashboard: DashboardDeployRecord | null;
  resources: ResourcesDeployRecord | null;
  docs: DocsDeployRecord | null;
  staging: StagingDeployRecord | null;
}

const WORKER_LABELS: Record<DeploymentTarget, string> = {
  dashboard: "Core Factory Stack",
  resources: "Resources Dashboard",
  docs: "Factory Docs",
  staging: "Preview Factory",
};

/** Targets that share the VPS host slot (ADR 0151, ADR 0184, ADR 0212): one runs at a time. */
const VPS_SLOT: readonly DeploymentTarget[] = ["dashboard", "resources", "staging"];

/**
 * Conditions that would make a submitted job sit in the queue or fail before it starts.
 * The backend reports them separately from a job, so an operator sees them before submitting.
 */
export function getHostHealthWarnings(
  status: DeployerStatusPayload | null,
  target: DeploymentTarget,
): string[] {
  const warnings: string[] = [];
  if (!status) return warnings;

  const worker = status.workers?.[target];
  if (worker && !worker.alive) {
    warnings.push(
      `${WORKER_LABELS[target]} worker is not running; a submitted ${target} deployment will stay queued.`,
    );
  }

  if (target !== "docs" && status.disk_free_bytes !== null && status.disk_free_bytes < status.min_free_bytes) {
    const free = (status.disk_free_bytes / 1024 ** 3).toFixed(1);
    const required = Math.ceil(status.min_free_bytes / 1024 ** 3);
    warnings.push(
      `Factory Host has ${free} GiB free; a ${target} deployment needs at least ${required} GiB.`,
    );
  }
  return warnings;
}

export interface DeploymentBlockerOptions {
  /** The page is still loading its first status payload. */
  loading?: boolean;
  /** The operator has submitted this target and the request has not settled. */
  submitting?: Partial<Record<DeploymentTarget, boolean>>;
}

function deployIsActive(target: DeploymentTarget, latest: LatestDeployments): boolean {
  switch (target) {
    case "dashboard":
      return isActiveDashboardDeploy(latest.dashboard);
    case "resources":
      return isActiveResourcesDeploy(latest.resources);
    case "staging":
      return isActiveStagingDeploy(latest.staging);
    case "docs":
      return isActiveDocsDeploy(latest.docs);
  }
}

/**
 * The single source of truth for whether a deploy button is disabled, shared by
 * the console and the read-only WebMCP status view. The rules mirror the
 * Deployment Backend's own conflict rules: Core Factory Stack, Resources Dashboard
 * and Preview Factory share the VPS host slot, while Factory Docs is independent.
 */
export function getDeploymentBlockers(
  target: DeploymentTarget,
  status: DeployerStatusPayload | null,
  latest: LatestDeployments,
  options: DeploymentBlockerOptions = {},
): string[] {
  const blockers: string[] = [];

  if (options.loading) {
    blockers.push("Deployment status is still loading.");
  }
  if (status?.deployment_backend_configured === false) {
    blockers.push("Deployment Backend is not configured.");
  }

  if (target === "docs") {
    if (latest.docs?.recovery_required) {
      blockers.push("Factory Docs deployment requires recovery.");
    }
    if (options.submitting?.docs || isActiveDocsDeploy(latest.docs)) {
      blockers.push("A Factory Docs deployment is already running.");
    }
    blockers.push(...getHostHealthWarnings(status, target));
    return blockers;
  }

  for (const member of VPS_SLOT) {
    if (latest[member]?.recovery_required) {
      blockers.push(`${WORKER_LABELS[member]} deployment requires recovery.`);
    }
  }
  for (const member of VPS_SLOT) {
    if (options.submitting?.[member] || deployIsActive(member, latest)) {
      blockers.push(`A ${WORKER_LABELS[member]} deployment is already running.`);
    }
  }
  blockers.push(...getHostHealthWarnings(status, target));

  return blockers;
}
