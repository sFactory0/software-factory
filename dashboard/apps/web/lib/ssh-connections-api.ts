import {
  SandboxSshConnectionsResponseSchema,
  SshConnectionDeleteResponseSchema,
  SshConnectionEntrySchema,
  type SandboxSshConnectionsResponse,
  type SshConnectionDeleteResponse,
  type SshConnectionEntry,
} from "@dashboard/types";
import { extractApiError } from "@/lib/format";

/** BFF path for a sandbox's username/password SSH Connections (never includes a password). */
export function buildSandboxSshConnectionsPath(sandboxId: string): string {
  return `/api/sandboxes/${encodeURIComponent(sandboxId)}/ssh-connections`;
}

export function buildSandboxSshConnectionDeletePath(
  sandboxId: string,
  username: string,
): string {
  return `${buildSandboxSshConnectionsPath(sandboxId)}?username=${encodeURIComponent(username)}`;
}

async function parseResponse<T>(
  res: Response,
  schema: { parse(data: unknown): T },
  fallback: string,
): Promise<T> {
  if (!res.ok) {
    const err = await extractApiError(res, fallback);
    throw new Error(err.message);
  }
  return schema.parse(await res.json());
}

export async function fetchSshConnections(
  sandboxId: string,
  signal?: AbortSignal,
): Promise<SandboxSshConnectionsResponse> {
  const res = await fetch(buildSandboxSshConnectionsPath(sandboxId), {
    cache: "no-store",
    signal,
  });
  return parseResponse(res, SandboxSshConnectionsResponseSchema, "Failed loading SSH connections");
}

export async function generateSshConnection(sandboxId: string): Promise<SshConnectionEntry> {
  const res = await fetch(buildSandboxSshConnectionsPath(sandboxId), {
    method: "POST",
  });
  return parseResponse(res, SshConnectionEntrySchema, "Failed generating SSH connection");
}

export async function deleteSshConnection(
  sandboxId: string,
  username: string,
): Promise<SshConnectionDeleteResponse> {
  const res = await fetch(buildSandboxSshConnectionDeletePath(sandboxId, username), {
    method: "DELETE",
  });
  return parseResponse(res, SshConnectionDeleteResponseSchema, "Failed deleting SSH connection");
}
