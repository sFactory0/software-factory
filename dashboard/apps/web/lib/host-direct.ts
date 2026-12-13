/**
 * Direct host transfers from a Vercel-hosted dashboard.
 *
 * Bounded control responses still go through the same-origin BFF. Bulk bytes and
 * long-lived streams use a short-lived path/method grant and call api.<domain>
 * directly, so they never consume Vercel function or transfer bandwidth.
 */

const configuredOrigin = (process.env.NEXT_PUBLIC_FACTORY_HOST_API_ORIGIN || "").trim().replace(/\/$/, "");

type GrantResponse = { token: string; expires_at: number; origin: string };

export function hostApiOrigin(): string | null {
  return configuredOrigin || null;
}

export function isDirectHostTransferConfigured(): boolean {
  return Boolean(configuredOrigin);
}

async function requestGrant(path: string, method: string, signal?: AbortSignal): Promise<GrantResponse> {
  const response = await fetch("/api/host-grants", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ method, path, ttl_seconds: 120 }),
    cache: "no-store",
    signal,
  });
  if (!response.ok) {
    let detail = "The direct host transfer could not be authorized.";
    try {
      const body = (await response.json()) as { detail?: string };
      if (body.detail) detail = body.detail;
    } catch {
      // Keep the fixed message.
    }
    throw new Error(detail);
  }
  return (await response.json()) as GrantResponse;
}

function withGrant(path: string, token: string): string {
  const separator = path.includes("?") ? "&" : "?";
  return `${path}${separator}grant=${encodeURIComponent(token)}`;
}

/** Fetch a bulk route directly from the Factory Host, falling back to the same-origin BFF on a host deploy. */
export async function hostDirectFetch(path: string, init: RequestInit = {}): Promise<Response> {
  const origin = hostApiOrigin();
  if (!origin) return fetch(path, { cache: "no-store", ...init });
  const method = (init.method || "GET").toUpperCase();
  const grant = await requestGrant(path.split("?", 1)[0], method, init.signal ?? undefined);
  const headers = new Headers(init.headers);
  headers.set("Authorization", `Bearer ${grant.token}`);
  return fetch(`${origin}${path}`, { ...init, headers, cache: "no-store" });
}

/** A signed URL suitable for a link, image, video, or EventSource. */
export async function hostDirectUrl(path: string, method = "GET", signal?: AbortSignal): Promise<string> {
  const origin = hostApiOrigin();
  if (!origin) return path;
  const grant = await requestGrant(path.split("?", 1)[0], method.toUpperCase(), signal);
  return `${origin}${withGrant(path, grant.token)}`;
}

/** Download a bulk response as a browser attachment without passing the bytes through Vercel. */
export async function hostDirectDownload(path: string, filename: string): Promise<void> {
  const response = await hostDirectFetch(path);
  if (!response.ok) throw new Error("The backup download failed.");
  const blob = await response.blob();
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  link.rel = "noopener";
  document.body.append(link);
  link.click();
  link.remove();
  URL.revokeObjectURL(url);
}
