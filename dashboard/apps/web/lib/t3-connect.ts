import { T3ConnectLinkSchema, T3ConnectViewSchema, T3ConnectDevicesResponseSchema, T3ConnectDeviceRemovalResponseSchema, type T3ConnectLink, type T3ConnectView, type T3ConnectDeviceRemovalResponse, type T3ConnectDevicesResponse } from "@dashboard/types";
export type { T3ConnectStatus, T3ConnectLinkStatus, T3ConnectLink, T3ConnectView, T3ConnectDevice, T3ConnectDeviceSource, T3ConnectCapacity, T3ConnectDevicesResponse, T3ConnectDeviceRemovalResponse } from "@dashboard/types";

async function readResponse<T>(
  response: Response,
  schema: { safeParse(value: unknown): { success: true; data: T } | { success: false } },
  label: string,
): Promise<T> {
  let body: unknown;
  try { body = await response.json(); } catch { body = null; }
  if (!response.ok) {
    const b = body as { detail?: unknown; error?: unknown } | null;
    const message = b && (b.detail ?? b.error);
    throw new Error(safeT3ConnectMessage(typeof message === "string" ? message : `Request failed (${response.status})`));
  }
  const parsed = schema.safeParse(body);
  if (!parsed.success) throw new Error(`T3 Connect returned an invalid ${label} response.`);
  return parsed.data as T;
}

export async function requestT3ConnectDevices(init?: RequestInit): Promise<T3ConnectDevicesResponse> {
  return readResponse(await fetch("/api/t3-connect/devices", { cache: "no-store", ...init }), T3ConnectDevicesResponseSchema, "devices");
}
export async function removeT3ConnectDevice(environmentId: string, init?: RequestInit): Promise<T3ConnectDeviceRemovalResponse> {
  return readResponse(await fetch(`/api/t3-connect/devices/${encodeURIComponent(environmentId)}`, { cache: "no-store", method: "DELETE", ...init }), T3ConnectDeviceRemovalResponseSchema, "removal");
}

export const EMPTY_T3_CONNECT: T3ConnectView = {
  status: "signed_out", account: null, attempt: null, links: [],
};

export function t3ConnectNeedsPolling(view: T3ConnectView): boolean {
  return view.attempt?.status === "pending" || view.status === "disconnect_pending" ||
    view.links.some((link) => link.status === "linking" || link.status === "unlinking");
}

/** Fresh launches start with Link to T3 Connect off; linking is opt-in per launch (ADR 0114). */
export function t3ConnectDefaultEnabled(): boolean {
  return false;
}

export function resolveT3ConnectLaunchRequest(view: T3ConnectView, requested: boolean): boolean {
  return view.status === "signed_in" && requested;
}

/** The launch's t3_connect value: an untouched checkbox uses the off default, and signed-out launches never link. */
export function resolveT3ConnectLaunchChoice(view: T3ConnectView, choice: boolean | null): boolean {
  return resolveT3ConnectLaunchRequest(view, choice ?? t3ConnectDefaultEnabled());
}

export function safeT3ConnectMessage(message: string): string {
  return message
    .replace(/(?:access|refresh|bearer)\s+token\s*[:=]?\s*\S+/gi, "credential")
    .replace(/\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\b/g, "[redacted credential]")
    .replace(/\b(?:sk|t3c|t3_connect)[-_][A-Za-z0-9_-]{16,}\b/g, "[redacted credential]");
}

export async function requestT3Connect<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(path, { cache: "no-store", ...init });
  const schema = path.startsWith("/api/sandboxes/") ? T3ConnectLinkSchema : T3ConnectViewSchema;
  return (await readResponse<T3ConnectLink | T3ConnectView>(response, schema, "status")) as T;
}

export function t3ConnectSandboxPath(id: string): string {
  return `/api/sandboxes/${encodeURIComponent(id)}/t3-connect`;
}
