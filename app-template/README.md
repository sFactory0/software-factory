# App Template

Canonical Next.js 16 web and optional Expo React Native starter blueprint for Software Factory. It is materialized by `create-app` on a workstation or from `/opt/app-template` inside a sandbox.

The template is a source blueprint, not a versioned package registry. `create-app` copies the selected starter source, glue, compose, Dockerfile, workspace and skill files into the generated application as ordinary project-owned files. Every generated file can be edited in place: there is no feature registry, release tarball, payload synchronization or removed per-project feature record.

```bash
# Full-stack defaults: web, database starter, authentication, skills, install and Git.
create-app my-app -y

# Minimal web app without database or authentication starter files.
create-app my-demo --no-db --no-auth -y

# Opt-in GitHub repository push and optional direct Hosted App deployment.
create-app my-app --github --deploy -y
```

`base/` supplies the root workspace files. `apps/web/base` supplies the web starter pages, and `apps/web/glue-db` and `apps/web/glue-auth` the glue files that `--db` and `--auth` add. `apps/mobile/base` supplies the optional mobile client. `packages/` holds the source modules (`web`, `db`, `auth`, `styling`, `storage`) that `create-app` copies into the generated project as local workspace modules under `packages/`; `web` and `styling` are always copied, `db` and `auth` only when selected. Build and non-importable files live under each module's `payload/` folder and are copied to the project root by `create-app`. `skills.json` defines the agent skill allowlist.

This directory is excluded from the factory's pnpm workspace. Run installation, tests, and app commands inside a generated application. Configure `DATABASE_URL` before using database-backed starter files; credentials and cloud resources are opt-in rather than prerequisites for a minimal web scaffold.

See [application creation and deployment](../docs/guides/applications.md) for local/cloud prerequisites, Hosted App HTTPS, environment handling and teardown; [CLI reference](../docs/guides/cli.md) for options; and [ADR 0246](../docs/adr/0246-remove-project-adoption-and-factory-feature-ownership.md) for the decision to remove the former adoption workflow and per-feature ownership model.

## Starter modules

| Module | Contents |
| --- | --- |
| `web` | `createHealthHandler(checks)` and shared types (`ApiResponse`, `User`, `Session`, `HealthCheckResponse`). Its `payload/` ships `Dockerfile`, `.dockerignore`, `docker-compose.yml`, `pnpm-workspace.yaml` and `.github/workflows/factory-image.yml`. |
| `styling` | The Warm Canvas design tokens as a Tailwind v4 `@theme` block (`theme.css`) and TypeScript tokens (`colors`, `typography`, `spacing`, `radii`, `warmCanvasPreset`). |
| `db` | `resolveDatabaseConfig`, `createDb(schema)`, `databaseCheck(db)`, the `factory` Postgres schema and migrations, `runMigrations`, plus `payload/apps/web/drizzle.config.ts` and `payload/docker-compose.db.yml` (local PostgreSQL 16). |
| `auth` | `createAuth({ db, schema })` on Better Auth with the Drizzle adapter, `toNextJsHandler`, the allowlist helpers, the authentication tables and `authMigrations`. |
| `storage` | `createStorage()` and `createS3Client(config)` over the `create-s3` variables, `storageCheck(storage)`, and `payload/docker-compose.storage.yml` (local SeaweedFS). No `create-app` option selects it yet; copy it into a project when needed. |

The generated project imports the selected local modules through `@repo/web`, `@repo/styling`, and `@repo/db`/`@repo/auth` when selected. `create-app` adds `workspace:*` dependencies for those modules, and the root `postinstall` script compiles them to `dist/` so the Next app, the migration script and the TypeScript checks resolve them. `@repo/storage` is not copied by `create-app` by default; copy it into `packages/storage` and add its workspace dependency when needed.

### How `create-app` writes a project

In order, `create-app`:

