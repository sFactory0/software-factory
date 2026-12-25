/**
 * Browser-side calls to this dashboard's own route handlers. Nothing here reaches the Secrets Store API
 * directly, and nothing here stores a value or a key.
 */

export class ApiError extends Error {
  readonly status: number;
  readonly currentRevision: number | null;

  constructor(status: number, message: string, currentRevision: number | null) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.currentRevision = currentRevision;
  }
}

export async function callApi<T>(path: string, method: "GET" | "POST" | "PUT" | "DELETE", body?: unknown): Promise<T> {
  const response = await fetch(path, {
    method,
    headers: body === undefined ? undefined : { "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
    cache: "no-store",
  });
  const data = (await response.json().catch(() => ({}))) as { detail?: unknown; current_revision?: unknown };
  if (!response.ok) {
    const message = typeof data.detail === "string" ? data.detail : `The request failed with ${response.status}.`;
    const currentRevision = typeof data.current_revision === "number" ? data.current_revision : null;
    throw new ApiError(response.status, message, currentRevision);
  }
  return data as T;
}

export function describeError(error: unknown): string {
  return error instanceof Error ? error.message : "Something went wrong.";
}

/** The path segment for one repository part, encoded for a URL. */
export function segment(value: string): string {
  return encodeURIComponent(value);
}

/** Route paths for one repository. `repository` is `owner/repo`. */
export function repositoryPath(repository: string): string {
  const [owner, repo] = repository.split("/");
  return `/api/repositories/${segment(owner)}/${segment(repo)}`;
}

export function recordPath(repository: string, kind: string, name: string): string {
  return `${repositoryPath(repository)}/records/${segment(kind)}/${segment(name)}`;
}

export function variablePath(repository: string, file: string, variable: string): string {
  return `${repositoryPath(repository)}/env/${segment(file)}/variables/${segment(variable)}`;
}

export function revealPath(repository: string, file: string): string {
  return `${repositoryPath(repository)}/env/${segment(file)}/reveal`;
}
