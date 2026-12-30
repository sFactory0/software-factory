import { describe, expect, it } from "vitest";
import { consumeSseStream } from "@/lib/format";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { T3ConnectAccountControls } from "@/components/t3-connect-controls";
import { FreshSandboxModal } from "@/components/modals/fresh-sandbox-modal";
import { renderWithDashboard } from "./support/render";
import {
  EMPTY_T3_CONNECT,
  requestT3Connect,
  resolveT3ConnectLaunchChoice,
  resolveT3ConnectLaunchRequest,
  safeT3ConnectMessage,
  t3ConnectDefaultEnabled,
  t3ConnectNeedsPolling,
  t3ConnectSandboxPath,
  type T3ConnectView,
} from "@/lib/t3-connect";
import { T3ConnectDevicesResponseSchema, T3ConnectDeviceRemovalResponseSchema } from "@dashboard/types";

const inventory = { devices: [{ environment_id: "env-1", name: "host", linked_at: null, source: "external_host", sandbox_id: null, profile: null, link_status: null }], capacity: { registered_count: 1, occupied_slots: null, max_slots: 3, plan: "free", usage_known: false, limit_known: true }, fetched_at: "2026-12-01T00:00:00Z" };

const signedIn: T3ConnectView = {
  ...EMPTY_T3_CONNECT,
  status: "signed_in",
  account: { user_id: "user-1", email: "operator@example.test" },
};

