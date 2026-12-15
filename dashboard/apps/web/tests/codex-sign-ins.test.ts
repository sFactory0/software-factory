import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { AccountCard } from "@/components/sign-ins/account-card";
import { RECOVER_HINT, RECOVER_WARNING, REMOVAL_COPY } from "@/lib/sign-ins/labels";
import { account, attempt, lease, noopActions, signIn } from "./support/sign-ins";

/** The renderer escapes the apostrophe in the removal copy, so the copy is counted in its escaped form. */
const RENDERED_REMOVAL_COPY = REMOVAL_COPY.replace(/'/g, "&#x27;");

const render = (card: ReturnType<typeof account>, busy = false) =>
  renderToStaticMarkup(createElement(AccountCard, { account: card, actions: noopActions(), busy }));

const codex = (signIns: ReturnType<typeof signIn>[], overrides: Partial<ReturnType<typeof account>> = {}) =>
  account({ provider: "codex", name: "Codex Work", sign_ins: signIns, ...overrides });

describe("Codex Provider Account card", () => {
  it("offers Sign in for an unsigned Sign-in and Sign in again once it has credentials", () => {
    const unsigned = render(codex([signIn({ state: "unsigned", detail: "Not signed in", eligible: false, reason: "not_ready" })]));
    expect(unsigned).toContain("Not signed in");
    expect(unsigned).toContain(">Sign in<");
    expect(unsigned).not.toContain("Sign in again");

    const ready = render(codex([signIn({ state: "ready" })]));
    expect(ready).toContain(">Sign in again<");
    expect(ready).toContain(">Check<");
  });

  it("shows the lease label of an exclusive Sign-in and withholds a login until the lease ends", () => {
    const html = render(codex([signIn({ leases: [lease("Sandbox repo-a")], eligible: false, reason: "all_in_use" })]));
    expect(html).toContain("In use by Sandbox repo-a");
    expect(html).toContain("Sign in again after the current sandbox or run finishes.");
    expect(html).not.toContain(">Sign in again<");
  });

  it("offers Add sign-in on an exclusive card only after its identity is verified", () => {
    const verified = render(codex([signIn()], { identity: "work@example.test" }));
    expect(verified).toContain(">Add sign-in<");

    const unverified = render(codex([signIn({ state: "unsigned", detail: "Not signed in", eligible: false, reason: "not_ready" })], { identity: null, identity_label: null }));
    expect(unverified).not.toContain(">Add sign-in<");
    expect(unverified).toContain("A second Sign-in can be added once this account&#x27;s first sign-in is verified.");
    expect(unverified).toContain("Identity appears after the first sign-in is verified.");
  });

  it("shows the device code and a cancel action while a Codex login is pending", () => {
    const html = render(codex([signIn({
      state: "unsigned", detail: "Signing in", eligible: false, reason: "login_in_progress",
      login: attempt({ status: "pending", verification_url: "https://auth.openai.example.test/device", user_code: "WXYZ-2345" }),
    })]));
    expect(html).toContain("WXYZ-2345");
    expect(html).toContain("Open Codex sign-in ↗");
    expect(html).toContain("Enter this code on the provider&#x27;s page.");
    expect(html).toContain("Cancel sign-in");
    expect(html).toContain("Signing in");
    expect(html).not.toContain(">Sign in<");
  });

  it("hides the cancel action while the attempt is verifying the credentials", () => {
    const html = render(codex([signIn({
      state: "unsigned", detail: "Verifying", eligible: false, reason: "login_in_progress",
      login: attempt({ status: "saving" }),
    })]));
    expect(html).toContain("Verifying and saving the Codex sign-in…");
    expect(html).not.toContain("Cancel sign-in");
  });

  it("reports a failed login and keeps the previous credentials available to sign in again", () => {
    const html = render(codex([signIn({
      state: "ready",
      login: attempt({ status: "failed", error: "The device code expired before it was entered.", detail: "Login failed" }),
    })]));
    expect(html).toContain("Last sign-in: failed");
    expect(html).toContain("The device code expired before it was entered.");
    expect(html).toContain(">Sign in again<");
  });

  it("Recover appears only for an unknown held Sign-in, with the warning that the stored copy may be older", () => {
    const held = render(codex([signIn({ state: "unknown", detail: "Unknown (held until recovered)", eligible: false, reason: "unknown_held", leases: [lease("Sandbox two", "held")] })]));
    expect(held).toContain(">Recover<");
    expect(held).toContain(RECOVER_HINT);
    expect(held).toContain(RECOVER_WARNING);
    expect(held).toContain("Held by Sandbox two");
    expect(held).not.toContain(">Sign in<");

    const ready = render(codex([signIn({ state: "ready" })]));
    expect(ready).not.toContain(">Recover<");
    expect(ready).not.toContain(RECOVER_WARNING);
  });

  it("prints the removal copy inside Remove Sign-in and Remove account, and says the last Sign-in takes the account with it", () => {
    const single = render(codex([signIn()]));
    expect(single).toContain("Remove Sign-in");
    expect(single).toContain("Remove account");
    expect(single.split(RENDERED_REMOVAL_COPY)).toHaveLength(3);
    expect(single).toContain("Removing the last Sign-in removes this account.");

    const pair = render(codex([signIn(), signIn({ id: "s-2", name: "Sign-in 2" })]));
    expect(pair.split(RENDERED_REMOVAL_COPY)).toHaveLength(4);
    expect(pair).not.toContain("Removing the last Sign-in removes this account.");
  });

  it("says a removal pending Sign-in takes no login, check or new lease, and offers no further removal", () => {
    const html = render(codex([signIn({ removal_pending: true, state: "ready", eligible: false, reason: "removal_pending" })]));
    expect(html).toContain("Removal pending");
    expect(html).not.toContain(">Sign in again<");
    expect(html).not.toContain(">Check<");
    expect(html).not.toContain("Remove Sign-in");
  });

  it("offers Set primary only on a card that is not already primary", () => {
    expect(render(codex([signIn()], { primary: true }))).not.toContain("Set primary");
    expect(render(codex([signIn()], { primary: false }))).toContain("Set primary");
  });

  it("renders the account identity and the Sign-in state, never a credential", () => {
    const html = render(codex([signIn({ account_hint: null })], { identity: "work@example.test", identity_label: "email" }));
    expect(html).toContain("email: work@example.test");
    for (const secret of ["access_token", "refresh_token", "auth.json", "id_token", "PRIVATE KEY"]) {
      expect(html).not.toContain(secret);
    }
  });

  it("disables every action while another change is in flight", () => {
    const html = render(codex([signIn()]), true);
    expect(html).toContain("disabled");
  });
});