1. Writes the root files of `base/` and the web starter, parameterizing the project name and scripts.
2. Writes the selected project-owned payload files (`Dockerfile`, `.dockerignore`, `docker-compose.yml`, `pnpm-workspace.yaml`, `.github/workflows/factory-image.yml`, and with `--db` `apps/web/drizzle.config.ts` and `docker-compose.db.yml`).
3. Copies each selected source module into `packages/<name>` with its source, migrations, tsconfig and an adjusted package manifest named `@repo/<name>`.
4. Writes the selected glue files (`db/index.ts`, `db/schema.ts`, `scripts/migrate.mjs`, the health route, and with auth `lib/auth.ts`, `lib/auth-client.ts` and the auth route) and environment files. They are ordinary project files from then on.
5. When `--mobile-app` is selected, writes the Expo client and points it at the local workspace modules.
6. Writes a project `README.md` and appends a Project section to `AGENTS.md` describing the project-owned files, local commands, retained workflow skills and credential boundaries. With `--skills`, copies the allowlisted agent skills and docs from `skills.json`.
7. Runs `pnpm install` unless `--no-install` is given, then optionally initializes Git and commits.
8. With `--github`, creates and pushes the repository; with `--deploy` (which requires `--github`), deploys the pushed repository to the Factory Host.

### Health and database contracts

`/api/health` always answers HTTP 200 (ADR 0139). Its body is `status` (`ok`, or `degraded` when any check is `unavailable`), `uptime`, `timestamp`, `environment` and a `checks` map keyed by service. A check that throws, rejects or exceeds `timeoutMs` (default 3000) counts as `unavailable`. The checks run in parallel, so the handler answers within the slowest check, at most `timeoutMs`; the default stays below the 5 s `healthcheck.timeout` of `docker-compose.yml`, so a slow dependency makes the response `degraded` in time instead of failing the container's probe.

`databaseCheck(db)` runs `select 1` and then confirms that the shared migrations were applied: the tracking table `drizzle.__factory_db_migrations` must hold at least as many rows as the module ships migrations (a static count in `src/migration-count.ts`). A missing table or fewer rows is `unavailable`, so a deploy whose `migrate` step did not run never reports the database `ok`.

`DATABASE_URL` is the connection string; without it the Local Environment database (`postgres://postgres:postgres@localhost:5432/app`) is used. TLS is used when the URL carries `sslmode=require`, `verify-ca` or `verify-full`; `RESOURCE_PLANE_CA_CERT` is the path of the certificate authority the server certificate is verified against, and an unreadable path is an error. `createDb(schema)` connects lazily, so a build needs no database.

`runMigrations(db, { factoryMigrations, projectMigrationsFolder })` applies the shared migration folders first and then the project's. Each shared folder is a `{ name, folder }` entry tracked in its own table, `drizzle.__factory_<name>_migrations`. The project's own folder keeps Drizzle's default `drizzle.__drizzle_migrations`.

### Authentication contract

`createAuth({ db, schema })` reads `SIGNUP_OPEN`, `SIGNUP_ALLOWLIST`, `BETTER_AUTH_SECRET` and `NEXT_PUBLIC_APP_URL`. With `SIGNUP_OPEN=true`, any email may sign up and the allowlist is ignored. Otherwise sign-up is restricted to the emails in `SIGNUP_ALLOWLIST` (comma-separated, case-insensitive); an empty or missing list refuses every sign-up with HTTP 403 `Sign-up is closed`. `create-app --auth` writes `SIGNUP_OPEN=true` by default. Its tables live in the `factory` schema, and its migration folder, `authMigrations`, is applied through the runner and tracked in `drizzle.__factory_auth_migrations`, so a project that does not pass it never gets them: `runMigrations(db, { factoryMigrations: [dbMigrations, authMigrations], ... })`.

The generated browser auth client omits `baseURL`, so Better Auth uses its same-origin `/api/auth` default; it does not bake `NEXT_PUBLIC_APP_URL` into the browser bundle. The auth server keeps reading `NEXT_PUBLIC_APP_URL` from its runtime environment. `EXPO_PUBLIC_API_URL` remains in `.env.example` for the optional mobile app, which reads it in its own Expo build.

### Factory Test User ensure (ADR 0234)

