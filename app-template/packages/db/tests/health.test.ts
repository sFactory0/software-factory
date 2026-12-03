import { PgDialect } from "drizzle-orm/pg-core";
import { afterEach, describe, expect, it, vi } from "vitest";
import { databaseCheck, type Queryable } from "../src/index.js";
import { DB_MIGRATION_COUNT } from "../src/migration-count.js";

const dialect = new PgDialect();
const TABLE = "__factory_db_migrations";

/**
 * A fake database. `applied` is the row count of the tracking table, or
 * `undefined` when the table does not exist, which makes the query throw as
 * Postgres does. Every statement that was sent is recorded.
 */
function fakeDb(applied: number | undefined) {
  const statements: string[] = [];
  const db: Queryable = {
    async execute(query) {
      const { sql: text } = dialect.sqlToQuery(query);
      statements.push(text);
      if (/^select 1$/i.test(text)) return { rows: [{ "?column?": 1 }] };
      if (applied === undefined || !text.includes(`"drizzle"."${TABLE}"`)) {
        throw new Error(`relation "drizzle.${TABLE}" does not exist`);
      }
      return { rows: [{ applied }] };
    },
  };
  return { db, statements };
}

describe("databaseCheck", () => {
  it("ships at least one migration, so the check has something to confirm", () => {
    expect(DB_MIGRATION_COUNT).toBeGreaterThan(0);
  });

  it("is ok when the database answers and every migration is applied", async () => {
    const { db, statements } = fakeDb(DB_MIGRATION_COUNT);
    expect(await databaseCheck(db)()).toBe("ok");
    expect(statements).toEqual([
      "select 1",
      `select count(*)::int as applied from "drizzle"."${TABLE}"`,
    ]);
  });

  it("is unavailable when the schema is missing", async () => {
    expect(await databaseCheck(fakeDb(undefined).db)()).toBe("unavailable");
  });

  it("is unavailable when the tracking table exists but holds no row", async () => {
    expect(await databaseCheck(fakeDb(0).db)()).toBe("unavailable");
  });

  it("stays ok when the database holds more rows than this package version ships", async () => {
    expect(await databaseCheck(fakeDb(DB_MIGRATION_COUNT + 5).db)()).toBe("ok");
  });

  it("is unavailable when fewer migrations are applied than the package ships", async () => {
    vi.resetModules();
    vi.doMock("../src/migration-count.js", () => ({ DB_MIGRATION_COUNT: 3 }));
    const { databaseCheck: strict } = await import("../src/client.js");
    expect(await strict(fakeDb(2).db)()).toBe("unavailable");
    expect(await strict(fakeDb(3).db)()).toBe("ok");
    expect(await strict(fakeDb(4).db)()).toBe("ok");
  });

  it("is unavailable, and never throws, when the connection fails", async () => {
    const refused: Queryable = {
      execute: async () => {
        throw new Error("connection refused");
      },
    };
    await expect(databaseCheck(refused)()).resolves.toBe("unavailable");
  });

  it("is unavailable when the probe throws synchronously or answers something unreadable", async () => {
    const sync: Queryable = {
      execute: () => {
        throw new Error("pool closed");
      },
    };
    await expect(databaseCheck(sync)()).resolves.toBe("unavailable");
    const unreadable: Queryable = { execute: async () => ({ rows: [] }) };
    await expect(databaseCheck(unreadable)()).resolves.toBe("unavailable");
    const nothing: Queryable = { execute: async () => undefined };
    await expect(databaseCheck(nothing)()).resolves.toBe("unavailable");
  });

  it("accepts a driver whose result is a plain array of rows", async () => {
    const db: Queryable = {
      async execute(query) {
        return /^select 1$/i.test(dialect.sqlToQuery(query).sql) ? [] : [{ applied: DB_MIGRATION_COUNT }];
      },
    };
    expect(await databaseCheck(db)()).toBe("ok");
  });

  it("sees the migrations applied after an unavailable answer, without a restart", async () => {
    let applied: number | undefined;
    const { db } = fakeDb(undefined);
    const live: Queryable = { execute: (query) => fakeDb(applied).db.execute(query) };
    const check = databaseCheck(live);
    expect(await check()).toBe("unavailable");
    applied = DB_MIGRATION_COUNT;
    expect(await check()).toBe("ok");
    expect(db).toBeDefined();
  });
});

afterEach(() => {
  vi.doUnmock("../src/migration-count.js");
});
