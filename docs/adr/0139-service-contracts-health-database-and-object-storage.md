# Service Contracts: Health, Database, Authentication and Object Storage

**Status**: Accepted and implemented: `web` 1.3.0, `db` 1.2.0 and `auth` 1.1.0. Builds on [ADR 0135](0135-app-template-as-separately-versioned-factory-features.md) and [ADR 0137](0137-factory-services-are-delivered-as-prebuilt-packages.md), and on the verification of [ADR 0138](0138-connecting-an-existing-repository-to-the-factory.md); the hosting of the compose files is **amended by** [ADR 0144](0144-a-factory-project-carries-a-portable-core-and-runs-without-the-factory.md). **Amended by**: [ADR 0246](0246-remove-project-adoption-and-factory-feature-ownership.md) — App Template source is project-owned, removed adoption/feature/Vercel-hosting behavior is superseded, and repository environment records remain.

Each service package implements a contract, and Feature Version `1.0.0` is its first. The factory's names win: a project that used different names adapts its code to them, and the factory does not emit alias variables.

## Health

`/api/health` always answers with HTTP 200. Its body carries `status`, `uptime`, `timestamp`, `environment` and a `checks` map keyed by service (`database`, `storage`). `status` is `degraded` when any check is unavailable and `ok` otherwise. A failing dependency does not make the response an error, so the container's own health check, which fails on HTTP errors only, does not stop a Hosted App during a temporary Resource Plane outage, and a completed integration is never removed by an outage. Verification reads the body and requires the check for each resource-backed feature to be `ok`.

(Amended by issue #263, `web` 1.1.1: the guarantee holds only if the handler answers before the container's probe gives up. The compose health check has `timeout: 5s`, and the handler's default per-check timeout was also 5000 ms, so a dependency that hung for the full 5 s made the probe fail and, after five failures, marked the container `unhealthy`. The default per-check timeout is now 3000 ms, below the probe's timeout. The checks run in parallel, so the handler's worst case is the slowest check, bounded by that timeout. A test reads `healthcheck.timeout` from the payload compose file, so the two values cannot drift apart. `HealthHandlerOptions.timeoutMs` remains the override; a project that sets it must keep it below the probe's timeout. No contract name changes.)

## Database

- The connection string comes from `DATABASE_URL`, and trust in the Resource Plane's certificate authority comes from `RESOURCE_PLANE_CA_CERT`.
- Factory tables live in the `factory` Postgres schema with migrations shipped in the package. The project's tables stay in its own schema and migration folder.
- The web workspace has a `db:migrate` script that runs the factory's migrations first and then the project's. The compose `migrate` service runs it. (Amended by [ADR 0144](0144-a-factory-project-carries-a-portable-core-and-runs-without-the-factory.md), `web` 1.1.0: the `web` and `migrate` services live in a portable `docker-compose.yml` that runs on any Docker host. What only the Factory Host needs, the `dbhost-network` network, the `.certs` mount with `RESOURCE_PLANE_CA_CERT`, and the container name that the Host Ingress Proxy routes to, moved into a Host Overlay, `docker-compose.factory-host.yml`, which `deploy-app` writes beside the project's files and passes with `-f` to every compose command it runs. The portable file publishes `web` on `127.0.0.1:${WEB_PORT:-3000}` so a clone can be opened in a browser without exposing it to the network, and the overlay removes that port on the Factory Host (`ports: !reset []`), where Hosted Apps share one machine and the ingress proxy reaches the container by name. The contract names in this ADR do not change.)
- `checks.database` runs a trivial query. From `db` 1.1.0 it also confirms that the factory migrations were applied: the tracking table `drizzle.__factory_db_migrations` must hold at least as many rows as the package ships migrations, otherwise the check is `unavailable`. A deploy whose `migrate` step did not run then fails verification instead of being recorded (issue #246). The count is a constant in the package, checked against the migrations folder by a test, because the health route is bundled and cannot read the folder at runtime.
- The local Postgres definition uses the Resource Plane's major version.

## Authentication

`auth` requires `web` and `database`, because Better Auth's Drizzle adapter persists to the database. Sign-up is restricted to the emails in `SIGNUP_ALLOWLIST`, a comma-separated list, **unless `SIGNUP_OPEN=true`**, which lets any email sign up and ignores the allowlist. An empty list with `SIGNUP_OPEN` unset or false means no sign-ups, and the connect flow sets it in `staging.env`. The public URL comes from `NEXT_PUBLIC_APP_URL`, which `deploy-app` sets per host, and the signing secret from `BETTER_AUTH_SECRET`. (Amended by [ADR 0178](0178-staging-sign-up-is-open-by-default.md) on 2026-12-09: `create-app --auth` and `projects provision auth` now write `SIGNUP_OPEN=true` by default locally and in staging; `--no-signup-open` restores the allowlist-only behaviour.)

## Object storage

The project's S3 client reads the variables `create-s3 --write-env` writes: `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`, `AWS_ENDPOINT_URL_S3`, `AWS_REGION` and `S3_BUCKET_NAME`. `checks.storage` writes, reads and deletes a probe object. The local object-storage definition is factory-owned.

## Consequences

- An existing project renames its own variables and scripts to these names, for example `BETTER_AUTH_URL` to `NEXT_PUBLIC_APP_URL` and `db-migrate` to `db:migrate`.
- A later breaking change to any name needs a major Feature Version and a migration note.
