import { authMigrations } from "@repo/auth";
import { databaseCheck, dbMigrations } from "@repo/db";
import { createHealthHandler } from "@repo/web";
import { db } from "../../../db";

export const dynamic = "force-dynamic";

// Keep this list the same as `factoryMigrations` in scripts/migrate.mjs, so the
// database reports `ok` only after every factory migration has been applied.
export const GET = createHealthHandler({
  database: databaseCheck(db, { factoryMigrations: [dbMigrations, authMigrations] }),
});
