import {
  TrustedDeviceProbeSchema,
  TrustedDeviceRemovalSchema,
  TrustedDeviceSchema,
  TrustedDevicesResponseSchema,
  type TrustedDevice,
  type TrustedDeviceProbe,
  type TrustedDeviceRemoval,
  type TrustedDevicesResponse,
} from "@dashboard/types";
import { extractApiError } from "@/lib/format";

const BASE = "/api/trusted-devices";

async function request<T>(path: string, schema: { parse(value: unknown): T }, init?: RequestInit): Promise<T> {
  const response = await fetch(`${BASE}${path}`, { cache: "no-store", ...init });
  if (!response.ok) throw new Error((await extractApiError(response)).message);
  return schema.parse(await response.json());
}

export const trustedDevicesApi = {
  list: (signal?: AbortSignal): Promise<TrustedDevicesResponse> => request("", TrustedDevicesResponseSchema, { signal }),
  probe: (pairingUrl: string): Promise<TrustedDeviceProbe> =>
    request("/probe", TrustedDeviceProbeSchema, json("POST", { pairing_url: pairingUrl })),
  install: (id: string): Promise<TrustedDevice> => request(`/${encodeURIComponent(id)}/install`, TrustedDeviceSchema, { method: "POST" }),
  test: (id: string): Promise<TrustedDevice> => request(`/${encodeURIComponent(id)}/test`, TrustedDeviceSchema, { method: "POST" }),
  refresh: (id: string): Promise<TrustedDevice> => request(`/${encodeURIComponent(id)}/refresh`, TrustedDeviceSchema, { method: "POST" }),
  remove: (id: string): Promise<TrustedDeviceRemoval> =>
    request(`/${encodeURIComponent(id)}`, TrustedDeviceRemovalSchema, { method: "DELETE" }),
};

function json(method: string, value: object): RequestInit {
  return { method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(value) };
}

export type TrustedDevicesApi = typeof trustedDevicesApi;
