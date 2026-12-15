import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { AccountCard } from "@/components/sign-ins/account-card";
import { REMOVAL_COPY } from "@/lib/sign-ins/labels";
import { account, attempt, lease, noopActions, signIn } from "./support/sign-ins";

const render = (card: ReturnType<typeof account>) =>
  renderToStaticMarkup(createElement(AccountCard, { account: card, actions: noopActions(), busy: false }));

/** Antigravity accounts are shared: each card holds exactly one Sign-in that any number of consumers use at once. */
const antigravity = (signIns: ReturnType<typeof signIn>[], overrides: Partial<ReturnType<typeof account>> = {}) =>
  account({
    id: "a-agy",
    provider: "antigravity",
    name: "Google Work",
    identity: "agy@example.test",
    identity_label: "email",
    sharing: "shared",
    sign_ins: signIns,
    ...overrides,
  });

describe("Antigravity shared account card", () => {
  it("shows one shared Sign-in with its consumer count, and offers no second Sign-in", () => {
    const html = render(antigravity([signIn({
      name: "Shared",
      leases: [lease("Sandbox one"), lease("Automation run 7")],
      eligible: true,
      reason: "eligible",
    })]));
    expect(html).toContain("Shared by 2 consumers");
    expect(html).toContain("In use by Sandbox one");
    expect(html).toContain("In use by Automation run 7");
    expect(html).not.toContain(">Add sign-in<");
    expect(html).not.toContain("A second Sign-in can be added");
  });

  it("offers Sign in again and a check for a shared Sign-in with saved credentials and no lease", () => {
    const html = render(antigravity([signIn({ name: "Shared", state: "ready" })]));
    expect(html).toContain(">Sign in again<");
    expect(html).toContain(">Check<");
  });

  it("asks for the authorization code or the final browser URL while the Google sign-in waits", () => {
    const html = render(antigravity([signIn({
      name: "Shared", state: "unsigned", detail: "Signing in", eligible: false, reason: "login_in_progress",
      login: attempt({ status: "pending", authorization_url: "https://accounts.google.example.test/o/oauth2/auth" }),
    })]));
    expect(html).toContain("Open Antigravity sign-in ↗");
    expect(html).toContain("Authorization code or final browser URL");
    expect(html).toContain("Complete sign-in");
    expect(html).toContain("Cancel sign-in");
  });

  it("tells the operator a Sign-in that needs sign-in again keeps its name and says so", () => {
    const html = render(antigravity([signIn({ name: "Shared", state: "sign_in_required", detail: "Sign-in required" })]));
    expect(html).toContain("Sign-in required");
    expect(html).toContain(">Sign in again<");
  });

  it("removes the card with the removal copy, and offers no separate Sign-in removal for a shared Sign-in", () => {
    const html = render(antigravity([signIn({ name: "Shared" })]));
    expect(html).toContain("Remove account");
    expect(html).toContain("Its Sign-ins are removed with it.");
    expect(html).toContain(REMOVAL_COPY.replace(/'/g, "&#x27;"));
    expect(html).not.toContain("Remove Sign-in");
  });

  it("states a removal pending card and offers no rename, primary, or removal on it", () => {
    const html = render(antigravity([signIn({ name: "Shared", removal_pending: true, eligible: false, reason: "removal_pending" })], { removal_pending: true }));
    expect(html).toContain("Removal pending");
    expect(html).not.toContain("Remove account");
    expect(html).not.toContain("Rename account");
    expect(html).not.toContain("Set primary");
  });
});
