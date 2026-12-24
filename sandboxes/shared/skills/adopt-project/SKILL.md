---
name: adopt-project
description: Adopt an existing repository into Software Factory when the operator asks to adopt Factory Features; guide detection, comparison with the factory's own implementations, explicit approval, integration on a branch, and post-merge verification.
---

# Adopt a Factory Project

**Instruction contract: 1.** Run `modal-sandbox projects status <repo>` before starting. If it reports incompatible instructions, use the refresh action it prints; if it reports a fact as unknown, do not guess it.

Use this skill when the operator wants to adopt an existing repository. It is the guided, in-sandbox
equivalent of the Factory Dashboard's **Projects** page: the same seven steps, the same Project API, the same
exact-text confirmation, and the same Project Store.

## Choose the mode first

- **Integration-only mode.** The launching prompt says `Mode: integration-only` or `Dashboard
  prerequisites complete (confirmed adoption sha256 ...)`, or the prompt already contains the confirmed feature list. Skip steps
  1–5 and start at step 6. Do not re-run `connect`, `detect`, `provision`, or `verify` in this sandbox.
- **Guided mode.** Any other invocation. Ask the operator for the inputs below and execute the steps in order. Use plain chat text, never the AskUserQuestion tool (the operator cannot read its dialog in the mobile app).
  Never infer confirmation from the adoption request or from silence.

The seven steps are the same as the table at the bottom of the Factory Dashboard's Projects page:

1. **Connect** — register the repository. No code changes.
2. **Detect** — read the default branch and report evidenced services. No writes.
3. **Compare** — privately compare the project's own implementation with the factory's.
4. **Confirm** — choose features and sign-up mode, then confirm the exact text and sha256.
5. **Provision** — create the Resource Plane resources and record Staging Credentials.
6. **Integrate** — install packages, sync payload, write glue, run checks, open a pull request.
7. **Verify** — after merge, deploy and check health, then record the verified features.

The Project API owns validation, dependencies, exact text, the SHA-256 confirmation, and provisioning. The skill
only collects the operator's input, displays what the API returns, and performs the code integration.

## 1. Connect

Ask for the repository if the operator has not named one. When the current checkout has an `origin`, propose its
bare repository name first; otherwise ask for a bare name in `GH_ORG_NAME`. Then run:

```bash
modal-sandbox projects connect <repo>
```

This registers the repository in the Factory Host Project Store. It does not modify the repository. If the
command reports a pending registration receipt, give the operator the printed
`modal-sandbox projects retry <receipt>` command.

## 2. Detect

```bash
modal-sandbox projects detect <repo> --json
```

Show the detected services (feature, libraries, files), adopted features, stale/behind entries, and any
unrecognized libraries. Treat an unrecognized library as a question for the operator. Detection writes nothing.

## 3. Compare

Run this at a project's first Project Adoption of each feature and whenever the operator asks, never on a re-run of
`detect`.

Run `modal-sandbox projects compare areas` for the checklist. For each area that has a counterpart in the
project, compare the project's own implementation with the factory's (a package area's source is
`app-template/packages/<area>` in the factory repository; the other areas are the matching starter files under
`app-template/`) and record a verdict and a short reason. **Leave the project's product logic out** of the
comparison. Derive at most five proposals, each from an area where the project is better or equal, with a named
criterion, evidence that is a generic scenario or test, and a statement of why every project gains. Write the
report in the [report format](comparison-report.md), outside the project checkout, and run:

```bash
modal-sandbox projects compare save <repo> <report-file>
modal-sandbox projects compare check <repo> <proposal-id>
```

Fix every problem `save` lists and save again. A refusal means edit that proposal in the report, save, and check
again. An Implementation Comparison **never blocks Project Adoption**: continue whatever the verdicts, and tell the operator that
**declining a feature keeps the project's own implementation** of that service.

Practices are re-implemented in the factory's own code and words and **never copied**. **The report is private**
(the Project Store); a proposal becomes a public issue, so write it with invented example names and no project
name, code, comment or secret. Show the operator the verdicts and, for each passed proposal, the exact text
`check` printed. **A declined proposal is remembered** and never proposed again. The operator may run
`modal-sandbox projects compare decide <repo> <proposal-id> declined` or
`modal-sandbox projects compare file <repo> <proposal-id>` from the dashboard or the CLI; in a Development
Sandbox, the guided skill may call the same Project API after showing the exact text and receiving an explicit
**`--confirm <sha256>`** approval. File still runs the leak guard and never files twice.

## 4. Confirm

Present the detected and operator-selected features, their dependencies, and the resources each would create.
`database`, `auth`, and `object-storage` can be detected; `styling`, `mobile`, and `agent-skills` require
operator choice. Do not infer approval from the adoption request.

Ask the operator which features to adopt. Seed the list with the detected, unadopted services; include required
dependencies automatically and say which feature pulled each one in. If `auth` is selected, sign-up is **open to
any email** by default (ADR 0178); offer **closed to an allowlist** and ask for addresses only if that mode is chosen.
If no `auth` is selected, say the Staging Environment will be publicly reachable and get explicit agreement.

