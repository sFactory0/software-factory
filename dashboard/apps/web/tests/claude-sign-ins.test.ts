import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { AccountCard } from "@/components/sign-ins/account-card";
import { account, attempt, lease, noopActions, signIn } from "./support/sign-ins";

const render = (card: ReturnType<typeof account>) =>
  renderToStaticMarkup(createElement(AccountCard, { account: card, actions: noopActions(), busy: false }));

const claude = (signIns: ReturnType<typeof signIn>[], overrides: Partial<ReturnType<typeof account>> = {}) =>
  account({ id: "a-claude", provider: "claude", name: "Claude Work", identity: "claude@example.test", sign_ins: signIns, ...overrides });

describe("Claude Provider Account card", () => {
  it("asks for the code#state the Anthropic page returns while the login waits for it", () => {
    const html = render(claude([signIn({
      state: "unsigned", detail: "Signing in", eligible: false, reason: "login_in_progress",
      login: attempt({ status: "pending", authorization_url: "https://claude.example.test/oauth/authorize" }),
    })]));
    expect(html).toContain("Open Claude sign-in ↗");
    expect(html).toContain("Authorization code (code#state)");
    expect(html).toContain("Complete sign-in");
    expect(html).toContain("Cancel sign-in");
    expect(html).toContain('type="password"');
    expect(html).not.toContain("Enter this code on the provider&#x27;s page.");
  });

  it("shows the login as verifying once the code is accepted, with no cancel action", () => {
    const html = render(claude([signIn({
      state: "unsigned", detail: "Verifying", eligible: false, reason: "login_in_progress",
      login: attempt({ status: "saving" }),
    })]));
    expect(html).toContain("Verifying and saving the Claude sign-in…");
    expect(html).not.toContain("Complete sign-in");
    expect(html).not.toContain("Cancel sign-in");
  });

  it("says a login that expired kept the previous credentials and can be started again", () => {
    const html = render(claude([signIn({
      state: "ready",
      login: attempt({ status: "expired", detail: "Login expired. Start a new login." }),
    })]));
    expect(html).toContain("Last sign-in: expired · Login expired. Start a new login.");
    expect(html).toContain("Sign in again");
  });

  it("offers Sign in for an unsigned Claude Sign-in and no pasted code before a login starts", () => {
    const html = render(claude([signIn({ state: "unsigned", detail: "Not signed in", eligible: false, reason: "not_ready" })]));
    expect(html).toContain(">Sign in<");
    expect(html).not.toContain("Authorization code (code#state)");
  });

  it("lists a Claude Sign-in leased to a sandbox under its consumer label, and allows no login meanwhile", () => {
    const html = render(claude([signIn({ leases: [lease("Sandbox claude-a")], eligible: false, reason: "all_in_use" })]));
    expect(html).toContain("In use by Sandbox claude-a");
    expect(html).not.toContain(">Sign in again<");
    expect(html).not.toContain(">Sign in<");
  });
});
