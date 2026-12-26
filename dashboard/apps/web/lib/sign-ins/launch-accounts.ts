import { z } from "zod";
import { PROVIDER_UI_LIST, providerLabel } from "@/lib/provider-ui";
import { reasonLabel } from "./labels";
import { AUTOMATIC } from "./selection";
import type { EligibilitySignIn } from "./types";

/**
 * The launch forms' Provider Account choice. Automatic leases the first eligible account of a Provider (today's
 * behavior). Select accounts leases each checked account in its own provider instance; the first checked account in
 * account order is the sandbox default.
 */

/** One Provider Account as a launch form lists it: its name, and whether and why it can be leased now. */
export interface LaunchAccount {
  id: string;
  name: string;
  /** `eligible`, or the reason the account cannot be leased now (`all_in_use`, `none_configured`, ...). */
  reason: string;
  /** The state of the Sign-in that gave `reason`; tells a `not_ready` Sign-in apart. */
  state: string;
  eligible: boolean;
}

/** A Provider's accounts, grouped by `account_id` in first-seen order, which is account order. */
export function groupAccounts(entries: readonly EligibilitySignIn[]): LaunchAccount[] {
  const rowsByAccount = new Map<string, EligibilitySignIn[]>();
  for (const entry of entries) {
    const group = rowsByAccount.get(entry.account_id);
    if (group) group.push(entry);
    else rowsByAccount.set(entry.account_id, [entry]);
  }
  return [...rowsByAccount].map(([id, rows]) => accountOf(id, rows));
}

function accountOf(id: string, rows: readonly EligibilitySignIn[]): LaunchAccount {
  const first = rows[0];
  const eligibleRow = rows.find((row) => row.eligible);
  // An older backend reports no account_reason: derive the aggregate the backend would have sent.
  const reported = rows.find((row) => row.account_reason)?.account_reason ?? "";
  const reason = reported || (eligibleRow ? "eligible" : first.reason);
  const stateRow = rows.find((row) => row.reason === reason) ?? first;
  return {
    id,
    name: first.account_name || first.name,
    reason,
    state: stateRow.state,
    eligible: reason === "eligible",
  };
}

/** The Automatic option's text: names the account it would lease now, or says none is eligible. */
export function automaticAccountLabel(accounts: readonly LaunchAccount[]): string {
  const first = accounts.find((account) => account.eligible);
  return first ? `Automatic (${first.name})` : "Automatic (no account is eligible now)";
}

/** The first checked account in account order: the sandbox default, marked Primary. */
export function primaryAccountId(accounts: readonly LaunchAccount[], accountIds: readonly string[]): string | null {
  return accounts.find((account) => accountIds.includes(account.id))?.id ?? null;
}

/** The checked ids in account order. An id no account lists sorts last, in the order it was checked. */
export function orderAccountIds(accountIds: readonly string[], accounts: readonly LaunchAccount[]): string[] {
  const rank = new Map(accounts.map((account, index) => [account.id, index]));
  const position = (accountId: string) => rank.get(accountId) ?? Number.MAX_SAFE_INTEGER;
  return [...new Set(accountIds)].sort((a, b) => position(a) - position(b));
}

/** A launch form's choice for one Provider. `accountIds` keeps the checks while Automatic is showing. */
export interface LaunchSignInChoice {
  mode: "automatic" | "accounts";
  accountIds: string[];
}

export function automaticLaunchChoice(): LaunchSignInChoice {
  return { mode: "automatic", accountIds: [] };
}

/** Every Provider starts on Automatic, so a launch needs no choice to proceed. */
export function automaticLaunchChoices(providers: readonly string[]): Record<string, LaunchSignInChoice> {
  return Object.fromEntries(providers.map((provider) => [provider, automaticLaunchChoice()]));
}

/** Checks or unchecks one account. Checks keep the order they were made in; the payload sorts them into account order. */
export function setLaunchAccount(choice: LaunchSignInChoice, accountId: string, checked: boolean): LaunchSignInChoice {
  const others = choice.accountIds.filter((id) => id !== accountId);
  return { ...choice, accountIds: checked ? [...others, accountId] : others };
}

/** One Provider's `sign_ins` value: Automatic, or the checked account ids in account order. */
export type LaunchSignInValue = typeof AUTOMATIC | string[];

