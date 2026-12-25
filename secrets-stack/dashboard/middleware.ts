import { NextResponse, type NextRequest } from "next/server";
import { isAuthorized } from "./lib/basic-auth";

/**
 * Every route needs the operator login: the Factory Dashboard's WEB_UI_USERNAME and WEB_UI_PASSWORD (ADR 0103).
 * Unlike the Resources Dashboard, the login fails closed in every environment: a secrets console with no
 * password must refuse to serve, not serve openly.
 */
export function middleware(request: NextRequest) {
  const expectedUser = process.env.WEB_UI_USERNAME;
  const expectedPass = process.env.WEB_UI_PASSWORD;
  if (!expectedUser || !expectedPass) {
    return new Response("Server authentication is not configured: WEB_UI_USERNAME and WEB_UI_PASSWORD must be set.\n", {
      status: 500,
      headers: { "Content-Type": "text/plain; charset=utf-8" },
    });
  }
  if (!isAuthorized(request.headers.get("authorization"), expectedUser, expectedPass)) {
    return new Response("Unauthorized: the Secrets Dashboard requires sign-in.\n", {
      status: 401,
      headers: {
        "WWW-Authenticate": 'Basic realm="Secrets Dashboard", charset="UTF-8"',
        "Content-Type": "text/plain; charset=utf-8",
      },
    });
  }
  return NextResponse.next();
}

export const config = {
  matcher: ["/((?!_next/static|_next/image|favicon.ico).*)"],
};
