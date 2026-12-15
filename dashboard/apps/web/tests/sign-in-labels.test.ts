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
import { addAutomationModel, isTaskEnableable, selectionUsable } from "@/lib/dashboard/automations";
import { automaticChoice, automaticLabel, isUsable, signInOptionLabel } from "@/lib/sign-ins/selection";
import type { AutomationModelChoice, AutomationSignIn, AutomationTask } from "@/lib/dashboard/automations";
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

describe("Automatic and usable Sign-ins in automation choices", () => {
  const usable: AutomationSignIn = { ...eligibility({ id: "s-free", name: "Work" }), provider: "codex" };
  const busy: AutomationSignIn = { ...eligibility({ id: "s-busy", name: "Spare", eligible: false, reason: "all_in_use" }), provider: "codex" };
  const removing: AutomationSignIn = { ...eligibility({ id: "s-gone", name: "Old", eligible: false, reason: "removal_pending" }), provider: "codex" };
  const held: AutomationSignIn = { ...eligibility({ id: "s-held", name: "Held", eligible: false, reason: "unknown_held", state: "unknown" }), provider: "codex" };

  it("counts a busy Sign-in as usable, and a Sign-in being removed or held as not", () => {
    expect(isUsable(usable)).toBe(true);
    expect(isUsable(busy)).toBe(true);
    expect(isUsable(removing)).toBe(false);
    expect(isUsable(held)).toBe(false);
  });

  it("leases the first eligible Sign-in on Automatic, and names it", () => {
    expect(automaticChoice([busy, usable])?.id).toBe("s-free");
    expect(automaticChoice([busy])).toBeNull();
    expect(automaticLabel([busy, usable])).toBe("Automatic (Work)");
    expect(automaticLabel([busy])).toBe("Automatic (no Sign-in is eligible now)");
  });

  it("accepts Automatic when any usable Sign-in serves the Provider, and a named one only when it is usable", () => {
    expect(selectionUsable({ provider: "codex", sign_in_id: null }, [held, busy])).toBe(true);
    expect(selectionUsable({ provider: "codex", sign_in_id: null }, [held, removing])).toBe(false);
    expect(selectionUsable({ provider: "codex", sign_in_id: "s-busy" }, [busy])).toBe(true);
    expect(selectionUsable({ provider: "codex", sign_in_id: "s-held" }, [held])).toBe(false);
    expect(selectionUsable({ provider: "claude", sign_in_id: null }, [usable])).toBe(false);
  });

  it("enables a task only when readiness passes and every choice has a usable Sign-in", () => {
    const models: AutomationTask["models"] = [{ provider: "codex", sign_in_id: null, model: "m", options: {} }];
    const task = { prompt: "Fix it", readiness: { ready: true, detail: "" }, models } as unknown as AutomationTask;
    expect(isTaskEnableable(task, [busy])).toBe(true);
    expect(isTaskEnableable(task, [held])).toBe(false);
    expect(isTaskEnableable({ ...task, readiness: { ready: false, detail: "" } } as AutomationTask, [usable])).toBe(false);
    expect(isTaskEnableable({ ...task, prompt: " " } as AutomationTask, [usable])).toBe(false);
  });

  it("adds a model on Automatic, preferring a Provider with a usable Sign-in", () => {
    const models: AutomationModelChoice[] = [
      { provider: "claude", model: "claude-m", label: "Claude", option_key: "effort", options: ["low"], default_option: "low" },
      { provider: "codex", model: "codex-m", label: "Codex", option_key: "reasoningEffort", options: ["low"], default_option: "low" },
    ];
    const claudeOnly: AutomationSignIn = { ...eligibility({ id: "s-claude", name: "Claude" }), provider: "claude" };
    // Codex is listed first but its only Sign-in is being removed, so Claude, with a usable Sign-in, is chosen.
    expect(addAutomationModel([], models, [removing, claudeOnly])).toEqual([
      { provider: "claude", sign_in_id: null, model: "claude-m", options: { effort: "low" } },
    ]);
    expect(addAutomationModel([], models, [])).toEqual([]);
  });
});
