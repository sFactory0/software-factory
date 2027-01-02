# Vercel Dashboard Releases

The apex **Factory Dashboard** is one Vercel project (`FACTORY_DASHBOARD_VERCEL_PROJECT_ID`) released by `modal-sandbox infra dashboards` at one pinned commit. **Factory Docs** has its own Vercel project and prebuilt release through `modal-sandbox infra docs`; both share the host-side Vercel connection in `factory.db`. There is no Deployment Dashboard or second dashboard project (ADR 0247). Releases are explicit: `infra dashboards --deploy` submits, `--record` adopts a manual Vercel CLI release, `--refresh` checks the provider state and the live production commit, and `--status` reads the saved record without contacting Vercel. There is no job queue or waiting checkpoint. This guide records the release path and the Vercel quota and limits that apply to it.

The Vercel connection serves only the Factory Dashboard and Factory Docs; per-app Vercel hosting for generated projects is retired.

> **Provider facts verified 2026-12-13.** The values and links below were checked against Vercel's official documentation on that date. Re-check them before relying on them later; provider limits change.

## What a release does

`modal-sandbox infra dashboards --deploy --commit <40-character-commit>` does the following:

1. Validates the full commit. It requires `FACTORY_DASHBOARD_VERCEL_PROJECT_ID` and the Vercel connection. The service writes `FACTORY_INSTANCE_ROLE=live` to the project's production scope and then `NEXT_PUBLIC_DASHBOARD_COMMIT=<commit>`. The dashboard fails closed without the role; a failed role write stops the release before any deployment is created.
2. Exports the commit's tracked files with `git archive` into an empty temporary tree (`sandboxes/sandbox/vercel/_source.py`) or consumes the source archive staged for that commit (`PUT /api/vercel/source/<commit>`, `sandboxes/sandbox/vercel/_source_store.py`). The tree contains tracked files only: no `.env`, `.secrets`, untracked file, dependency directory, or build output.
3. Persists a submission attempt before the CLI upload and the deployment record after it, so a crash or failure after an upload keeps that record and a retry reuses it. A failure before the Vercel CLI is contacted (for example a missing source archive, an exporter failure, or a missing CLI) is recorded as `failed` and a normal retry is allowed. An unresolved uncertain attempt from a crash or CLI timeout after contact is not resubmitted until the operator confirms recovery with `--deploy --commit <sha> --recover` (or a matching provider deployment is recorded with `--record`).
4. Runs `vercel deploy --prod --yes --no-wait --json --project <project-id> --build-env NEXT_PUBLIC_DASHBOARD_COMMIT=<commit> --meta factoryCommit=<commit>`, adding `--scope <team>` when the saved connection names a team. The token is read from the saved connection and passed as `VERCEL_TOKEN` in the child environment, never in argv. The CLI resolves from `vercel` on `PATH`, then `npx --yes vercel`; set `VERCEL_CLI` to an exact command to override both. On a Factory Backend host-service release the release-local pinned Vercel CLI on `PATH` is used and the `npx --yes` fetch fallback is refused when that binary is missing.
5. Saves the release record, deployment ID, URL, commit, and the dashboard input fingerprint when one is known. `--refresh` queries the saved deployment state and then the public production origin `https://<APPS_BASE_DOMAIN>/api/health`; only a `READY` deployment whose production domain serves the recorded commit marks the release complete. A failed refresh keeps the saved record and reports the error.

`--record --commit <40-character-commit>` saves a production release made manually with the Vercel CLI. It matches the project's production deployment `meta.factoryCommit` to the commit and saves the same record without deploying. `--status` reads the saved record without contacting Vercel. A page read, push, or timer never creates or refreshes a deployment ([ADR 0200](../adr/0200-dashboards-use-an-authenticated-host-api-and-saved-provider-snapshots.md)).

`modal-sandbox infra dashboards` runs on the Factory Host or from an Admin Sandbox through the Factory Host over the strict SSH boundary. The operation executes against the host `factory.db` and saved Vercel connection, so no host credential enters a sandbox. The command works from both places with the same `--status`, `--deploy`, `--record`, `--refresh`, and `--recover` options.

