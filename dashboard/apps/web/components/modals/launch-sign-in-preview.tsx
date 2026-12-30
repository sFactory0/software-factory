import type { SignInEligibilityView } from "@/lib/launch-sign-in-preview";
import { PROVIDER_UI_LIST, type ProviderId } from "@/lib/provider-ui";
import { LaunchAccountPicker } from "@/components/sign-ins/launch-account-picker";
import { hasNoSavedSignIn, initialLaunchChoice, type LaunchSignInChoice } from "@/lib/sign-ins/launch-accounts";

/**
 * The launch form's Sign-in choice for each Provider with a saved Sign-in. Exclusive Providers (Codex and Claude)
 * start on Automatic and may select accounts; a Provider with none is disabled in T3 Code for that launch with the
 * reason in its launch log (the CLIs stay installed, and an operator can enable it manually in T3 Settings until the
 * next start). Shared Providers (Antigravity and OpenCode) show direct account checkboxes with every eligible account
 * pre-checked, and zero checked accounts sends explicit `none` for manual sign-in. A Provider with no saved Sign-in
 * has no row, and the section is left out once no row remains. While the eligibility read is pending or has failed,
 * every Provider keeps its row.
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
  const answered = !view.loading && !view.error;
  const rows = PROVIDER_UI_LIST.filter((entry) => !answered || !hasNoSavedSignIn(view.byProvider, entry.id));
  if (rows.length === 0) return null;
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
        {rows.map((entry) => (
          <LaunchAccountPicker
            key={entry.id}
            id={`launch-sign-in-${entry.id}`}
            label={`${entry.tabLabel} Sign-in`}
            sharing={entry.sharing}
            entries={view.loading || view.error ? null : (view.byProvider[entry.id] ?? [])}
            pendingLabel={pendingLabel}
            choice={choices[entry.id] ?? initialLaunchChoice(entry.id)}
            issue={issues[entry.id]}
            disabled={disabled}
            onChange={(choice) => onChoose(entry.id, choice)}
          />
        ))}
      </div>
      <p className="text-muted">
        Sign-ins are leased when the launch starts. Changes apply to the next launch. Each selected account runs as its own
        provider instance, and the first selected account in account order is the sandbox default. Exclusive Providers
        start on Automatic; Shared Providers start with every eligible account checked, and unchecking all of a Shared
        Provider launches it for manual sign-in.
      </p>
    </section>
  );
}
