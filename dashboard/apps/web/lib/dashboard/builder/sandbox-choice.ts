import type { FactoryAppView, SandboxSummary } from "@dashboard/types";
import { FEATURE_FLAGS } from "@dashboard/types";
import type { launchRequestBody } from "./launch-request";

/**
 * Which Development Sandbox hosts the next Builder Workspace (ADR 0121). `auto` follows the
 * default (the sandbox last used, else a new one) until the operator picks.
 */
export type SandboxChoice = { mode: "auto" } | { mode: "new" } | { mode: "existing"; sandboxId: string };

/** What the Builder has selected that a sandbox must provide. Mirrors the backend's FeatureRequirements. */
export interface FeatureRequirements {
  profile: string | null;
  testing: boolean;
  vm: boolean;
  react_native: boolean;
  xfce: boolean;
  modal: boolean;
  sops: boolean;
}

/** Features match as "at least these"; these are the Launch Options the manifest marks `matched`. */
const matchable = FEATURE_FLAGS as readonly (keyof FeatureRequirements)[];

/**
 * The requirements of a launch request. Settings such as memory and ports are not requirements,
 * and the Modal Profile and testing mode must match exactly.
 */
export function requirementsFor(body: ReturnType<typeof launchRequestBody>): FeatureRequirements {
  const request = body as Record<string, unknown>;
  const features = Object.fromEntries(
    matchable.map((flag) => [flag, Boolean(request[flag])]),
  );
  return {
    profile: typeof request.profile === "string" ? request.profile : null,
    testing: Boolean(request.testing),
    ...features,
    vm: Boolean(request.vm || request.xfce),
  } as FeatureRequirements;
}

/** Whether a recorded T3 sandbox can host a workspace with these requirements while alive or booting. */
export function isEligible(sandbox: SandboxSummary, required: FeatureRequirements): boolean {
  const features = sandbox.features;
  if (!features || !features.t3) return false;
  // The Builder's launch, snapshot, and workspace flow is Modal-only in the initial non-Modal scope.
  if (
    sandbox.backend === "openshell" || sandbox.backend === "docker"
    || features.backend === "openshell" || features.backend === "docker"
  ) return false;
  if (!(sandbox.running || sandbox.booting)) return false;
  if ((features.profile ?? null) !== required.profile || Boolean(features.testing) !== required.testing) return false;
  const recorded = features as Record<string, unknown>;
  return FEATURE_FLAGS.every((flag) => Boolean(recorded[flag]) || !required[flag as keyof FeatureRequirements]);
}

export function eligibleSandboxes(sandboxes: SandboxSummary[], required: FeatureRequirements): SandboxSummary[] {
  return sandboxes.filter((sandbox) => isEligible(sandbox, required));
}

/** The sandbox of the newest Builder Workspace that has one. */
export function lastUsedSandboxId(apps: FactoryAppView[]): string | null {
  const newest = [...apps]
    .sort((a, b) => b.created_at.localeCompare(a.created_at))
    .find((app) => app.requested_sandbox_id || app.sandbox_id);
  return newest ? (newest.requested_sandbox_id ?? newest.sandbox_id ?? null) : null;
}

/** The sandbox id to launch on, or null to launch a new sandbox. A choice no longer offered falls back to the default. */
export function resolveChoice(
  choice: SandboxChoice,
  eligible: SandboxSummary[],
  apps: FactoryAppView[],
): string | null {
  if (choice.mode === "new") return null;
  const offered = (id: string | null) => (id && eligible.some((sandbox) => sandbox.id === id) ? id : null);
  if (choice.mode === "existing") {
    const chosen = offered(choice.sandboxId);
    if (chosen) return chosen;
  }
  return offered(lastUsedSandboxId(apps));
}
