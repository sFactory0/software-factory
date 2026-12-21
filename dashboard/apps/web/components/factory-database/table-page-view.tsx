"use client";

import { Fragment } from "react";
import { Lock } from "lucide-react";
import type { FactoryDatabaseTablePage } from "@dashboard/types";
import { cellKey, type CellDetailState } from "@/lib/factory-database-store";
import { CellDetailView, CellPreview } from "@/components/factory-database/cell-value";

export type TablePanelProps = {
  table: string | null;
  page: FactoryDatabaseTablePage | null;
  pageLoading: boolean;
  canGoPrevious: boolean;
  details: Record<string, CellDetailState>;
  onToggleCell: (rowid: number, column: string) => void;
  onLoadMore: (rowid: number, column: string, nextOffset: number) => void;
  onPrevious: () => void;
  onNext: () => void;
};

/** One page of the selected table: its columns, a row per record, and the controls that move between pages. */
export function FactoryDatabaseTablePanel({
  table,
  page,
  pageLoading,
  canGoPrevious,
  details,
  onToggleCell,
  onLoadMore,
  onPrevious,
  onNext,
}: TablePanelProps) {
  if (!table) {
    return (
      <section className="rounded-xl border border-dashed border-hairline bg-surface-soft p-6 text-center text-sm text-muted">
        Choose a table to read its rows.
      </section>
    );
  }
  if (!page || page.table !== table) {
    return (
      <section className="rounded-xl border border-hairline bg-surface-soft p-6 text-sm text-muted">
        {pageLoading ? `Loading ${table}…` : `${table} has not loaded yet.`}
      </section>
    );
  }

  const maskedColumns = page.columns.filter((column) => column.masked).length;
  const first = page.rows.length === 0 ? 0 : page.offset + 1;
  const last = page.offset + page.rows.length;

  return (
    <section className="min-w-0 rounded-xl border border-hairline bg-surface-soft shadow-2xs">
      <header className="flex flex-wrap items-baseline justify-between gap-2 border-b border-hairline px-4 py-3">
        <h2 className="min-w-0 break-all font-mono text-sm font-semibold text-ink">{page.table}</h2>
        <p className="text-xs text-muted">
          {page.row_count.toLocaleString()} rows
          {maskedColumns > 0 ? ` · ${maskedColumns} masked ${maskedColumns === 1 ? "column" : "columns"}` : ""}
        </p>
      </header>
      <div className="max-w-full overflow-x-auto">
        <table className="min-w-full text-xs">
          <thead>
            <tr className="text-left text-muted">
              {page.columns.map((column) => (
                <th
                  key={column.name}
                  scope="col"
                  title={column.type ? `${column.name} · ${column.type}` : column.name}
                  className="whitespace-nowrap px-3 py-2 font-medium"
                >
                  <span className="inline-flex items-center gap-1 font-mono">
                    {column.name}
                    {column.primary_key && <span className="text-[10px] text-muted">key</span>}
                    {column.masked && <Lock className="w-3 h-3" aria-label="masked column" />}
                  </span>
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {page.rows.map((row) => (
              <Fragment key={row.rowid}>
                <tr className="border-t border-hairline align-top">
                  {page.columns.map((column, index) => {
                    const cell = row.cells[index];
                    const key = cellKey(row.rowid, column.name);
                    return (
                      <td key={column.name} className="min-w-[7rem] max-w-xs px-3 py-2">
                        {cell && (
                          <CellPreview
                            cell={cell}
                            open={key in details}
                            onToggle={() => onToggleCell(row.rowid, column.name)}
                          />
                        )}
                      </td>
                    );
                  })}
                </tr>
                {page.columns.map((column) => {
                  const key = cellKey(row.rowid, column.name);
                  const state = details[key];
                  if (!state) return null;
                  return (
                    <tr key={key} className="bg-canvas">
                      <td colSpan={page.columns.length} className="px-3 pb-3 pt-1">
                        <p className="mb-1 font-mono text-[11px] text-muted">
                          {column.name} · rowid {row.rowid}
                        </p>
                        <CellDetailView state={state} onLoadMore={(nextOffset) => onLoadMore(row.rowid, column.name, nextOffset)} />
                      </td>
                    </tr>
                  );
                })}
              </Fragment>
            ))}
          </tbody>
        </table>
        {page.rows.length === 0 && <p className="px-4 py-6 text-center text-xs text-muted">This table has no rows.</p>}
      </div>
      <footer className="flex flex-wrap items-center justify-between gap-2 border-t border-hairline px-4 py-3 text-xs">
        <span className="font-mono text-muted">
          {page.rows.length === 0 ? "0 rows" : `Rows ${first.toLocaleString()}–${last.toLocaleString()} of ${page.row_count.toLocaleString()}`}
        </span>
        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={onPrevious}
            disabled={!canGoPrevious || pageLoading}
            className="rounded-lg border border-hairline bg-canvas px-2.5 py-1.5 font-medium text-ink hover:bg-surface-card disabled:opacity-50"
          >
            Previous
          </button>
          <button
            type="button"
            onClick={onNext}
            disabled={page.next_offset === null || pageLoading}
            className="rounded-lg border border-hairline bg-canvas px-2.5 py-1.5 font-medium text-ink hover:bg-surface-card disabled:opacity-50"
          >
            Next
          </button>
        </div>
      </footer>
    </section>
  );
}
