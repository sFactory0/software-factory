/**
 * Browser-side helpers for the short-lived Agent Session cookie (ADR 0232).
 *
 * The cookie itself is HttpOnly and opaque. This module only parses request cookie
 * headers and asks the Factory Backend whether the token is still active. The
 * dashboard's BFF forwards the token; it never receives the Basic Auth password.
 */

export const AGENT_SESSION_COOKIE = "sf_agent_session";
export const AGENT_SESSION_ACTIVE_COOKIE = "sf_agent_session_active";
export const AGENT_SESSION_COOKIE_PATH = "/";

type HeaderCarrier = {
  headers: { get(name: string): string | null };
};

/** Read one raw cookie value from a cookie header; malformed percent-encoding is returned as sent. */
export function readCookie(cookieHeader: string | null, name: string): string | null {
  if (!cookieHeader) return null;
  for (const part of cookieHeader.split(";")) {
    const separator = part.indexOf("=");
    if (separator < 0) continue;
    const key = part.slice(0, separator).trim();
    if (key !== name) continue;
    const value = part.slice(separator + 1).trim();
    if (!value) return null;
    try {
      return decodeURIComponent(value);
    } catch {
      return value;
    }
  }
  return null;
}

/** The opaque session token presented by a browser request, or null. */
export function agentSessionToken(request: HeaderCarrier): string | null {
  return readCookie(request.headers.get("cookie"), AGENT_SESSION_COOKIE);
}

/** Whether the non-secret UI hint says a browser tab should renew an Agent Session. */
export function hasAgentSessionActiveCookie(request: HeaderCarrier): boolean {
  return readCookie(request.headers.get("cookie"), AGENT_SESSION_ACTIVE_COOKIE) === "1";
}

/** Resolve the control plane origin without importing Node-only environment loaders into middleware. */
export function middlewareControlPlaneOrigin(env: NodeJS.ProcessEnv = process.env): string | null {
  const raw = (env.SANDBOX_CONTROL_PLANE_URL || env.SANDBOX_DASHBOARD_UPSTREAM || "").trim();
  if (!raw) return null;
  try {
    const parsed = new URL(raw.includes("://") ? raw : `https://${raw}`);
    if (parsed.protocol !== "http:" && parsed.protocol !== "https:") return null;
    if ((parsed.pathname && parsed.pathname !== "/") || parsed.search || parsed.hash) return null;
    return parsed.origin;
  } catch {
    return null;
  }
}

export async function validateAgentSessionToken(
  token: string,
  options: { env?: NodeJS.ProcessEnv; fetchImpl?: typeof fetch } = {},
): Promise<boolean> {
  const origin = middlewareControlPlaneOrigin(options.env ?? process.env);
  if (!origin || !token) return false;
  const fetchImpl = options.fetchImpl ?? fetch;
  try {
    const response = await fetchImpl(`${origin}/api/agent-session/validate`, {
      method: "GET",
      headers: { "X-Agent-Session": token, Accept: "application/json" },
      cache: "no-store",
    });
    return response.ok;
  } catch {
    return false;
  }
}
