# App Template

Canonical Next.js 16 web and optional Expo React Native blueprint for Software Factory. It is materialized by `create-app` on a workstation or from `/opt/app-template` inside a sandbox.

The App Template release line begins at `1.0.0`; `VERSION` is `2.0.0`, because the starter now depends on the released packages instead of copying `theme` and `types` and the database and auth overlays (the tree of `app-template/v1.0.0` stays what `projects migrate-manifests` reads). A release is published by tagging the committed template tree as `app-template/v<VERSION>`. Published tag content is immutable; breaking generated-project changes require a major version, compatible additions a minor version, and fixes a patch version. The tag covers the starter content only (ADR 0135): `packages/`, `integration/`, `scripts/` and `features.json` are template-directory files that no project is scaffolded from, so changing them never makes a release look modified. Scaffolding records the locally verified web, styling, mobile and agent-skills features only when the starter matches that tag and the generated project's dependency installation, installed package versions and URLs, payload-file check, typecheck, production build, and default-branch commit all pass. Database and authentication stay pending until `modal-sandbox projects verify` passes staging deployment and health on the Factory Host or from a factory-repository Development Sandbox through the Factory Host; project sandboxes are refused. The verify gate does not run project tests, the Clean-Room Run is frozen by [ADR 0144](../docs/adr/0144-a-factory-project-carries-a-portable-core-and-runs-without-the-factory.md), and Docker is no longer required.

```bash
# Full-stack defaults: web, database, authentication, skills, install, and Git.
create-app my-app -y

# Minimal web app without persistence/authentication requirements.
create-app my-demo --no-db --no-auth -y

# Opt-in GitHub + Resource Plane DB in staging.env.
create-app my-app --github --provision-db -y
```

