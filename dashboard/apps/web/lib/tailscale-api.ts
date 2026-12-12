import {
  TailscaleScanSchema,
  TailscaleStatusSchema,
  type TailscaleScan,
  type TailscaleStatus,
} from "@dashboard/types";
import { extractApiError } from "@/lib/format";

const BASE = "/api/trusted-devices/tailscale";

async function request<T>(path: string, schema: { parse(value: unknown): T }, init?: RequestInit): Promise<T> {
  const response = await fetch(`${BASE}${path}`, { cache: "no-store", ...init });
  if (!response.ok) throw new Error((await extractApiError(response)).message);
  return schema.parse(await response.json());
}

function json(method: string, body: object): RequestInit {
  return { method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) };
}

export const tailscaleApi = {
  get: (signal?: AbortSignal): Promise<TailscaleStatus> =>
    request("", TailscaleStatusSchema, { signal }),
  checkHost: (): Promise<TailscaleStatus> => request("/host/check", TailscaleStatusSchema, { method: "POST" }),
  installHost: (): Promise<TailscaleStatus> => request("/host/install", TailscaleStatusSchema, { method: "POST" }),
  loginHost: (hostname: string, tag: string): Promise<TailscaleStatus> =>
    request("/host/login", TailscaleStatusSchema, json("POST", { hostname, tag })),
  joinHost: (authKey: string, hostname: string): Promise<TailscaleStatus> =>
    request("/host/join", TailscaleStatusSchema, json("POST", { auth_key: authKey, hostname })),
  scan: (): Promise<TailscaleScan> => request("/scan", TailscaleScanSchema, { method: "POST" }),
};

export type TailscaleApi = typeof tailscaleApi;