export type LaunchSignInPlan =
  | { ok: true; sign_ins: Record<string, LaunchSignInValue> }
  | { ok: false; issues: Record<string, string> };

/**
 * Whether a Provider's eligibility read answered with no saved Sign-in. Such a Provider has no launch row and launches
 * with Automatic. The read publishes answers only after it finishes without error, so while it is pending or has failed
 * no Provider has an answer, and none counts as having no Sign-in.
 */
export function hasNoSavedSignIn(
  eligibility: Readonly<Record<string, readonly EligibilitySignIn[] | undefined>>,
  provider: string,
): boolean {
  const rows = eligibility[provider];
  return rows !== undefined && rows.length === 0;
}

/**
 * The `sign_ins` a launch sends, or the inline message for each Provider with no account checked (the launch is
 * blocked). A form nobody touched sends "automatic" for every Provider, as it always has. A Provider with no saved
 * Sign-in sends "automatic" whatever its choice, so an account checked before it disappeared never reaches the launch.
 */
export function buildLaunchSignIns(
  choices: Readonly<Record<string, LaunchSignInChoice>>,
  eligibility: Readonly<Record<string, readonly EligibilitySignIn[] | undefined>>,
): LaunchSignInPlan {
  const signIns: Record<string, LaunchSignInValue> = {};
  const issues: Record<string, string> = {};
  for (const [provider, choice] of Object.entries(choices)) {
    if (choice.mode === "automatic" || hasNoSavedSignIn(eligibility, provider)) {
      signIns[provider] = AUTOMATIC;
    } else if (choice.accountIds.length === 0) {
      issues[provider] = `Check at least one ${providerLabel(provider)} account, or choose Automatic.`;
    } else {
      signIns[provider] = orderAccountIds(choice.accountIds, groupAccounts(eligibility[provider] ?? []));
    }
  }
  return Object.keys(issues).length > 0 ? { ok: false, issues } : { ok: true, sign_ins: signIns };
}

const SignInUnavailableSchema = z.object({
  code: z.literal("sign_in_unavailable"),
  message: z.string().catch(""),
  provider: z.string(),
  account_id: z.string().nullish(),
  account_name: z.string().nullish(),
  reason: z.string().nullish(),
});
const ErrorBodySchema = z.object({ detail: z.unknown() });
const DetailMessageSchema = z.object({ message: z.string() });

/**
 * Why a launch did not start. `account`: a selected account cannot be leased (HTTP 409, `sign_in_unavailable`), so the
 * form shows the message beside that Provider and keeps every selection. `message`: any other error text.
 */
export type LaunchRefusal =
  | {
      kind: "account";
      provider: string;
      accountId: string | null;
      accountName: string | null;
      reason: string | null;
      message: string;
    }
  | { kind: "message"; message: string };

/** Reads a failed launch's answer tolerantly: `detail` is the refused-account object, or text. */
export function launchRefusal(status: number, body: unknown, fallback: string): LaunchRefusal {
  const detail = ErrorBodySchema.safeParse(body).data?.detail;
  if (status === 409) {
    const refused = SignInUnavailableSchema.safeParse(detail);
    if (refused.success && PROVIDER_UI_LIST.some((entry) => entry.id === refused.data.provider)) {
      const { provider, account_id, account_name, reason, message } = refused.data;
      return {
        kind: "account",
        provider,
        accountId: account_id ?? null,
        accountName: account_name ?? null,
        reason: reason ?? null,
        message: message.trim() || unavailableMessage(provider, account_name, reason),
      };
    }
  }
  if (typeof detail === "string" && detail.trim()) return { kind: "message", message: detail };
  const text = DetailMessageSchema.safeParse(detail);
  if (text.success && text.data.message.trim()) return { kind: "message", message: text.data.message };
  return { kind: "message", message: fallback };
}

function unavailableMessage(
  provider: string,
  accountName: string | null | undefined,
  reason: string | null | undefined,
): string {
  const account = accountName ? ` ${accountName}` : "";
  const why = reason ? ` (${reasonLabel(reason)})` : "";
  return `The selected ${providerLabel(provider)} account${account} is unavailable${why}.`;
}
