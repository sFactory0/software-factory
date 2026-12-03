import { defineRelations, sql } from "drizzle-orm";
import { drizzle } from "drizzle-orm/node-postgres";
import { Pool, type PoolConfig } from "pg";
import { resolveDatabaseConfig, type DatabaseConfig } from "./config.js";
import { DB_MIGRATION_COUNT } from "./migration-count.js";
import { factoryTrackingTable, TRACKING_SCHEMA } from "./tracking.js";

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

/** The number of rows in the `db` tracking table. A missing table makes the query throw. */
async function countApplied(db: Queryable): Promise<number> {
  const table = sql`${sql.identifier(TRACKING_SCHEMA)}.${sql.identifier(factoryTrackingTable("db"))}`;
  const result = await db.execute(sql`select count(*)::int as applied from ${table}`);
  const rows = Array.isArray(result) ? result : (result as { rows?: unknown[] } | null)?.rows;
  const applied = Number((rows?.[0] as { applied?: unknown } | undefined)?.applied);
  if (!Number.isInteger(applied)) throw new Error("unreadable tracking table count");
  return applied;
}

/**
 * The `checks.database` probe for the health handler.
 *
 * It runs a trivial query, then confirms that the factory migrations were
 * applied: the tracking table `drizzle.__factory_db_migrations` must hold at
 * least as many rows as the package ships migrations. A database that answers
 * but has no schema, which is what a Hosted App is left with when its
 * `migrate` step did not run, reports `unavailable`. More rows (a later
 * package version was applied) are fine. The probe only reads, and any
 * failure, including a missing tracking table, is `unavailable` rather than an
 * error. The factory's `db:migrate` applies every factory folder in one run, so
 * this one table also shows whether the other factory packages' migrations ran.
 *
 * @example
 * export const GET = createHealthHandler({ database: databaseCheck(db) });
 */
export function databaseCheck(db: Queryable): () => Promise<"ok" | "unavailable"> {
  return async () => {
    try {
      await db.execute(sql`select 1`);
      return (await countApplied(db)) >= DB_MIGRATION_COUNT ? "ok" : "unavailable";
    } catch {
      return "unavailable";
    }
  };
}
