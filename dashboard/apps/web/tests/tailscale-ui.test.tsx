import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, describe, expect, it, vi } from "vitest";
import { TailscaleDeviceSchema, TailscaleScanSchema, TailscaleStatusSchema } from "@dashboard/types";
import { tailscaleApi } from "@/lib/tailscale-api";
import { trustedDevicesApi } from "@/lib/trusted-devices-api";
import { TailscaleCard, TailscaleConnectForm } from "@/components/settings/tailscale-card";
import type { TailscaleState } from "@/hooks/use-tailscale";

const host = {
  installed: true, connected: true, id: "n-host", hostname: "factory", dns_name: "factory.tail.ts.net",
  os: "linux", addresses: ["100.64.0.5"], version: "1.80.0", tailnet: "tail.ts.net",
  tags: ["tag:factory-host"], key_expiry: "2027-06-10T00:00:00Z", auth_url: null,
  backend_state: "Running", error: null, checked_at: "2026-12-12T10:00:00Z",
};

const status = { host, scanned_at: "2026-12-12T10:00:00Z" };

const device = {
  id: "n123", node_id: "n123", name: "studio", hostname: "studio", dns_name: "studio.tail.ts.net",
  os: "linux", addresses: ["100.64.0.9"], tags: ["tag:laptop"], user: "owner@example.com",
  last_seen: "2026-12-12T10:00:00Z", expired: false, key_expiry: "2027-06-10T00:00:00Z",
  online: true, route: "direct", relay: null, is_factory_host: false, trusted_device_id: null, status: "ready",
};

function state(overrides: Partial<TailscaleState> = {}): TailscaleState {
  return {
    status: TailscaleStatusSchema.parse(status),
    scanResult: null,
    loading: false,
    busy: null,
    error: null,
    checkHost: vi.fn(),
    installHost: vi.fn(),
    loginHost: vi.fn(),
    joinHost: vi.fn(),
    scan: vi.fn(),
    ...overrides,
  };
}

function render(value: TailscaleState, devices: Parameters<typeof TailscaleCard>[0]["devices"] = []) {
  return renderToStaticMarkup(createElement(TailscaleCard, {
    state: value,
    devices,
    connecting: false,
    onConnect: vi.fn(async () => true),
  } as Parameters<typeof TailscaleCard>[0]));
}

afterEach(() => vi.unstubAllGlobals());

describe("Tailscale API contract", () => {
  it("accepts the host and scan shapes and rejects a returned secret", () => {
    expect(TailscaleStatusSchema.parse(status).host.connected).toBe(true);
    expect(() => TailscaleStatusSchema.parse({ ...status, client_secret: "must-not-appear" })).toThrow();
    const scan = TailscaleScanSchema.parse({ host, devices: [device], scanned_at: status.scanned_at });
    expect(scan.devices[0].status).toBe("ready");
    expect(() => TailscaleDeviceSchema.parse({ ...device, machine_key: "secret" })).toThrow();
  });

  it("sends only the operator's fields for sign-in, join, and scan", async () => {
    const fetchMock = vi.fn().mockImplementation(() => Promise.resolve(Response.json(status)));
    vi.stubGlobal("fetch", fetchMock);
    await tailscaleApi.loginHost("factory", "tag:factory-host");
    expect(fetchMock).toHaveBeenCalledWith("/api/trusted-devices/tailscale/host/login", expect.objectContaining({
      method: "POST",
      body: JSON.stringify({ hostname: "factory", tag: "tag:factory-host" }),
    }));

    fetchMock.mockImplementation(() => Promise.resolve(Response.json(status)));
    await tailscaleApi.joinHost("tskey-auth-one", "factory-node");
    expect(JSON.parse(fetchMock.mock.calls[1][1].body as string)).toEqual({
      auth_key: "tskey-auth-one", hostname: "factory-node",
    });

    fetchMock.mockImplementation(() => Promise.resolve(Response.json({ host, devices: [device], scanned_at: status.scanned_at })));
    await tailscaleApi.scan();
    expect(fetchMock.mock.calls[2][0]).toBe("/api/trusted-devices/tailscale/scan");
  });

  it("connects a scanned device by its T3 user and asks the device for a T3Code link", async () => {
    const trusted = {
      id: "device-1", name: "Studio", environment_id: "env-1",
      platform: { os: "linux", arch: "x64", server_version: "0.1.15", hostname: "studio" },
      status: "pending", access_state: "pending", error: null, tailscale: null, connection: null,
      access: { factory_host: false, github: false, organization: null, host: null, user: null, port: null },
      last_checked_at: null, last_action: null,
      created_at: "2026-12-12T10:00:00Z", updated_at: "2026-12-12T10:00:00Z",
    };
    const available = {
      factory_host: true, github: true, organization: null, host: null, user: null, port: null,
      public_origin: "https://factory.example.com",
    };
    const fetchMock = vi.fn()
      .mockResolvedValueOnce(Response.json({ device: trusted, available }))
      .mockResolvedValueOnce(Response.json({
        id: "link-1", url: "https://studio.example.com/pair#token=once", status: "active",
        label: "Trusted Device Pairing", created_at: "2026-12-12T10:00:00Z", expires_at: "2026-12-13T10:00:00Z",
      }));
    vi.stubGlobal("fetch", fetchMock);
    await trustedDevicesApi.connect("n123", "owner");
    expect(fetchMock.mock.calls[0][0]).toBe("/api/trusted-devices/tailscale/connect");
    expect(JSON.parse(fetchMock.mock.calls[0][1].body as string)).toEqual({ device_id: "n123", user: "owner" });
    const created = await trustedDevicesApi.t3Link("device-1");
    expect(fetchMock.mock.calls[1][0]).toBe("/api/trusted-devices/device-1/t3-links");
    expect(created.status).toBe("active");
  });
});