describe("T3 Connect UI contract helpers", () => {
  it("validates device inventory and rejects fractional capacity counts", () => {
    expect(T3ConnectDevicesResponseSchema.safeParse(inventory).success).toBe(true);
    expect(T3ConnectDevicesResponseSchema.safeParse({ ...inventory, capacity: { ...inventory.capacity, registered_count: 1.5 } }).success).toBe(false);
  });

  it("validates the device removal response contract", () => {
    expect(T3ConnectDeviceRemovalResponseSchema.safeParse({ removed_environment_id: "env-1", source: "external_host", sandbox_id: null, account: signedIn, inventory, inventory_error: null }).success).toBe(true);
  });

  it("requests inventory and removes an encoded device id with safe error redaction", async () => {
    const originalFetch = globalThis.fetch;
    const calls: string[] = [];
    globalThis.fetch = async (input) => { calls.push(String(input)); return Response.json(inventory); };
    try {
      const { requestT3ConnectDevices, removeT3ConnectDevice } = await import("@/lib/t3-connect");
      await requestT3ConnectDevices();
      globalThis.fetch = async (input) => { calls.push(String(input)); return Response.json({ removed_environment_id: "env / 1", source: "external_host", sandbox_id: null, account: signedIn, inventory, inventory_error: null }); };
      await removeT3ConnectDevice("env / 1");
      expect(calls).toEqual(["/api/t3-connect/devices", "/api/t3-connect/devices/env%20%2F%201"]);
      globalThis.fetch = async () => Response.json({ detail: "refresh token: t3c_secret_abcdefghijklmnop" }, { status: 403 });
      await expect(removeT3ConnectDevice("env")).rejects.toThrow("credential");
    } finally { globalThis.fetch = originalFetch; }
  });
  it("defaults fresh T3 launches to unlinked even for a signed-in account", () => {
    expect(t3ConnectDefaultEnabled()).toBe(false);
    expect(resolveT3ConnectLaunchRequest(signedIn, false)).toBe(false);
    expect(resolveT3ConnectLaunchRequest(signedIn, true)).toBe(true);
    expect(resolveT3ConnectLaunchRequest(EMPTY_T3_CONNECT, true)).toBe(false);
    expect(resolveT3ConnectLaunchChoice(signedIn, null)).toBe(false);
    expect(resolveT3ConnectLaunchChoice(signedIn, false)).toBe(false);
    expect(resolveT3ConnectLaunchChoice(signedIn, true)).toBe(true);
    expect(resolveT3ConnectLaunchChoice(EMPTY_T3_CONNECT, true)).toBe(false);
  });

  it("renders Link to T3 Connect unchecked for a signed-in fresh launch and hides it when signed out", () => {
    const render = (view: T3ConnectView) => renderWithDashboard(createElement(FreshSandboxModal, {
      open: true,
      profiles: [],
      selectedProfile: "all",
      t3Connect: view,
      onClose: () => {},
      onToast: () => {},
      onLaunched: () => {},
    }));
    const signedInHtml = render(signedIn);
    const marker = "Link to T3 Connect";
    const at = signedInHtml.indexOf(marker);
    expect(at).toBeGreaterThan(-1);
    const label = signedInHtml.slice(signedInHtml.lastIndexOf("<label", at), signedInHtml.indexOf("</label>", at));
    expect(label).toContain('type="checkbox"');
    expect(label).not.toContain("checked");
    expect(render(EMPTY_T3_CONNECT)).not.toContain(marker);
  });

  it("polls pending sign-in and link lifecycle states, not stable state", () => {
    expect(t3ConnectNeedsPolling({ ...signedIn, attempt: { id: "a", status: "pending", verification_url: null, user_code: null, expires_at: null, error: null } })).toBe(true);
    expect(t3ConnectNeedsPolling({ ...signedIn, links: [{ sandbox_id: "sb", profile: null, name: null, status: "linking", desired: true, error_code: null, error: null, updated_at: "now" }] })).toBe(true);
    expect(t3ConnectNeedsPolling(signedIn)).toBe(false);
    expect(t3ConnectSandboxPath("id / one")).toBe("/api/sandboxes/id%20%2F%20one/t3-connect");
  });

  it("returns readable API errors without exposing credential text", async () => {
    const originalFetch = globalThis.fetch;
    globalThis.fetch = async () => Response.json({ detail: "refresh token: t3c_secret_abcdefghijklmnop" }, { status: 400 });
    try {
      await expect(requestT3Connect("/api/t3-connect")).rejects.toThrow("credential");
      await expect(requestT3Connect("/api/t3-connect")).rejects.not.toThrow("t3c_secret");
    } finally {
      globalThis.fetch = originalFetch;
    }
    expect(safeT3ConnectMessage("bad bearer token ABCDEF")).toBe("bad credential");
    expect(safeT3ConnectMessage("upstream rejected eyJabcdefgh.abcdefgh.abcdefgh")).toContain("[redacted credential]");
  });

  it("shows signed-in re-login and exposes account fetch failures accessibly", () => {
    const html = renderToStaticMarkup(createElement(T3ConnectAccountControls, {
      view: signedIn,
      busy: false,
      loadError: "Network unavailable",
      onLogin: () => {},
      onCancel: () => {},
      onDisconnect: () => {},
    }));
    expect(html).toContain("Re-login");
    expect(html).toContain("Unable to load account status");
    expect(html).toContain('role="alert"');
  });

  it("preserves the optional Connect result while validating launch stream events", async () => {
    const events: unknown[] = [];
    const link = { sandbox_id: "sb-1", profile: null, name: "box", status: "capacity",
      desired: true, error_code: "capacity", error: "machine limit", updated_at: "now" };
    const response = new Response(`data: ${JSON.stringify({ type: "done", response: {
      sandbox_id: "sb-1", app_name: "app", sandbox_name: "box", t3_connect: link,
    } })}\n\n`, {
      headers: { "Content-Type": "text/event-stream" },
    });
    await consumeSseStream(response, (event) => events.push(event));
    expect(events).toEqual([expect.objectContaining({ type: "done", response: expect.objectContaining({ t3_connect: link }) })]);
  });

  it("rejects malformed account status instead of rendering unvalidated data", async () => {
    const originalFetch = globalThis.fetch;
    globalThis.fetch = async () => Response.json({ status: "signed_in", access_token: "secret" });
    try {
      await expect(requestT3Connect("/api/t3-connect")).rejects.toThrow("invalid status");
    } finally {
      globalThis.fetch = originalFetch;
    }
  });
});
