"use client";

import type { SignInAccountActions } from "@/lib/dashboard/sign-in-accounts";
import { canAddSignIn, canSetPrimary, identityText } from "@/lib/sign-ins/labels";
import type { ProviderAccount } from "@/lib/sign-ins/types";
import { RemoveDisclosure, RenameDisclosure, secondaryButton } from "./disclosures";
import { SignInRow } from "./sign-in-row";

/**
 * One Provider Account card (spec section 2): its name and verified identity, its primary standing, the card actions,
 * and its Sign-ins. An exclusive card can add a Sign-in once its identity is verified (spec section 10).
 */
export function AccountCard({
  account,
  actions,
  busy,
}: {
  account: ProviderAccount;
  actions: SignInAccountActions;
  busy: boolean;
}) {
  return (
    <article aria-label={`${account.name} account`} className="min-w-0 space-y-4 rounded-xl border border-hairline bg-surface-soft p-4">
      <header className="min-w-0 space-y-1">
        <div className="flex flex-wrap items-center gap-2">
          <h3 className="min-w-0 break-words text-lg font-semibold">{account.name}</h3>
          {account.primary && (
            <span className="rounded-md border border-hairline bg-canvas px-2 py-0.5 text-xs font-medium text-muted">Primary</span>
          )}
          {account.removal_pending && (
            <span className="rounded-md border border-hairline bg-canvas px-2 py-0.5 text-xs font-medium text-warning">
              Removal pending
            </span>
          )}
        </div>
        <p className="break-words text-sm text-muted">{identityText(account)}</p>
      </header>

      {!account.removal_pending && (
        <div className="flex flex-wrap gap-2">
          {canSetPrimary(account) && (
            <button type="button" disabled={busy} onClick={() => void actions.setPrimary(account.id)} className={secondaryButton}>
              Set primary
            </button>
          )}
          <RenameDisclosure
            label="Rename account"
            currentName={account.name}
            disabled={busy}
            onSave={(name) => actions.renameAccount(account.id, name)}
          />
          <RemoveDisclosure
            label="Remove account"
            confirmLabel="Confirm removal"
            note="Its Sign-ins are removed with it."
            disabled={busy}
            onConfirm={() => actions.removeAccount(account.id)}
          />
        </div>
      )}

      <ul className="space-y-3">
        {account.sign_ins.map((sign) => (
          <SignInRow key={sign.id} account={account} sign={sign} actions={actions} busy={busy} />
        ))}
      </ul>

      {canAddSignIn(account) && (
        <button type="button" disabled={busy} onClick={() => void actions.addSignIn(account.id)} className={secondaryButton}>
          Add sign-in
        </button>
      )}
      {account.sharing === "exclusive" && !account.identity && !account.removal_pending && (
        <p className="text-xs text-muted">A second Sign-in can be added once this account&apos;s first sign-in is verified.</p>
      )}
    </article>
  );
}