`apps/web/base` supplies the web app's starter pages, and `apps/web/glue-db` and `apps/web/glue-auth` the glue files that `--db` and `--auth` add. Its `next.config.ts` also reads `NEXT_ALLOWED_DEV_ORIGINS` (comma-separated hostnames, no scheme or port) into Next's `allowedDevOrigins`, so a remote sandbox or tunnel can load dev-only assets. `apps/mobile/base` supplies the mobile client when requested. `skills.json` defines the agent skill allowlist. Nothing Factory-Owned is copied into the project except payload files: `create-app` depends on the released packages ([How `create-app` adopts the packages](#how-create-app-adopts-the-packages)).

This directory is excluded from the factory's pnpm workspace. Run installation, tests, and app commands inside a generated application. Configure `DATABASE_URL` before using database-backed features; credentials and cloud resources are opt-in rather than prerequisites for a minimal web scaffold.

See [application creation and deployment](../docs/guides/applications.md) for local/cloud prerequisites, Hosted App HTTPS, environment handling, and teardown; [CLI reference](../docs/guides/cli.md) for options; and [ADR 0087](../docs/adr/0087-app-template-and-scaffolder-integration.md) for design history.

## Factory feature packages

Factory-Owned Code ([ADR 0137](../docs/adr/0137-factory-services-are-delivered-as-prebuilt-packages.md)) is delivered as separately versioned packages, one per Factory Feature, built from `packages/<name>/` and distributed as release tarballs ([ADR 0141](../docs/adr/0141-factory-packages-are-distributed-as-release-tarballs.md)). Each ships **prebuilt output only**: compiled JavaScript, `.d.ts` files and, where it has them, migrations. No TypeScript source ships, so a consumer needs no `transpilePackages`. A package's `version` is its Feature Version.

| Feature | Package directory | Contents |
| --- | --- | --- |
| `web` | `packages/web` | `createHealthHandler(checks)`, the shared types (`ApiResponse`, `User`, `Session`, `HealthCheckResponse`) and the payload files `Dockerfile`, `.dockerignore`, `docker-compose.yml` (portable since `1.1.0`; the Factory Host's parts are the Host Overlay of `deploy-app`, ADR 0144) and `pnpm-workspace.yaml` |
| `database` | `packages/db` | `resolveDatabaseConfig`, `createDb(schema)`, `databaseCheck(db)`, the `factory` Postgres schema with its migrations, `runMigrations`, and the payload files `apps/web/drizzle.config.ts` and `docker-compose.db.yml` (local PostgreSQL 16) |
| `auth` | `packages/auth` | `createAuth({ db, schema })` on Better Auth with the Drizzle adapter, `toNextJsHandler`, the allowlist helpers, the authentication tables and `authMigrations` |
| `styling` | `packages/styling` | The design tokens as a Tailwind v4 `@theme` block (`theme.css`) and as TypeScript (`colors`, `typography`, `spacing`, `radii`, `warmCanvasPreset`) |
| `object-storage` | `packages/storage` | `createStorage()` and `createS3Client(config)` over the `create-s3` variables, `storageCheck(storage)`, and `payload/docker-compose.storage.yml` (local SeaweedFS) |

The other features of the registry (`mobile`, `agent-skills`) have no package: their content is in the starter, and their registry `markers` let `projects verify` prove it is present and record their version and verified commit. The former `packages/theme` and `packages/types` directories are gone; `styling` and `web` replace them.

Project source imports the packages as `@repo/web`, `@repo/db`, `@repo/auth`, `@repo/styling` and `@repo/storage`. A package is not published to any registry: each release is the `npm pack` tarball attached to a GitHub Release of the factory repository, and the project's `package.json` maps the alias to the tarball's URL, so only the dependency lines say where a package comes from:

`<repository>` is `distribution.repository` of `features.json`:

```json
"@repo/web": "https://github.com/<repository>/releases/download/app-template/web/v1.3.0/web-1.3.0.tgz"
```

The URL is computed from the `distribution` block of `features.json` (see [Registry](#registry)). Installs are anonymous while the repository is public: there is no token, no `.npmrc` and no registry configuration. The package names stay `@software-factory/<name>`; they identify the package inside the tarball and claim nothing on any registry. Upgrading a feature is changing the URL in a reviewed pull request; there are no semver ranges. The project's lockfile records the URL and a `sha512` of the tarball, and an install fails if the bytes at the URL change, which needs npm 11 or pnpm 12 (pnpm 10.31 records only the hash and cannot reinstall from its lockfile, which is why the template is on pnpm 12). `gh attestation verify <tarball> --repo <repository>` checks that a downloaded tarball was built by the release workflow; installing does not check it.

### How `create-app` adopts the packages

`create-app` ([ADR 0135](../docs/adr/0135-app-template-as-separately-versioned-factory-features.md), [ADR 0137](../docs/adr/0137-factory-services-are-delivered-as-prebuilt-packages.md), [ADR 0141](../docs/adr/0141-factory-packages-are-distributed-as-release-tarballs.md)) treats its options as feature selection: `web` and `styling` always, `database` with `--db`, `auth` with `--auth` (which needs `--db`), `mobile` with `--mobile-app` and `agent-skills` with `--skills`. `object-storage` has no option. In order:

1. It writes the root files of `base/` and the web starter, and adds one dependency line per adopted package to `apps/web/package.json` (and `@repo/styling` and `@repo/web` to `apps/mobile/package.json`): `"@repo/db": "<tarball URL>"`, computed from `features.json` (`distribution` and the feature's `version`), never written by hand. The web app is named `<app>-web`, because `@repo/web` is the factory's package.
2. It writes the glue files once, from `apps/web/glue-db` and `apps/web/glue-auth`: `db/index.ts` and `db/schema.ts` (the starter's `items` table), `scripts/migrate.mjs` (the factory's migrations first, then the project's `drizzle/` folder if it has one), `app/api/health/route.ts` with the database check, and for auth `lib/auth.ts`, `lib/auth-client.ts` and `app/api/auth/[...all]/route.ts`. They are the project's from then on.
3. It writes the adopted features' payload files from this directory's packages (`packages/<name>/payload`), so the project is complete before any download, and `pnpm-workspace.yaml` is there for the install. The starter keeps no second copy of a payload file.
4. `pnpm install` downloads the packages from GitHub Releases and writes `pnpm-lock.yaml`, then the payload sync (`modal-sandbox projects sync`) runs against the installed packages and replaces any file that differs. If github.com cannot be reached, the scaffold stays complete without a lockfile and says so.
5. With `--github`, after the verification gate and the push, it records every adopted feature with the registry's `version` and the pushed commit in one write of the Project Feature Manifest, replacing the single `app-template` entry. A legacy entry in an existing manifest is left for `migrate-manifests`.

`create-app` also writes a project `README.md` from the selected features, with local service, migration, preview, modification and deployment instructions, and appends a generated Factory Project section to `AGENTS.md`. The section names the starting status command, the workflow skills, the local commands, the project-owned glue, the Factory-Owned payload files for the adopted versions, and the credential boundaries; with `--skills` it follows the starter instructions rather than replacing them. The scaffolded app builds, migrates, answers `/api/health` and is clean for `projects detect` and `projects sync --check`; `integration/tests/create-app.test.ts` checks all of that against the packed tarballs.

### Health and database contracts

`/api/health` always answers HTTP 200 ([ADR 0139](../docs/adr/0139-service-contracts-health-database-and-object-storage.md)). Its body is `status` (`ok`, or `degraded` when any check is `unavailable`), `uptime`, `timestamp`, `environment` and a `checks` map keyed by service. A check that throws, rejects or exceeds `timeoutMs` (default 3000, since `web` `1.1.1`; it was 5000) counts as `unavailable`. The checks run in parallel, so the handler answers within the slowest check, at most `timeoutMs`; the default stays below the 5 s `healthcheck.timeout` of the payload `docker-compose.yml`, so a slow dependency makes the response `degraded` in time instead of failing the container's probe.

```ts
// app/api/health/route.ts
import { databaseCheck } from "@repo/db";
import { createHealthHandler } from "@repo/web";
import { db } from "../../../db";

export const dynamic = "force-dynamic";
export const GET = createHealthHandler({ database: databaseCheck(db) });
```

`databaseCheck(db)` (introduced in Feature Version `1.1.0`) runs `select 1` and then confirms that the factory migrations were applied: the tracking table `drizzle.__factory_db_migrations` must hold at least as many rows as the package ships migrations (a static count in `src/migration-count.ts`, which a test keeps equal to the `migrations/` folder, so no folder is read at runtime and a bundler has nothing to follow). A missing table or fewer rows is `unavailable`, so a deploy whose `migrate` step did not run never reports the database `ok`; more rows, from a later version, are fine. The probe is read-only, never throws, and runs on every health request. A project that also applies the auth migrations needs no extra argument: the factory's `db:migrate` applies the `db` folder and the `auth` folder in one run.

`DATABASE_URL` is the connection string; without it the Local Environment database (`postgres://postgres:postgres@localhost:5432/app`) is used. TLS is used when the URL carries `sslmode=require`, `verify-ca` or `verify-full`; `RESOURCE_PLANE_CA_CERT` is the path of the certificate authority the server certificate is verified against, and an unreadable path is an error. `createDb(schema)` connects lazily, so a build needs no database.

`runMigrations(db, { factoryMigrations, projectMigrationsFolder })` applies factory migration folders first and then the project's. Each factory folder is a `{ name, folder }` entry tracked in its own table, `drizzle.__factory_<name>_migrations`. Tracking tables live in the `drizzle` schema and never in `factory`, because Drizzle creates the tracking schema before the first migration and the first migration creates `factory`. The project's own folder keeps Drizzle's default `drizzle.__drizzle_migrations`. A package that ships factory tables exports its own entry, and the caller passes the list, for example `[dbMigrations, authMigrations]`.

### Authentication contract

`createAuth({ db, schema })` ([ADR 0139](../docs/adr/0139-service-contracts-health-database-and-object-storage.md)) reads `SIGNUP_OPEN`, `SIGNUP_ALLOWLIST`, `BETTER_AUTH_SECRET` and `NEXT_PUBLIC_APP_URL`. With `SIGNUP_OPEN=true`, any email may sign up and the allowlist is ignored. Otherwise sign-up is restricted to the emails in `SIGNUP_ALLOWLIST` (comma-separated, case-insensitive); an empty or missing list refuses every sign-up with HTTP 403 `Sign-up is closed`. `create-app --auth` and `projects provision auth` write `SIGNUP_OPEN=true` by default under [ADR 0178](../docs/adr/0178-staging-sign-up-is-open-by-default.md). Its tables live in the `factory` schema, and its migration folder, `authMigrations`, is applied through the runner and tracked in `drizzle.__factory_auth_migrations`, so a project that does not pass it never gets them: `runMigrations(db, { factoryMigrations: [dbMigrations, authMigrations], ... })`. The glue files a project writes, and the rest of the contract, are in [`packages/auth/README.md`](packages/auth/README.md).

The generated browser auth client omits `baseURL`, so Better Auth uses its same-origin `/api/auth` default; it does not bake `NEXT_PUBLIC_APP_URL` into the browser bundle. The auth server keeps reading `NEXT_PUBLIC_APP_URL` from its runtime environment. `EXPO_PUBLIC_API_URL` remains in `.env.example` for the optional mobile app, which reads it in its own Expo build.

### Factory Test User ensure (ADR 0234)

The auth package has a local-only capability that makes the Factory Test User exist with a known email, name and password, so `run-project` can sign a local session in. It is served by the auth route the glue files already mount: `POST /api/auth/factory-test-user/ensure` with the JSON body `{ email, name, password }`. In code, `ensureFactoryTestUser(auth, identity, { env })` does the same in-process. The contract is in [`packages/auth/README.md`](packages/auth/README.md), and the decision in [ADR 0234](../docs/adr/0234-factory-test-user.md).

- **Local only.** It acts only when `NODE_ENV` is `development` or `test` and the app is served from a loopback host (`localhost`, `127.0.0.1`, `[::1]`). Anything else, including staging and production, answers 403 `FACTORY_TEST_USER_NOT_LOCAL` and changes nothing.
- **Stable ID.** The row keeps the ID `factory-test-user`, and reconciliation looks up that ID, never the email. A changed email, name or password edits the same row, so the project rows that refer to the user survive.
- **Session revocation.** A new email or password is a credential change: it revokes every session of that user. A new name alone revokes nothing, and an identical identity writes nothing.
- **Collision refusal.** If the email already belongs to another user, the call answers 409 `FACTORY_TEST_USER_EMAIL_TAKEN` and changes neither account. It never takes over an account.
- **Input and output.** An email address, a non-blank name, or a password of 8 to 128 characters with no control characters is required; anything else answers 400 `FACTORY_TEST_USER_INVALID`. A success returns `{ id, email, name, status }`, where `status` is `created`, `updated` or `unchanged`. The password is never returned or logged.

Ordinary sign-up and sign-in are unchanged, and ensure does not consult `SIGNUP_ALLOWLIST` or `SIGNUP_OPEN`.

The source in this repository already has the capability, but it ships in auth Feature Version `1.2.0`, which is not released yet (S6 of ADR 0234). Released projects can call the route only after that release. Until then the auth Feature Version `1.1.0` has no ensure route, and `run-project` falls back to sign-in and then sign-up, which needs `SIGNUP_OPEN` or an allowlisted email.

### Styling and the web base

`@import "@repo/styling/theme.css"` under Tailwind v4 supplies the colors and radii as one `@theme` block. The web base (`apps/web/base`) does not depend on any theme or styling package: its `app/globals.css` declares the same tokens inline, so it builds without `styling`, and a project that adopts the feature replaces that block with the import. The two declare identical tokens and compile to byte-identical CSS, which `packages/styling/tests` and `integration/tests/web-base.test.ts` check. Fonts and spacing stay in the TypeScript tokens, because a `--font-sans` in the theme would change the base font. `create-app` always adopts `styling`: it makes that replacement when it writes `apps/web/app/globals.css`, and the mobile base takes `warmCanvasPreset` from `@repo/styling`.

### Object-storage contract

The client reads `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`, `AWS_ENDPOINT_URL_S3`, `AWS_REGION` (default `us-east-1`) and `S3_BUCKET_NAME`. `modal-sandbox projects provision <repo> object-storage` records these Staging Credentials in `staging.env`; `create-s3` prints connection details without writing a file. Without `AWS_ENDPOINT_URL_S3` the Local Environment object storage is used; with it, a missing variable is an error that names it, so a half-configured Staging Environment never falls back to local values. `createStorage({ prefix })` reads environment variables with that prefix. Addressing is path-style, and `createStorage()` reads the environment on first use, so a build needs none.

```ts
// app/api/health/route.ts
import { databaseCheck } from "@repo/db";
import { storageCheck } from "@repo/storage";
import { createHealthHandler } from "@repo/web";
import { db } from "../../../db";
import { storage } from "../../../lib/storage"; // export const storage = createStorage();

export const dynamic = "force-dynamic";
export const GET = createHealthHandler({
  database: databaseCheck(db),
  storage: storageCheck(storage),
});
```

`checks.storage` writes a probe object under `.factory-health/`, reads it back, deletes it and reports `ok`; any failure, including a read-back that differs, is `unavailable`.

The package's `payload/docker-compose.storage.yml` is the factory-owned local object-storage definition: SeaweedFS from `chrislusf/seaweedfs`, pinned to a version tag, on `127.0.0.1:8333` (`S3_LOCAL_PORT` overrides the host port) with local-only credentials that match the package defaults. A file `payload/<path>` of a package is synced to `<path>` in the project, which is the path the registry's `payload` list names. The bucket is created on the first write.

### Payload files and `projects sync`

Files that must live inside the project ship in the owning package's `payload/` folder and are copied in by an explicit command, never by an install script ([ADR 0137](../docs/adr/0137-factory-services-are-delivered-as-prebuilt-packages.md) decision 3). A file `payload/<path>` is copied to `<path>` in the project. `web` ships the Dockerfile, `.dockerignore`, `docker-compose.yml` (the `web` service and the `migrate` profile service that runs the web workspace's `db:migrate`; it runs on any Docker host, and `deploy-app` adds the Factory Host's network, certificate mount and container name as its own Host Overlay) and `pnpm-workspace.yaml`; `database` ships `apps/web/drizzle.config.ts` and `docker-compose.db.yml`; `object-storage` ships `docker-compose.storage.yml`. Per-project differences come only from environment variables, never from edits, and the registry's `payload` list names exactly the files each package ships.

```bash
modal-sandbox projects sync my-app --dir ./my-app          # copy the payload files of the installed packages
modal-sandbox projects sync my-app --dir ./my-app --check  # change nothing; exit 1 if any file differs or is missing
```

`sync` reads the project's `package.json` dependency lines (`@repo/<service>` aliases), matches them to the registry and copies the payload from the installed package in `node_modules`, so a project is synced to the version it has installed. It is idempotent. `.ts` files are accepted under `payload/` only: `scripts/assert-prebuilt.mjs` still rejects TypeScript source everywhere else in a tarball. Both the Dockerfile and the workspace file are written for pnpm 12.

### Registry

`features.json` has a top-level `distribution` block and a `features` map. `distribution` says where the packages are released:

```json
"distribution": {
  "type": "github-release",
  "repository": "<owner>/<repo>",
  "tagTemplate": "app-template/{name}/v{version}",
  "assetTemplate": "{name}-{version}.tgz"
}
```

`{name}` is the package directory name under `packages/` (`web`, `db`, `auth`, `styling`, `storage`), not the feature id: the `database` feature uses the `db` directory. `{version}` is the feature's `version`. The tarball URL of a feature version is `https://github.com/<repository>/releases/download/<tag>/<asset>`, with the tag and the asset filled from the templates: for `web` at `1.0.0` it is `https://github.com/<repository>/releases/download/app-template/web/v1.0.0/web-1.0.0.tgz`. GitHub serves release downloads for a tag with slashes (a public repository with `@scope/name@x.y.z` release tags does), so the tag is the one the release workflow is dispatched with; changing a template changes the URL of every project's dependency line. `sandboxes/tests/test_app_template_packages.py` validates the block and computes the URL of every feature that has a package.

Each entry of `features` lists, for each feature id: `package` (package name, or `null` when it has none yet), `source` (directory under `app-template/`), `version`, `requires` (feature ids), `payload` (project-relative files the sync command copies in), optional `payloadIntroducedIn` (payload path -> first version that ships it), `libraries` (client libraries that `projects detect` accepts as evidence of need), and optional `markers` (project-relative files that prove a package-less feature such as `mobile` or `agent-skills` is present; `projects verify` checks them instead of an installed version). `projects sync` and `projects verify` use the installed package version's payload list, so a file added to a newer registry version is not required from an older installed package. `sandboxes/tests/test_app_template_packages.py` validates the schema and that every dependency resolves.

### Developing and releasing

The template uses pnpm 12.25.1 (`packageManager`, the Dockerfiles and the CI workflows). The web and integration consumer Dockerfiles use the Node major in `sandboxes/shared/image/manifest.yaml`; run `python -m sandbox.template_node` after changing that manifest pin. Each package is its own project outside the root workspace; install with `pnpm install` inside it, then `pnpm typecheck`, `pnpm test` and `pnpm build` (`pnpm pack` builds first through `prepack`). pnpm 12 reads which dependency build scripts may run from `pnpm-workspace.yaml` (`allowBuilds`), not from `package.json`. With pnpm 12.25.1, undecided scripts are listed under "Packages awaiting approval" and install exits 0, skipping them. Projects should approve needed scripts in their own `allowBuilds` or accept that they are skipped. `packages/db`, `packages/auth`, `base/` and the integration fixture each carry that file. Do not pass `--ignore-workspace`: it also skips that file. A new lockfile must be written by pnpm 12, which refuses versions published in the last day (`minimumReleaseAge`).

`integration/` packs the packages, installs the tarballs into a fresh Next app under `@repo/*` aliases, builds it, applies the factory and project migrations to a PostgreSQL 16 container, starts the local object storage from the storage package's payload, starts the standalone server and checks `/api/health` with the database and object storage up, either stopped, and the database reached over TLS with `RESOURCE_PLANE_CA_CERT`, signs up an allowlisted email, refuses another with 403 and signs in, then builds the app in Docker from the tarballs. `tests/payload-sync.test.ts` installs the `web` and `database` tarballs into a project that owns none of the factory's files, runs `projects sync` (`--check`, sync, idempotence, drift and restore), starts the local PostgreSQL 16 from the database payload, builds with the payload Dockerfile, applies migrations with the payload `migrate` service and reads `/api/health` through the payload compose file; it also needs Python with the factory's dependencies (`pip install .` at the repository root). A second suite builds the template web base (with the `web` package installed from its tarball) with and without the styling package. `tests/create-app.test.ts` runs the real `create-app` with `--no-install`, checks that its dependency lines are the URLs `features.json` computes, points their host at a local server that serves the packed tarballs, installs them with pnpm 12 (the lockfile records each URL and `sha512`), checks `projects sync --check` and `projects detect` report the app clean, typechecks, tests and builds it, generates the project's migration and applies the factory's and the project's migrations to a PostgreSQL 16 container with the app's own `db:migrate`, and reads `/api/health` (database `ok`, then `unavailable` with the database stopped) and the sign-up allowlist from the standalone server. The auth tests of `packages/auth` also run against PostgreSQL 16. It needs Docker and network access, and skips itself with a stated reason where Docker is missing:

```bash
cd app-template/integration
pnpm install
pnpm test   # REQUIRE_DOCKER_INTEGRATION=1 fails instead of skipping
```

A third suite, `tests/url-install.test.ts`, needs no Docker. It serves the packed `web` and `db` tarballs from a local HTTP server at the URLs `features.json` computes (a 302 to an extension-less location on another host name, as GitHub does) and installs them as URL dependencies under `@repo/*` with npm 11 and pnpm 12. It checks that each lockfile records the URL and a `sha512`, that a clean directory reinstalls from the lockfile with a fresh cache (`npm ci`, `pnpm install --frozen-lockfile`), and that the same URL serving different bytes fails with the manager's integrity error. It uses the `npm` and `pnpm` on `PATH` and fails if they are not npm 11 and pnpm 12.

Push the tag `app-template/<name>/vX.Y.Z`, then dispatch `.github/workflows/app-template-release.yml` with that `tag`; the workflow runs in two jobs (manual dispatch only, ADR 0179). Run the package test workflow manually before merging with `gh workflow run app-template-packages.yml --ref <branch>`; pull requests no longer start it. `build` has read-only permissions: it checks that the tag, `package.json`, `features.json` and the tag `distribution` computes agree, installs, typechecks, tests, packs, renames the tarball to the asset name, asserts it is prebuilt only and keeps it as a workflow artifact. `release` needs `build`, has `contents: write`, `id-token: write` and `attestations: write`, attests the tarball with `actions/attest-build-provenance` and creates the GitHub Release with `gh release create`; it fails if a release for the tag exists and never replaces a release or an asset, so a version's bytes are fixed once released. **The `release` job runs only when the repository variable `APP_TEMPLATE_PUBLISH` is exactly `true`; otherwise the workflow only builds, tests and packs, and creates no release.** The variable stays unset until the first release is meant to happen.
