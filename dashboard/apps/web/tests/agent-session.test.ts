import { afterEach, describe, expect, it, vi } from "vitest";
import { NextRequest } from "next/server";
import { middleware } from "@/middleware";
import { isExemptFromBasicAuth } from "@/lib/auth";
import {
  AGENT_SESSION_COOKIE,
  agentSessionToken,
  readCookie,
  validateAgentSessionToken,
} from "@/lib/agent-session";
import { proxyToControlPlane } from "@/lib/control-plane";

const ENV = {
  SANDBOX_CONTROL_PLANE_URL: "https://api.factory.example.com",
  WEB_UI_USERNAME: "operator",
  WEB_UI_PASSWORD: "secret",
} as unknown as NodeJS.ProcessEnv;

function withEnv(values: NodeJS.ProcessEnv, run: () => void | Promise<void>) {
  const saved = new Map<string, string | undefined>();
  for (const key of Object.keys(values)) {
    saved.set(key, process.env[key]);
    process.env[key] = values[key];
  }
  const restore = () => {
    for (const [key, value] of saved) {
      if (value === undefined) delete process.env[key];
      else process.env[key] = value;
    }
  };
  try {
    const result = run();
    if (result instanceof Promise) return result.finally(restore);
    restore();
    return result;
  } catch (error) {
    restore();
    throw error;
  }
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("Agent Session cookies and middleware", () => {
  it("parses request cookies and exempts only the one-time login route", () => {
    expect(readCookie("a=1; sf_agent_session=token-1; other=2", AGENT_SESSION_COOKIE)).toBe("token-1");
    expect(readCookie("sf_agent_session=token%2D1", AGENT_SESSION_COOKIE)).toBe("token-1");
    expect(agentSessionToken({ headers: { get: () => "sf_agent_session=" } })).toBeNull();
    expect(isExemptFromBasicAuth("/api/agent-session/login")).toBe(true);
    expect(isExemptFromBasicAuth("/api/agent-session/refresh")).toBe(false);
  });

  it("validates a session token against the Factory Backend", async () => {
    const fetchImpl = vi.fn(async () => Response.json({ valid: true }));
    expect(
      await validateAgentSessionToken("token-1", { env: ENV, fetchImpl }),
    ).toBe(true);
    expect(fetchImpl).toHaveBeenCalledWith(
      "https://api.factory.example.com/api/agent-session/validate",
      expect.objectContaining({
        method: "GET",
        cache: "no-store",
        headers: expect.objectContaining({ "X-Agent-Session": "token-1" }),
      }),
    );
  });

  it("accepts a valid session cookie without Basic Auth and rejects an invalid one", async () => {
    await withEnv(ENV, async () => {
      vi.stubGlobal("fetch", vi.fn(async () => Response.json({ valid: true })));
      const accepted = await Promise.resolve(
        middleware(
          new NextRequest("http://localhost:3000/sandboxes", {
            headers: { cookie: `sf_agent_session=token-1` },
          }),
        ),
      );
      expect(accepted.status).toBe(200);

      vi.stubGlobal("fetch", vi.fn(async () => Response.json({ detail: "expired" }, { status: 401 })));
      const refused = await Promise.resolve(
        middleware(
          new NextRequest("http://localhost:3000/sandboxes", {
            headers: { cookie: `sf_agent_session=token-1` },
          }),
        ),
      );
      expect(refused.status).toBe(401);
      expect(refused.headers.get("set-cookie")).toContain("sf_agent_session=;");
    });
  });

  it("lets an invalid session cookie fall back to valid Basic Auth", async () => {
    await withEnv(ENV, async () => {
      vi.stubGlobal("fetch", vi.fn(async () => Response.json({ detail: "expired" }, { status: 401 })));
      const basic = Buffer.from("operator:secret").toString("base64");
      const response = await Promise.resolve(
        middleware(
          new NextRequest("http://localhost:3000/sandboxes", {
            headers: {
              cookie: "sf_agent_session=stale",
              Authorization: `Basic ${basic}`,
            },
          }),
        ),
      );
      expect(response.status).toBe(200);
      expect(response.headers.get("set-cookie")).toContain("sf_agent_session=;");
    });
  });

  it("forwards the session token instead of server Basic Auth through the BFF", async () => {
    let captured: Headers | undefined;
    const response = await proxyToControlPlane(
      new Request("http://localhost:3000/api/apps", {
        headers: { cookie: "sf_agent_session=token-1" },
      }),
      ["apps"],
      {
        env: ENV,
        fetchImpl: async (_input, init) => {
          captured = new Headers(init?.headers);
          return Response.json({ ok: true });
        },
      },
    );
    expect(response.status).toBe(200);
    expect(captured?.get("X-Agent-Session")).toBe("token-1");
    expect(captured?.get("Authorization")).toBeNull();
  });

  it("does not let a session override usage writer Bearer forwarding", async () => {
    let captured: Headers | undefined;
    await proxyToControlPlane(
      new Request("http://localhost:3000/api/t3-usage/manifest", {
        headers: {
          cookie: "sf_agent_session=token-1",
          Authorization: "Bearer writer-token",
        },
      }),
      ["t3-usage", "manifest"],
      {
        env: ENV,
        fetchImpl: async (_input, init) => {
          captured = new Headers(init?.headers);
          return Response.json({ ok: true });
        },
      },
    );
    expect(captured?.get("Authorization")).toBe("Bearer writer-token");
    expect(captured?.get("X-Agent-Session")).toBeNull();
  });
});
