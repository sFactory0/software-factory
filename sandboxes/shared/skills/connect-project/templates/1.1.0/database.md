# Database glue template — Feature Version 1.1.0

Checked against `@software-factory/db` 1.1.0 exports and the integration consumer fixture. Version 1.1.0 changes one contract: `databaseCheck` also confirms the factory migrations were applied (see below). The glue files are otherwise the 1.0.0 ones. Adapt project paths while preserving these package contracts.

```ts
// apps/web/db/index.ts
import { createDb } from "@repo/db";
import * as schema from "./schema";

export const db = createDb(schema);
```

```ts
// apps/web/app/api/health/route.ts
import { databaseCheck } from "@repo/db";
import { createHealthHandler } from "@repo/web";
import { db } from "../../../db";

export const dynamic = "force-dynamic";
export const GET = createHealthHandler({ database: databaseCheck(db) });
```

The package exports `createDb`, `databaseCheck`, `dbMigrations`, and `runMigrations`. `databaseCheck(db)` reports `ok` only when the database answers and every migration of `dbMigrations` is recorded in its tracking table (`drizzle.__factory_db_migrations`); a database with no schema, which is what a deploy is left with when the `migrate` service did not run, reports `unavailable`, and `projects verify` then fails with a hint to run it. A project that applies other factory migration folders passes the same list it gives `runMigrations`, for example `databaseCheck(db, { factoryMigrations: [dbMigrations, authMigrations] })`; the authentication template shows it. Keep the project's existing tables in `db/schema.ts`, which is passed directly to `createDb(schema)` so its queries retain their typed schema. The synced Drizzle config targets that project schema and the web workspace's `drizzle` migration folder. Run factory migrations before project migrations; keep project tables and domain logic in the project's schema. The synced local compose file uses PostgreSQL 16, matching the Resource Plane major version.

In `apps/web/package.json`, set `"db:migrate": "node scripts/migrate.mjs"`. The factory compose migrate service invokes this workspace script. Run it with `apps/web` as the working directory so the migration path matches the synced Drizzle config; supply local environment values through the process environment or the local `.env` files.

```js
// apps/web/scripts/migrate.mjs
import fs from "node:fs";
import path from "node:path";
import { createDb, dbMigrations, runMigrations } from "@repo/db";

for (const file of [".env", "../../.env"]) {
  if (fs.existsSync(file) && typeof process.loadEnvFile === "function") process.loadEnvFile(file);
}

const projectMigrationsFolder = path.resolve("drizzle");
const db = createDb({});
try {
  await runMigrations(db, {
    factoryMigrations: [dbMigrations],
    ...(fs.existsSync(projectMigrationsFolder) ? { projectMigrationsFolder } : {}),
  });
} finally {
  await db.$client.end();
}
```
