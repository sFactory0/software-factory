import { afterEach, describe, expect, it, vi } from "vitest";

describe("direct host transfers", () => {
  afterEach(() => {
    vi.unstubAllEnvs();
    vi.unstubAllGlobals();
    vi.resetModules();
  });

  it("falls back to the same-origin BFF when no host API origin is configured", async () => {
    vi.stubEnv("NEXT_PUBLIC_FACTORY_HOST_API_ORIGIN", "");
    const fetchMock = vi.fn(async () => new Response("ok"));
    vi.stubGlobal("fetch", fetchMock);
    const { hostDirectFetch } = await import("../lib/host-direct");
    await hostDirectFetch("/api/testing/runs/r/artifacts/video.mp4");
    expect(fetchMock).toHaveBeenCalledWith(
      "/api/testing/runs/r/artifacts/video.mp4",
      expect.objectContaining({ cache: "no-store" }),
    );
  });

  it("mints one scoped grant and sends bulk bytes straight to api.<domain>", async () => {
    vi.stubEnv("NEXT_PUBLIC_FACTORY_HOST_API_ORIGIN", "https://api.apps.example.com");
    const calls: Array<{ url: string; init?: RequestInit }> = [];
    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      calls.push({ url: String(input), init });
      if (String(input) === "/api/host-grants") {
        return Response.json({ token: "fhg1.payload.sig", expires_at: 1, origin: "https://api.apps.example.com" });
      }
      return new Response("bytes");
    });
    vi.stubGlobal("fetch", fetchMock);
    const { hostDirectFetch } = await import("../lib/host-direct");
    await hostDirectFetch("/api/testing/runs/r/artifacts/video.mp4?inline=1", { method: "GET" });
    expect(calls).toHaveLength(2);
    expect(calls[0].url).toBe("/api/host-grants");
    expect(JSON.parse(String(calls[0].init?.body))).toMatchObject({
      method: "GET", path: "/api/testing/runs/r/artifacts/video.mp4",
    });
    expect(calls[1].url).toBe("https://api.apps.example.com/api/testing/runs/r/artifacts/video.mp4?inline=1");
    expect(new Headers(calls[1].init?.headers).get("Authorization")).toBe("Bearer fhg1.payload.sig");
  });

  it("builds a signed URL for media elements", async () => {
    vi.stubEnv("NEXT_PUBLIC_FACTORY_HOST_API_ORIGIN", "https://api.apps.example.com");
    const fetchMock = vi.fn(async () =>
      Response.json({ token: "grant-token", expires_at: 1, origin: "https://api.apps.example.com" }));
    vi.stubGlobal("fetch", fetchMock);
    const { hostDirectUrl } = await import("../lib/host-direct");
    const url = await hostDirectUrl("/api/sandbox-launches/abc/stream");
    expect(url).toBe("https://api.apps.example.com/api/sandbox-launches/abc/stream?grant=grant-token");
  });
});
