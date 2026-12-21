"use client";

import { Lock } from "lucide-react";
import { FACTORY_DATABASE_MASK, type FactoryDatabaseCell, type FactoryDatabaseCellDetail } from "@dashboard/types";
import type { CellDetailState } from "@/lib/factory-database-store";
import { formatBytes } from "@/lib/format";

/** One cell of a table page: its preview, and a control that opens the whole value when there is more to read. */
export function CellPreview({
  cell,
  open,
  onToggle,
}: {
  cell: FactoryDatabaseCell;
  open: boolean;
  onToggle: () => void;
}) {
  if (cell.kind === "null") return <span className="text-muted italic">NULL</span>;
  if (cell.kind === "masked") {
    return (
      <span className="inline-flex items-center gap-1 text-muted">
        <Lock className="w-3 h-3" aria-hidden="true" />
        <span>masked</span>
      </span>
    );
  }
  if (cell.kind === "blob") {
    return <span className="font-mono text-muted">binary · {formatBytes(cell.bytes)}</span>;
  }
  if (cell.kind === "integer" || cell.kind === "real") {
    return <span className="font-mono tabular-nums text-ink">{String(cell.value ?? "")}</span>;
  }
  const expandable = cell.kind === "json" || cell.truncated === true;
  return (
    <div className="min-w-0 space-y-1">
      <div className="font-mono text-ink break-all">
        {String(cell.value ?? "")}
        {cell.truncated ? "…" : ""}
      </div>
      {expandable && (
        <button
          type="button"
          aria-expanded={open}
          onClick={onToggle}
          className="text-xs font-medium text-primary-active hover:underline"
        >
          {open ? "Collapse" : cell.kind === "json" ? "Expand JSON" : "Show full value"}
        </button>
      )}
    </div>
  );
}

/** The opened value: a JSON tree, or one window of text with the next window on demand. */
export function CellDetailView({
  state,
  onLoadMore,
}: {
  state: CellDetailState;
  onLoadMore: (nextOffset: number) => void;
}) {
  if (state.error) return <p role="alert" className="text-xs text-error">{state.error}</p>;
  const detail = state.detail;
  if (!detail) return <p className="text-xs text-muted">Loading value…</p>;
  return (
    <div className="space-y-2">
      <DetailBody detail={detail} text={state.text} />
      {detail.view === "text" && detail.next_offset !== null && (
        <button
          type="button"
          disabled={state.loading}
          onClick={() => onLoadMore(detail.next_offset ?? 0)}
          className="inline-flex items-center rounded-lg border border-hairline bg-canvas px-2.5 py-1 text-xs font-medium text-ink hover:bg-surface-card disabled:opacity-50"
        >
          {state.loading ? "Loading…" : `Load more · ${formatBytes(remainingBytes(detail))} left`}
        </button>
      )}
    </div>
  );
}

function DetailBody({ detail, text }: { detail: FactoryDatabaseCellDetail; text: string }) {
  if (detail.view === "json") {
    return (
      <div className="max-h-96 overflow-auto rounded-lg border border-hairline bg-canvas p-2 font-mono text-xs">
        <JsonValue value={detail.value} depth={0} />
      </div>
    );
  }
  if (detail.view === "value") return <p className="font-mono text-xs text-ink">{String(detail.value)}</p>;
  if (detail.view === "text") {
    return (
      <pre className="max-h-96 overflow-auto whitespace-pre-wrap break-all rounded-lg border border-hairline bg-canvas p-2 font-mono text-xs text-ink">
        {text}
      </pre>
    );
  }
  return <p className="text-xs text-muted">This value holds no content to show.</p>;
}

function remainingBytes(detail: FactoryDatabaseCellDetail): number {
  return Math.max((detail.bytes ?? 0) - (detail.next_offset ?? 0), 0);
}

/** A parsed JSON value as nested, collapsible lists. Masked values keep their place and show as masked. */
export function JsonValue({ value, depth }: { value: unknown; depth: number }) {
  if (value === null || value === undefined) return <span className="text-muted">null</span>;
  if (typeof value === "string") {
    return value === FACTORY_DATABASE_MASK ? (
      <span className="inline-flex items-center gap-1 italic text-muted">
        <Lock className="w-3 h-3" aria-hidden="true" />
        masked
      </span>
    ) : (
      <span className="break-all text-ink">&quot;{value}&quot;</span>
    );
  }
  if (typeof value === "number" || typeof value === "boolean") {
    return <span className="text-primary-active">{String(value)}</span>;
  }
  const isList = Array.isArray(value);
  const entries: [string, unknown][] = isList
    ? value.map((item, index) => [String(index), item])
    : Object.entries(value as Record<string, unknown>);
  return (
    <details open={depth < 1} className="pl-2">
      <summary className="cursor-pointer text-muted">
        {isList ? `[${entries.length}]` : `{${entries.length}}`}
      </summary>
      <ul className="space-y-0.5 pl-2">
        {entries.map(([key, item]) => (
          <li key={key} className="break-all">
            {!isList && <span className="text-muted">&quot;{key}&quot;: </span>}
            <JsonValue value={item} depth={depth + 1} />
          </li>
        ))}
      </ul>
    </details>
  );
}
