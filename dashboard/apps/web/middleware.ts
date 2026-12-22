import { NextResponse, type NextRequest } from "next/server";
import {
  AGENT_SESSION_ACTIVE_COOKIE,
  AGENT_SESSION_COOKIE,
  AGENT_SESSION_COOKIE_PATH,
  agentSessionToken,
  validateAgentSessionToken,
} from "./lib/agent-session";
import {
  constantTimeEqual,
  extractBasicAuth,
  isExemptFromBasicAuth,
  unauthorizedBasicResponse,
} from "./lib/auth";

function enforceBasicAuth(request: NextRequest): Response {
  const expectedUser = process.env.WEB_UI_USERNAME;
  const expectedPass = process.env.WEB_UI_PASSWORD;

  if (!expectedUser || !expectedPass) {
    if (process.env.NODE_ENV === "production") {
      return new Response(
        "Server authentication misconfigured: WEB_UI_USERNAME and WEB_UI_PASSWORD must be set.\n",
        { status: 500, headers: { "Content-Type": "text/plain; charset=utf-8" } },
      );
    }
    return NextResponse.next();
  }

  const parsed = extractBasicAuth(request.headers.get("authorization"));
  if (
    !parsed ||
    !constantTimeEqual(parsed.user, expectedUser) ||
    !constantTimeEqual(parsed.pass, expectedPass)
  ) {
    return unauthorizedBasicResponse();
  }

  return NextResponse.next();
}

function clearInvalidSession(response: Response): Response {
  response.headers.append(
    "Set-Cookie",
    `${AGENT_SESSION_COOKIE}=; Max-Age=0; Path=${AGENT_SESSION_COOKIE_PATH}; HttpOnly; SameSite=Lax`,
  );
  response.headers.append(
    "Set-Cookie",
    `${AGENT_SESSION_ACTIVE_COOKIE}=; Max-Age=0; Path=${AGENT_SESSION_COOKIE_PATH}; SameSite=Lax`,
  );
  return response;
}

export function middleware(request: NextRequest): Response | Promise<Response> {
  const path = request.nextUrl.pathname;
  // Sandboxes reach the usage API with a writer-scoped Bearer token, not the dashboard's
  // Basic Auth. The host API remains the authority for /api/t3-usage/*; the BFF forwards the
  // token untouched so a deployment cannot leave the public route at the dashboard login gate.
  const usageBearer = path.startsWith("/api/t3-usage/") &&
    (request.headers.get("authorization") ?? "").toLowerCase().startsWith("bearer ");
  if (usageBearer) return NextResponse.next();

  if (isExemptFromBasicAuth(path)) {
    return NextResponse.next();
  }

  const sessionToken = agentSessionToken(request);
  if (sessionToken) {
    return validateAgentSessionToken(sessionToken).then((valid) =>
      valid ? NextResponse.next() : clearInvalidSession(enforceBasicAuth(request)),
    );
  }

  return enforceBasicAuth(request);
}

export const config = {
  matcher: ["/((?!_next/static|_next/image|favicon.ico|icon.svg).*)"],
};
