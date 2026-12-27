import {
  VercelConnectionSchema,
  VercelUsageSchema,
  type VercelConnection,
  type VercelUsage,
} from "@dashboard/types";
import { extractApiError } from "@/lib/format";

async function request<T>(path: string, schema: { parse(value: unknown): T }, init?: RequestInit): Promise<T> {
  const response = await fetch(path, { cache: "no-store", ...init });
  if (!response.ok) throw new Error((await extractApiError(response)).message);
  return schema.parse(await response.json());
}

function json(method: string, body: object = {}): RequestInit {
  return { method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) };
}

/** Vercel connection API: one host-wide sign-in and usage for the Factory Dashboard and Factory Docs releases. */
export const vercelApi = {
  connection: (signal?: AbortSignal): Promise<VercelConnection> =>
    request("/api/vercel/connection", VercelConnectionSchema, { signal }),
  signIn: (): Promise<VercelConnection> => request("/api/vercel/sign-in", VercelConnectionSchema, { method: "POST" }),
  pollSignIn: (signal?: AbortSignal): Promise<VercelConnection> =>
    request("/api/vercel/sign-in", VercelConnectionSchema, { signal }),
  cancelSignIn: (): Promise<VercelConnection> =>
    request("/api/vercel/sign-in", VercelConnectionSchema, { method: "DELETE" }),
  disconnect: (): Promise<VercelConnection> =>
    request("/api/vercel/disconnect", VercelConnectionSchema, { method: "POST" }),
  refreshAccount: (): Promise<VercelConnection> =>
    request("/api/vercel/refresh", VercelConnectionSchema, { method: "POST" }),
  selectTeam: (teamId: string | null): Promise<VercelConnection> =>
    request("/api/vercel/team", VercelConnectionSchema, json("POST", { team_id: teamId })),
  usage: (signal?: AbortSignal): Promise<VercelUsage> =>
    request("/api/vercel/usage", VercelUsageSchema, { signal }),
  refreshUsage: (): Promise<VercelUsage> =>
    request("/api/vercel/usage/refresh", VercelUsageSchema, { method: "POST" }),
};
