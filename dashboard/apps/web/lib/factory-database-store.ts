import type { FactoryDatabaseCellDetail, FactoryDatabaseOverview, FactoryDatabaseTablePage } from "@dashboard/types";
import { factoryDatabaseApi, type FactoryDatabaseApi } from "@/lib/factory-database-api";

/** Rows requested per page. The Factory Backend also caps a page by bytes, so a page can hold fewer. */
export const DATABASE_PAGE_ROWS = 50;

export type CellDetailState = {
  loading: boolean;
  detail: FactoryDatabaseCellDetail | null;
  /** The text read so far, across the windows of a large value. */
  text: string;
  error: string | null;
};

export type FactoryDatabaseSnapshot = {
  overview: FactoryDatabaseOverview | null;
  overviewLoading: boolean;
  table: string | null;
  page: FactoryDatabaseTablePage | null;
  pageLoading: boolean;
  /** Offsets of the pages before the current one, so Previous returns to the page it came from. */
  history: number[];
  details: Record<string, CellDetailState>;
  loadedAt: Date | null;
  error: string | null;
};

const EMPTY_CELL: CellDetailState = { loading: false, detail: null, text: "", error: null };

const INITIAL: FactoryDatabaseSnapshot = {
  overview: null,
  overviewLoading: false,
  table: null,
  page: null,
  pageLoading: false,
  history: [],
  details: {},
  loadedAt: null,
  error: null,
};

export const cellKey = (rowid: number, column: string): string => `${rowid}:${column}`;

function messageOf(cause: unknown, fallback: string): string {
  return cause instanceof Error && cause.message ? cause.message : fallback;
}

/**
 * The Database page's state, kept outside React so its rules can be tested directly.
 *
 * Nothing loads by itself except the table list, which the page requests once when it opens. Tables, pages, and
 * values load only when an operator asks for them, and Refresh reloads the current scope once. There are no timers.
 * A response that a newer request has overtaken is dropped. A failed load keeps the last successful snapshot on
 * screen (ADR 0199).
 */
export function createFactoryDatabaseStore(
  api: FactoryDatabaseApi = factoryDatabaseApi,
  clock: () => Date = () => new Date(),
) {
  let snapshot: FactoryDatabaseSnapshot = INITIAL;
  const listeners = new Set<() => void>();
  let overviewRequest = 0;
  let pageRequest = 0;
  // Advances whenever the page's rows change, so a value requested for an earlier page is dropped on arrival.
  let pageScope = 0;

  function publish(patch: Partial<FactoryDatabaseSnapshot>): void {
    snapshot = { ...snapshot, ...patch };
    for (const listener of listeners) listener();
  }

  async function loadOverview(): Promise<void> {
    const request = ++overviewRequest;
    publish({ overviewLoading: true });
    try {
      const overview = await api.overview();
      if (request !== overviewRequest) return;
      publish({ overview, loadedAt: clock(), error: null });
    } catch (cause) {
      if (request !== overviewRequest) return;
      publish({ error: messageOf(cause, "The database tables could not be loaded.") });
    } finally {
      if (request === overviewRequest) publish({ overviewLoading: false });
    }
  }

  async function loadPage(table: string, offset: number): Promise<void> {
    const request = ++pageRequest;
    const scope = ++pageScope;
    publish({ pageLoading: true });
    try {
      const page = await api.table(table, { offset, limit: DATABASE_PAGE_ROWS });
      if (request !== pageRequest) return;
      if (scope === pageScope) publish({ page, details: {}, loadedAt: clock(), error: null });
    } catch (cause) {
      if (request !== pageRequest) return;
      publish({ error: messageOf(cause, `${table} could not be loaded.`) });
    } finally {
      if (request === pageRequest) publish({ pageLoading: false });
    }
  }

  function openTable(table: string): void {
    publish({ table, history: [], details: {} });
    void loadPage(table, 0);
  }

  function goNext(): void {
    const { table, page, history } = snapshot;
    if (!table || !page || page.next_offset === null) return;
    publish({ history: [...history, page.offset] });
    void loadPage(table, page.next_offset);
  }

  function goPrevious(): void {
    const { table, history } = snapshot;
    if (!table || history.length === 0) return;
    publish({ history: history.slice(0, -1) });
    void loadPage(table, history[history.length - 1]);
  }

  function refresh(): void {
    const { table, page } = snapshot;
    void loadOverview();
    if (table) void loadPage(table, page && page.table === table ? page.offset : 0);
  }

  async function loadDetail(rowid: number, column: string, offset = 0): Promise<void> {
    const table = snapshot.table;
    if (!table) return;
    const scope = pageScope;
    const key = cellKey(rowid, column);
    publish({
      details: { ...snapshot.details, [key]: { ...(snapshot.details[key] ?? EMPTY_CELL), loading: true, error: null } },
    });
    try {
      const detail = await api.cell(table, rowid, column, offset);
      if (scope !== pageScope) return;
      const sofar = offset > 0 ? (snapshot.details[key]?.text ?? "") : "";
      publish({
        details: {
          ...snapshot.details,
          [key]: {
            loading: false,
            detail,
            text: detail.view === "text" ? sofar + (detail.text ?? "") : "",
            error: null,
          },
        },
      });
    } catch (cause) {
      if (scope !== pageScope) return;
      publish({
        details: {
          ...snapshot.details,
          [key]: {
            ...(snapshot.details[key] ?? EMPTY_CELL),
            loading: false,
            error: messageOf(cause, "The value could not be loaded."),
          },
        },
      });
    }
  }

  function closeDetail(rowid: number, column: string): void {
    const details = { ...snapshot.details };
    delete details[cellKey(rowid, column)];
    publish({ details });
  }

  return {
    getSnapshot: (): FactoryDatabaseSnapshot => snapshot,
    subscribe: (listener: () => void): (() => void) => {
      listeners.add(listener);
      return () => {
        listeners.delete(listener);
      };
    },
    loadOverview,
    openTable,
    goNext,
    goPrevious,
    refresh,
    loadDetail,
    closeDetail,
  };
}

export type FactoryDatabaseStore = ReturnType<typeof createFactoryDatabaseStore>;
