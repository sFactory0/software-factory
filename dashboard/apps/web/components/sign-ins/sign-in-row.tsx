"use client";

import type { SignInAccountActions } from "@/lib/dashboard/sign-in-accounts";
import { providerLabel } from "@/lib/provider-ui";
import {
  RECOVER_HINT,
  RECOVER_WARNING,
  canCheck,
  canRecover,
  canStartLogin,
  hasSavedCredentials,
  leaseLabel,
  signInStatus,
  type SignInTone,
} from "@/lib/sign-ins/labels";
import { isActiveLogin, usesBrowserLogin, type ProviderAccount, type SignIn } from "@/lib/sign-ins/types";
import { KeyForm } from "./key-form";
import { LoginProgress } from "./login-progress";
import { RemoveDisclosure, RenameDisclosure, primaryButton, secondaryButton } from "./disclosures";

const TONE: Record<SignInTone, string> = {
  ready: "text-success",
  active: "text-primary-active",
  warning: "text-warning",
  error: "text-error",
  muted: "text-muted",
};

/**
 * One Sign-in of a card: its state badge, detail, lease labels, and the actions its state allows. The backend refuses
 * the same cases (a login during use, a removal pending), so the buttons that would fail are not offered.
 */
export function SignInRow({
  account,
  sign,
  actions,
  busy,
}: {
  account: ProviderAccount;
  sign: SignIn;
  actions: SignInAccountActions;
  busy: boolean;
}) {
  const title = providerLabel(account.provider);
  const status = signInStatus(sign, account.sharing);
  const attempt = sign.login ?? null;
  const exclusive = account.sharing === "exclusive";
  const lastSignIn = account.sign_ins.length === 1;

  return (
    <li aria-label={`${sign.name} Sign-in`} className="min-w-0 space-y-3 rounded-lg border border-hairline bg-canvas p-3">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <h4 className="min-w-0 break-words font-medium">{sign.name}</h4>
        <span className={`shrink-0 text-sm font-medium ${TONE[status.tone]}`}>{status.label}</span>
      </div>
      {sign.detail && <p className="break-words text-sm text-muted">{sign.detail}</p>}
      {sign.state === "unknown" && <p className="text-sm text-error">{RECOVER_HINT}</p>}
      {sign.leases.length > 0 && (
        <ul aria-label={`${sign.name} leases`} className="space-y-1 text-xs text-muted">
          {sign.leases.map((lease, index) => (
            <li key={`${lease.kind}-${index}`}>{leaseLabel(lease)}</li>
          ))}
        </ul>
      )}

      {usesBrowserLogin(account.provider) ? (
        <div className="space-y-2">
          {attempt && (
            <LoginProgress
              provider={account.provider}
              title={title}
              attempt={attempt}
              busy={busy}
              onCancel={() => void actions.cancelLogin(sign.id)}
              onSendCode={(code) => actions.submitCode(sign.id, code)}
            />
          )}
          {!isActiveLogin(attempt) && !sign.removal_pending && canStartLogin(sign) && (
            <button type="button" disabled={busy} onClick={() => void actions.beginLogin(sign.id)} className={primaryButton}>
              {hasSavedCredentials(sign) ? "Sign in again" : "Sign in"}
            </button>
          )}
          {!isActiveLogin(attempt) && !sign.removal_pending && !canStartLogin(sign) && sign.state !== "unknown" && (
            <p className="text-xs text-muted">Sign in again after the current sandbox or run finishes.</p>
          )}
        </div>
      ) : (
        !sign.removal_pending && <KeyForm sign={sign} busy={busy} onSave={(key) => actions.saveKey(sign.id, key)} />
      )}

      {canRecover(sign) && <p className="text-xs text-muted">{RECOVER_WARNING}</p>}
      <div className="flex flex-wrap gap-2">
        {canRecover(sign) && (
          <button type="button" disabled={busy} onClick={() => void actions.recover(sign.id)} className={secondaryButton}>
            Recover
          </button>
        )}
        {!sign.removal_pending && canCheck(sign) && (
          <button type="button" disabled={busy} onClick={() => void actions.check(sign.id)} className={secondaryButton}>
            Check
          </button>
        )}
        {!sign.removal_pending && (
          <RenameDisclosure
            label="Rename Sign-in"
            currentName={sign.name}
            disabled={busy}
            onSave={(name) => actions.renameSignIn(sign.id, name)}
          />
        )}
        {exclusive && !sign.removal_pending && (
          <RemoveDisclosure
            label="Remove Sign-in"
            confirmLabel="Confirm removal"
            note={lastSignIn ? "Removing the last Sign-in removes this account." : undefined}
            disabled={busy}
            onConfirm={() => actions.removeSignIn(sign.id)}
          />
        )}
      </div>
    </li>
  );
}
