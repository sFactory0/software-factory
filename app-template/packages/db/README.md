# @repo/db

The database starter module copied into a generated project's `packages/db`. It provides connection settings from `DATABASE_URL` and `RESOURCE_PLANE_CA_CERT`, a Drizzle client on node-postgres, the `factory` Postgres schema with its migrations, a health check and the migration runner.

```ts
import { createDb, databaseCheck, runMigrations } from "@repo/db";
```

`databaseCheck(db)` runs `select 1` and confirms that the shared migrations were applied: the tracking table `drizzle.__factory_db_migrations` must exist and hold at least as many rows as the module ships migrations (`DB_MIGRATION_COUNT` in `src/migration-count.ts`). Otherwise it reports `unavailable`. The check only reads and never throws.

`payload/` holds the project files copied by `create-app`: `apps/web/drizzle.config.ts` and `docker-compose.db.yml` (local PostgreSQL 16 on `127.0.0.1:5432`). Both become ordinary project-owned files after scaffolding. See [`app-template/README.md`](../../README.md) and ADR 0139.
