import fs from "node:fs";
import path from "node:path";
import { describe, expect, it } from "vitest";
import {
  dbMigrations,
  factoryTrackingTable,
  runMigrations,
  TRACKING_SCHEMA,
} from "../src/index.js";

// Validation runs before any query, so no database is needed here.
const noDb = {} as Parameters<typeof runMigrations>[0];

describe("runMigrations validation", () => {
  it("tracks each factory folder in its own table in the drizzle schema", () => {
    expect(TRACKING_SCHEMA).toBe("drizzle");
    expect(factoryTrackingTable("db")).toBe("__factory_db_migrations");
    expect(factoryTrackingTable("auth")).toBe("__factory_auth_migrations");
  });

  it("ships a migration folder that creates the factory schema", () => {
    expect(fs.existsSync(dbMigrations.folder)).toBe(true);
    const sql = fs
      .readdirSync(dbMigrations.folder)
      .map((entry) =>
        path.join(dbMigrations.folder, entry, "migration.sql"),
      )
      .filter((file) => fs.existsSync(file))
      .map((file) => fs.readFileSync(file, "utf-8"))
      .join("\n");
    expect(sql).toContain('CREATE SCHEMA IF NOT EXISTS "factory"');
  });

  it("rejects duplicate folder names", async () => {
    await expect(
      runMigrations(noDb, { factoryMigrations: [dbMigrations, dbMigrations] }),
    ).rejects.toThrow(/Duplicate/);
  });

  it("rejects names that would make an unsafe table name", async () => {
    await expect(
      runMigrations(noDb, {
        factoryMigrations: [{ name: "Bad-Name", folder: dbMigrations.folder }],
      }),
    ).rejects.toThrow(/Invalid factory migration name/);
  });

  it("rejects a missing factory or project folder", async () => {
    await expect(
      runMigrations(noDb, {
        factoryMigrations: [{ name: "auth", folder: "/does/not/exist" }],
      }),
    ).rejects.toThrow(/not found/);
    await expect(
      runMigrations(noDb, { projectMigrationsFolder: "/does/not/exist" }),
    ).rejects.toThrow(/the project/);
  });
});
