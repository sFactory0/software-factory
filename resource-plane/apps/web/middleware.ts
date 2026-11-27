import { NextResponse, type NextRequest } from "next/server";
import {
  constantTimeEqual,
  extractBasicAuth,
  isExemptFromBasicAuth,
} from "./lib/auth-middleware";

export function middleware(request: NextRequest) {
  const pathname = request.nextUrl.pathname;
  if (isExemptFromBasicAuth(pathname)) {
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

  const auth = extractBasicAuth(request.headers.get("authorization"));
  if (
    !auth ||
    !constantTimeEqual(auth.user, expectedUser) ||
    !constantTimeEqual(auth.pass, expectedPass)
  ) {
    return new Response("Unauthorized: Resources Dashboard requires authentication.\n", {
      status: 401,
      headers: {
        "WWW-Authenticate": 'Basic realm="Resources Dashboard", charset="UTF-8"',
        "Content-Type": "text/plain; charset=utf-8",
      },
    });
  }

  return NextResponse.next();
}

export const config = {
  matcher: ["/((?!_next/static|_next/image|favicon.ico).*)"],
};