Show the exact adoption text and sha256 with:

```bash
modal-sandbox projects preview <repo> --feature <feature> --json
modal-sandbox projects preview <repo> --feature auth --signup-email <email> --no-signup-open
```

Read the printed text to the operator. Then ask for one explicit choice:

- **Confirm and continue** — provision in the next step with the printed `--confirm <sha256>` and the same
  feature and sign-up options.
- **Cancel** — do not provision.

The sha256 must match the text the operator reviewed. If `preview` now prints a different sha256, show the new
text and ask again. Never provision features the operator has not confirmed against the exact text.

## 5. Provision

Only after confirmation, run:

```bash
modal-sandbox projects provision <repo> <feature>... --confirm <sha256>
```

The Factory Host recomputes the exact adoption text and refuses a `--confirm` sha256 that no longer matches. If it
refuses, show the new text from `projects preview` and ask again. Report the created
or already-existing resources and which `staging.env` keys changed, never a value. Provisioning creates empty
resources and moves no data. The operator plans and performs data movement outside the sandbox, using explicitly
pulled credentials only when needed. Staging Credentials remain encrypted in the Factory Host Project Store and
never enter the sandbox; never ask for them or pull them for the agent. Local services use local values.

## 6. Integrate

In guided mode, use the current checkout. In integration-only mode, the dashboard has already prepared the
sandbox and the confirmed features; do not re-ask for confirmation and do not run `connect` or `provision`.

Create a project branch. Add only approved Factory Features and their required dependencies. For each packaged
feature, resolve its current version, package name, tag and asset from `app-template/features.json`
(`distribution.repository`, `distribution.tagTemplate`, `distribution.assetTemplate`, and that feature's
fields). In both templates, `{name}` is the package directory under `packages/` (`web`, `db`, `auth`), not the
feature id: the `database` feature uses the `db` directory. Add a dependency under an `@repo/*` alias using the
GitHub Release tarball URL; for example, the web 1.1.0 line has this shape:

```json
"@repo/web": "https://github.com/<distribution.repository>/releases/download/app-template/web/v1.1.0/web-1.1.0.tgz"
```

Substitute the literal repository value and templates from `features.json`; do not guess a URL. Downloads are
anonymous. Use pnpm 12 or newer, or npm 11 or newer, so the lockfile retains both the URL and integrity hash. A
project on pnpm 10 must regenerate and commit its lockfile with pnpm 12. With pnpm 12.25.1, undecided build
scripts are listed under "Packages awaiting approval" and install exits 0, skipping those scripts (for example,
`skills` if it is undecided). Approve needed scripts in the project's own `allowBuilds`, or accept that pnpm
skips them. pnpm 12 resolves a `^` range to the lowest version that satisfies it; if a project's range for a
shared dependency (for example, the auth library) differs from the version pinned by a factory package,
installation can contain two copies. Check with `pnpm why <lib>` and align the versions by raising the project's
range or adding an `overrides` entry in `pnpm-workspace.yaml`. Do not add registry auth, tokens, or `.npmrc`
entries.

Before the first `sync`, move project-owned services from `docker-compose.yml` (for example, object storage) into
a separate file such as `docker-compose.storage.yml`; `sync` replaces the root compose file with the factory
payload. Update the project's scripts to pass both files, for example
`docker compose -f docker-compose.yml -f docker-compose.storage.yml ...`. Run `pnpm install` or `npm install` to
update and commit the lockfile after changing dependencies, then run
`modal-sandbox projects sync <repo> --dir <project-path>` to copy package payload files. If `sync` stops and
lists existing files, they are the project's own (they differ from the factory's version and have no
"Factory-owned" header) and nothing was written: move the project's own content, commit it, and run `sync` again.
Never add `--overwrite <path>` on your own: it replaces that file with the factory's version, so use it only when
the operator has agreed that the file's content is to be discarded or has been moved. The payload assumes the web
workspace is `apps/web`; after moving the app there, review every leading-slash anchored `.gitignore` entry (such
as `/node_modules`, `/.next`, and `/drizzle/meta`) and update it to match the new location. The first `next dev`
run in `apps/web` generates `AGENTS.md` and `CLAUDE.md`; follow the project's convention to commit or ignore them
before treating the working tree as clean. Adapt the project layout and root scripts to the payload contract
instead of editing payload files. Dependency aliases use the package name's last segment (`database` uses
`@repo/db`, `object-storage` uses `@repo/storage`). Write project-owned glue from the linked versioned templates
below; compare each template with the selected package's exports and contract before adapting it. Replace the
project's own implementation for each approved service while retaining product and domain logic. Use the
factory's names (`DATABASE_URL`, `RESOURCE_PLANE_CA_CERT`, `BETTER_AUTH_SECRET`, `SIGNUP_OPEN`,
`SIGNUP_ALLOWLIST`, `NEXT_PUBLIC_APP_URL`, S3 variable names, `db:migrate`, and `/api/health` checks). For E2E
tests and seed scripts that sign up users, set `SIGNUP_OPEN=false` and start the test server with
`SIGNUP_ALLOWLIST` set to exactly the fixed addresses per spec or seed, then set Playwright
`reuseExistingServer: false` so it cannot reuse a server started without them. With `SIGNUP_OPEN=true`, any email
may sign up and the allowlist is ignored. If the project has a local database, have the operator dump and restore
its data when aligning its major version with the Resource Plane (PostgreSQL 16). A Docker-backed Local
Environment needs a VM Sandbox: Standard Sandboxes cannot run Docker.

