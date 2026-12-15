import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { AccountCard } from "@/components/sign-ins/account-card";
import { createSignInApi } from "@/lib/sign-ins/api";
import { OPENCODE_CONSOLE_URL } from "@/lib/provider-links";
import { account, lease, noopActions, signIn } from "./support/sign-ins";

/** OpenCode's Sign-in is a key, not a browser login. Its card shows only the key's last characters. */
const opencode = (signIns: ReturnType<typeof signIn>[]) =>
  account({ id: "a-oc", provider: "opencode", name: "OpenCode Go", identity: null, identity_label: null, sharing: "shared", sign_ins: signIns });
const render = (card: ReturnType<typeof account>, busy = false) =>
  renderToStaticMarkup(createElement(AccountCard, { account: card, actions: noopActions(), busy }));

describe("OpenCode key Sign-in", () => {
  it("offers a key form with no browser sign-in, and saves it under Save key", () => {
    const html = render(opencode([signIn({ name: "Go key", state: "unsigned", detail: "Not signed in", eligible: false, reason: "not_ready" })]));
    expect(html).toContain("OpenCode Go API key");
    expect(html).toContain(">Save key<");
    expect(html).not.toContain(">Sign in<");
    expect(html).not.toContain("Sign in again");
    expect(html).not.toContain("Cancel sign-in");
    expect(html).not.toContain("Authorization code");
  });

  it("uses the key input for entry only: a password field that never echoes a value", () => {
    const html = render(opencode([signIn({ id: "s-key", name: "Go key", state: "unsigned", eligible: false, reason: "not_ready" })]));
    const keyInput = html.match(/<input[^>]*id="key-s-key"[^>]*>/)?.[0] ?? "";
    expect(keyInput).toContain('type="password"');
    expect(keyInput).toMatch(/autocomplete="off"/i);
    expect(keyInput).not.toMatch(/\svalue="[^"]+"/);
  });

  it("shows only the saved key's last characters, and offers Replace key once one is saved", () => {
    const html = render(opencode([signIn({ name: "Go key", state: "ready", account_hint: "wxyz" })]));
    expect(html).toContain("Saved key ends in");
    expect(html).toContain("wxyz");
    expect(html).toContain(">Replace key<");
    expect(html).toContain(">Check<");
    expect(html).toContain("The key is verified with OpenCode before it is saved and is never shown again.");
  });

  it("states a key the provider rejected as sign-in required and offers Replace key", () => {
    const html = render(opencode([signIn({ name: "Go key", state: "sign_in_required", account_hint: "wxyz", detail: "Sign-in required" })]));
    expect(html).toContain("Sign-in required");
    expect(html).toContain(">Replace key<");
  });

  it("offers no Sign-in removal of its own: removing the account removes the key", () => {
    const html = render(opencode([signIn({ name: "Go key", state: "ready", account_hint: "wxyz" })]));
    expect(html).not.toContain("Remove Sign-in");
    expect(html).toContain("Remove account");
  });

  it("links to the OpenCode console for a new key, and shows a leased key under its consumer", () => {
    const html = render(opencode([signIn({ name: "Go key", state: "ready", account_hint: "wxyz", leases: [lease("Sandbox oc")] })]));
    expect(html).toContain(`href="${OPENCODE_CONSOLE_URL}"`);
    expect(html).toContain("Shared by 1 consumer");
    expect(html).toContain("In use by Sandbox oc");
  });
});

describe("OpenCode key requests", () => {
  it("sends the key once, as a PUT of the Sign-in's credentials, and returns nothing that carries it", async () => {
    const calls: Array<{ path: string; init?: RequestInit }> = [];
    const api = createSignInApi(async (path, init) => {
      calls.push({ path, init });
      return Response.json({ id: "a-oc" }, { status: 200 });
    });
    await api.saveKey("s-oc", "not-a-real-key");
    expect(calls).toHaveLength(1);
    expect(calls[0].path).toBe("/api/sign-in-accounts/sign-ins/s-oc/credentials");
    expect(calls[0].init?.method).toBe("PUT");
    expect(JSON.parse(String(calls[0].init?.body))).toEqual({ key: "not-a-real-key" });
  });

  it("surfaces the backend's refusal of a key with its message", async () => {
    const api = createSignInApi(async () => Response.json({ detail: "The key was rejected by OpenCode." }, { status: 400 }));
    await expect(api.saveKey("s-oc", "not-a-real-key")).rejects.toThrow("The key was rejected by OpenCode.");
  });
});
