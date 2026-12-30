"use client";

import type { ProviderSharing } from "@/lib/provider-ui";
import { reasonLabel } from "@/lib/sign-ins/labels";
import {
  automaticAccountLabel,
  groupAccounts,
  primaryAccountId,
  setLaunchAccount,
  type LaunchSignInChoice,
} from "@/lib/sign-ins/launch-accounts";
import type { EligibilitySignIn } from "@/lib/sign-ins/types";

const CHOICE_ROW = "flex min-w-0 cursor-pointer select-none items-center gap-1.5 text-xs text-body";
const CONTROL = "rounded border-hairline text-primary focus:ring-0";

/**
 * One Provider's launch choice, following its Provider Registry sharing mode. An Exclusive Provider offers Automatic
 * or Select accounts with a checkbox per account. A Shared Provider shows direct account checkboxes with every
 * eligible account pre-checked and no Automatic choice. An account that cannot be leased shows its reason and stays
 * disabled unless it is checked, so a checked one can still be unchecked. `entries` is null while the eligibility
 * read is pending or failed; `pendingLabel` says which. `issue` is a message for this Provider (a refused launch),
 * shown beside its control.
 */
export function LaunchAccountPicker({
  id,
  label,
  sharing,
  entries,
  pendingLabel,
  choice,
  issue,
  disabled,
  onChange,
}: {
  id: string;
  label: string;
  sharing: ProviderSharing;
  entries: readonly EligibilitySignIn[] | null;
  pendingLabel: string;
  choice: LaunchSignInChoice;
  issue?: string;
  disabled: boolean;
  onChange: (choice: LaunchSignInChoice) => void;
}) {
  const accounts = entries === null ? [] : groupAccounts(entries);
  const listed = new Set(accounts.map((account) => account.id));
  // A checked account the list no longer shows stays visible, so the operator can see it and uncheck it.
  const unlisted = entries === null ? [] : choice.accountIds.filter((accountId) => !listed.has(accountId));
  const primary = primaryAccountId(accounts, choice.accountIds);
  const selecting = choice.mode === "accounts";
  const shared = sharing === "shared";

  const accountList = (
    <ul className="space-y-1.5">
      {accounts.map((account) => {
        const checked = choice.accountIds.includes(account.id);
        return (
          <li key={account.id}>
            <label className={`${CHOICE_ROW} flex-wrap`}>
              <input
                type="checkbox"
                checked={checked}
                disabled={!account.eligible && !checked}
                onChange={(event) => onChange(setLaunchAccount(choice, account.id, event.currentTarget.checked))}
                className={CONTROL}
              />
              <span className="font-medium text-ink">{account.name}</span>
              <span className="text-muted">{reasonLabel(account.reason, account.state)}</span>
              {account.id === primary && (
                <span className="rounded-md border border-hairline bg-canvas px-2 py-0.5 text-xs font-medium text-muted">
                  Primary
                </span>
              )}
            </label>
          </li>
        );
      })}
      {unlisted.map((accountId) => (
        <li key={accountId}>
          <label className={CHOICE_ROW}>
            <input
              type="checkbox"
              checked
              onChange={() => onChange(setLaunchAccount(choice, accountId, false))}
              className={CONTROL}
            />
            <span className="text-muted">Saved account is no longer available</span>
          </label>
        </li>
      ))}
    </ul>
  );

  return (
    <fieldset id={id} disabled={disabled} className="min-w-0 space-y-1.5">
      <legend className="text-xs font-medium text-ink">{label}</legend>
      {shared ? (
        entries === null ? <p className="text-xs text-muted">{pendingLabel}</p> : accountList
      ) : (
        <>
          <div className="flex flex-wrap gap-x-4 gap-y-1.5">
            <label className={CHOICE_ROW}>
              <input
                type="radio"
                name={`${id}-mode`}
                value="automatic"
                checked={!selecting}
                onChange={() => onChange({ ...choice, mode: "automatic" })}
                className={CONTROL}
              />
              <span>{entries === null ? pendingLabel : automaticAccountLabel(accounts)}</span>
            </label>
            <label className={CHOICE_ROW}>
              <input
                type="radio"
                name={`${id}-mode`}
                value="accounts"
                checked={selecting}
                onChange={() => onChange({ ...choice, mode: "accounts" })}
                className={CONTROL}
              />
              <span>Select accounts</span>
            </label>
          </div>
          {selecting && entries === null && <p className="text-xs text-muted">{pendingLabel}</p>}
          {selecting && entries !== null && accountList}
        </>
      )}
      {issue && <p role="alert" className="text-xs text-error">{issue}</p>}
    </fieldset>
  );
}
