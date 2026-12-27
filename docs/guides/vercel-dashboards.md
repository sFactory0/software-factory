# Vercel Dashboard Releases

The apex **Factory Dashboard** and the `deploy.` **Deployment Dashboard** are Vercel projects released by their respective stacks at one pinned commit: the **Core Factory Stack** job releases the Factory Dashboard (`dashboard` kind) after the Factory Backend is verified, and the **Core Deployment Stack** action releases the Deployment Dashboard (`deployer` kind) after Deployment Backend is verified. Both stacks submit once, persist a durable waiting checkpoint (commit, kind, deployment IDs/commits/states, provider state, timestamps, error, verification flags), and finish only after explicit **Refresh deployment status** checks the verified Factory Backend host API (`POST /api/vercel/dashboards/refresh` with only that kind) once and the live commit/health verifies; no job or thread polls Vercel while waiting. There are no Factory Host dashboard web fallbacks: `/opt/sandbox-dashboard` serves only the Factory Backend and host API/CLI routes, `/opt/dashboard-deployer` is retired, and `modal-sandbox infra deployer` is refused with guidance. `modal-sandbox infra dashboards` remains the explicit manual release, record, refresh, and recovery path for both projects. A Vercel release failure is recorded in the waiting checkpoint and reports a partial outcome with retry only when the host stack is verified healthy and compatibility is proven. This guide records the release path and the Vercel quota and limits that apply to it. **Factory Docs** has its own Vercel project and prebuilt release path through the shared host-side Vercel connection; it joins the same waiting/Refresh contract; see [deploying documentation](deploying-documentation.md).

The Vercel connection serves only these factory dashboards and Factory Docs; per-app Vercel hosting for generated projects is retired.

> **Provider facts verified 2026-12-13.** The values and links below were checked against Vercel's official documentation on that date. Re-check them before relying on them later; provider limits change.

## What a release does

`modal-sandbox infra dashboards --deploy --commit <40-character-commit>` (and a stack release for its own dashboard project) does the following:

1. Validates the full commit, writes `FACTORY_INSTANCE_ROLE=live` to each project's production scope (the dashboards fail closed without it), then writes `NEXT_PUBLIC_DASHBOARD_COMMIT` to the project or projects being released. A failed role write stops the release before any deployment is created. When the Deployment Dashboard (`deployer`) is released, it also writes its input marker, `FACTORY_DEPLOYER_VERCEL_FINGERPRINT`, to the `deploy.` project's production scope before that project's submission attempt is recorded. The value is the release's `deployer` fingerprint, or an empty string when the release has none, so a previous release's marker never reports. The Deployment Dashboard's `/api/health` returns the value as `deployer_fingerprint` (`null` when empty). The Factory Dashboard writes no marker. A refused marker write stops that project's release before its attempt is recorded. A call that submits no new Deployment Dashboard deployment writes no marker. `deploy` refuses, with `409` and before any Vercel write or saved change, a `deployer` marker that differs from the saved one, or any marker when none was saved, when the call would keep a release at that commit that is not FAILED, or an uncertain attempt there that resolves to its deployment, because Vercel would keep its current value. A FAILED release is uploaded again with the marker instead. Release a new commit to change the marker.
2. Exports the commit's tracked files with `git archive` into an empty temporary tree (`sandboxes/sandbox/vercel/_source.py`). The Factory Backend holds no repository, and its release never reads GitHub: it exports only the archive staged for that commit (`sandboxes/sandbox/vercel/_source_store.py`). An upload to `PUT /api/vercel/source/<commit>` stages it, as the Core Factory Stack's release does. The Core Deployment Stack stages its own on submission, from a checkout of the pinned commit in Source Deployment Mode with the GitHub access its host step already uses, or from the verified Official Release source archive in Consumer Deployment Mode. Official Release deployments require no GitHub credential or broad `GH_TOKEN` (ADR 0218).
3. Persists a submission attempt per project before its CLI upload and the deployment record after it, so a crash or failure after one upload keeps that project's record and a retry reuses it. An unresolved uncertain attempt is not resubmitted until the operator confirms recovery with `--recover` (or a matching provider deployment is recorded).
4. Runs `vercel deploy --prod --yes --no-wait --json --project <id> --build-env NEXT_PUBLIC_DASHBOARD_COMMIT=<commit> --meta factoryCommit=<commit>` for each project being released: `factory-dashboard` for the Core Factory Stack job, `factory-deployer` for the Core Deployment Stack action, or both for the manual command.
5. Saves the release record and waiting checkpoint. Each release also persists the pinned commit's dashboard input marker under `input_fingerprints` with the saved release/checkpoint, including the Deployment Dashboard's `deployer` marker from the `vercel-deployer` input plan (or `FACTORY_DEPLOYER_VERCEL_FINGERPRINT` in Consumer Deployment Mode). The Core Factory Stack preflight reads the saved deployer Vercel state through the verified Factory Backend's `GET /api/vercel/dashboards` host API and treats missing, unreadable, unverified, or mismatched state as stale. `--record` applies the same refusal in every release state: when a release in any state, or an uncertain attempt, is saved at that commit, a `deployer` marker that differs from the saved one, or any marker when none was saved, is refused with `409` before any Vercel lookup or saved change. A first-time record, or one at a new commit, saves its marker as before. A stack job or run submits once and exits waiting; **Refresh deployment status** queries only its own dashboard kind once through the verified Factory Backend host API and verifies the live commit before completing the continuation. The manual `--refresh` checks both; `--status` reads the saved record without contacting Vercel.

