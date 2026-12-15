import type { SignInEligibilityView } from "@/lib/launch-sign-in-preview";
import { PROVIDER_UI_LIST, type ProviderId } from "@/lib/provider-ui";
import { SignInSelect } from "@/components/sign-ins/sign-in-select";
import { AUTOMATIC, type SignInChoice } from "@/lib/sign-ins/selection";

/**
 * The launch form's Sign-in choice for every Provider. Automatic is the default: the launch leases the first eligible
 * Sign-in, and a Provider with none launches for manual sign-in with the reason in its launch log.
 */
export function LaunchSignInPreview({
  view,
  choices,
  disabled,
  onChoose,
  onRefresh,
}: {
  view: SignInEligibilityView;
  choices: Record<string, SignInChoice>;
  disabled: boolean;
  onChoose: (provider: ProviderId, choice: SignInChoice) => void;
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
          <SignInSelect
            key={entry.id}
            id={`launch-sign-in-${entry.id}`}
            label={`${entry.tabLabel} Sign-in`}
            providerTitle={entry.tabLabel}
            entries={view.loading || view.error ? null : (view.byProvider[entry.id] ?? [])}
            pendingLabel={pendingLabel}
            value={choices[entry.id] ?? AUTOMATIC}
            disabled={disabled}
            onChange={(choice) => onChoose(entry.id, choice)}
          />
        ))}
      </div>
      <p className="text-muted">
        Sign-ins are leased when the launch starts. Changes apply to the next launch.
      </p>
    </section>
  );
}
