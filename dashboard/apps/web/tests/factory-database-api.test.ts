import { afterEach, describe, expect, it, vi } from "vitest";
import { factoryDatabaseApi } from "@/lib/factory-database-api";

const overview = {
  database: "factory.db",
  tables: [{ name: "launches", row_count: 3 }],
  limits: { rows_per_page: 50, preview_chars: 200, detail_window_bytes: 65536, response_bytes: 262144 },
};

const page = {
  table: "launches",
  row_count: 3,
  columns: [
    { name: "request_id", type: "TEXT", primary_key: true, masked: false },
    { name: "data_json", type: "TEXT", primary_key: false, masked: false },
  ],
  rows: [{ rowid: 3, cells: [{ kind: "text", value: "r3", bytes: 2, truncated: false }, { kind: "json", value: "{}", bytes: 2, truncated: false }] }],
  offset: 0,
  limit: 50,
  next_offset: null,
};

const detail = {
  table: "singletons",
  rowid: 7,
  column: "data_json",
  kind: "json",
  view: "json",
  value: { entries: { gh_token: { value: "[masked]" } } },
  bytes: 48,
  offset: 0,
  next_offset: null,
};

function json(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
}

describe("factoryDatabaseApi", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("reads the table list once, uncached, from the same-origin BFF", async () => {
    const fetchMock = vi.fn<typeof fetch>(async () => json(overview));
    vi.stubGlobal("fetch", fetchMock);

    const result = await factoryDatabaseApi.overview();

    expect(result.tables).toEqual([{ name: "launches", row_count: 3 }]);
    expect(fetchMock).toHaveBeenCalledTimes(1);
    expect(fetchMock.mock.calls[0]).toEqual([
      "/api/factory-database",
      expect.objectContaining({ cache: "no-store" }),
    ]);
  });

  it("asks for one bounded window of one table", async () => {
    const fetchMock = vi.fn<typeof fetch>(async () => json(page));
    vi.stubGlobal("fetch", fetchMock);

    const result = await factoryDatabaseApi.table("launches", { offset: 50, limit: 50 });

    expect(result.rows[0].rowid).toBe(3);
    expect(fetchMock.mock.calls[0][0]).toBe("/api/factory-database/tables/launches?offset=50&limit=50");
  });

  it("addresses one value by its rowid and column, encoding both names", async () => {
    const fetchMock = vi.fn<typeof fetch>(async () => json(detail));
    vi.stubGlobal("fetch", fetchMock);

    const result = await factoryDatabaseApi.cell("singletons", 7, "data_json", 0);

    expect(result.view).toBe("json");
    expect(fetchMock.mock.calls[0][0]).toBe(
      "/api/factory-database/tables/singletons/rows/7/cells/data_json?offset=0",
    );
    const unusual = vi.fn<typeof fetch>(async () => json(detail));
    vi.stubGlobal("fetch", unusual);
    await factoryDatabaseApi.cell("odd/table", 1, "a column", 0);
    expect(unusual.mock.calls[0][0]).toBe(
      "/api/factory-database/tables/odd%2Ftable/rows/1/cells/a%20column?offset=0",
    );
  });

  it("surfaces the Factory Backend's message when a request is refused", async () => {
    vi.stubGlobal("fetch", vi.fn<typeof fetch>(async () => json({ detail: "No such table in factory.db." }, 404)));

    await expect(factoryDatabaseApi.table("nope", { offset: 0, limit: 50 })).rejects.toThrow(
      "No such table in factory.db.",
    );
  });

  it("refuses a response that does not match the contract instead of rendering it", async () => {
    vi.stubGlobal("fetch", vi.fn<typeof fetch>(async () => json({ ...page, rows: [{ rowid: 3 }] })));

    await expect(factoryDatabaseApi.table("launches", { offset: 0, limit: 50 })).rejects.toThrow();
  });
});
