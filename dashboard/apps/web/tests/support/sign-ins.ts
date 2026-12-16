import type { SignInAccountActions } from "@/lib/dashboard/sign-in-accounts";
import type {
  EligibilitySignIn,
  ProviderAccount,
  SignIn,
  SignInLease,
  SignInLoginAttempt,
  SignInProvider,
} from "@/lib/sign-ins/types";

/** Synthetic Sign-in views in the shape the backend serves (spec section 9). None carries credential material. */

export const SIGN_IN_PROVIDERS: SignInProvider[] = [
  { id: "codex", title: "Codex", sharing: "exclusive" },
  { id: "claude", title: "Claude", sharing: "exclusive" },
  { id: "antigravity", title: "Antigravity", sharing: "shared" },
  { id: "opencode", title: "OpenCode", sharing: "shared" },
];

export const SIGN_IN_EXPIRY_EPOCH_SECONDS = Date.parse("2026-12-15T12:15:00Z") / 1000;

export function signIn(overrides: Partial<SignIn> = {}): SignIn {
  return {
    id: "s-1",
    name: "Sign-in 1",
    state: "ready",
    detail: "Ready",
    eligible: true,
    reason: "eligible",
    removal_pending: false,
    account_hint: null,
    login: null,
    leases: [],
    ...overrides,
  };
}

export function account(overrides: Partial<ProviderAccount> = {}): ProviderAccount {
  return {
    id: "a-1",
    provider: "codex",
    name: "Work",
    identity: "work@example.test",
    identity_label: "email",
    primary: true,
    removal_pending: false,
    sharing: "exclusive",
    sign_ins: [signIn()],
    ...overrides,
  };
}

/** An eligibility row on account `a-1` ("Account 1"). Its account reason follows the row unless overridden. */
export function eligibility(overrides: Partial<EligibilitySignIn> = {}): EligibilitySignIn {
  const row = {
    id: "s-1",
    account_id: "a-1",
    name: "Sign-in 1",
    eligible: true,
    reason: "eligible",
    state: "ready",
    account_name: "Account 1",
    ...overrides,
  };
  return { ...row, account_reason: overrides.account_reason ?? (row.eligible ? "eligible" : row.reason) };
}

export function lease(label: string, state: "active" | "held" = "active"): SignInLease {
  return { kind: "modal_sandbox", label, state, since: null, reason: null };
}

export function attempt(overrides: Partial<SignInLoginAttempt> = {}): SignInLoginAttempt {
  return {
    id: "t-1",
    status: "pending",
    detail: "Waiting for the provider",
    expires_at: SIGN_IN_EXPIRY_EPOCH_SECONDS,
    authorization_url: null,
    verification_url: null,
    user_code: null,
    error: null,
    ...overrides,
  };
}

/** The seed a test gives `createDashboard({ initial: { signInAccounts } })`: loaded, with no change in flight. */
export function loadedSignIns(accounts: ProviderAccount[]) {
  return { accounts, providers: SIGN_IN_PROVIDERS, loaded: true, error: "", busyId: null };
}

/** Action methods that do nothing, for server-rendering a card. Behaviour is tested on the store, not by clicking. */
export function noopActions(): SignInAccountActions {
  const accepted = async () => true;
  return {
    load: async () => undefined,
    start: () => () => undefined,
    createAccount: accepted,
    renameAccount: accepted,
    setPrimary: accepted,
    removeAccount: accepted,
    addSignIn: accepted,
    renameSignIn: accepted,
    removeSignIn: accepted,
    beginLogin: accepted,
    submitCode: accepted,
    cancelLogin: accepted,
    saveKey: accepted,
    check: accepted,
    recover: accepted,
    importModalVolumes: async () => null,
    clearError: () => undefined,
  };
}