For both stacks, admission stays closed through host replacement and verification and maintenance closes only after required images are available and verified; a Vercel release failure retains the verified backend and reports a partial outcome with retry only when the host stack is verified healthy and compatibility is proven, with the error kept in the waiting checkpoint. A waiting job or run releases its claim, target lock, and Factory Reservation, guards only same-kind submissions until explicit Refresh, Retry, or supersede, makes zero automatic Vercel calls while waiting, and survives browser reloads and worker restarts. The host stacks no longer deploy, update, health-check, or roll back a dashboard web fallback. The Official Release manifest lists its 7 required images (five GHCR stack images and the two Docker Hub environment variants), omits `dashboard-web` (CI still publishes it for the Installed Local Factory only), and retires `deployer-web`; see [ADR 0200](../adr/0200-dashboards-use-an-authenticated-host-api-and-saved-provider-snapshots.md) and [ADR 0215](../adr/0215-one-click-deploys-the-whole-factory-stack.md).

The projects are not connected to GitHub ([ADR 0203](../adr/0203-vercel-dashboards-deploy-through-the-vercel-cli.md)). The release is a **source upload**, not a Git deployment. Both projects keep `"git": { "deploymentEnabled": false }` in `vercel.json`, so a future Git connection would not build on every push.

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

At the verified date the tracked tree is about **33 MiB** and roughly **2,700 files** (`git archive HEAD | wc -c`; `git ls-files | wc -l`). One release therefore:

- creates **2 deployments** (one per Vercel project),
- stays well inside both the **100 MB** Hobby source ceiling and the **15,000-file** limit,
- spends **2 builds**, which are the recurring cost,
- uploads only content Vercel does not already have.

The Vercel release path above is the only part that consumes Vercel deployments and builds. The Core Factory Stack and Core Deployment Stack host updates create no Vercel deployment of their own beyond their dashboard release step, and the manual `modal-sandbox infra dashboard` host command consumes none of this either; `modal-sandbox infra deployer` is retired and refused.

## Why not send only the Git changes?

A Vercel deployment is a full file manifest, not a patch. The API accepts either uploaded `files` or a `gitSource` that names a repository Vercel already knows:

- `gitSource` requires a stable `repoId` and `sha`; a public repository URL is not a deployment source ([Create a New Deployment](https://vercel.com/docs/rest-api/deployments/create-a-new-deployment)).
- `gitMetadata.remoteUrl` only labels a source upload; it does not make Vercel clone that URL.
- `vercel git connect <url>` establishes a Git connection ([CLI git](https://vercel.com/docs/cli/git)).
- The URL-based third-party Git import is for providers Vercel does not natively support, not the supported path for GitHub ([Import a Third-Party Git Repository](https://vercel.com/new/git/third-party)).

So "send only the changed commits" is possible only by letting Vercel clone the repository through a Git connection. A source upload can only send the tree, with file-level deduplication. A public repository removes the access problem, not the link requirement.

If an operator ever connects GitHub for these projects, that is a deliberate change covered by an ADR amendment: install the Vercel GitHub connection, keep `git.deploymentEnabled: false` ([Git Configuration](https://vercel.com/docs/project-configuration/git-configuration), [External Pipelines](https://vercel.com/docs/git/external-pipelines)), and deploy with `gitSource` at a pinned commit. That removes the upload, but not the two builds.

## Runtime traffic is separate

The Vercel-hosted Factory Dashboard's BFF refuses bulk artifact, backup-archive, backup-upload, launch-stream, and sandbox usage-sync (`/api/t3-usage/*`) paths with `409`; Vercel serves only non-bulk pages, assets, and bounded control/metadata responses, while those bulk bytes go directly to `api.<APPS_BASE_DOMAIN>` (a sandbox launched before the host API origin fix must be relaunched). The Deployment Dashboard's active-job poll sends `If-None-Match` on its 2.5-second request; an unchanged record returns `304` with no log tail instead of re-sending the bounded 200-line log tail. A waiting job is not an active poll: the UI shows the saved checkpoint and a kind-scoped Refresh button, making no provider call until clicked. Quota state is read only while the tab is visible: every 60 seconds when idle and every 2 seconds during a quota run, and again when a hidden tab becomes visible. See [ADR 0199](../adr/0199-manual-external-data-refresh-and-direct-bulk-transfers.md) and [ADR 0200](../adr/0200-dashboards-use-an-authenticated-host-api-and-saved-provider-snapshots.md).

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
