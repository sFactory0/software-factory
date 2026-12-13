import {
  VercelCommitsSchema,
  VercelConnectionSchema,
  VercelHostingSchema,
  VercelProjectsSchema,
  VercelUsageSchema,
  type VercelCommits,
  type VercelConnection,
  type VercelHosting,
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

const projectBase = (repo: string) => `/api/projects/${encodeURIComponent(repo)}/vercel`;

/** Vercel Hosting API: the connection, the pickable Vercel projects, and one Factory Project's link. */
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
  projects: () => request("/api/vercel/projects", VercelProjectsSchema),
  hosting: (repo: string, signal?: AbortSignal): Promise<VercelHosting> =>
    request(projectBase(repo), VercelHostingSchema, { signal }),
  link: (repo: string, projectId: string): Promise<VercelHosting> =>
    request(projectBase(repo), VercelHostingSchema, json("PUT", { project_id: projectId })),
  unlink: (repo: string): Promise<VercelHosting> =>
    request(projectBase(repo), VercelHostingSchema, { method: "DELETE" }),
  prepare: (repo: string): Promise<VercelHosting> =>
    request(`${projectBase(repo)}/prepare`, VercelHostingSchema, { method: "POST" }),
  commits: (repo: string): Promise<VercelCommits> => request(`${projectBase(repo)}/commits`, VercelCommitsSchema),
  deploy: (repo: string, commit?: string): Promise<VercelHosting> =>
    request(`${projectBase(repo)}/deploy`, VercelHostingSchema, json("POST", commit ? { commit } : {})),
  refresh: (repo: string): Promise<VercelHosting> =>
    request(`${projectBase(repo)}/refresh`, VercelHostingSchema, { method: "POST" }),
  cancel: (repo: string): Promise<VercelHosting> =>
    request(`${projectBase(repo)}/cancel`, VercelHostingSchema, { method: "POST" }),
};
