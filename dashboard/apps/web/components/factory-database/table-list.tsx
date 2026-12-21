"use client";

import type { FactoryDatabaseOverview } from "@dashboard/types";

/** The tables of factory.db, each with its row count. Choosing one is the only thing that loads its rows. */
export function FactoryDatabaseTableList({
  overview,
  selected,
  loading,
  onSelect,
}: {
  overview: FactoryDatabaseOverview | null;
  selected: string | null;
  loading: boolean;
  onSelect: (table: string) => void;
}) {
  if (!overview) {
    return (
      <div className="rounded-xl border border-hairline bg-surface-soft p-4 text-xs text-muted">
        {loading ? "Loading tables…" : "The tables could not be listed yet."}
      </div>
    );
  }
  return (
    <nav
      aria-label="factory.db tables"
      className="min-w-0 space-y-1 rounded-xl border border-hairline bg-surface-soft p-2 shadow-2xs"
    >
      {overview.tables.map((table) => {
        const active = table.name === selected;
        return (
          <button
            key={table.name}
            type="button"
            aria-pressed={active}
            onClick={() => onSelect(table.name)}
            className={`flex w-full min-w-0 items-center justify-between gap-2 rounded-lg px-2.5 py-1.5 text-left text-xs transition-colors ${
              active ? "bg-primary text-on-primary shadow-xs" : "text-ink hover:bg-surface-card"
            }`}
          >
            <span className="min-w-0 truncate font-mono">{table.name}</span>
            <span className={`shrink-0 font-mono tabular-nums ${active ? "" : "text-muted"}`}>
              {table.row_count.toLocaleString()}
            </span>
          </button>
        );
      })}
    </nav>
  );
}
