# Integration details

The detail behind step 6 of [adopt-project](SKILL.md#6-integrate), which holds the order, gates and prohibitions.

## Package dependencies

- For each packaged feature, resolve its current version, package name, tag and asset from `app-template/features.json`: `distribution.repository`, `distribution.tagTemplate`, `distribution.assetTemplate`, and that feature's fields.
- In both templates, `{name}` is the package directory under `packages/` (`web`, `db`, `auth`), not the feature id: the `database` feature uses the `db` directory.
- Add a dependency under an `@repo/*` alias using the GitHub Release tarball URL. For example, the web 1.1.0 line has this shape:

  ```json
  "@repo/web": "https://github.com/<distribution.repository>/releases/download/app-template/web/v1.1.0/web-1.1.0.tgz"
  ```

- Substitute the literal repository value and templates from `features.json`. Downloads are anonymous.
- Dependency aliases use the package name's last segment (`database` uses `@repo/db`, `object-storage` uses `@repo/storage`).

## Package manager

- Use pnpm 12 or newer, or npm 11 or newer, so the lockfile retains both the URL and integrity hash. A project on pnpm 10 must regenerate and commit its lockfile with pnpm 12.
- With pnpm 12.25.1, undecided build scripts are listed under "Packages awaiting approval" and install exits 0, skipping those scripts (for example, `skills` if it is undecided). Approve needed scripts in the project's own `allowBuilds`, or accept that pnpm skips them.
- pnpm 12 resolves a `^` range to the lowest version that satisfies it. If a project's range for a shared dependency (for example, the auth library) differs from the version pinned by a factory package, installation can contain two copies. Check with `pnpm why <lib>` and align the versions by raising the project's range or adding an `overrides` entry in `pnpm-workspace.yaml`.
- After changing dependencies, run `pnpm install` or `npm install` to update and commit the lockfile.

## Compose and payload sync

- Before the first `sync`, move project-owned services from `docker-compose.yml` (for example, object storage) into a separate file such as `docker-compose.storage.yml`.
- Update the project's scripts to pass both files, for example `docker compose -f docker-compose.yml -f docker-compose.storage.yml ...`.
- When `sync` stops and lists existing files, they are the project's own (they differ from the factory's version and have no "Factory-owned" header) and nothing was written.

## Project layout

- The payload assumes the web workspace is `apps/web`. After moving the app there, review every leading-slash anchored `.gitignore` entry (such as `/node_modules`, `/.next`, and `/drizzle/meta`) and update it to match the new location.
- The first `next dev` run in `apps/web` generates `AGENTS.md` and `CLAUDE.md`. Follow the project's convention to commit or ignore them before treating the working tree as clean.

## Project-owned glue

- Write it from the versioned templates listed in [glue references](glue-references.md). Compare each template with the selected package's exports and contract before adapting it.
- Use the factory's names: `DATABASE_URL`, `RESOURCE_PLANE_CA_CERT`, `BETTER_AUTH_SECRET`, `SIGNUP_OPEN`, `SIGNUP_ALLOWLIST`, `NEXT_PUBLIC_APP_URL`, S3 variable names, `db:migrate`, and `/api/health` checks.

## Sign-up in E2E tests and seed scripts

For E2E tests and seed scripts that sign up users:

1. Set `SIGNUP_OPEN=false`.
2. Start the test server with `SIGNUP_ALLOWLIST` set to exactly the fixed addresses per spec or seed.
3. Set Playwright `reuseExistingServer: false` so it cannot reuse a server started without them.

With `SIGNUP_OPEN=true`, any email may sign up and the allowlist is ignored.

## The `Factory Project` section of `AGENTS.md`

Include:

- the adopted feature versions;
- the Factory-Owned payload files (`payloadIntroducedIn` decides what the installed version ships);
- the project-owned glue;
- the starting `projects status` command;
- the credential boundary.

Use the same section shape `create-app` generates, between its `factory-project` markers.
