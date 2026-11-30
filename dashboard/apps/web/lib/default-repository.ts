import type { FactorySettingsView, RepositoryCatalogCache } from "@dashboard/types";

/**
 * The Builder's starting selection: the Default Repository and its default branch from the
 * cached Repository Catalog (`main` until the catalog has been refreshed). Null when none is set.
 */
export function defaultRepoSelection(
  settings: Pick<FactorySettingsView, "default_repository"> | null | undefined,
  catalog: Pick<RepositoryCatalogCache, "repos"> | null | undefined,
): { repo: string; branch: string } | null {
  const repo = settings?.default_repository?.trim();
  if (!repo) return null;
  const match = catalog?.repos?.find((r) => r.full_name.toLowerCase() === repo.toLowerCase());
  return { repo, branch: match?.default_branch || "main" };
}
