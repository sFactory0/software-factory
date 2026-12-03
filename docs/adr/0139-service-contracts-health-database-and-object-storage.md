# Service Contracts: Health, Database, Authentication and Object Storage

**Status**: Accepted design; implementation pending. Builds on [ADR 0135](0135-app-template-as-separately-versioned-factory-features.md) and [ADR 0137](0137-factory-services-are-delivered-as-prebuilt-packages.md), and on the verification of [ADR 0138](0138-connecting-an-existing-repository-to-the-factory.md).

Each service package implements a contract, and Feature Version `1.0.0` is its first. The factory's names win: a project that used different names adapts its code to them, and the factory does not emit alias variables.

## Health

`/api/health` always answers with HTTP 200. Its body carries `status`, `uptime`, `timestamp`, `environment` and a `checks` map keyed by service (`database`, `storage`). `status` is `degraded` when any check is unavailable and `ok` otherwise. A failing dependency does not make the response an error, so the container's own health check, which fails on HTTP errors only, does not stop a Hosted App during a temporary Resource Plane outage, and a completed integration is never removed by an outage, as ADR 0102 intends. Verification reads the body and requires the check for each resource-backed feature to be `ok`.

## Database

- The connection string comes from `DATABASE_URL`, and trust in the Resource Plane's certificate authority comes from `RESOURCE_PLANE_CA_CERT`.
- Factory tables live in the `factory` Postgres schema with migrations shipped in the package. The project's tables stay in its own schema and migration folder.
- The web workspace has a `db:migrate` script that runs the factory's migrations first and then the project's. The compose `migrate` service runs it.
- `checks.database` runs a trivial query. From `db` 1.1.0 it also confirms that the factory migrations were applied: each factory migration folder's tracking table (`drizzle.__factory_<name>_migrations`) must hold at least as many rows as the folder has migrations, otherwise the check is `unavailable`. A deploy whose `migrate` step did not run then fails verification instead of being recorded (issue #246). The default folder is the package's own `dbMigrations`; a project that also applies `authMigrations` passes `[dbMigrations, authMigrations]` to `databaseCheck`.
- The local Postgres definition uses the Resource Plane's major version.

## Authentication

`auth` requires `web` and `database`, because Better Auth's Drizzle adapter persists to the database. Sign-up is restricted to the emails in `SIGNUP_ALLOWLIST`, a comma-separated list. An empty list means no sign-ups, and the connect flow sets it in `staging.env`. The public URL comes from `NEXT_PUBLIC_APP_URL`, which `deploy-app` sets per host, and the signing secret from `BETTER_AUTH_SECRET`.

## Object storage

The project's S3 client reads the variables `create-s3 --write-env` writes: `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`, `AWS_ENDPOINT_URL_S3`, `AWS_REGION` and `S3_BUCKET_NAME`. `checks.storage` writes, reads and deletes a probe object. The local object-storage definition is factory-owned.

## Consequences

- An existing project renames its own variables and scripts to these names, for example `BETTER_AUTH_URL` to `NEXT_PUBLIC_APP_URL` and `db-migrate` to `db:migrate`.
- A later breaking change to any name needs a major Feature Version and a migration note.
