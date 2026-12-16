import { z } from "zod";

/**
 * Public Sign-in views as the Factory Backend serves them (spec section 9). No view carries a credential,
 * token, attempt secret or key: an OpenCode Sign-in shows only its `account_hint`.
 *
 * Unknown strings still parse (state, reason, lease state) so a backend that adds a value renders its raw
 * text rather than failing the whole list.
 */

export const SignInLeaseSchema = z.object({
  kind: z.string(),
  label: z.string(),
  state: z.string(),
  since: z.number().nullish(),
  reason: z.string().nullish(),
});
export type SignInLease = z.infer<typeof SignInLeaseSchema>;

/** A login attempt's public view. `expires_at` is epoch seconds from the backend clock. */
export const SignInLoginAttemptSchema = z.object({
  id: z.string(),
  status: z.string(),
  detail: z.string().nullish(),
  expires_at: z.union([z.number(), z.string()]).nullish(),
  authorization_url: z.string().nullish(),
  verification_url: z.string().nullish(),
  user_code: z.string().nullish(),
  error: z.string().nullish(),
});
export type SignInLoginAttempt = z.infer<typeof SignInLoginAttemptSchema>;

export const SignInSchema = z.object({
  id: z.string(),
  name: z.string(),
  state: z.string(),
  detail: z.string().nullish(),
  eligible: z.boolean(),
  reason: z.string(),
  removal_pending: z.boolean(),
  account_hint: z.string().nullish(),
  login: SignInLoginAttemptSchema.nullish(),
  leases: z.array(SignInLeaseSchema),
});
export type SignIn = z.infer<typeof SignInSchema>;

export const ProviderAccountSchema = z.object({
  id: z.string(),
  provider: z.string(),
  name: z.string(),
  identity: z.string().nullish(),
  identity_label: z.string().nullish(),
  primary: z.boolean(),
  removal_pending: z.boolean(),
  sharing: z.string(),
  sign_ins: z.array(SignInSchema),
});
export type ProviderAccount = z.infer<typeof ProviderAccountSchema>;

export const SignInProviderSchema = z.object({
  id: z.string(),
  title: z.string(),
  sharing: z.string(),
});
export type SignInProvider = z.infer<typeof SignInProviderSchema>;

export const SignInAccountsResponseSchema = z.object({
  accounts: z.array(ProviderAccountSchema),
  providers: z.array(SignInProviderSchema).default([]),
});
export type SignInAccountsResponse = z.infer<typeof SignInAccountsResponseSchema>;

/**
 * One row of `GET /api/sign-ins/eligibility`: a launch or automation choice and why it is or is not available.
 * `account_name` is the row's Provider Account and `account_reason` that account's aggregate (`eligible` when any of its
 * Sign-ins is). An older backend reports neither, so both read as "".
 */
export const EligibilitySignInSchema = z.object({
  id: z.string(),
  account_id: z.string(),
  name: z.string(),
  eligible: z.boolean(),
  reason: z.string(),
  state: z.string(),
  account_name: z.string().catch(""),
  account_reason: z.string().catch(""),
});
export type EligibilitySignIn = z.infer<typeof EligibilitySignInSchema>;

export const EligibilityResponseSchema = z.object({
  sign_ins: z.array(EligibilitySignInSchema),
});

/**
 * The per-Provider line a launch response reports (spec section 15). `sign_in_id` and `name` are null when none was leased.
 * A launch that selects accounts reports one line per account, primary first. The account fields, `primary` and
 * `instance_id` are absent on an older backend and null on a Provider with no lease.
 */
export const LaunchSignInLineSchema = z.object({
  provider: z.string(),
  sign_in_id: z.string().nullable(),
  name: z.string().nullable(),
  reason: z.string().nullable(),
  account_id: z.string().nullish(),
  account_name: z.string().nullish(),
  primary: z.boolean().nullish(),
  instance_id: z.string().nullish(),
});
export type LaunchSignInLine = z.infer<typeof LaunchSignInLineSchema>;

/** Login attempts still holding their Sign-in: the poll keeps them moving and the list shows them as "Signing in". */
export const ACTIVE_LOGIN_STATUSES: readonly string[] = ["starting", "pending", "saving"];

export function isActiveLogin(attempt: SignInLoginAttempt | null | undefined): boolean {
  return Boolean(attempt && ACTIVE_LOGIN_STATUSES.includes(attempt.status));
}

/** Providers whose Sign-in takes a pasted key and has no browser login (spec section 7). */
const KEY_ENTRY_PROVIDERS: ReadonlySet<string> = new Set(["opencode"]);

export function usesBrowserLogin(provider: string): boolean {
  return !KEY_ENTRY_PROVIDERS.has(provider);
}

/**
 * One Modal Volume slot the upgrade import looked at: its provider and volume name, and the account or reason it
 * produced. The backend returns names and counts only; a field it adds that is not listed here is dropped on parse.
 */
export const ModalImportItemSchema = z.object({
  provider: z.string(),
  volume: z.string(),
  /** The identity the saved login belongs to, on imported and already-present slots. */
  account: z.string().nullish(),
  /** Why the slot was not imported, on skipped slots. */
  reason: z.string().nullish(),
});
export type ModalImportItem = z.infer<typeof ModalImportItemSchema>;

export const ModalImportReportSchema = z.object({
  imported: z.array(ModalImportItemSchema).default([]),
  already_present: z.array(ModalImportItemSchema).default([]),
  skipped: z.array(ModalImportItemSchema).default([]),
  counts: z
    .object({
      imported: z.number().int().nonnegative(),
      already_present: z.number().int().nonnegative(),
      skipped: z.number().int().nonnegative(),
    })
    .default({ imported: 0, already_present: 0, skipped: 0 }),
});
export type ModalImportReport = z.infer<typeof ModalImportReportSchema>;
