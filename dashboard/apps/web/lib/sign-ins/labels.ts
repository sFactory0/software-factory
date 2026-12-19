import { isActiveLogin, type EligibilitySignIn, type ProviderAccount, type SignIn, type SignInLease, type SignInLoginAttempt } from "./types";

/** Shown under a held Sign-in: spec section 11. */
export const RECOVER_HINT = "Recover after confirming the sandbox is gone";
/** Recover clears the held lease, so the stored copy may be older than the copy the sandbox or run had. */
export const RECOVER_WARNING =
  "Recovering clears the held lease. The stored copy may be older than the copy the sandbox or run used, so confirm it is gone first.";
/** The removal copy of spec section 11. It appears wherever an account or a Sign-in is removed. */
export const REMOVAL_COPY =
  "Removal waits for active sandboxes and runs to finish. Removing does not revoke the provider's access.";

export type SignInTone = "ready" | "active" | "warning" | "error" | "muted";

export interface SignInStatus {
  label: string;
  tone: SignInTone;
}

const REASON_LABELS: Record<string, string> = {
  eligible: "Eligible",
  all_in_use: "In use by a running sandbox or run",
  login_in_progress: "Signing in now",
  unknown_held: "Unknown until an operator recovers it",
  removal_pending: "Being removed",
  none_configured: "No Sign-in configured",
  not_found: "Sign-in not found",
};

/** A backend reason code in words. `state` tells `not_ready` apart: a Sign-in that needs sign-in or was never signed in. */
export function reasonLabel(reason: string | null | undefined, state?: string): string {
  if (!reason) return "No Sign-in leased";
  if (reason === "not_ready") return state === "sign_in_required" ? "Sign-in required" : "Not signed in";
  return REASON_LABELS[reason] ?? reason.replace(/_/g, " ");
}

/** The text a launch or automation form shows for one Sign-in: "Eligible", or why it is not. */
export function eligibilityText(entry: EligibilitySignIn): string {
  return entry.eligible ? "Eligible" : reasonLabel(entry.reason, entry.state);
}

const consumers = (count: number) => `${count} consumer${count === 1 ? "" : "s"}`;

/** The one state badge of a Sign-in, in the order spec section 11 lists its states. */
export function signInStatus(sign: SignIn, sharing: string): SignInStatus {
  if (sign.removal_pending) return { label: "Removal pending", tone: "warning" };
  if (isActiveLogin(sign.login)) return { label: "Signing in", tone: "active" };
  if (sign.state === "unknown") return { label: "Unknown (held)", tone: "error" };
  if (sign.state === "sign_in_required") return { label: "Sign-in required", tone: "error" };
  if (sign.state === "unsigned") return { label: "Not signed in", tone: "muted" };
  if (sign.state === "ready" && sign.leases.length > 0) {
    return sharing === "shared"
      ? { label: `Shared by ${consumers(sign.leases.length)}`, tone: "active" }
      : { label: `In use by ${sign.leases[0].label}`, tone: "active" };
  }
  if (sign.state === "ready") return { label: "Ready", tone: "ready" };
  return { label: sign.state, tone: "muted" };
}

/** A lease label as the backend names it: `label` is the consumer (a sandbox name, an automation run). */
export function leaseLabel(lease: SignInLease): string {
  return lease.state === "held" ? `Held by ${lease.label}` : `In use by ${lease.label}`;
}

/** A login starts only when nothing holds the Sign-in: no removal, no live attempt, no held state, no lease. */
export function canStartLogin(sign: SignIn): boolean {
  return !sign.removal_pending && !isActiveLogin(sign.login) && sign.state !== "unknown" && sign.leases.length === 0;
}

/** A Sign-in with saved credentials: the state a re-login, a check or a recovery applies to. */
export function hasSavedCredentials(sign: SignIn): boolean {
  return sign.state === "ready" || sign.state === "sign_in_required";
}

export function canCheck(sign: SignIn): boolean {
  return hasSavedCredentials(sign) && !sign.removal_pending && !isActiveLogin(sign.login);
}

export function canRecover(sign: SignIn): boolean {
  return sign.state === "unknown";
}

/** Only an exclusive card can hold a second Sign-in, and only after its identity is verified (spec section 5). */
export function canAddSignIn(account: ProviderAccount): boolean {
  return account.sharing === "exclusive" && Boolean(account.identity) && !account.removal_pending;
}

export function canSetPrimary(account: ProviderAccount): boolean {
  return !account.primary && !account.removal_pending;
}

export function identityText(account: ProviderAccount): string {
  if (!account.identity) return "Identity appears after the first sign-in is verified.";
  return `${account.identity_label ?? "Account"}: ${account.identity}`;
}

/** The moment a login attempt stops waiting, as ISO text. The backend sends epoch seconds; an ISO string also parses. */
export function attemptExpiresIso(attempt: SignInLoginAttempt): string | null {
  const value = attempt.expires_at;
  if (value === null || value === undefined) return null;
  const ms = typeof value === "number" ? value * 1000 : Date.parse(value);
  return Number.isFinite(ms) ? new Date(ms).toISOString() : null;
}
