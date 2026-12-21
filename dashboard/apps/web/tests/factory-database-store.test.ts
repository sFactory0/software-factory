import { afterEach, describe, expect, it, vi } from "vitest";
import type { FactoryDatabaseApi } from "@/lib/factory-database-api";
import {
  cellKey,
  createFactoryDatabaseStore,
  DATABASE_PAGE_ROWS,
  type FactoryDatabaseSnapshot,
} from "@/lib/factory-database-store";
import { deferred } from "./support/render";

type Table = string;

const OVERVIEW = {
  database: "factory.db",
  tables: [
    { name: "launches", row_count: 120 },
    { name: "singletons", row_count: 2 },
  ],
  limits: { rows_per_page: 50, preview_chars: 200, detail_window_bytes: 65536, response_bytes: 262144 },
};

function pageFor(table: string, offset: number) {
  const rowCount = table === "launches" ? 120 : 2;
  const rows = Array.from({ length: Math.min(DATABASE_PAGE_ROWS, Math.max(rowCount - offset, 0)) }, (_, index) => ({
    rowid: rowCount - offset - index,
    cells: [{ kind: "text" as const, value: `row ${offset + index}`, bytes: 5, truncated: false }],
  }));
  const next = offset + rows.length;
  return {
    table,
    row_count: rowCount,
    columns: [{ name: "name", type: "TEXT", primary_key: false, masked: false }],
    rows,
    offset,
    limit: DATABASE_PAGE_ROWS,
    next_offset: next < rowCount ? next : null,
  };
}

function detailFor(rowid: number, column: string, offset: number, text?: string) {
  return {
    table: "launches",
    rowid,
    column,
    kind: "text" as const,
    view: text === undefined ? ("value" as const) : ("text" as const),
    text,
    value: text === undefined ? 1 : undefined,
    bytes: 200000,
    offset,
    next_offset: text === undefined ? null : offset + 3,
  };
}

function fakeApi(
  calls: string[],
  overrides: Partial<FactoryDatabaseApi> = {},
): FactoryDatabaseApi {
  return {
    overview: overrides.overview ?? (async () => {
      calls.push("overview");
      return OVERVIEW;
    }),
    table: overrides.table ?? (async (table: Table, options) => {
      calls.push(`table:${table}:${options.offset}`);
      return pageFor(table, options.offset);
    }),
    cell: overrides.cell ?? (async (table: Table, rowid, column, offset) => {
      calls.push(`cell:${table}:${rowid}:${column}:${offset}`);
      return { table, rowid, column, kind: "text", view: "value", value: 1, bytes: null, offset: 0, next_offset: null } as never;
    }),
  } as FactoryDatabaseApi;
}

async function settle(): Promise<void> {
  for (let turn = 0; turn < 10; turn += 1) await Promise.resolve();
}

