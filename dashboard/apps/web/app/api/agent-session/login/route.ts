import { NextResponse } from "next/server";
import { proxyToControlPlane } from "@/lib/control-plane";
import {
  AGENT_SESSION_ACTIVE_COOKIE,
  AGENT_SESSION_COOKIE,
  AGENT_SESSION_COOKIE_PATH,
} from "@/lib/agent-session";

export const dynamic = "force-dynamic";
export const runtime = "nodejs";

function secureRequest(request: Request): boolean {
  if (request.url.startsWith("https://")) return true;
  return (request.headers.get("x-forwarded-proto") || "").split(",")[0].trim() === "https";
}

function refused(status: number, detail: string): Response {
  return new Response(`${detail}\n`, {
    status,
    headers: {
      "Content-Type": "text/plain; charset=utf-8",
      "Cache-Control": "no-store",
    },
  });
}

export async function GET(request: Request): Promise<Response> {
  const code = (new URL(request.url).searchParams.get("code") || "").trim();
  if (!code) return refused(400, "This Agent Session login link is incomplete.");

  const exchange = await proxyToControlPlane(
    new Request("http://dashboard.internal/api/agent-session/exchange", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ code }),
    }),
    ["agent-session", "exchange"],
  );
  if (!exchange.ok) {
    return refused(401, "This Agent Session login link is invalid or expired.");
  }

  let token = "";
  try {
    const body = (await exchange.json()) as { token?: unknown };
    if (typeof body.token === "string") token = body.token;
  } catch {
    token = "";
  }
  if (!token) return refused(502, "The Agent Session could not be established.");

  const response = NextResponse.redirect(new URL("/", request.url), 303);
  response.headers.set("Cache-Control", "no-store");
  const secure = secureRequest(request);
  response.cookies.set(AGENT_SESSION_COOKIE, token, {
    httpOnly: true,
    sameSite: "lax",
    secure,
    path: AGENT_SESSION_COOKIE_PATH,
  });
  response.cookies.set(AGENT_SESSION_ACTIVE_COOKIE, "1", {
    httpOnly: false,
    sameSite: "lax",
    secure,
    path: AGENT_SESSION_COOKIE_PATH,
  });
  return response;
}
