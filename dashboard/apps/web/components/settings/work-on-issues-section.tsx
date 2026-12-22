"use client";

/** Where the selected issues go in the template. The lib that renders it is retired with the Builder (ADR 0239). */
const ISSUES_PLACEHOLDER = "{{issues}}";

const field =
  "w-full bg-canvas border border-hairline focus:border-primary rounded-lg px-3 py-2.5 sm:py-2 text-base sm:text-sm text-ink focus:outline-none";

/**
 * The shared Work on Issues Template (ADR 0123). Saved with the rest of Factory Settings; it only
 * fills the Builder prompt, which the operator reviews before launching.
 */
export function WorkOnIssuesSection({
  value,
  defaultText,
  onChange,
}: {
  value: string;
  defaultText: string;
  onChange: (value: string) => void;
}) {
  const empty = !value.trim();
  const missingPlaceholder = !empty && !value.includes(ISSUES_PLACEHOLDER);
  return (
    <section
      id="settings-work-on-issues"
      className="bg-surface-soft border border-hairline rounded-2xl p-4 sm:p-6 shadow-sm space-y-4"
    >
      <div>
        <h4 className="text-base font-semibold text-ink">Work on Issues</h4>
        <p className="text-xs sm:text-sm text-muted">
          The prompt the Scratchpad puts in the Builder when you choose open GitHub issues and click
          Open in Builder. <code className="font-mono text-ink">{ISSUES_PLACEHOLDER}</code> becomes one
          line per issue with its number, title and link. Shared by every operator and used for every
          repository.
        </p>
      </div>
      <textarea
        id="settings-work-on-issues-template"
        aria-label="Work on Issues Template"
        rows={14}
        value={value}
        onChange={(e) => onChange(e.target.value)}
        className={`${field} font-mono text-xs sm:text-xs resize-y`}
      />
      {empty && (
        <p role="status" className="text-xs text-error">
          The template cannot be empty. Reset it to the default or write your own.
        </p>
      )}
      {missingPlaceholder && (
        <p role="status" className="text-xs text-muted">
          No <code className="font-mono">{ISSUES_PLACEHOLDER}</code> placeholder: the issue list is added at the end.
        </p>
      )}
      <button
        id="settings-work-on-issues-reset"
        type="button"
        disabled={!defaultText || value === defaultText}
        onClick={() => onChange(defaultText)}
        className="inline-flex items-center justify-center gap-2 px-4 py-2.5 sm:py-2 rounded-lg text-sm font-semibold transition-colors disabled:opacity-50 bg-surface-card border border-hairline text-ink hover:bg-canvas"
      >
        Reset to default
      </button>
    </section>
  );
}
