import {
  SandboxT3FavoritesResponseSchema,
  type SandboxT3FavoritesResponse,
  type T3Favorite,
  type T3FavoritesDiff,
} from "@dashboard/types";
import { extractApiError } from "@/lib/format";

function basePath(sandboxId: string): string {
  return `/api/sandboxes/${encodeURIComponent(sandboxId)}/t3-favorites`;
}

function profileQuery(profile?: string | null): string {
  return profile ? `?profile=${encodeURIComponent(profile)}` : "";
}

export function buildSandboxT3FavoritesPath(sandboxId: string, profile?: string | null): string {
  return `${basePath(sandboxId)}${profileQuery(profile)}`;
}

export function buildSandboxT3FavoritesSyncPath(sandboxId: string, profile?: string | null): string {
  return `${basePath(sandboxId)}/sync${profileQuery(profile)}`;
}

/** Reads a running sandbox's T3Code favorites and their diff against the saved Orchestration Spec. */
export async function readSandboxT3Favorites(
  sandbox: { id: string; profile?: string | null },
  signal?: AbortSignal,
): Promise<SandboxT3FavoritesResponse> {
  const res = await fetch(buildSandboxT3FavoritesPath(sandbox.id, sandbox.profile), {
    cache: "no-store",
    signal,
  });
  if (!res.ok) {
    const err = await extractApiError(res, "Failed reading the T3Code favorites");
    throw new Error(err.message);
  }
  return SandboxT3FavoritesResponseSchema.parse(await res.json());
}

/** Replaces the saved Orchestration Spec t3.favorites with the sandbox's list; writes nothing inside the sandbox. */
export async function syncSandboxT3Favorites(
  sandbox: { id: string; profile?: string | null },
): Promise<SandboxT3FavoritesResponse> {
  const res = await fetch(buildSandboxT3FavoritesSyncPath(sandbox.id, sandbox.profile), {
    method: "POST",
  });
  if (!res.ok) {
    const err = await extractApiError(res, "Failed syncing T3Code favorites");
    throw new Error(err.message);
  }
  return SandboxT3FavoritesResponseSchema.parse(await res.json());
}

export function favoriteLabel(entry: T3Favorite): string {
  return `${entry.provider}: ${entry.model}`;
}

export interface FavoriteDiffLine {
  kind: "removed" | "added";
  text: string;
}

/** Git-diff-style lines for the confirmation dialog: removed entries first, then added entries. */
export function favoriteDiffLines(diff: T3FavoritesDiff): FavoriteDiffLine[] {
  return [
    ...diff.removed.map((entry) => ({ kind: "removed" as const, text: `- ${favoriteLabel(entry)}` })),
    ...diff.added.map((entry) => ({ kind: "added" as const, text: `+ ${favoriteLabel(entry)}` })),
  ];
}

/** Confirmation is enabled only for an available sandbox whose list differs from the saved favorites. */
export function canConfirmT3Favorites(response: SandboxT3FavoritesResponse | null): boolean {
  return Boolean(response?.available) && !response?.diff.identical;
}
