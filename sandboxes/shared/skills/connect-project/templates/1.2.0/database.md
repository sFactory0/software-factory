# Database glue template — Feature Version 1.2.0

Checked against `@software-factory/db` 1.2.0 exports and the integration consumer fixture. Version 1.2.0 changes no package API: the local Compose payload now names its container `<Compose project>-database` instead of `app-database` (override with `DATABASE_CONTAINER_NAME`). The `databaseCheck` contract introduced in 1.1.0 is unchanged, and the glue files are the 1.1.0 ones. Adapt project paths while preserving these package contracts.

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

The package exports `createDb`, `databaseCheck`, `dbMigrations`, and `runMigrations`. `databaseCheck(db)` reports `ok` only when the database answers and `drizzle.__factory_db_migrations` holds at least as many rows as the package ships migrations. A database with no schema, which is what a deploy is left with when the `migrate` service did not run, reports `unavailable`, and `projects verify` then fails with a hint to run it. The glue needs no extra argument, including with `auth`: the `db:migrate` script applies the `db` and `auth` folders in one run, so the `db` tracking table shows whether it ran.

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
