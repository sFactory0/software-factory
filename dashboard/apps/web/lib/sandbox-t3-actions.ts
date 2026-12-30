import type { SandboxSummary } from "@dashboard/types";

/**
 * Whether a sandbox's T3Code action is a direct link to its own Pairing URL. Only an OpenShell sandbox is: its
 * Trusted Device serves the link (ADR 0189). Modal and Docker Cloud sandboxes open the T3Code Pairing Links modal,
 * which lists the recorded links and generates new ones (ADR 0210).
 */
export function usesDirectT3Link(sandbox: SandboxSummary): boolean {
  return sandbox.backend === "openshell";
}

/**
 * Whether a sandbox shows its T3 Connect toggle. Every backend does except OpenShell: a Trusted Device's T3 Code
 * Server is reached through the device's own pairing, not an account link (ADR 0114, ADR 0189).
 */
export function supportsT3ConnectToggle(sandbox: SandboxSummary): boolean {
  return sandbox.backend !== "openshell";
}

/**
 * Whether a sandbox offers Sync T3Code favorites. Only a running Modal or Docker Cloud sandbox has a
 * backend exec handle to read its T3 Code settings.json; OpenShell, stopped, and booting sandboxes do not.
 */
export function supportsT3FavoritesSync(sandbox: SandboxSummary): boolean {
  const backend = sandbox.backend ?? "modal";
  return Boolean(sandbox.running) && !sandbox.booting && (backend === "modal" || backend === "docker");
}
