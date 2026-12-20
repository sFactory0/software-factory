# Adopting an Existing Project

Adopt one existing GitHub repository explicitly with `modal-sandbox projects connect my-app`. The Project Feature Manifest, Comparison Reports, and project environments live in the Factory Host's Project Store (`factory.db`). The repository receives only application code and the Factory-Owned Code it adopts. Follow this guide from an operator-controlled machine, or use the Factory Dashboard's **Projects** page, which shows the same seven steps and publishes the method at the bottom of the page. The page also lists each project's `default.env` and `staging.env` variable names with masked values, read-only. For the agent sequence, see the shared [`adopt-project` skill](https://github.com/YoungMahesh/software-factory/blob/main/sandboxes/shared/skills/adopt-project/SKILL.md); it can now run the guided adoption in a Development Sandbox and use the same Project API as the page.

## Connect and detect

Set up the Modal Sandbox CLI and its required GitHub credentials as described in the [CLI reference](cli.md). Use a bare repository name in `GH_ORG_NAME`:

```bash
modal-sandbox projects connect my-app
modal-sandbox projects detect my-app
```

`connect` registers only `my-app`. `detect` reads its default branch and reports the services evidenced by imported client libraries, features already adopted, stale or behind entries, and unrecognized libraries. It makes no changes. Treat unknown libraries as a question for the operator. `database`, `auth`, and `object-storage` are detectable; `styling`, `mobile`, and `agent-skills` require operator choice. See the command details in the [CLI reference](cli.md#project-store-cli-utilities-env).

## Run the Implementation Comparison before replacing

Project Adoption replaces a project's own implementation of a service with the factory's. Before you confirm the feature list, compare the two, so a practice in which the project is better can reach the factory ([ADR 0142](../adr/0142-the-factory-absorbs-better-practices-from-the-projects-it-connects.md)). Do this at a project's first Project Adoption of each feature and whenever you want to; `detect` never starts it. An Implementation Comparison never blocks Project Adoption: whatever it finds, you continue to the next section. If replacing a service would be a clear step backwards, decline that feature and the project keeps its own implementation of it.

Practices are re-implemented in the factory's own code and words, never copied. An Implementation Comparison covers what the factory owns, not the project's product logic. The report stays private in the Project Store (`projects/my-app/comparison.yml`); a proposal becomes a public issue on the factory repository only after the operator reviews the exact text.

**List the checklist and compare.** Open the factory's side in `app-template/` of the factory repository (a package area `web`, `db`, `auth`, `storage` or `styling` is `app-template/packages/<area>`; `template`, `payload`, `skills`, `docs` and `tooling` are the matching starter files) next to the project's own code:

```bash
modal-sandbox projects compare areas
```

**Write and store the report.** Write one finding for each area that has a counterpart in the project, with a verdict (`same`, `factory-better`, `project-better` or `differs-equal`) and a short reason. A proposal comes only from a `project-better` or `differs-equal` area, names one criterion (`removes-dependency`, `safer-default`, `tests` or `contracts`), gives a generic scenario or test as evidence and says why every project gains. Write at most five. The [report format](https://github.com/YoungMahesh/software-factory/blob/main/sandboxes/shared/skills/adopt-project/comparison-report.md) has a complete example, and the [CLI reference](cli.md#projects-compare) lists every field and limit. Keep the file outside the project's repository, then store and read it back:

```bash
modal-sandbox projects compare save my-app comparison-report.yml
modal-sandbox projects compare show my-app
```

**Check each proposal.** The tool composes the issue from the stored proposal, so write it with invented example names and no project name, code, comment or secret. A refusal names the rule; edit the proposal in the report, save and check again:

```bash
modal-sandbox projects compare check my-app auth-revoke-sessions-on-password-change
```

`check` fails closed. Once the project has `staging.env` (after `provision`), `check` refuses inside a sandbox because that file is never decrypted there; run it from your machine.

**Decide.** Run `file` once to print the exact public text and its sha256; nothing is filed. Read the text, then run it again with that sha256 to create the issue:

```bash
modal-sandbox projects compare file my-app auth-revoke-sessions-on-password-change
modal-sandbox projects compare file my-app auth-revoke-sessions-on-password-change --confirm <sha256>
```

To drop a proposal, record the decision instead. A declined proposal is remembered and is not proposed again by a later Implementation Comparison; a deferred one may be:

```bash
modal-sandbox projects compare decide my-app auth-revoke-sessions-on-password-change declined
```

`decide` and `file` run only from your machine or a Factory Host, never inside a sandbox, so an agent cannot decide or file for you. If `file` creates the issue but cannot record it, it prints the issue URL and exits 2; do not file again, finish the record with `modal-sandbox projects compare file my-app auth-revoke-sessions-on-password-change --record-filed <issue-url>`. The text you confirm is the real control: the guard catches the project's name, copied text and secret values, not a paraphrase that reveals the project's own business logic, so read every word before you confirm. `areas` and `show` also accept `--json`.

## Confirm and provision

Show the detection report, the Implementation Comparison's verdicts, dependencies, and resource effects to the operator. Ask them to confirm the exact feature list before provisioning. An adoption request alone does not confirm features.

After confirmation, use the exact command with the repository, confirmed resource-backed features, any chosen auth allowlist, and the sha256 printed by `projects preview` substituted. The guided skill may request provisioning from its sandbox; the CLI sends it to the Factory Backend, which keeps the Resource Plane admin token on the Factory Host. `auth` requires `database`; sign-up is open by default and needs no email. To close sign-up, use `--no-signup-open` with at least one `--signup-email`:

```bash
# The guided skill routes this request to the Factory Host.
modal-sandbox projects provision my-app database object-storage --confirm <sha256>
modal-sandbox projects provision my-app database auth --signup-email owner@example.com --confirm <sha256>
```

Resource Provisioning creates empty resources and stores Staging Credentials in the Project Store. It moves no existing data. The operator is responsible for planning and performing data movement. Staging Credentials stay out of Development Sandboxes. The guided skill may run `projects provision` from any Development Sandbox; the CLI sends it to the Factory Backend, where the Resource Plane admin token stays. `staging.env` uses the separate Staging Key (`staging_age_private_key` in Host Configuration, `STAGING_AGE_PRIVATE_KEY` in factory-repository sandboxes); the global Age recipient overrides do not apply. If an operator needs local staging data, they must explicitly pull `staging.env` to an operator-controlled machine that has the Staging Key:

```bash
pull-repo-env -r my-app --name staging.env --dest /secure/operator-only/my-app-staging.env
```

Treat that file as secret; keep it outside the repository and outside the sandbox. `projects verify` reads staging values itself from the Project Store. It may run in a sandbox launched for the factory repository, but not in a project sandbox. In guided mode, `projects preview` shows the exact adoption text and sha256, and `projects provision --confirm <sha256>` requires that reviewed digest; the Factory Backend recomputes the exact text and refuses a changed sha256.

For a local database major-version change, the operator first dumps the old database with a compatible PostgreSQL client, retains the backup, starts the synced PostgreSQL 16 service, and restores the project's schemas and data into it. Run factory migrations before project migrations and check the restored application before retiring the old volume. Moving data into staging is a separate operator decision using the explicitly pulled credentials; review the destination and existing data before restoring. Adapting old authentication records to the factory schema also needs a project-specific migration plan. Local application services use local credentials, never the pulled staging file.

## Integrate on a branch

Create a branch in the project repository and install only the confirmed packaged features. Feature package names and versions come from `app-template/features.json`. Compute each GitHub Release URL from its `distribution.repository`, `distribution.tagTemplate`, and `distribution.assetTemplate`. In both templates `{name}` is the package directory under `packages/` (`web`, `db`, `auth`), not the feature id: the `database` feature uses the `db` directory. The web 1.3.0 dependency shape is:

```json
"@repo/web": "https://github.com/<distribution.repository>/releases/download/app-template/web/v1.3.0/web-1.3.0.tgz"
```

Replace `<distribution.repository>` with the config value. Use each selected feature's `package` and `version` fields, and derive its tag and asset from the templates. Packages are prebuilt and installed anonymously from GitHub Release tarballs. No registry credentials or `.npmrc` are needed. Use pnpm 12 or newer or npm 11 or newer so the lockfile records both the tarball URL and its integrity hash. A project on pnpm 10 must regenerate its lockfile with pnpm 12. With pnpm 12.25.1, undecided build scripts are listed under "Packages awaiting approval" and install exits 0, skipping those scripts (for example, `skills` if it is undecided). Approve needed scripts in the project's own `allowBuilds`, or accept that pnpm skips them. pnpm 12 resolves a `^` range to the lowest satisfying version; when a shared dependency (for example, the auth library) has one range in the project and a pinned range in a factory package, the install can contain two copies. Run `pnpm why <lib>` to inspect the dependency tree, then align the ranges by raising the project's range or adding an `overrides` entry in `pnpm-workspace.yaml`.

The alias uses the final segment of the package name: for example, the `database` feature installs as `@repo/db` and `object-storage` as `@repo/storage`. The synced payload assumes the web workspace is `apps/web`; align the project layout with that contract instead of editing payload files. After moving the app into `apps/web`, review every leading-slash anchored `.gitignore` entry, including patterns such as `/node_modules`, `/.next`, and `/drizzle/meta`, and update entries whose old-root location no longer matches. The first `next dev` run in `apps/web` generates `AGENTS.md` and `CLAUDE.md`; follow the project's convention to commit or ignore them before treating the working tree as clean. Define root `typecheck`, `build`, and `test` scripts for the project's checks, and a web-workspace `db:migrate` script when adopting the database feature.

Install dependencies from the project root, then synchronize the versioned factory payload files into the checkout:

```bash
pnpm install
modal-sandbox projects sync my-app --dir .
```

With npm, use `npm install` instead. Commit the updated lockfile after changing dependencies; verification later installs from that committed lockfile. Before the first `sync`, move project-owned services out of `docker-compose.yml` (for example, object storage into `docker-compose.storage.yml`), because sync replaces that file with the factory payload. Update project scripts to pass both files, for example `-f docker-compose.yml -f docker-compose.storage.yml`. `sync` copies the installed packages' payload; do not edit those factory-owned files. Write project-owned glue from the skill's versioned reference templates ([1.0.0](https://github.com/YoungMahesh/software-factory/tree/main/sandboxes/shared/skills/adopt-project/templates/1.0.0) for auth and styling, [1.1.0](https://github.com/YoungMahesh/software-factory/tree/main/sandboxes/shared/skills/adopt-project/templates/1.1.0) for object storage, [1.2.0](https://github.com/YoungMahesh/software-factory/tree/main/sandboxes/shared/skills/adopt-project/templates/1.2.0) for database, [1.1.1](https://github.com/YoungMahesh/software-factory/tree/main/sandboxes/shared/skills/adopt-project/templates/1.1.1) for web) and confirm the contracts against the selected packages. The templates cover web health, styling, database, auth, and object storage. Merge service checks into `/api/health` and retain the project's domain logic while replacing only its own implementation of each approved service.

If `sync` stops with a list of existing files, those files are the project's own (they differ from the factory's version and do not start with the "Factory-owned" header) and nothing was written. Move the project's own content, such as an extra compose service, into a file of its own and run `sync` again; pass `--overwrite <path>` for a file only when its content is to be replaced by the factory's version (see [`projects sync`](cli.md#projects-sync)).

Use the factory's contract names: `DATABASE_URL`, `RESOURCE_PLANE_CA_CERT`, `BETTER_AUTH_SECRET`, `SIGNUP_OPEN`, `SIGNUP_ALLOWLIST`, `NEXT_PUBLIC_APP_URL`, and the S3 variables (`AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`, `AWS_ENDPOINT_URL_S3`, `AWS_REGION`, `S3_BUCKET_NAME`). The database workspace uses `db:migrate`; the health handler reports resource checks at `/api/health`. For E2E tests and seed scripts that sign up users, set `SIGNUP_OPEN=false`, use a fixed allowlisted address per spec or seed, and start the test server with `SIGNUP_ALLOWLIST` set to exactly those addresses. Set Playwright `reuseExistingServer: false` so a server started without those addresses is never reused. With `SIGNUP_OPEN=true`, any email may sign up and the allowlist is ignored. If the project runs a Local Environment with Docker, use a VM Sandbox: Standard Sandboxes cannot run Docker. The local database definition uses PostgreSQL 16, matching the Resource Plane's major version.

Run the project's own tests, typecheck, and production build. Review that the branch contains only confirmed features, expected tarball URLs and lockfile integrity, unchanged synced payload files, preserved product logic, and no credentials or project feature manifest. Open a pull request and let the operator review and merge it.

## Verify the merged default branch

After merge, run verification on the Factory Host or from a factory-repository Development Sandbox through the Factory Host. Project sandboxes are refused. Select features matching the packages in the merged project (or `mobile` and `agent-skills`, which verify from their presence markers), or omit the list to check every installed Factory package and every recorded package-less feature:

If the project has no auth feature, its Staging Environment is fully public. Explain this and obtain explicit operator agreement before deployment. With auth, staging sign-up is open by default ([ADR 0178](../adr/0178-staging-sign-up-is-open-by-default.md)); ask whether the operator wants it open, or closed by running provisioning again with `--no-signup-open` and an allowlist.

```bash
modal-sandbox projects verify my-app database object-storage
```

Verification installs from the project's lockfile, runs typecheck and a production build, checks payload files, deploys to the Staging Environment (unless the project is linked to Vercel hosting, where the Dashboard deploys on request), and requires resource checks to be `ok`. It does not run project tests. The Clean-Room Run is frozen by [ADR 0144](../adr/0144-a-factory-project-carries-a-portable-core-and-runs-without-the-factory.md); the report shows `clean-room` as `SKIPPED` with `frozen (ADR 0144 amendment)`. Docker is no longer required. `verify` may run on the Factory Host or in a factory-repository Development Sandbox through the Factory Host. It refuses project sandboxes and explains where to run instead. It records each installed Feature Version (or a package-less feature's recorded/registry version after checking its markers) and `verified_commit` only after every check succeeds. Nothing is recorded from a working branch or before this command succeeds. If the manifest update fails, use the retry receipt printed by the command; do not repeat provisioning or implementation.

`mobile` and `agent-skills` have no package. Verification checks their registry presence markers instead: `apps/mobile/app.json` and `apps/mobile/package.json` for `mobile`, and `skills-lock.json` and `.agents/skills` for `agent-skills`. Include them in the feature list when they were adopted, or leave the list empty to include recorded ones. A missing marker fails with the path rather than keeping a stale record.

The command reads Staging Credentials from the Project Store for deployment. Factory-repository sandboxes receive a launch marker from the same declared scope that delivers the Staging Key and Resource Plane admin token; project sandboxes do not. A sandbox resumed from an older Filesystem Snapshot retains the skills baked into that snapshot; start a sandbox with the current skill when it is needed.
