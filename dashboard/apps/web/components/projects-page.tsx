"use client";

import type { Project } from "@dashboard/types";
import { GitBranch, Layers } from "lucide-react";

/** Read-only project list: every connected project and the features the Central Config Store records. */
export function ProjectsPage({
  projects,
  error,
}: {
  projects: Project[] | null;
  error: string | null;
}) {
  return (
    <div className="space-y-4">
      <div>
        <h2 className="text-base font-semibold text-ink">Projects</h2>
        <p className="mt-1 text-xs text-muted">
          Repositories connected to this Factory. Feature versions and verified commits come from the Central Config Store.
        </p>
      </div>

      {error ? (
        <div role="alert" className="rounded-xl border border-danger/40 bg-danger/10 px-4 py-3 text-xs text-ink">
          Projects could not be loaded: {error}
        </div>
      ) : projects === null ? (
        <div className="rounded-xl border border-hairline bg-surface-soft px-4 py-8 text-center text-xs text-muted">
          Loading connected projects...
        </div>
      ) : projects.length === 0 ? (
        <div className="rounded-xl border border-hairline bg-surface-soft px-4 py-8 text-center text-xs text-muted">
          No projects are connected yet. Connecting an existing repository arrives in a later step.
        </div>
      ) : (
        <ul className="grid gap-3 lg:grid-cols-2" aria-label="Connected projects">
          {projects.map((project) => (
            <li key={project.repo} className="rounded-xl border border-hairline bg-surface-soft p-4 space-y-3">
              <div className="flex items-start gap-2 min-w-0">
                <Layers className="mt-0.5 h-4 w-4 flex-shrink-0 text-primary" />
                <div className="min-w-0">
                  <h3 className="truncate font-mono text-sm font-semibold text-ink" title={project.repo}>
                    {project.repo}
                  </h3>
                  <p className="text-[11px] text-muted">
                    {project.features.length} recorded feature{project.features.length === 1 ? "" : "s"}
                  </p>
                </div>
              </div>

              {project.features.length === 0 ? (
                <p className="text-xs text-muted">No features recorded yet.</p>
              ) : (
                <div className="overflow-x-auto">
                  <table className="w-full text-left text-xs">
                    <thead className="text-[10px] uppercase tracking-wider text-muted">
                      <tr>
                        <th className="pb-1 pr-3 font-semibold">Feature</th>
                        <th className="pb-1 pr-3 font-semibold">Version</th>
                        <th className="pb-1 font-semibold">Verified commit</th>
                      </tr>
                    </thead>
                    <tbody className="font-mono text-body">
                      {project.features.map((feature) => (
                        <tr key={feature.id} className="border-t border-hairline/70">
                          <td className="py-1.5 pr-3 text-ink">{feature.id}</td>
                          <td className="py-1.5 pr-3">{feature.version}</td>
                          <td className="py-1.5" title={feature.verified_commit}>
                            <span className="inline-flex items-center gap-1">
                              <GitBranch className="h-3 w-3 text-muted" />
                              {feature.verified_commit.slice(0, 7)}
                            </span>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
