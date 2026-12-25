import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { NextRequest } from "next/server";
import { middleware } from "@/middleware";

function request(authorization?: string): NextRequest {
  return new NextRequest("https://secrets.example.test/keys", {
    headers: authorization ? { authorization } : undefined,
  });
}

describe("operator login", () => {
  beforeEach(() => {
    vi.stubEnv("WEB_UI_USERNAME", "admin");
    vi.stubEnv("WEB_UI_PASSWORD", "operator-pass");
  });

  afterEach(() => {
    vi.unstubAllEnvs();
  });

  it("serves a request that carries the Factory Dashboard login", () => {
    const response = middleware(request(`Basic ${btoa("admin:operator-pass")}`));
    expect(response.headers.get("x-middleware-next")).toBe("1");
  });

  it("challenges a request without the login, with the Basic realm", () => {
    const response = middleware(request());
    expect(response.status).toBe(401);
    expect(response.headers.get("WWW-Authenticate")).toContain('Basic realm="Secrets Dashboard"');
  });

  it("refuses a wrong password", () => {
    expect(middleware(request(`Basic ${btoa("admin:nope")}`)).status).toBe(401);
  });

  it("fails closed when the login is not configured, in every environment", () => {
    vi.stubEnv("WEB_UI_PASSWORD", "");
    const response = middleware(request(`Basic ${btoa("admin:")}`));
    expect(response.status).toBe(500);
  });
});
