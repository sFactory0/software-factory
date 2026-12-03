# @software-factory/db

The `database` Factory Feature of Software Factory: connection settings from `DATABASE_URL` and `RESOURCE_PLANE_CA_CERT`, a Drizzle client on node-postgres, the `factory` Postgres schema with its migrations, a health check and the migration runner. The package is prebuilt: compiled JavaScript, type declarations and migrations only.

```ts
import { createDb, databaseCheck, runMigrations } from "@repo/db"; // alias for @software-factory/db
```

## Health check

`databaseCheck(db, options?)` returns the probe for `createHealthHandler({ database: ... })`. It runs `select 1` and then confirms that every factory migration folder was applied: the tracking table `drizzle.__factory_<name>_migrations` must exist and hold at least as many rows as the folder has migrations. Otherwise the check is `unavailable`, which is how a deploy that skipped the compose `migrate` service shows up in `/api/health` and in `projects verify`. The check only reads and never throws.

```ts
databaseCheck(db); // the package's own dbMigrations
databaseCheck(db, { factoryMigrations: [dbMigrations, authMigrations] }); // when the project also applies the auth migrations
```

Upgrading from `1.0.0` to `1.1.0`: pass the same `factoryMigrations` list to `databaseCheck` as to `runMigrations`. A project with `auth` that keeps `databaseCheck(db)` still reports `ok`, but only confirms the `db` migrations.

Regenerate the factory migrations with `pnpm db:generate` inside `app-template/packages/db`. See [`app-template/README.md`](../../README.md) and ADR 0139.

## Payload files

`payload/` holds the files a project needs for the database and cannot import. `modal-sandbox projects sync <repo>` copies each `payload/<path>` to `<path>` in the project from the installed package, never on install ([ADR 0137](../../../docs/adr/0137-factory-services-are-delivered-as-prebuilt-packages.md)). They are factory-owned and never edited by hand; `sync --check` fails when one differs.

| File | Contents |
| --- | --- |
| `apps/web/drizzle.config.ts` | Drizzle Kit configuration for the project's own tables: schema `apps/web/db/schema.ts`, migrations in `apps/web/drizzle`, connection from `resolveDatabaseConfig()`. It is a `.ts` file that is copied and never imported, so `scripts/assert-prebuilt.mjs` allows it under `payload/` only |
| `docker-compose.db.yml` | Local PostgreSQL 16 (`postgres:16-alpine`, the Resource Plane's major version) on `127.0.0.1:5432` with the credentials of the default `DATABASE_URL`: `docker compose -f docker-compose.db.yml up -d --wait`. `DATABASE_LOCAL_PORT` and `DATABASE_CONTAINER_NAME` override the port and container name |
