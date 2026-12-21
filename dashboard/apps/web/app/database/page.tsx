"use client";

import { RefreshCw } from "lucide-react";
import { FactoryDatabaseTableList } from "@/components/factory-database/table-list";
import { FactoryDatabaseTablePanel } from "@/components/factory-database/table-page-view";
import { useFactoryDatabase } from "@/hooks/use-factory-database";
import { cellKey } from "@/lib/factory-database-store";

/** The Factory Host's factory.db, read-only: tables, rows, and whole values on request (ADR 0229). */
export default function DatabasePage() {
  const database = useFactoryDatabase();
  const busy = database.overviewLoading || database.pageLoading;
  const loadedAt = database.loadedAt ? database.loadedAt.toLocaleTimeString() : null;

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2.5 rounded-xl border border-hairline bg-surface-soft px-4 py-3 text-xs shadow-2xs">
        <div className="flex min-w-0 flex-wrap items-center gap-2">
          <span className="font-semibold text-ink">Factory Database</span>
          <span className="font-mono text-muted">factory.db · read-only</span>
        </div>
        <div className="flex items-center gap-2">
          {loadedAt && <span className="font-mono text-muted">Loaded {loadedAt}</span>}
          <button
            type="button"
            disabled={busy}
            onClick={database.refresh}
            className="inline-flex items-center gap-1.5 rounded-lg border border-hairline bg-canvas px-2.5 py-1.5 text-xs font-medium text-ink transition-colors hover:bg-surface-card disabled:opacity-50 sm:py-1"
          >
            <RefreshCw className={`h-3 w-3 ${busy ? "animate-spin text-primary" : ""}`} aria-hidden="true" />
            <span>{busy ? "Refreshing..." : "Refresh"}</span>
          </button>
        </div>
      </div>
      <p className="text-xs text-muted">
        The Factory Backend masks credentials before they reach this page. Rows load only when you open a table, move
        between pages, or press Refresh.
      </p>
      {database.error && (
        <div role="alert" className="rounded-xl border border-error/25 bg-error/10 px-4 py-3 text-xs text-error">
          {database.error}
          {database.overview || database.page ? " The last loaded data is still shown." : ""}
        </div>
      )}
      <div className="grid gap-4 md:grid-cols-[15rem_minmax(0,1fr)]">
        <FactoryDatabaseTableList
          overview={database.overview}
          selected={database.table}
          loading={database.overviewLoading}
          onSelect={database.openTable}
        />
        <FactoryDatabaseTablePanel
          table={database.table}
          page={database.page}
          pageLoading={database.pageLoading}
          canGoPrevious={database.canGoPrevious}
          details={database.details}
          onToggleCell={(rowid, column) => {
            if (cellKey(rowid, column) in database.details) database.closeDetail(rowid, column);
            else void database.loadDetail(rowid, column, 0);
          }}
          onLoadMore={(rowid, column, nextOffset) => void database.loadDetail(rowid, column, nextOffset)}
          onPrevious={database.goPrevious}
          onNext={database.goNext}
        />
      </div>
    </div>
  );
}
