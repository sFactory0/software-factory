import { describe, expect, it, vi } from "vitest";
import { StoreError, storeRequest, storeSettings } from "@/lib/store-client";

const environment = {
  SECRETS_API_ORIGIN: "https://api.example.test/secrets-api/",
  SECRETS_API_PUBLIC_ORIGIN: "https://api.example.test/secrets-api",
  WEB_UI_USERNAME: "admin",
  WEB_UI_PASSWORD: "operator-pass",
};

describe("storeSettings", () => {
  it("fails closed and names what is missing", () => {
    expect(() => storeSettings({ ...environment, SECRETS_API_ORIGIN: undefined })).toThrow(StoreError);
    expect(() => storeSettings({ ...environment, WEB_UI_PASSWORD: undefined })).toThrow("WEB_UI_USERNAME");
  });

  it("trims trailing slashes and encodes the operator login", () => {
    const settings = storeSettings(environment);
    expect(settings.origin).toBe("https://api.example.test/secrets-api");
    expect(settings.authorization).toBe(`Basic ${btoa("admin:operator-pass")}`);
  });
});

describe("storeRequest", () => {
  it("sends the login, the query and the JSON body, and never caches", async () => {
    const fetchImpl = vi.fn(async () => Response.json({ ok: true }));
    const result = await storeRequest<{ ok: boolean }>(
      "/api/changes",
      { method: "POST", body: { recipient: "age1x" }, query: { limit: 5 } },
      { fetchImpl, environment },
    );

    expect(result).toEqual({ ok: true });
    const [url, init] = fetchImpl.mock.calls[0] as unknown as [URL, RequestInit];
    expect(String(url)).toBe("https://api.example.test/secrets-api/api/changes?limit=5");
    expect((init.headers as Record<string, string>).Authorization).toBe(`Basic ${btoa("admin:operator-pass")}`);
    expect(init.body).toBe(JSON.stringify({ recipient: "age1x" }));
    expect(init.cache).toBe("no-store");
  });

  it("turns a refusal into a StoreError with its detail and current revision", async () => {
    const fetchImpl = vi.fn(async () => Response.json({ detail: "The record changed since it was read.", current_revision: 4 }, { status: 409 }));
    await expect(storeRequest("/api/x", { method: "PUT" }, { fetchImpl, environment })).rejects.toMatchObject({
      status: 409,
      message: "The record changed since it was read.",
      currentRevision: 4,
    });
  });

  it("keeps a status-only message when the refusal has no JSON body", async () => {
    const fetchImpl = vi.fn(async () => new Response("<html>bad gateway</html>", { status: 502 }));
    await expect(storeRequest("/api/x", {}, { fetchImpl, environment })).rejects.toMatchObject({
      status: 502,
      message: "The Secrets Store API answered 502.",
      currentRevision: null,
    });
  });
});
