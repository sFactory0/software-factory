/** One built-in Writing Model that the one-time catalog migration brought back (ADR 0235 decision 4). */
export interface ReappearedWritingEntry {
  id: string;
  /** The label the Writing Model shows, or the ID when no label is known. */
  label: string;
  /** The table's Hide action for this entry; omitted where the notice has no catalog table. */
  onHide?: () => void;
  /** Why Hide is unavailable, such as for the Built-in Default Writing Model. */
  hideDisabledReason?: string;
}

/**
 * Names the built-in Writing Models the one-time merge brought back. They are now in the Built-in
 * Default. The merge cannot tell an old removal from a stale copy, so the notice never calls them
 * hidden: the operator decides by hiding them again. It clears when the General Writing Model
 * catalog is saved or reset.
 */
export function WritingReappearedNotice({
  entries,
  busy = false,
}: {
  entries: ReappearedWritingEntry[];
  busy?: boolean;
}) {
  if (entries.length === 0) return null;
  return (
    <section
      role="status"
      aria-label="Writing Model entries now in the Built-in Default"
      className="space-y-2.5 rounded-xl border border-hairline bg-surface-soft p-3.5"
    >
      <div>
        <h5 className="text-sm font-semibold text-ink">Now in the Built-in Default</h5>
        <p className="text-xs text-muted">
          The one-time catalog merge brought these back. It cannot tell an old removal from a stale copy, so hide
          any you removed on purpose in General → Writing Model. This notice clears when you save or reset that
          catalog.
        </p>
      </div>
      <ul className="space-y-1.5">
        {entries.map((entry) => (
          <li key={entry.id} className="flex flex-wrap items-center justify-between gap-x-3 gap-y-1 text-sm">
            <span>
              <span className="font-medium text-ink">{entry.label}</span>{" "}
              <span className="font-mono text-xs text-muted break-all">{entry.id}</span>
            </span>
            {entry.onHide && (
              <button
                type="button"
                disabled={busy || Boolean(entry.hideDisabledReason)}
                title={entry.hideDisabledReason}
                onClick={entry.onHide}
                className="text-xs font-medium text-error hover:underline disabled:opacity-40 disabled:no-underline"
              >
                Hide
              </button>
            )}
          </li>
        ))}
      </ul>
    </section>
  );
}
