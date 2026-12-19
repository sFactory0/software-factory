"use client";

import {
  AUTOMATIC,
  automaticLabel,
  signInOptionLabel,
  type SignInChoice,
} from "@/lib/sign-ins/selection";
import type { EligibilitySignIn } from "@/lib/sign-ins/types";

/**
 * One Provider's Sign-in choice: Automatic, then each eligible Sign-in, then each ineligible one disabled with its reason.
 * `entries` is null while the eligibility read is pending or failed; `pendingLabel` says which.
 */
export function SignInSelect({
  id,
  label,
  providerTitle,
  entries,
  pendingLabel,
  value,
  disabled,
  onChange,
}: {
  id: string;
  label: string;
  providerTitle: string;
  entries: readonly EligibilitySignIn[] | null;
  pendingLabel: string;
  value: SignInChoice;
  disabled: boolean;
  onChange: (choice: SignInChoice) => void;
}) {
  const known = entries ?? [];
  const eligible = known.filter((entry) => entry.eligible);
  const unavailable = known.filter((entry) => !entry.eligible);
  // A stored choice whose Sign-in was removed still shows, so the form does not silently switch to Automatic.
  const missing = value !== AUTOMATIC && entries !== null && !known.some((entry) => entry.id === value);

  return (
    <div className="min-w-0 space-y-1">
      <label htmlFor={id} className="block text-xs font-medium text-ink">
        {label}
      </label>
      <select
        id={id}
        value={value}
        disabled={disabled || entries === null}
        onChange={(event) => onChange(event.target.value)}
        className="w-full min-w-0 rounded-lg border border-hairline bg-canvas px-3 py-2 text-base text-ink focus:outline-none focus:ring-2 focus:ring-primary/30 disabled:opacity-60 sm:text-sm"
      >
        <option value={AUTOMATIC}>{entries === null ? pendingLabel : automaticLabel(known)}</option>
        {eligible.map((entry) => (
          <option key={entry.id} value={entry.id}>
            {signInOptionLabel(entry)}
          </option>
        ))}
        {unavailable.map((entry) => (
          <option key={entry.id} value={entry.id} disabled>
            {signInOptionLabel(entry)}
          </option>
        ))}
        {missing && (
          <option value={value} disabled>
            Saved Sign-in is no longer available
          </option>
        )}
      </select>
      {entries !== null && known.length === 0 && (
        <p className="text-xs text-muted">{`No ${providerTitle} Sign-in is saved. Automatic leaves this Provider for manual sign-in.`}</p>
      )}
    </div>
  );
}