The auth module has a local-only capability that makes the Factory Test User exist with a known email, name and password, so `run-project` can sign a local session in. It is served by `POST /api/auth/factory-test-user/ensure` with the JSON body `{ email, name, password }`. In code, `ensureFactoryTestUser(auth, identity, { env })` does the same in-process. The contract is in [`packages/auth/README.md`](packages/auth/README.md), and the decision in [ADR 0234](../docs/adr/0234-factory-test-user.md).

- **Local only.** It acts only when `NODE_ENV` is `development` or `test` and the app is served from a loopback host (`localhost`, `127.0.0.1`, `[::1]`). Anything else answers 403 `FACTORY_TEST_USER_NOT_LOCAL` and changes nothing.
- **Stable ID.** The row keeps the ID `factory-test-user`, and reconciliation looks up that ID, never the email.
- **Session revocation.** A new email or password is a credential change: it revokes every session of that user. Identical identity writes nothing.
- **Collision refusal.** If the email belongs to another user, it answers 409 `FACTORY_TEST_USER_EMAIL_TAKEN` and changes neither account.
- **Input and output.** A valid email, non-blank name, and 8–128 character password with no control characters are required; otherwise it answers 400 `FACTORY_TEST_USER_INVALID`. The password is never returned or logged.

### Styling and the web base

`@import "@repo/styling/theme.css"` under Tailwind v4 supplies the colors and radii as one `@theme` block. The starter always copies and imports the local `@repo/styling` module, replacing the base `@theme` block with that import. Fonts and spacing stay in the TypeScript tokens, because a `--font-sans` in the theme would change the base font.

### Object-storage contract

The client reads `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`, `AWS_ENDPOINT_URL_S3`, `AWS_REGION` (default `us-east-1`) and `S3_BUCKET_NAME`. `create-s3` prints connection details without writing a file. Without `AWS_ENDPOINT_URL_S3` the Local Environment object storage is used; with it, a missing variable is an error that names it, so a half-configured Staging Environment never falls back to local values. `createStorage({ prefix })` reads environment variables with that prefix. Addressing is path-style, and `createStorage()` reads the environment on first use, so a build needs none.

`checks.storage` writes a probe object under `.factory-health/`, reads it back, deletes it and reports `ok`; any failure, including a read-back that differs, is `unavailable`. `payload/docker-compose.storage.yml` is the local SeaweedFS definition: SeaweedFS from `chrislusf/seaweedfs`, pinned to a version tag, on `127.0.0.1:8333` (`S3_LOCAL_PORT` overrides the host port) with local-only credentials that match the module defaults. The bucket is created on the first write.

### Developing and testing the template

The template uses pnpm 12.25.1 (`packageManager`, the Dockerfile and the integration workspace). The web Dockerfile uses the Node major in `sandboxes/shared/image/manifest.yaml`; run `python -m sandbox.template_node` after changing that manifest pin. Each module under `packages/` is its own project outside the root workspace; install with `pnpm install` inside it, then `pnpm typecheck`, `pnpm test` and `pnpm build`. pnpm 12 reads which dependency build scripts may run from `pnpm-workspace.yaml` (`allowBuilds`), not from `package.json`. With pnpm 12.25.1, undecided scripts are listed under "Packages awaiting approval" and install exits 0, skipping them. Projects should approve needed scripts in their own `allowBuilds` or accept that they are skipped. `packages/db` and `packages/auth` carry that file. Do not pass `--ignore-workspace`: it also skips that file. A new lockfile must be written by pnpm 12, which refuses versions published in the last day (`minimumReleaseAge`).

`integration/tests/create-app.test.ts` runs the real `create-app`, checks the generated files are project-owned (no feature registry, manifest, tarball dependencies or factory ownership headers), installs, typechecks, tests and builds the project, builds its generated Docker image and applies the shared and project migrations through Compose against a PostgreSQL 16 container, and reads `/api/health` from the standalone server. It needs Docker and network access, and skips itself with a stated reason where Docker is missing:

```bash
cd app-template/integration
pnpm install
pnpm test   # REQUIRE_DOCKER_INTEGRATION=1 fails instead of skipping
```
