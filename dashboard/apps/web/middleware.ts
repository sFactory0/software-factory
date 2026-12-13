import { NextResponse, type NextRequest } from "next/server";
import {
  constantTimeEqual,
  extractBasicAuth,
  isExemptFromBasicAuth,
  unauthorizedBasicResponse,
} from "./lib/auth";

export function middleware(request: NextRequest) {
  const path = request.nextUrl.pathname;
  const scopedRegistrationRoute = request.method === "POST" &&
    (path === "/api/automations" || /^\/api\/automations\/[^/]+\/check$/.test(path)) &&
    !!request.headers.get("x-automation-credential-id")?.trim() &&
    !!request.headers.get("x-automation-credential")?.trim();
  if (scopedRegistrationRoute) return NextResponse.next();

  // Sandboxes reach the usage API with a writer-scoped Bearer token, not the dashboard's
  // Basic Auth. The host API remains the authority for /api/t3-usage/*; the BFF forwards the
  // token untouched so a deployment cannot leave the public route at the dashboard login gate.
  const usageBearer = path.startsWith("/api/t3-usage/") &&
    (request.headers.get("authorization") ?? "").toLowerCase().startsWith("bearer ");
  if (usageBearer) return NextResponse.next();

  if (isExemptFromBasicAuth(request.nextUrl.pathname)) {
    return NextResponse.next();
  }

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

export const config = {
  matcher: ["/((?!_next/static|_next/image|favicon.ico|icon.svg).*)"],
};
