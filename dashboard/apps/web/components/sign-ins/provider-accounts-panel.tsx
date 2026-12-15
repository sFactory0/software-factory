"use client";

import { useEffect, useState, type FormEvent } from "react";
import Link from "next/link";
import { RefreshCw } from "lucide-react";
import { useSearchQuery } from "@/components/search-query";
import { useDashboardModules, useSignInAccounts } from "@/hooks/use-dashboard";
import { providerLabel, type ProviderId } from "@/lib/provider-ui";
import type { ProviderAccount } from "@/lib/sign-ins/types";
import { AccountCard } from "./account-card";
import { primaryButton, secondaryButton, textField } from "./disclosures";
import { ModalImportControl } from "./modal-import-control";

/** The upgrade import reads Modal working volumes, which saved only Codex and Claude logins. */
const MODAL_IMPORT_PROVIDERS: ReadonlySet<string> = new Set(["codex", "claude"]);

const SHARING_COPY: Record<string, string> = {
  exclusive: "Each account can hold several Sign-ins, and a Sign-in serves one sandbox or run at a time.",
  shared: "Each account holds one Sign-in that any number of sandboxes and runs can use at once.",
};

/** The primary account leads; the backend's order (its primary rank) holds for the rest. */
function primaryFirst(accounts: ProviderAccount[]): ProviderAccount[] {
  return [...accounts].sort((a, b) => Number(b.primary) - Number(a.primary));
}

/** One Provider's tab: its Provider Account cards in primary order, and the form that adds an account. */
export function ProviderAccountsPanel({ provider }: { provider: ProviderId }) {
  const { signInAccounts } = useDashboardModules();
  const view = useSignInAccounts();
  const { searchQuery } = useSearchQuery();
  const [name, setName] = useState("");

  // The module is stable. Depending on the merged view would restart polling after every change.
  useEffect(() => signInAccounts.start(provider), [signInAccounts, provider]);

  const title = providerLabel(provider);
  const sharing = view.providers.find((entry) => entry.id === provider)?.sharing ?? "";
  const query = searchQuery.trim().toLowerCase();
  const rows = primaryFirst(
    view.accounts
      .filter((account) => account.provider === provider)
      .filter((account) => !query || `${account.name} ${account.identity ?? ""}`.toLowerCase().includes(query)),
  );
  const busy = view.busyId !== null;

  async function addAccount(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const value = name.trim();
    if (value && (await view.createAccount(provider, value))) setName("");
  }

  return (
    <div className="space-y-5">
      <section className="space-y-3 rounded-xl border border-hairline bg-surface-soft p-4 sm:p-5">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div className="min-w-0">
            <h2 className="text-xl font-semibold">{`${title} accounts`}</h2>
            {SHARING_COPY[sharing] && <p className="mt-1 text-sm text-muted">{SHARING_COPY[sharing]}</p>}
          </div>
          <div className="flex flex-wrap items-center gap-3">
            <button type="button" disabled={busy} onClick={() => void view.load()} className={`${secondaryButton} inline-flex items-center gap-1.5`}>
              <RefreshCw className="h-3.5 w-3.5" aria-hidden="true" />
              <span>Refresh</span>
            </button>
            <Link href="/quotas" className="text-sm text-primary-active underline">
              View Quotas
            </Link>
          </div>
        </div>
        <form onSubmit={addAccount} className="flex flex-wrap items-end gap-2">
          <label className="min-w-0 flex-1 text-sm">
            Account name
            <input
              className={textField}
              value={name}
              maxLength={80}
              required
              placeholder="e.g. Work"
              onChange={(event) => setName(event.target.value)}
            />
          </label>
          <button type="submit" disabled={busy || !name.trim()} className={primaryButton}>
            Add account
          </button>
        </form>
        <p className="text-xs text-muted">Adding an account creates its card and starts the first sign-in.</p>
      </section>

      {MODAL_IMPORT_PROVIDERS.has(provider) && (
        <ModalImportControl disabled={busy} onImport={() => view.importModalVolumes()} />
      )}

      {view.error && (
        <p role="alert" className="break-words rounded-lg border border-error p-3 text-error">
          {view.error}
        </p>
      )}
      {!view.loaded && <p role="status" className="text-muted">{`Loading ${title} accounts…`}</p>}
      {view.loaded && rows.length === 0 && (
        <p role="status" className="text-muted">{`No ${title} accounts yet. Add one above, then sign in with it.`}</p>
      )}
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
        {rows.map((account) => (
          <AccountCard key={account.id} account={account} actions={view} busy={busy} />
        ))}
      </div>
    </div>
  );
}
