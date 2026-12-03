import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { PgDialect } from "drizzle-orm/pg-core";
import { afterAll, describe, expect, it } from "vitest";
import {
  databaseCheck,
  dbMigrations,
  type FactoryMigrationFolder,
  type Queryable,
} from "../src/index.js";

const dialect = new PgDialect();

/** A folder with `count` Drizzle 1.x style migrations, standing in for another factory package's. */
const scratch = fs.mkdtempSync(path.join(os.tmpdir(), "db-health-"));
afterAll(() => fs.rmSync(scratch, { recursive: true, force: true }));

let folders = 0;
function folderWith(name: string, count: number): FactoryMigrationFolder {
  folders += 1;
  const folder = path.join(scratch, `${folders}-${name}`);
  for (let i = 0; i < count; i += 1) {
    const dir = path.join(folder, `2026120200000${i}_step_${i}`);
    fs.mkdirSync(dir, { recursive: true });
    fs.writeFileSync(path.join(dir, "migration.sql"), "select 1;");
  }
  fs.mkdirSync(folder, { recursive: true });
  return { name, folder };
}

const DB_MIGRATIONS = fs
  .readdirSync(dbMigrations.folder)
  .filter((entry) => fs.existsSync(path.join(dbMigrations.folder, entry, "migration.sql"))).length;

/**
 * A fake database. `applied` maps a tracking table to its row count; a table
 * that is not listed does not exist, which makes the query throw as Postgres
 * does. Every statement that was sent is recorded.
 */
function fakeDb(applied: Record<string, number>) {
  const statements: string[] = [];
  const db: Queryable = {
    async execute(query) {
      const { sql: text } = dialect.sqlToQuery(query);
      statements.push(text);
      if (/^select 1$/i.test(text)) return { rows: [{ "?column?": 1 }] };
      const table = /from "drizzle"\."([^"]+)"/.exec(text)?.[1];
      if (table === undefined || !(table in applied)) {
        throw new Error(`relation "drizzle.${table}" does not exist`);
      }
      return { rows: [{ applied: applied[table] }] };
    },
  };
  return { db, statements };
}

describe("databaseCheck", () => {
  it("ships at least one migration, so the default check has something to confirm", () => {
    expect(DB_MIGRATIONS).toBeGreaterThan(0);
  });

  it("is ok when the database answers and its own migrations are applied", async () => {
    const { db, statements } = fakeDb({ __factory_db_migrations: DB_MIGRATIONS });
    expect(await databaseCheck(db)()).toBe("ok");
    expect(statements).toEqual([
      "select 1",
      'select count(*)::int as applied from "drizzle"."__factory_db_migrations"',
    ]);
  });

  it("is unavailable when the schema is missing", async () => {
    const { db } = fakeDb({});
    expect(await databaseCheck(db)()).toBe("unavailable");
  });

  it("is unavailable when the tracking table exists but holds no row", async () => {
    const { db } = fakeDb({ __factory_db_migrations: 0 });
    expect(await databaseCheck(db)()).toBe("unavailable");
  });

  it("is unavailable when fewer migrations are applied than the folder holds", async () => {
    const three = folderWith("db", 3);
    expect(await databaseCheck(fakeDb({ __factory_db_migrations: 2 }).db, { factoryMigrations: [three] })()).toBe("unavailable");
    expect(await databaseCheck(fakeDb({ __factory_db_migrations: 3 }).db, { factoryMigrations: [three] })()).toBe("ok");
  });

  it("stays ok when the database holds more rows than this package version ships", async () => {
    const { db } = fakeDb({ __factory_db_migrations: DB_MIGRATIONS + 5 });
    expect(await databaseCheck(db)()).toBe("ok");
  });

  it("only counts subfolders that hold a migration.sql", async () => {
    const mixed = folderWith("db", 2);
    fs.mkdirSync(path.join(mixed.folder, "notes"));
    fs.writeFileSync(path.join(mixed.folder, "README.md"), "not a migration");
    expect(await databaseCheck(fakeDb({ __factory_db_migrations: 2 }).db, { factoryMigrations: [mixed] })()).toBe("ok");
  });

  describe("with the auth migrations", () => {
    const auth = folderWith("auth", 2);
    const both = { factoryMigrations: [dbMigrations, auth] };

    it("is ok when both folders are applied", async () => {
      const { db, statements } = fakeDb({
        __factory_db_migrations: DB_MIGRATIONS,
        __factory_auth_migrations: 2,
      });
      expect(await databaseCheck(db, both)()).toBe("ok");
      expect(statements).toHaveLength(3);
      expect(statements[2]).toContain('"drizzle"."__factory_auth_migrations"');
    });

    it("is unavailable when only the db migrations ran, the state of a skipped auth migration", async () => {
      const { db } = fakeDb({ __factory_db_migrations: DB_MIGRATIONS });
      expect(await databaseCheck(db, both)()).toBe("unavailable");
    });

    it("is unavailable when the auth migrations are partly applied", async () => {
      const { db } = fakeDb({ __factory_db_migrations: DB_MIGRATIONS, __factory_auth_migrations: 1 });
      expect(await databaseCheck(db, both)()).toBe("unavailable");
    });

    it("does not ask about auth unless it is passed", async () => {
      const { db, statements } = fakeDb({ __factory_db_migrations: DB_MIGRATIONS });
      expect(await databaseCheck(db)()).toBe("ok");
      expect(statements.join("\n")).not.toContain("auth");
    });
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

  it("is unavailable when a migration folder cannot be read", async () => {
    const { db } = fakeDb({ __factory_db_migrations: 1 });
    const missing = { name: "db", folder: path.join(scratch, "does-not-exist") };
    await expect(databaseCheck(db, { factoryMigrations: [missing] })()).resolves.toBe("unavailable");
  });

  it("accepts a driver whose result is a plain array of rows", async () => {
    const db: Queryable = {
      async execute(query) {
        return /^select 1$/i.test(dialect.sqlToQuery(query).sql) ? [] : [{ applied: DB_MIGRATIONS }];
      },
    };
    expect(await databaseCheck(db)()).toBe("ok");
  });

  it("sees a migration that is applied after an unavailable answer, without a restart", async () => {
    const applied: Record<string, number> = {};
    const { db } = fakeDb(applied);
    const check = databaseCheck(db);
    expect(await check()).toBe("unavailable");
    applied.__factory_db_migrations = DB_MIGRATIONS;
    expect(await check()).toBe("ok");
  });
});
