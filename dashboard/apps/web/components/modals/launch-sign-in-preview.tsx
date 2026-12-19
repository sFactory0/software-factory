import type { SignInEligibilityView } from "@/lib/launch-sign-in-preview";
import { PROVIDER_UI_LIST, type ProviderId } from "@/lib/provider-ui";
import { LaunchAccountPicker } from "@/components/sign-ins/launch-account-picker";
import { automaticLaunchChoice, type LaunchSignInChoice } from "@/lib/sign-ins/launch-accounts";

/**
 * The launch form's Sign-in choice for every Provider. Automatic is the default: the launch leases the first eligible
 * account, and a Provider with none launches for manual sign-in with the reason in its launch log. Select accounts
 * leases each checked account in its own provider instance; the first checked account is the sandbox default.
 */
export function LaunchSignInPreview({
  view,
  choices,
  issues,
  disabled,
  onChoose,
  onRefresh,
}: {
  view: SignInEligibilityView;
  choices: Record<string, LaunchSignInChoice>;
  /** A message per Provider, shown beside its control: a launch blocked or refused for that Provider. */
  issues: Partial<Record<string, string>>;
  disabled: boolean;
  onChoose: (provider: ProviderId, choice: LaunchSignInChoice) => void;
  onRefresh: () => void;
}) {
  const pendingLabel = view.error ? "Sign-ins unavailable" : "Checking Sign-ins…";
  return (
    <section aria-label="Sign-ins for this sandbox" className="space-y-3 rounded-xl border border-hairline bg-surface-soft p-3 text-xs">
      <div className="flex items-center justify-between gap-2">
        <h4 className="font-medium text-ink">Sign-ins for this sandbox</h4>
        <button
          type="button"
          className="text-primary underline disabled:opacity-50"
          disabled={disabled || view.loading}
          onClick={onRefresh}
        >
          Refresh sign-ins
        </button>
      </div>
      <div aria-live="polite" className="space-y-3">
        {!view.loading && view.error && (
          <p role="alert" className="text-error">
            {view.error} Refresh sign-ins before launching.
          </p>
        )}
        {PROVIDER_UI_LIST.map((entry) => (
          <LaunchAccountPicker
            key={entry.id}
            id={`launch-sign-in-${entry.id}`}
            label={`${entry.tabLabel} Sign-in`}
            providerTitle={entry.tabLabel}
            entries={view.loading || view.error ? null : (view.byProvider[entry.id] ?? [])}
            pendingLabel={pendingLabel}
            choice={choices[entry.id] ?? automaticLaunchChoice()}
            issue={issues[entry.id]}
            disabled={disabled}
            onChange={(choice) => onChoose(entry.id, choice)}
          />
        ))}
      </div>
      <p className="text-muted">
        Sign-ins are leased when the launch starts. Changes apply to the next launch. Each selected account runs as its own
        provider instance, and the first selected account is the sandbox default.
      </p>
    </section>
  );
}