describe("Tailscale setup card", () => {
  it("shows browser sign-in and no OAuth client fields", () => {
    const signInHost = { ...host, connected: false, tags: [], backend_state: "NeedsLogin", checked_at: "2026-12-12T10:00:00Z" };
    const html = render(state({ status: TailscaleStatusSchema.parse({ host: signInHost, scanned_at: null }) }));
    expect(html).toContain("Tailscale network");
    expect(html).toContain("Join the Factory Host");
    expect(html).toContain("Sign in with Tailscale");
    expect(html).toContain("Tailnet tag (recommended)");
    expect(html).toContain("Recommended tailnet policy");
    expect(html).toContain("tag:trusted-device");
    expect(html).toContain("autogroup:member");
    expect(html).toContain("tcp:3775");
    expect(html).toContain('id="settings-tailscale-copy-policy"');
    expect(html).not.toContain("OAuth client");
    expect(html).not.toContain("devices:core:read");
  });

  it("links to the Tailscale sign-in URL once the host has started sign-in", () => {
    const pending = { ...host, connected: false, tags: [], backend_state: "NeedsLogin", auth_url: "https://login.tailscale.com/a/abc123" };
    const html = render(state({ status: TailscaleStatusSchema.parse({ host: pending, scanned_at: null }) }));
    expect(html).toContain('id="settings-tailscale-sign-in"');
    expect(html).toContain("https://login.tailscale.com/a/abc123");
    expect(html).toContain("Advanced: use an auth key instead");
  });

  it("warns when a connected host has no tailnet tag and stays quiet when it is tagged", () => {
    const untagged = { ...host, tags: [] };
    const warning = render(state({ status: TailscaleStatusSchema.parse({ host: untagged, scanned_at: null }) }));
    expect(warning).toContain("This Factory Host is signed in as your user.");

    const tagged = render(state({ status: TailscaleStatusSchema.parse({ host, scanned_at: null }) }));
    expect(tagged).not.toContain("This Factory Host is signed in as your user.");
    expect(tagged).toContain("Tags: tag:factory-host");
  });

  it("renders scanned devices with Connect only for an online, unconnected device", () => {
    const connected = { ...device, id: "n456", node_id: "n456", name: "desk", hostname: "desk", addresses: ["100.64.0.10"], trusted_device_id: "record-1", status: "connected" };
    const factory = { ...device, id: "n-host", node_id: "n-host", name: "factory", hostname: "factory", is_factory_host: true, status: "connected" };
    const offline = { ...device, id: "n789", node_id: "n789", name: "old", hostname: "old", online: false, status: "offline" };
    const html = render(
      state({ scanResult: TailscaleScanSchema.parse({ host, devices: [device, connected, factory, offline], scanned_at: status.scanned_at }) }),
      [{ id: "record-1", name: "desk", tailscale: { device_id: "n456", name: "desk", addresses: ["100.64.0.10"] } } as Parameters<typeof TailscaleCard>[0]["devices"][number]],
    );
    expect(html).toContain("Factory Host is on your tailnet");
    expect(html).toContain("studio");
    expect(html).toContain("Online");
    expect(html).toContain("Offline");
    expect(html).toContain('id="settings-tailscale-connect-n123"');
    expect(html).not.toContain('id="settings-tailscale-connect-n456"');
    expect(html).not.toContain('id="settings-tailscale-connect-n-host"');
    expect(html).not.toContain('id="settings-tailscale-connect-n789"');
    expect(html).toContain("This Factory Host");
  });

  it("keeps an error visible without hiding the scan results", () => {
    const html = render(state({
      scanResult: TailscaleScanSchema.parse({ host, devices: [device], scanned_at: status.scanned_at }),
      error: "The Pairing URL names 100.64.0.10, but Tailscale device studio is 100.64.0.9.",
    }));
    expect(html).toContain("The Pairing URL names");
    expect(html).toContain("studio");
  });

  it("connects a scanned device by its T3 user without a pasted Pairing URL", () => {
    const html = renderToStaticMarkup(createElement(TailscaleConnectForm, {
      device: TailscaleDeviceSchema.parse(device),
      connecting: false,
      onConnect: vi.fn(async () => true),
    }));
    expect(html).toContain("T3 Code user on studio");
    expect(html).toContain('value="owner"');
    expect(html).toContain("Connect device");
    expect(html).toContain("Device setup");
    expect(html).toContain("tag:trusted-device");
    expect(html).toContain("t3 up --lan");
    expect(html).not.toContain("Pairing URL from");
  });
});
