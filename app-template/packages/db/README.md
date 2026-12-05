# @software-factory/db

The `database` Factory Feature of Software Factory: connection settings from `DATABASE_URL` and `RESOURCE_PLANE_CA_CERT`, a Drizzle client on node-postgres, the `factory` Postgres schema with its migrations, a health check and the migration runner. The package is prebuilt: compiled JavaScript, type declarations and migrations only.

```ts
import { createDb, databaseCheck, runMigrations } from "@repo/db"; // alias for @software-factory/db
```

## Health check

`databaseCheck(db)` returns the probe for `createHealthHandler({ database: ... })`. It runs `select 1` and then confirms that the factory migrations were applied: the tracking table `drizzle.__factory_db_migrations` must exist and hold at least as many rows as the package ships migrations (`DB_MIGRATION_COUNT` in `src/migration-count.ts`). Otherwise the check is `unavailable`, which is how a deploy that skipped the compose `migrate` service shows up in `/api/health` and in `projects verify`. More rows than the count, from a later package version, are fine. The check only reads and never throws.

The count is a constant, not a read of the `migrations/` folder, so a route that imports `databaseCheck` has nothing for a bundler to follow: `new URL("../migrations", import.meta.url)` in `migrate.ts` breaks a Next/Turbopack build and, once bundled, no longer points into the package. A test fails when the number of folders in `migrations/` differs from the count, so when you generate a migration with `pnpm db:generate`, update the constant. Nothing in `client.ts` may import `migrate.ts`.

Upgrading from `1.0.0` needs no code change: update the dependency and deploy so the `migrate` service runs.

## Payload files

`payload/` holds the files a project needs for the database and cannot import. `modal-sandbox projects sync <repo>` copies each `payload/<path>` to `<path>` in the project from the installed package, never on install ([ADR 0137](../../../docs/adr/0137-factory-services-are-delivered-as-prebuilt-packages.md)). They are factory-owned and never edited by hand; `sync --check` fails when one differs.

| File | Contents |
| --- | --- |
| `apps/web/drizzle.config.ts` | Drizzle Kit configuration for the project's own tables: schema `apps/web/db/schema.ts`, migrations in `apps/web/drizzle`, connection from `resolveDatabaseConfig()`. It is a `.ts` file that is copied and never imported, so `scripts/assert-prebuilt.mjs` allows it under `payload/` only |
| `docker-compose.db.yml` | Local PostgreSQL 16 (`postgres:16-alpine`, the Resource Plane's major version) on `127.0.0.1:5432` with the credentials of the default `DATABASE_URL`: `docker compose -f docker-compose.db.yml up -d --wait`. The container is named `<Compose project>-database`, so set `COMPOSE_PROJECT_NAME` when two checkouts must not collide; `DATABASE_LOCAL_PORT` and `DATABASE_CONTAINER_NAME` override the port and container name |
