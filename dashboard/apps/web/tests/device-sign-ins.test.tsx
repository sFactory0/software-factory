import { afterEach, describe, expect, it, vi } from "vitest";
import { DeviceSignInSchema, ProviderManifestSchema } from "@dashboard/types";
import { deviceSignInsApi } from "@/lib/device-sign-ins-api";
import { renderToStaticMarkup } from "react-dom/server";
import { DeviceSignInCard, DeviceSignInsSection } from "@/components/device-sign-ins-section";

const device = {
  id: "device-1", environment_id: "env-1", name: "Laptop", status: "ready", error: null,
  approval_code: null, access_url: null, instances: [{ instance_id: "codex-1", name: "Codex", managed: true, signed_in: true, account: "operator@example.com" }],
  attempt: null, revocation_status: null, updated_at: "2026-12-06T00:00:00Z",
};

afterEach(() => vi.unstubAllGlobals());

describe("device sign-in API contract", () => {
  it("accepts contract fields and rejects unknown fields", () => {
    expect(DeviceSignInSchema.parse(device).instances[0].account).toBe("operator@example.com");
    expect(() => DeviceSignInSchema.parse({ ...device, private_key: "must-not-appear" })).toThrow();
  });

  it("keeps older provider manifests valid while parsing the capability when present", () => {
    const oldManifest = [{ id: "codex", title: "Codex", sharing: "exclusive", quota: true, automation: true }];
    expect(ProviderManifestSchema.parse(oldManifest)[0].device_signin).toBeUndefined();
    expect(ProviderManifestSchema.parse([{ ...oldManifest[0], device_signin: true }])[0].device_signin).toBe(true);
  });

  it("sends a login only on an explicit call and uses the required instance/replace fields", async () => {
    const fetchMock = vi.fn().mockImplementation(() => Promise.resolve(Response.json(device)));
    vi.stubGlobal("fetch", fetchMock);
    await deviceSignInsApi.login("device / 1", "codex-1", true);
    expect(fetchMock).toHaveBeenCalledTimes(1);
    expect(fetchMock).toHaveBeenCalledWith("/api/device-sign-ins/device%20%2F%201/login", expect.objectContaining({
      method: "POST", body: JSON.stringify({ instance_id: "codex-1", replace: true }),
    }));
  });

  it("binds callback completion to the explicit attempt and removal to the device", async () => {
    const fetchMock = vi.fn().mockImplementation(() => Promise.resolve(Response.json(device)));
    vi.stubGlobal("fetch", fetchMock);
    await deviceSignInsApi.complete("device-1", "attempt-7", "http://localhost/callback?code=abc");
    expect(fetchMock.mock.calls[0][0]).toBe("/api/device-sign-ins/device-1/complete");
    expect(JSON.parse(fetchMock.mock.calls[0][1].body as string)).toEqual({ attempt_id: "attempt-7", callback_url: "http://localhost/callback?code=abc" });
    await deviceSignInsApi.remove("device-1");
    expect(fetchMock.mock.calls[1]).toMatchObject(["/api/device-sign-ins/device-1", { method: "DELETE" }]);
  });

  it("requires explicit managed Codex sign-out confirmation in the request", async () => {
    const fetchMock = vi.fn().mockImplementation(() => Promise.resolve(Response.json(device)));
    vi.stubGlobal("fetch", fetchMock);
    await deviceSignInsApi.signOut("device-1", "codex-1");
    expect(fetchMock).toHaveBeenCalledWith("/api/device-sign-ins/device-1/sign-out", expect.objectContaining({
      method: "POST", body: JSON.stringify({ instance_id: "codex-1", confirmed: true }),
    }));
  });
});

describe("Device Sign-ins section", () => {
  it("renders an independent, responsive T3 Connect section with explicit discovery", () => {
    const html = renderToStaticMarkup(<DeviceSignInsSection />);
    expect(html).toContain("Device Sign-ins");
    expect(html).toContain("T3 Connect devices");
    expect(html).toContain("Fast or Ultrafast");
    expect(html).toContain("min-h-10 w-full");
    expect(html).toContain("Connecting a device does not enable agent linking");
  });

  it.each(["waiting_for_approval", "offline", "unsupported"])("allows removal from %s before a managed instance is available", (status) => {
    const row = DeviceSignInSchema.parse({ ...device, status, instances: [] });
    const html = renderToStaticMarkup(<DeviceSignInCard device={row} onAction={() => {}} />);
    expect(html).toContain(">Remove from Factory</button>");
  });

  it("permits an explicit retry of an interrupted attempt and hides its old authorization link", () => {
    const row = DeviceSignInSchema.parse({ ...device, instances: [{ ...device.instances[0], signed_in: false }], attempt: {
      id: "old-attempt", instance_id: "codex-1", phase: "interrupted",
      authorization_url: "https://auth.openai.com/old-flow", expires_at: null, error: null,
    } });
    const html = renderToStaticMarkup(<DeviceSignInCard device={row} onAction={() => {}} />);
    expect(html).toContain(">Sign in to Codex</button>");
    expect(html).not.toMatch(/<button[^>]*\sdisabled(?:=|\s|>)[^>]*>Sign in to Codex/);
    expect(html).not.toContain("https://auth.openai.com/old-flow");
  });

  it("never turns a malformed authorization URL into an executable link", () => {
    const row = DeviceSignInSchema.parse({ ...device, attempt: {
      id: "attempt", instance_id: "codex-1", phase: "waiting", authorization_url: "javascript:alert(1)",
      expires_at: null, error: null,
    } });
    const html = renderToStaticMarkup(<DeviceSignInCard device={row} onAction={() => {}} />);
    expect(html).not.toContain("javascript:");
    expect(html).toContain("Authorization callback URL");
  });
});
