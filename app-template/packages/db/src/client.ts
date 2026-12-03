import { defineRelations, sql } from "drizzle-orm";
import { drizzle } from "drizzle-orm/node-postgres";
import { Pool, type PoolConfig } from "pg";
import fs from "node:fs";
import path from "node:path";
import { resolveDatabaseConfig, type DatabaseConfig } from "./config.js";
import {
  dbMigrations,
  factoryTrackingTable,
  TRACKING_SCHEMA,
  type FactoryMigrationFolder,
} from "./migrate.js";

const CONNECTION_TIMEOUT_MS = 5000;

export interface CreateDbOptions {
  /** Connection settings. Defaults to `resolveDatabaseConfig()`. */
  config?: DatabaseConfig;
  /** Extra node-postgres pool settings, for example `max`. */
  pool?: Omit<PoolConfig, "connectionString" | "ssl">;
}

/**
 * Creates the Drizzle client on node-postgres for the project's schema module.
 *
 * The pool connects lazily, so importing this module during a build does not
 * need a database. A dropped connection is logged rather than thrown: an idle
 * client error that nobody handles would otherwise crash the process, and a
 * temporary Resource Plane outage must show up as a `degraded` health check.
 */
export function createDb<TSchema extends Record<string, unknown>>(
  schema: TSchema,
  options: CreateDbOptions = {},
) {
  const { connectionString, ssl } = options.config ?? resolveDatabaseConfig();
  const pool = new Pool({
    connectionTimeoutMillis: CONNECTION_TIMEOUT_MS,
    ...options.pool,
    connectionString,
    ...(ssl ? { ssl } : {}),
  });
  pool.on("error", (error) => {
    console.error(`[db] idle client error: ${error.message}`);
  });
  return drizzle({ client: pool, relations: defineRelations(schema) });
}

/** The smallest surface `databaseCheck` needs, satisfied by `createDb`'s result. */
export interface Queryable {
  execute(query: ReturnType<typeof sql>): PromiseLike<unknown>;
}

export interface DatabaseCheckOptions {
  /**
   * The factory migration folders whose application the check confirms.
   * Defaults to this package's own. A project that also applies another
   * factory package's migrations passes the same list it gives
   * `runMigrations`: `[dbMigrations, authMigrations]`.
   */
  factoryMigrations?: FactoryMigrationFolder[];
}

/** The number of migrations in a folder: the subfolders that hold a `migration.sql`, as Drizzle reads them. */
function countMigrations(folder: string): number {
  return fs
    .readdirSync(folder)
    .filter((entry) => fs.existsSync(path.join(folder, entry, "migration.sql"))).length;
}

/** The number of rows in a tracking table. A missing table makes the query throw. */
async function countApplied(db: Queryable, name: string): Promise<number> {
  const table = sql`${sql.identifier(TRACKING_SCHEMA)}.${sql.identifier(factoryTrackingTable(name))}`;
  const result = await db.execute(sql`select count(*)::int as applied from ${table}`);
  const rows = Array.isArray(result) ? result : (result as { rows?: unknown[] } | null)?.rows;
  const applied = Number((rows?.[0] as { applied?: unknown } | undefined)?.applied);
  if (!Number.isInteger(applied)) throw new Error("unreadable tracking table count");
  return applied;
}

/**
 * The `checks.database` probe for the health handler.
 *
 * It runs a trivial query, then confirms that every factory migration folder
 * has been applied: each folder's tracking table
 * (`drizzle.__factory_<name>_migrations`) must hold at least as many rows as
 * the folder has migrations. A database that answers but has no schema, which
 * is what a Hosted App is left with when its `migrate` step did not run,
 * reports `unavailable`. The probe only reads, and any failure, including a
 * missing tracking table, is `unavailable` rather than an error.
 *
 * @example
 * export const GET = createHealthHandler({ database: databaseCheck(db) });
 *
 * @example
 * // A project that also applies the auth package's migrations:
 * databaseCheck(db, { factoryMigrations: [dbMigrations, authMigrations] });
 */
export function databaseCheck(
  db: Queryable,
  options: DatabaseCheckOptions = {},
): () => Promise<"ok" | "unavailable"> {
  const folders = options.factoryMigrations ?? [dbMigrations];
  const expected = new Map<string, number>();
  return async () => {
    try {
      await db.execute(sql`select 1`);
      for (const { name, folder } of folders) {
        let total = expected.get(name);
        if (total === undefined) {
          total = countMigrations(folder);
          expected.set(name, total);
        }
        if ((await countApplied(db, name)) < total) return "unavailable";
      }
      return "ok";
    } catch {
      return "unavailable";
    }
  };
}