describe("createFactoryDatabaseStore", () => {
  afterEach(() => {
    vi.useRealTimers();
  });

  it("loads the table list and keeps it when a later refresh fails", async () => {
    let fail = false;
    const calls: string[] = [];
    const store = createFactoryDatabaseStore(
      fakeApi(calls, {
        overview: async () => {
          if (fail) throw new Error("Factory Backend is restarting.");
          return OVERVIEW;
        },
      }),
      () => new Date("2026-12-21T10:00:00Z"),
    );

    await store.loadOverview();
    expect(store.getSnapshot().overview?.tables).toHaveLength(2);
    expect(store.getSnapshot().loadedAt?.toISOString()).toBe("2026-12-21T10:00:00.000Z");

    fail = true;
    store.refresh();
    await settle();

    const snapshot = store.getSnapshot();
    expect(snapshot.error).toBe("Factory Backend is restarting.");
    expect(snapshot.overview?.tables).toHaveLength(2);
    expect(snapshot.overviewLoading).toBe(false);
  });

  it("opens a table with exactly one page request", async () => {
    const calls: string[] = [];
    const store = createFactoryDatabaseStore(fakeApi(calls));

    store.openTable("launches");
    await settle();

    expect(calls).toEqual(["table:launches:0"]);
    const snapshot = store.getSnapshot();
    expect(snapshot.table).toBe("launches");
    expect(snapshot.page?.rows).toHaveLength(DATABASE_PAGE_ROWS);
    expect(snapshot.page?.next_offset).toBe(DATABASE_PAGE_ROWS);
  });

  it("pages forward and back, so Previous returns to the page it came from", async () => {
    const calls: string[] = [];
    const store = createFactoryDatabaseStore(fakeApi(calls));

    store.openTable("launches");
    await settle();
    store.goNext();
    await settle();
    store.goNext();
    await settle();
    expect(store.getSnapshot().page?.offset).toBe(100);
    expect(store.getSnapshot().page?.rows).toHaveLength(20);
    expect(store.getSnapshot().page?.next_offset).toBeNull();

    store.goPrevious();
    await settle();
    expect(store.getSnapshot().page?.offset).toBe(50);
    store.goPrevious();
    await settle();
    expect(store.getSnapshot().page?.offset).toBe(0);
    expect(store.getSnapshot().history).toEqual([]);
    expect(calls).toEqual(["table:launches:0", "table:launches:50", "table:launches:100", "table:launches:50", "table:launches:0"]);
  });

  it("drops a page that a newer selection has overtaken", async () => {
    const slow = deferred<ReturnType<typeof pageFor>>();
    const store = createFactoryDatabaseStore(
      fakeApi([], {
        table: async (table: Table, options) => (table === "launches" ? slow.promise : pageFor(table, options.offset)),
      }),
    );

    store.openTable("launches");
    store.openTable("singletons");
    await settle();
    slow.resolve(pageFor("launches", 0));
    await settle();

    const snapshot = store.getSnapshot();
    expect(snapshot.table).toBe("singletons");
    expect(snapshot.page?.table).toBe("singletons");
  });

  it("keeps the last good page on screen when a refresh fails", async () => {
    let fail = false;
    const store = createFactoryDatabaseStore(
      fakeApi([], {
        table: async (table: Table, options) => {
          if (fail) throw new Error("Upstream timed out.");
          return pageFor(table, options.offset);
        },
      }),
    );

    store.openTable("launches");
    await settle();
    fail = true;
    store.refresh();
    await settle();

    const snapshot = store.getSnapshot();
    expect(snapshot.error).toBe("Upstream timed out.");
    expect(snapshot.page?.table).toBe("launches");
    expect(snapshot.page?.rows).toHaveLength(DATABASE_PAGE_ROWS);
    expect(snapshot.pageLoading).toBe(false);
  });

  it("reads a large value in windows and appends them in order", async () => {
    const calls: string[] = [];
    const store = createFactoryDatabaseStore(
      fakeApi(calls, {
        cell: async (table: Table, rowid, column, offset) => {
          calls.push(`cell:${table}:${rowid}:${column}:${offset}`);
          return detailFor(rowid, column, offset, offset === 0 ? "first " : "second");
        },
      }),
    );

    store.openTable("launches");
    await settle();
    await store.loadDetail(3, "data_json", 0);
    const key = cellKey(3, "data_json");
    expect(store.getSnapshot().details[key]?.text).toBe("first ");
    expect(store.getSnapshot().details[key]?.detail?.next_offset).toBe(3);

    await store.loadDetail(3, "data_json", 3);
    expect(store.getSnapshot().details[key]?.text).toBe("first second");
    expect(calls.slice(1)).toEqual(["cell:launches:3:data_json:0", "cell:launches:3:data_json:3"]);
  });

  it("drops a value that arrives after its page was replaced", async () => {
    const pending = deferred<ReturnType<typeof detailFor>>();
    const store = createFactoryDatabaseStore(
      fakeApi([], { cell: async () => pending.promise as never }),
    );

    store.openTable("launches");
    await settle();
    const opened = store.loadDetail(3, "name", 0);
    store.refresh();
    await settle();
    pending.resolve(detailFor(3, "name", 0));
    await opened;

    expect(store.getSnapshot().details[cellKey(3, "name")]).toBeUndefined();
  });

  it("closes an expanded value without touching the page", async () => {
    const store = createFactoryDatabaseStore(fakeApi([]));
    store.openTable("launches");
    await settle();
    await store.loadDetail(120, "name", 0);
    expect(store.getSnapshot().details[cellKey(120, "name")]).toBeDefined();

    store.closeDetail(120, "name");

    expect(store.getSnapshot().details[cellKey(120, "name")]).toBeUndefined();
    expect(store.getSnapshot().page?.table).toBe("launches");
  });

  it("never polls: nothing reloads on a timer once the page is open", async () => {
    vi.useFakeTimers({ toFake: ["setInterval", "setTimeout"] });
    const calls: string[] = [];
    const store = createFactoryDatabaseStore(fakeApi(calls));

    await store.loadOverview();
    store.openTable("launches");
    await settle();
    const before = calls.length;
    vi.advanceTimersByTime(10 * 60 * 1000);
    await settle();

    expect(calls.length).toBe(before);
  });

  it("notifies subscribers with a new snapshot object on every change", async () => {
    const store = createFactoryDatabaseStore(fakeApi([]));
    const seen: FactoryDatabaseSnapshot[] = [];
    const unsubscribe = store.subscribe(() => seen.push(store.getSnapshot()));

    await store.loadOverview();
    store.openTable("launches");
    await settle();
    const notified = seen.length;
    unsubscribe();
    store.goNext();
    await settle();

    expect(notified).toBeGreaterThan(2);
    expect(seen[0]).not.toBe(seen[1]);
    expect(seen[notified - 1]?.page?.table).toBe("launches");
    expect(seen).toHaveLength(notified);
  });
});
