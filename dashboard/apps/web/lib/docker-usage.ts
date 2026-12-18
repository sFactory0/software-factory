import { DockerUsageSchema, type DockerUsage } from "@dashboard/types";
import { extractApiError } from "@/lib/format";

export const DOCKER_USAGE_PATH = "/api/docker-usage";

async function request(path: string, init: RequestInit = {}): Promise<DockerUsage> {
  const response = await fetch(path, { cache: "no-store", ...init });
  if (!response.ok) throw new Error((await extractApiError(response)).message);
  return DockerUsageSchema.parse(await response.json());
}

/** Read the saved Docker Cloud usage snapshot; this never contacts Docker. */
export function loadDockerUsage(signal?: AbortSignal): Promise<DockerUsage> {
  return request(DOCKER_USAGE_PATH, { signal });
}

/** Ask the Factory Host to refresh Docker Cloud usage from Docker's billing API. */
export function refreshDockerUsage(): Promise<DockerUsage> {
  return request(`${DOCKER_USAGE_PATH}/refresh`, { method: "POST" });
}
