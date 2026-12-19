"use client";

import { useEffect } from "react";
import { useSearchQuery } from "@/components/search-query";
import { useDashboardModules, useSignInAccounts } from "@/hooks/use-dashboard";
import { providerLabel } from "@/lib/provider-ui";
import { identityText, leaseLabel, reasonLabel, signInStatus, type SignInTone } from "@/lib/sign-ins/labels";
import type { ProviderAccount, SignIn } from "@/lib/sign-ins/types";

const TONE: Record<SignInTone, string> = {
  ready: "text-success",
  active: "text-primary-active",
  warning: "text-warning",
  error: "text-error",
  muted: "text-muted",
};

/** Whether a Sign-in can be leased now, and why not: the same eligibility the launch and automation forms show. */
function eligibilityLine(sign: SignIn): string {
  return sign.eligible ? "Eligible now" : reasonLabel(sign.reason, sign.state);
}

/**
 * The Provider Account cards behind the quota observations: each Sign-in with its state, its eligibility, and the
 * consumers that lease it. Quota numbers stay in the observations above; this section says which Sign-in holds them.
 */
export function QuotaSignInCards() {
  const { signInAccounts } = useDashboardModules();
  const view = useSignInAccounts();
  const { searchQuery } = useSearchQuery();

  useEffect(() => signInAccounts.start(), [signInAccounts]);

  const query = searchQuery.trim().toLowerCase();
  const accounts = view.accounts.filter(
    (account) => !query || `${providerLabel(account.provider)} ${account.name} ${account.identity ?? ""}`.toLowerCase().includes(query),
  );

  return (
    <section aria-labelledby="quota-sign-ins" className="space-y-3">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h3 id="quota-sign-ins" className="font-semibold">Sign-ins behind these quotas</h3>
        <p className="text-xs text-muted">Each run leases one eligible Sign-in per Provider Account.</p>
      </div>
      {!view.loaded && <p role="status" className="text-sm text-muted">Loading Sign-ins…</p>}
      {view.loaded && accounts.length === 0 && (
        <p className="text-sm text-muted">No Provider Accounts are saved. Add one in Providers.</p>
      )}
      <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
        {accounts.map((account: ProviderAccount) => (
          <section
            key={account.id}
            aria-label={`${providerLabel(account.provider)} ${account.name}`}
            className="min-w-0 space-y-3 rounded-xl border border-hairline bg-surface-soft p-4"
          >
            <div className="min-w-0">
              <h4 className="break-words font-semibold">
                {`${providerLabel(account.provider)} · ${account.name}`}
                {account.primary && <span className="ml-2 text-xs font-medium text-muted">Primary</span>}
              </h4>
              <p className="break-words text-xs text-muted">{identityText(account)}</p>
            </div>
            <ul className="space-y-2">
              {account.sign_ins.map((sign) => {
                const status = signInStatus(sign, account.sharing);
                return (
                  <li key={sign.id} className="min-w-0 space-y-1 rounded-lg border border-hairline bg-canvas p-3 text-sm">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <span className="break-words font-medium">{sign.name}</span>
                      <span className={`text-xs font-medium ${TONE[status.tone]}`}>{status.label}</span>
                    </div>
                    <p className={`text-xs ${sign.eligible ? "text-success" : "text-muted"}`}>{eligibilityLine(sign)}</p>
                    {sign.leases.length > 0 && (
                      <ul aria-label={`${sign.name} leases`} className="text-xs text-muted">
                        {sign.leases.map((lease, index) => (
                          <li key={`${lease.kind}-${index}`}>{leaseLabel(lease)}</li>
                        ))}
                      </ul>
                    )}
                  </li>
                );
              })}
            </ul>
          </section>
        ))}
      </div>
    </section>
  );
}