Add or update the `Factory Project` section of the project's `AGENTS.md`: the adopted feature versions, the
Factory-Owned payload files (`payloadIntroducedIn` decides what the installed version ships), the project-owned
glue, the starting `projects status` command, and the credential boundary. Use the same section shape `create-app`
generates, between its `factory-project` markers.

Run the project's own tests, typecheck, and production build. Review the diff for retained domain logic, only
approved features, expected package URLs and lockfile integrity, synced payload files, and absence of credentials
or project feature metadata. Open a pull request and report its URL to the operator. Stop for the operator to
review and merge it.

## 7. Verify

After the operator merges, give them the exact command with the repository and selected packaged feature names
substituted:

```bash
modal-sandbox projects verify <repo> <feature...>
```

Omit the feature list to check every installed package and every recorded package-less feature (`mobile`,
`agent-skills`) whose presence markers exist. Without auth, the Staging Environment is fully public:
explain that and get explicit agreement before deployment. With auth, staging sign-up is open by default (ADR
0178); confirm whether the operator wants it open, or closed with `--no-signup-open` and an allowlist, before
deployment. Verification runs install, typecheck and production build, checks payload files, deploys (unless the
project is linked to Vercel hosting, where deployment is requested from the Factory Dashboard), and reads
Staging Credentials itself. It does not run project tests. The Clean-Room Run is frozen by ADR 0144 and appears as
skipped. Docker is no longer required. `verify` may run on the Factory Host or in a factory-repository Development Sandbox
through the Factory Host; project sandboxes are refused. In integration-only mode the dashboard
has already recorded the prerequisites, so hand off verification rather than running it. If data transfer requires
credentials, the operator explicitly pulls them outside the sandbox with
`pull-repo-env -r <repo> --name staging.env --dest <operator-controlled-path>`. Only successful verification of
the merged default branch records feature versions and `verified_commit`; nothing is recorded from the branch or
before verification.

## Versioned glue references

Read the reference for every selected feature before editing glue: [web health and the portable compose
file](templates/1.1.1/web.md), [database and migrations](templates/1.2.0/database.md),
[authentication](templates/1.0.0/auth.md), [styling](templates/1.0.0/styling.md), and [object
storage](templates/1.1.0/object-storage.md). Each folder names the package version its references cover: `1.0.0`
for `auth` and `styling`, `1.1.0` for `storage`, `1.1.1` for `web`, whose payload `docker-compose.yml` is
portable and leaves the Factory Host's network, certificate mount and container name to the Host Overlay of
`deploy-app` (ADR 0144) and whose health handler gives each check 3 s so a slow dependency never makes the
container unhealthy, and `1.2.0` for `db`, whose `databaseCheck` (introduced in 1.1.0) also confirms the factory
migrations were applied. A project that stays on `web` 1.0.0 or 1.1.0 uses [web 1.0.0](templates/1.0.0/web.md) or
[web 1.1.0](templates/1.1.0/web.md) (those two versions give a check 5 s, which the container health check's 5 s
timeout can cut off, so move to 1.1.1); one that stays on `db` 1.0.0 uses
[database 1.0.0](templates/1.0.0/database.md); one that stays on `db` 1.1.0 uses
[database 1.1.0](templates/1.1.0/database.md); and one that stays on `storage` 1.0.0 uses [object storage
1.0.0](templates/1.0.0/object-storage.md). Another version requires its own contract review.

`mobile` and `agent-skills` have no package. `projects verify` checks their registry presence markers
(`apps/mobile/app.json` and `apps/mobile/package.json`; `skills-lock.json` and `.agents/skills`) and records the
version already in the manifest, or the registry version for a first verification. Include them in the verify
command when they were adopted; do not claim them as completed before verification. Preserve any existing manifest
entries.

## Boundaries

- Filesystem Snapshot restores keep the skills baked into the older snapshot. This skill applies only when it is
  present in the running sandbox.
- A Standard Sandbox cannot run Docker. Run a Docker-backed Local Environment in a VM Sandbox.
- The Staging Environment may contain real data. The operator owns data movement and explicit staging credential
  pulls; keep both outside the sandbox.
- Project records and project environments live in the Factory Host's Project Store (`factory.db`). The project
  repository contains application code and factory-owned payload, not a connection marker or feature manifest.
