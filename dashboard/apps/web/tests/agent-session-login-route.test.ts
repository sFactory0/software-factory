import { beforeEach, describe, expect, it, vi } from "vitest";

const { proxyToControlPlane } = vi.hoisted(() => ({
  proxyToControlPlane: vi.fn(),
}));

vi.mock("@/lib/control-plane", () => ({ proxyToControlPlane }));

import { GET } from "@/app/api/agent-session/login/route";

beforeEach(() => {
  proxyToControlPlane.mockReset();
});

describe("Agent Session login route", () => {
  it("exchanges a one-time code for an HttpOnly session cookie and redirects home", async () => {
    proxyToControlPlane.mockResolvedValue(
      Response.json({
        token: "session-token",
        workflow_id: "workflow-1",
        expires_at: 123,
        workflow_deadline: 456,
      }),
    );
    const response = await GET(
      new Request("https://factory.example.com/api/agent-session/login?code=one-time-code"),
    );

    expect(response.status).toBe(303);
    expect(response.headers.get("location")).toBe("https://factory.example.com/");
    expect(response.headers.get("cache-control")).toBe("no-store");
    const cookie = response.headers.get("set-cookie") ?? "";
    expect(cookie).toContain("sf_agent_session=session-token");
    expect(cookie).toMatch(/HttpOnly/i);
    expect(cookie).toMatch(/SameSite=lax/i);
    expect(cookie).toMatch(/Secure/i);
    expect(cookie).toContain("sf_agent_session_active=1");

    const call = proxyToControlPlane.mock.calls[0];
    expect(call[1]).toEqual(["agent-session", "exchange"]);
    const body = await new Request("https://api.example.com/api/agent-session/exchange", {
      method: "POST",
      body: await call[0].text(),
    }).json();
    expect(body).toEqual({ code: "one-time-code" });
  });

  it("refuses a missing, invalid, or malformed link without setting a cookie", async () => {
    const missing = await GET(
      new Request("https://factory.example.com/api/agent-session/login"),
    );
    expect(missing.status).toBe(400);
    expect(proxyToControlPlane).not.toHaveBeenCalled();

    proxyToControlPlane.mockResolvedValue(
      Response.json({ detail: "The Agent Session login link is invalid or expired." }, { status: 401 }),
    );
    const invalid = await GET(
      new Request("https://factory.example.com/api/agent-session/login?code=expired"),
    );
    expect(invalid.status).toBe(401);
    expect(invalid.headers.get("set-cookie")).toBeNull();

    proxyToControlPlane.mockResolvedValue(Response.json({ token: "" }));
    const malformed = await GET(
      new Request("https://factory.example.com/api/agent-session/login?code=ok"),
    );
    expect(malformed.status).toBe(502);
    expect(malformed.headers.get("set-cookie")).toBeNull();
  });
});