The Official Release manifest lists its 5 required images (three GHCR stack images and the two Docker Hub environment variants) and omits `dashboard-web` (CI still publishes it for the Installed Local Factory only) ([ADR 0247](../adr/0247-remove-the-core-deployment-stack.md)). The retired `factory-deployer` Vercel project and `deploy.<APPS_BASE_DOMAIN>` DNS record will be removed by the operator-approved agent action recorded in #531 Action 4 (see the [dated ADR 0247 amendment](../adr/0247-remove-the-core-deployment-stack.md#amendment-2027-01-01-531-approved-agent-removal-of-the-external-factory-deployer-project-and-dns-record)), executed only by `complete-pending-work` with `deploy` in Phase 2; that removal has not run yet, and the factory still does not read or remove `FACTORY_DEPLOYER_VERCEL_PROJECT_ID` or `FACTORY_DEPLOYER_VERCEL_FINGERPRINT`.

The project is not connected to GitHub ([ADR 0203](../adr/0203-vercel-dashboards-deploy-through-the-vercel-cli.md)). The release is a **source upload**, not a Git deployment. The project keeps `"git": { "deploymentEnabled": false }` in `vercel.json`, so a future Git connection would not build on every push.

## What the CLI upload consumes

There is no per-byte "source upload" line item in Vercel's usage metrics. The upload is deployment traffic: it counts toward the deployment allowance and the per-deployment source limits, and the build that follows is the billed metric.

