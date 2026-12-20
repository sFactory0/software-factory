import { describe, expect, it } from "vitest";
import {
  attemptExpiresIso,
  canAddSignIn,
  canCheck,
  canRecover,
  canSetPrimary,
  canStartLogin,
  eligibilityText,
  hasSavedCredentials,
  leaseLabel,
  reasonLabel,
  signInStatus,
} from "@/lib/sign-ins/labels";
import { automaticChoice, automaticLabel, signInOptionLabel } from "@/lib/sign-ins/selection";
import { account, attempt, eligibility, lease, signIn, SIGN_IN_EXPIRY_EPOCH_SECONDS } from "./support/sign-ins";

describe("Sign-in state badge", () => {
  it.each([
    ["removal pending", signIn({ removal_pending: true, state: "ready" }), "exclusive", "Removal pending"],
    ["a login in progress", signIn({ state: "unsigned", login: attempt({ status: "pending" }) }), "exclusive", "Signing in"],
    ["an unknown held Sign-in", signIn({ state: "unknown" }), "exclusive", "Unknown (held)"],
    ["a Sign-in that needs sign-in", signIn({ state: "sign_in_required" }), "exclusive", "Sign-in required"],
    ["a Sign-in never signed in", signIn({ state: "unsigned" }), "exclusive", "Not signed in"],
    ["a ready Sign-in with no lease", signIn({ state: "ready" }), "exclusive", "Ready"],
    ["an exclusive Sign-in in use", signIn({ leases: [lease("Sandbox a")] }), "exclusive", "In use by Sandbox a"],
    ["a shared Sign-in with one consumer", signIn({ leases: [lease("Run 1")] }), "shared", "Shared by 1 consumer"],
    ["a shared Sign-in with two consumers", signIn({ leases: [lease("Run 1"), lease("Run 2")] }), "shared", "Shared by 2 consumers"],
  ])("labels %s", (_case, sign, sharing, label) => {
    expect(signInStatus(sign, sharing).label).toBe(label);
  });

  it("gives a removal pending Sign-in the warning tone even while it is in use", () => {
    expect(signInStatus(signIn({ removal_pending: true, leases: [lease("Sandbox a")] }), "exclusive").tone).toBe("warning");
  });

  it("words a lease as in use or held", () => {
    expect(leaseLabel(lease("Sandbox a"))).toBe("In use by Sandbox a");
    expect(leaseLabel(lease("Sandbox b", "held"))).toBe("Held by Sandbox b");
  });
});

describe("Eligibility reasons", () => {
  it.each([
    ["all_in_use", "In use by a running sandbox or run"],
    ["login_in_progress", "Signing in now"],
    ["unknown_held", "Unknown until an operator recovers it"],
    ["removal_pending", "Being removed"],
    ["none_configured", "No Sign-in configured"],
    ["not_found", "Sign-in not found"],
  ])("words the %s reason", (reason, text) => {
    expect(reasonLabel(reason)).toBe(text);
    expect(eligibilityText(eligibility({ eligible: false, reason }))).toBe(text);
  });

  it("tells a not-ready Sign-in apart by its state", () => {
    expect(eligibilityText(eligibility({ eligible: false, reason: "not_ready", state: "unsigned" }))).toBe("Not signed in");
    expect(eligibilityText(eligibility({ eligible: false, reason: "not_ready", state: "sign_in_required" }))).toBe("Sign-in required");
  });

  it("words an eligible Sign-in as eligible and shows no reason for it in its option", () => {
    expect(eligibilityText(eligibility())).toBe("Eligible");
    expect(signInOptionLabel(eligibility({ name: "Work" }))).toBe("Work");
    expect(signInOptionLabel(eligibility({ name: "Spare", eligible: false, reason: "all_in_use" }))).toBe("Spare · In use by a running sandbox or run");
  });
});

describe("What an operator may do to a Sign-in or account", () => {
  it("starts a login only when nothing holds the Sign-in", () => {
    expect(canStartLogin(signIn({ state: "unsigned" }))).toBe(true);
    expect(canStartLogin(signIn({ state: "ready", leases: [lease("Sandbox a")] }))).toBe(false);
    expect(canStartLogin(signIn({ state: "ready", removal_pending: true }))).toBe(false);
    expect(canStartLogin(signIn({ state: "unknown" }))).toBe(false);
    expect(canStartLogin(signIn({ state: "unsigned", login: attempt({ status: "pending" }) }))).toBe(false);
  });

  it("checks and re-logs in only Sign-ins that hold saved credentials", () => {
    expect(hasSavedCredentials(signIn({ state: "ready" }))).toBe(true);
    expect(hasSavedCredentials(signIn({ state: "sign_in_required" }))).toBe(true);
    expect(hasSavedCredentials(signIn({ state: "unsigned" }))).toBe(false);
    expect(canCheck(signIn({ state: "unsigned" }))).toBe(false);
    expect(canCheck(signIn({ state: "ready", removal_pending: true }))).toBe(false);
  });

  it("recovers only an unknown held Sign-in", () => {
    expect(canRecover(signIn({ state: "unknown" }))).toBe(true);
    expect(canRecover(signIn({ state: "ready" }))).toBe(false);
  });

  it("adds a Sign-in only to an exclusive card whose identity is verified", () => {
    expect(canAddSignIn(account({ sharing: "exclusive", identity: "a@example.test" }))).toBe(true);
    expect(canAddSignIn(account({ sharing: "exclusive", identity: null }))).toBe(false);
    expect(canAddSignIn(account({ sharing: "shared", identity: "a@example.test" }))).toBe(false);
    expect(canAddSignIn(account({ sharing: "exclusive", identity: "a@example.test", removal_pending: true }))).toBe(false);
  });

  it("sets primary on a card that is neither primary nor being removed", () => {
    expect(canSetPrimary(account({ primary: false }))).toBe(true);
    expect(canSetPrimary(account({ primary: true }))).toBe(false);
    expect(canSetPrimary(account({ primary: false, removal_pending: true }))).toBe(false);
  });

  it("reads a login's expiry from the backend's epoch seconds, or an ISO string", () => {
    expect(attemptExpiresIso(attempt({ expires_at: SIGN_IN_EXPIRY_EPOCH_SECONDS }))).toBe("2026-12-15T12:15:00.000Z");
    expect(attemptExpiresIso(attempt({ expires_at: "2026-12-15T12:15:00Z" }))).toBe("2026-12-15T12:15:00.000Z");
    expect(attemptExpiresIso(attempt({ expires_at: "not a time" }))).toBeNull();
    expect(attemptExpiresIso(attempt({ expires_at: null }))).toBeNull();
  });
});
