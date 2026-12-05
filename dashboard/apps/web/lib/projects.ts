import { ProjectsSchema, type Project } from "@dashboard/types";
import { extractApiError } from "@/lib/format";

/** The connected Factory Projects as the Factory Backend serves them (`GET /api/projects`, ADR 0158). */
export async function fetchProjects(signal?: AbortSignal): Promise<Project[]> {
  const response = await fetch("/api/projects", { cache: "no-store", signal });
  if (!response.ok) throw new Error((await extractApiError(response)).message);
  return ProjectsSchema.parse(await response.json());
}