| Vercel item | Consumed by the CLI upload? | Limit or behavior | Official source |
| :--- | :--- | :--- | :--- |
| **Fast Data Transfer** | **No.** Fast Data Transfer is data between Vercel's CDN and the visitor's device. | Runtime traffic only; a source upload is not Fast Data Transfer. | [CDN usage](https://vercel.com/docs/manage-cdn-usage#fast-data-transfer) |
| **Deployments created per day** | **Yes.** One per `vercel deploy` call, per project. | 100 per day on Hobby; 6,000 per day on Pro. | [Limits](https://vercel.com/docs/limits#deployments-created-per-day) |
| **Static file upload size** | Yes, as a hard ceiling. | 100 MB on Hobby; 1 GB on Pro. A larger source fails the deployment. | [Limits](https://vercel.com/docs/limits#static-file-uploads) |
| **Files per deployment** | Yes, as a hard ceiling. | 15,000 source files. `--archive=tgz` handles more files but negates the source-file upload cache. | [Limits](https://vercel.com/docs/limits#files), [CLI deploy](https://vercel.com/docs/cli/deploy#archive) |
| **Build Minutes** | Not the upload; the build it creates. | Hobby uses the Basic build machine and its monthly allotment. Paid teams pay $0.007 per build minute or $0.0035 per CPU minute for Basic. | [Builds](https://vercel.com/docs/builds), [Managing builds](https://vercel.com/docs/builds/managing-builds) |
| **Build rate and concurrency** | Indirectly, by creating a build. | 100 builds per hour and 1 concurrent deployment on Hobby; up to 500 concurrent deployments on Pro. Build time is capped at 45 minutes per deployment. | [Limits](https://vercel.com/docs/limits#builds-per-hour) |
| **Deployment retention** | Not billed; the deployment and its source are kept per policy. | 30 days on Hobby and Pro for production, pre-production, errored, and canceled deployments. | [Deployment retention](https://vercel.com/docs/deployment-retention) |

Vercel's file upload is content-addressed, and the CLI reuses files it already uploaded, so later releases skip unchanged files instead of sending the whole tree again ([Upload Deployment Files](https://vercel.com/docs/rest-api/deployments/upload-deployment-files), [CLI deploy](https://vercel.com/docs/cli/deploy)).

### Applied to this repository

At the verified date the tracked tree is about **33 MiB** and roughly **2,700 files** (`git archive HEAD | wc -c`; `git ls-files | wc -l`). One Factory Dashboard release therefore:

- creates **1 deployment**,
- stays well inside both the **100 MB** Hobby source ceiling and the **15,000-file** limit,
- spends **1 build**, which is the recurring cost,
- uploads only content Vercel does not already have.

The Vercel release path above is the only part that consumes Vercel deployments and builds. `modal-sandbox infra dashboard` and the other host stack commands create no Vercel deployment; Factory Docs uses its own project and prebuilt release.

## Why not send only the Git changes?

A Vercel deployment is a full file manifest, not a patch. The API accepts either uploaded `files` or a `gitSource` that names a repository Vercel already knows:

- `gitSource` requires a stable `repoId` and `sha`; a public repository URL is not a deployment source ([Create a New Deployment](https://vercel.com/docs/rest-api/deployments/create-a-new-deployment)).
- `gitMetadata.remoteUrl` only labels a source upload; it does not make Vercel clone that URL.
- `vercel git connect <url>` establishes a Git connection ([CLI git](https://vercel.com/docs/cli/git)).
- The URL-based third-party Git import is for providers Vercel does not natively support, not the supported path for GitHub ([Import a Third-Party Git Repository](https://vercel.com/new/git/third-party)).

So "send only the changed commits" is possible only by letting Vercel clone the repository through a Git connection. A source upload can only send the tree, with file-level deduplication. A public repository removes the access problem, not the link requirement.

If an operator ever connects GitHub for this project, that is a deliberate change covered by an ADR amendment: install the Vercel GitHub connection, keep `git.deploymentEnabled: false` ([Git Configuration](https://vercel.com/docs/project-configuration/git-configuration), [External Pipelines](https://vercel.com/docs/git/external-pipelines)), and deploy with `gitSource` at a pinned commit. That removes the upload, but not the build.

## Runtime traffic is separate

The Vercel-hosted Factory Dashboard's BFF refuses bulk artifact, backup-archive, backup-upload, launch-stream, and sandbox usage-sync (`/api/t3-usage/*`) paths with `409`; Vercel serves only non-bulk pages, assets, and bounded control/metadata responses, while those bulk bytes go directly to `api.<APPS_BASE_DOMAIN>` (a sandbox launched before the host API origin fix must be relaunched). Quota state is read only while the tab is visible: every 60 seconds when idle and every 2 seconds during a quota run, and again when a hidden tab becomes visible. See [ADR 0199](../adr/0199-manual-external-data-refresh-and-direct-bulk-transfers.md) and [ADR 0200](../adr/0200-dashboards-use-an-authenticated-host-api-and-saved-provider-snapshots.md).

## Official sources

Checked 2026-12-13:

- [Vercel Limits](https://vercel.com/docs/limits): projects, deployments created per day, build time, static file uploads, files, concurrency, and rate limits.
- [Vercel Builds](https://vercel.com/docs/builds): Build Minutes and pricing.
- [Managing Builds](https://vercel.com/docs/builds/managing-builds): billable duration, `vercel inspect`, and build machine types.
- [CDN Usage and Pricing](https://vercel.com/docs/manage-cdn-usage#fast-data-transfer): the Fast Data Transfer definition.
- [Deployment Retention](https://vercel.com/docs/deployment-retention): default retention periods.
- [Vercel CLI `deploy`](https://vercel.com/docs/cli/deploy): source upload and `--archive`.
- [Upload Deployment Files](https://vercel.com/docs/rest-api/deployments/upload-deployment-files): content-addressed file upload.
- [Create a New Deployment](https://vercel.com/docs/rest-api/deployments/create-a-new-deployment): `files`, `gitSource`, and `gitMetadata`.
- [Git Configuration](https://vercel.com/docs/project-configuration/git-configuration): `git.deploymentEnabled`.
- [External Pipelines](https://vercel.com/docs/git/external-pipelines): turning off automatic Git deployments.
- [Vercel CLI `git`](https://vercel.com/docs/cli/git): `vercel git connect`.
- [Import a Third-Party Git Repository](https://vercel.com/new/git/third-party): URL-based import for unsupported providers.

Keep this page current: when a value or link changes, update the table and the verified date.
