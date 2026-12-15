import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { proxyDeployStatusById } from "../lib/control-plane";
import { pollDeployRecord } from "../lib/deploy-poll";

describe("deploy status polling with validators", () => {
  beforeEach(() => {
    vi.stubEnv("DEPLOYMENT_BACKEND_URL", "https://deployment.modal.run");
    vi.stubEnv("WEB_UI_USERNAME", "admin");
    vi.stubEnv("WEB_UI_PASSWORD", "secret");
  });

  afterEach(() => {
    vi.unstubAllEnvs();
    vi.unstubAllGlobals();
  });

  it("forwards the poll's If-None-Match and passes an unchanged 304 back without a body", async () => {
    const seen: Array<{ url: string; ifNoneMatch: string | null }> = [];
    vi.stubGlobal("fetch", async (input: RequestInfo | URL, init?: RequestInit) => {
      seen.push({ url: String(input), ifNoneMatch: new Headers(init?.headers).get("If-None-Match") });
      return new Response(null, { status: 304, headers: { ETag: '"v1"' } });
    });

    const res = await proxyDeployStatusById(
      "/api/dashboard/deploy",
      "dash-1",
      new Request("https://deploy.example.com/api/deploy/dash-1", { headers: { "If-None-Match": '"v1"' } }),
    );

    expect(seen).toHaveLength(1);
    expect(seen[0].url).toMatch(/\/api\/dashboard\/deploy\/dash-1$/);
    expect(seen[0].ifNoneMatch).toBe('"v1"');
    expect(res.status).toBe(304);
    expect(res.headers.get("etag")).toBe('"v1"');
    expect(await res.text()).toBe("");
  });

  it("passes a changed record back with its new ETag for the next poll", async () => {
    vi.stubGlobal("fetch", async () =>
      Response.json({ deploy_id: "dash-1", status: "building" }, { headers: { ETag: '"v2"' } }));

    const res = await proxyDeployStatusById(
      "/api/dashboard/deploy",
      "dash-1",
      new Request("https://deploy.example.com/api/deploy/dash-1"),
    );

    expect(res.status).toBe(200);
    expect(res.headers.get("etag")).toBe('"v2"');
    expect(((await res.json()) as { status: string }).status).toBe("building");
  });
});

describe("pollDeployRecord", () => {
  it("sends the last validator and reports the job unchanged on 304", async () => {
    let sentIfNoneMatch: string | null = null;
    const result = await pollDeployRecord("/api/deploy/dash-1", '"v1"', (async (_input, init) => {
      sentIfNoneMatch = new Headers(init?.headers).get("If-None-Match");
      return new Response(null, { status: 304 });
    }) as typeof fetch);

    expect(sentIfNoneMatch).toBe('"v1"');
    expect(result).toEqual({ kind: "unchanged" });
  });

  it("omits the validator before the first record and returns the new one with it", async () => {
    let sentIfNoneMatch: string | null = "unset";
    const result = await pollDeployRecord<{ status: string }>("/api/deploy/dash-1", null, (async (_input, init) => {
      sentIfNoneMatch = new Headers(init?.headers).get("If-None-Match");
      return Response.json({ status: "ready" }, { headers: { ETag: '"v2"' } });
    }) as typeof fetch);

    expect(sentIfNoneMatch).toBeNull();
    expect(result).toEqual({ kind: "updated", record: { status: "ready" }, etag: '"v2"' });
  });

  it("reports a failed poll so the console keeps the last record and validator", async () => {
    const result = await pollDeployRecord("/api/deploy/dash-1", '"v1"', (async () =>
      new Response("Bad gateway", { status: 502 })) as typeof fetch);

    expect(result).toEqual({ kind: "failed" });
  });
});
