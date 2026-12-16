# Deployment Backend

**Deployment Backend** runs on the **Factory Host** in an independent Docker Compose project at `/opt/deployment-backend`. Its private HTTP interface and job workers run in separate containers, with a dedicated SQLite WAL database and immutable configuration snapshots. **Factory Backend** remains a separate stack at `/opt/sandbox-dashboard` and serves the authenticated `https://api.<APPS_BASE_DOMAIN>` host API; the **Factory Dashboard** and **Deployment Dashboard** are served from Vercel at the apex and `https://deploy.<APPS_BASE_DOMAIN>`, with `/opt/sandbox-dashboard` and `/opt/dashboard-deployer` kept as Factory Host fallbacks. See [ADR 0112](../adr/0112-factory-host-deployment-backend.md). The Factory Host's own T3 Code Server is another independent stack at `/opt/t3-host` (`modal-sandbox infra t3-host`, [ADR 0168](../adr/0168-the-factory-host-runs-its-own-t3-code-server.md)); it shares its state directory with the Factory Backend but is not part of Deployment Backend.

**Deploy Core Factory Stack** (the Deployment Dashboard's button, the `dashboard` Deploy Kind) deploys only the **Core Factory Stack** at one pinned `main` commit: Factory Backend and host Factory Dashboard fallback, the Vercel Factory Dashboard, both Development Sandbox Environment Image variants, and the Host Ingress Proxy routes for the apex and `api.` origins. Deployment Backend also updates the Resources Dashboard, Factory Docs, and the Staging Factory ([ADR 0212](../adr/0212-staging-factory-deploys-from-the-deployment-dashboard.md)). The **Core Deployment Stack** (Deployment Backend and Deployment Dashboard, their images, and the Host Ingress Proxy routes for `deploy.` and `/deployment-api`) is upgraded from **Factory Settings → Deployment** in the Factory Dashboard or the CLI; its Vercel Deployment Dashboard release runs through the verified Factory Backend's Vercel connection ([ADR 0200](../adr/0200-dashboards-use-an-authenticated-host-api-and-saved-provider-snapshots.md), [ADR 0203](../adr/0203-vercel-dashboards-deploy-through-the-vercel-cli.md)). Factory Docs publishes to its own Vercel project through the shared host-side Vercel connection; Cloudflare Pages remains a temporary rollback host ([documentation deployment](deploying-documentation.md)). Application images are built through GitHub Actions and pulled from GHCR. Workers use SSH to administer the Factory Host. `modal-sandbox infra dashboards` remains the explicit manual release and verification path. Modal continues to run Development Sandboxes; normal deployment control and deployment history do not require Modal.

## Bootstrap

Use a clean, committed source revision pushed to the configured repository. Configure the root Bootstrap Configuration (`.env`), including `WEB_UI_USERNAME`, `WEB_UI_PASSWORD`, `GH_TOKEN`, `GH_ORG_NAME`, Factory Host `FACTORY_HOST_SSH_*`, `APPS_BASE_DOMAIN`, and the Cloudflare settings required by the target stacks. The SSH key must exist on the operator machine; configuration refresh resolves its contents into the protected worker snapshot. Keep the existing shared dashboard credentials for the operator and Factory Host. The first deployment after the repository-scoped sandbox credential change must rotate `WEB_UI_PASSWORD` (and `STAGING_WEB_UI_PASSWORD` if it falls back to it), because earlier Development Sandboxes received a copy; relaunch existing sandboxes and snapshots afterwards.

Publish the `deployment-backend` images for that revision through `.github/workflows/images.yml`, then install the independent stack:

For private GHCR images, set `GHCR_TOKEN` to a classic personal access token with `read:packages`; the GitHub API credential in `GH_TOKEN` may instead be a fine-grained token with repository and Actions permissions. An existing Factory Host registry credential can be reused. [GitHub's registry authentication documentation](https://docs.github.com/en/packages/working-with-a-github-packages-registry/working-with-the-container-registry) describes the supported token types.

On a fresh Factory Host this is the first step. It creates the shared `dbhost-network` and the Factory Reservation ledger. The full order is in [Fresh Factory Host order](cli.md#fresh-factory-host-order).

```bash
modal-sandbox infra deployment-backend bootstrap --commit <40-character-commit>
modal-sandbox deployment refresh-config --env-file .env
modal-sandbox deployment status
```

The stack starts with job execution and submissions disabled. Bootstrap the other stacks through their existing CLI commands if necessary, verify configuration and workers, then explicitly enable deployment jobs:

```bash
modal-sandbox deployment resume
```

The API joins the existing private Docker network as `deployment-backend-api:8000`, with an additional host-loopback listener at `127.0.0.1:18001`. Set `DEPLOYMENT_BACKEND_URL=http://deployment-backend-api:8000` in host-container callers. Shared Basic authentication protects the interface. The Dashboard receives no deployment SSH credentials or configuration snapshot mount. The API mounts the protected snapshot directory only so `POST /api/config/connection` can apply a Factory Host connection activated in Factory Settings; it receives the SSH material in that authenticated request and has no Docker socket.

For local development, forward host loopback port `18001` through SSH and set the local dashboard's `DEPLOYMENT_BACKEND_URL` to `http://127.0.0.1:18001`. There is no public Deployment Backend hostname.

## Configuration snapshots

Each queued job binds an immutable configuration identity. Snapshot files preserve the complete configuration, including arbitrary factory settings and resolved SSH key material. They live in a protected directory mounted into workers, the API (only to apply the active Factory Host connection), and operator tooling, independently of the SQLite metadata mounted into the API. Public job records contain references and recovery information rather than snapshot contents.

Refresh configuration explicitly:

```bash
modal-sandbox deployment refresh-config --env-file .env
```

Refreshing also copies the confirmed `factory-host/known_hosts` lines for `FACTORY_HOST_SSH_HOST` into the immutable snapshot, reading the local pin first or the Factory Config Store when needed. If no pin is available, the command stops with guidance to run `modal-sandbox host pin`. Workers write the snapshot pin to a private `0600` `known_hosts` file for each job and require strict SSH verification; a changed key fails the job and is never refreshed automatically.

Existing jobs retain their bound configuration. Editing another stack's `.env` does not silently replace a queued job's snapshot. Referenced snapshots remain available for deployment history, restoration, and explicit recovery.

Activating a Factory Host connection under **Settings → Connections → Factory Host** merges its address, user, port, private key, and pinned host keys into the active snapshot through the private `POST /api/config/connection` endpoint. It does not touch jobs that already captured an older snapshot, so a running deployment keeps the configuration it started with while new jobs use the replacement. If Deployment Backend is unreachable or has no active configuration, the connection is still saved for sandbox and host use and the Dashboard reports that the deployment snapshot was not updated; run `modal-sandbox deployment refresh-config` after recovery.

## Deployment behavior

The **Deploy Core Factory Stack** job (Deploy Kind `dashboard`) pins one full commit and computes input-addressed artifact fingerprints from that pinned checkout ([ADR 0215](../adr/0215-one-click-deploys-the-whole-factory-stack.md)). `images.yml` in selective mode reuses published `input-<fingerprint>` tags and builds only missing components; environment variants keep their content-fingerprint tags. The job resolves every tag to a GHCR digest and source-commit label, pins host Compose images by digest, and records the requested release commit plus actual per-artifact source commits and digests. Before pulling those images it reads the Factory Host's free space and refuses a pull below 8 GiB, then removes unused tags for the Core Factory Stack, keeping images referenced by any container, the currently deployed release, the pinned target release, and `latest`/`local` tags. It requires at least 8 GiB free again after that cleanup and fails the job while the previous stack is still serving when space remains insufficient. All target host image references are then pulled before maintenance closes, so replacing the Factory Backend does not wait on downloads.

Before changing the host, the job refuses in preflight when Deployment Backend or Deployment Dashboard inputs changed, naming the Factory Dashboard's **Deploy Core Deployment Stack** button and the CLI fallback; those components are outside the Core Factory Stack. It also runs a compatibility preflight between the target Factory Backend and the previously published Vercel Factory Dashboard. A live backend that reports `dirty: true` or has maintenance tracking disabled is refused before any host change, because the job cannot reliably roll back a revision that does not match its checkout. The error names the state and tells the operator to deploy it cleanly from the operator machine or Factory Host with `modal-sandbox infra dashboard --commit <commit>` before retrying. The job replaces only components whose applied fingerprint (including effective configuration) changed: unchanged Factory Backend, host Factory Dashboard fallback, and Vercel Factory Dashboard components are skipped and recorded as `unchanged`. When the backend changed, the job closes new mutations, drains active requests and workers for up to 15 minutes, replaces Factory Backend over SSH from the already-pulled images, and verifies its full commit. Admission stays closed through Factory Backend replacement, the host Factory Dashboard fallback update, and the public usage canary; any failure before reopening restores the previous Factory Backend and host fallback and fails the job. The host Factory Dashboard fallback is updated only when its inputs changed and its container is verified against its report; the check reads the Factory Host over SSH, not the public apex, because ADR 0200 serves the apex from Vercel. After the host stack is live, it also mints a short-lived writer token through the public URL, reads the public usage manifest with that Bearer token, and probes the upload authorization contract. A response from the dashboard login gate or any unexpected status fails the deployment, so a stale Caddy `/api/t3-usage/*` route cannot silently continue dropping sandbox uploads. The Vercel Factory Dashboard release is submitted only when its component changed; an unchanged component keeps its previous deployment and is verified against its own commit, and a release failure reports a partial outcome with retry only when the host stack is verified healthy and compatibility is proven. Each job records `phase_timings`, `component_outcomes`, and artifact provenance. A release already recorded at a matching commit is not submitted twice, so retry and recovery reuse completed components and rerun only failed ones. Running Development Sandboxes remain independent.

A drain timeout aborts before replacement. A failure before reopening restores the previous Factory Backend and host Factory Dashboard fallback and fails the job. A Vercel Factory Dashboard release failure reports a partial outcome with retry at the same pinned commit only when the host stack is verified healthy and compatibility is proven. Existing dashboard/backend compatibility requirements continue to apply.

Resources Dashboard deployment preserves its `.env` and persistent data, verifies its commit plus PostgreSQL and SeaweedFS health, and excludes concurrent Core Factory Stack updates. It does not close Factory Backend maintenance and does not automatically roll back database migrations after failure. Factory Docs publishes independently: it builds strictly with Zensical, uploads a prebuilt static Vercel deployment through the shared host-side Vercel connection, waits for `READY`, and verifies `/deploy-info.json` at `https://docs.<APPS_BASE_DOMAIN>` reports the pinned commit. The docs worker mounts `/opt/sandbox-dashboard/.data` at `/factory-state` and sets `FACTORY_STATE_DB_PATH` to its `factory.db`; no Vercel token is copied into the configuration snapshot.

The **Staging Factory** job (`staging` kind, [ADR 0212](../adr/0212-staging-factory-deploys-from-the-deployment-dashboard.md)) pins `main` when it is created and runs the stack path of `modal-sandbox infra dashboard --staging`: it preserves `/opt/factory-staging/.data` and its `factory.db`, and it is `ready` only when the public staging origin reports `instance_role: "staging"` and the pinned `dashboard_commit`. It never closes Live maintenance or touches `/opt/sandbox-dashboard`. It shares the VPS host slot with Factory Dashboard and Resources Dashboard and holds the `staging` Factory Reservation. A failed job is terminal and is redeployed. An interrupted job is recovered with `modal-sandbox deployment recover staging <job-id> --outcome finalized` when the Staging Factory serves the pinned commit, or `--outcome failed` when it serves another healthy commit.

The Deployment Dashboard's **Deploy Core Factory Stack** button is the one button for the Core Factory Stack ([ADR 0215](../adr/0215-one-click-deploys-the-whole-factory-stack.md)). It pins one commit from `main`, updates only changed Factory Backend, host Factory Dashboard fallback, and Vercel Factory Dashboard components, records phase and component outcomes, and refuses in preflight when Deployment Backend or Deployment Dashboard inputs changed, naming the Factory Dashboard's **Deploy Core Deployment Stack** button and the CLI fallback. `modal-sandbox infra dashboards` remains the explicit manual release and recovery path, and `modal-sandbox infra deployment-backend upgrade` and `modal-sandbox infra deployer` remain for bootstrap and recovery.

### Worker and host health

Each worker writes a heartbeat every few seconds with the free space it sees on the Factory Host's storage. `GET /api/status` returns per-kind `workers` (liveness and last heartbeat), the freshest `disk_free_bytes`, `min_free_bytes` (8 GiB), and the control state. Deployment Dashboard reads it, shows a **Deployment Backend health** warning, and blocks a submission that would only queue when that kind's worker has not reported recently or the host is below the minimum. `/health` remains the API container's own liveness check and never implies that a worker is consuming the queue. If the workers stop, restart the worker services in `/opt/deployment-backend` with `docker compose up -d --no-deps --force-recreate dashboard-worker docs-worker resources-worker staging-worker`.

A worker that fails while starting a claimed job records it as `failed` with the exception type instead of leaving it in `cloning`, so the next job for that target is not blocked indefinitely. A job that had already begun keeps its checkpoints and still requires explicit recovery.

### Vercel dashboards

The apex Factory Dashboard and the `deploy.` Deployment Dashboard are Vercel projects released by their respective stacks at the stack's pinned commit ([ADR 0200](../adr/0200-dashboards-use-an-authenticated-host-api-and-saved-provider-snapshots.md), [ADR 0203](../adr/0203-vercel-dashboards-deploy-through-the-vercel-cli.md)): the **Core Factory Stack** job releases the Factory Dashboard (`dashboard` kind) and the **Core Deployment Stack** action releases the Deployment Dashboard (`deployer` kind) through the verified Factory Backend's existing `/api/vercel/dashboards/*` routes. `modal-sandbox infra dashboards --deploy --commit <40-character-commit>`, `--record`, and `--refresh` remain the explicit manual release, record, and verification path for both projects. Each stack release needs the project ID for its dashboard in its snapshot and a connected Vercel account in Factory Settings; the host Factory Backend exports the pinned commit from its GitHub checkout fallback and runs the Vercel CLI. The Factory Host keeps `/opt/sandbox-dashboard` and `/opt/dashboard-deployer` as fallbacks, and `api.` plus `staging.` remain on the Factory Host. A Vercel build requires `NEXT_PUBLIC_FACTORY_HOST_API_ORIGIN`; the dashboard BFF refuses bulk artifact, backup, and launch-stream paths there so those bytes go directly to the host API. Each project release spends one Vercel build; provider limits and the quota each release consumes are recorded in [Vercel dashboard releases](vercel-dashboards.md), verified 2026-12-13.

### Factory Docs on Vercel

**Deploy Factory Docs** needs `FACTORY_DOCS_VERCEL_PROJECT_ID` in its snapshot and the same connected Vercel account in Factory Settings. The docs worker stages the strict Zensical build as a Vercel Build Output API v3 prebuilt directory and runs `vercel deploy --prebuilt --prod --yes --no-wait --json --project <project-id> --meta factoryCommit=<commit>`; Vercel runs no build, and the project is not connected to GitHub. The worker opens the same host `factory.db` through the shared Vercel credential module and refreshes an expiring access token under a short SQLite lease coordinated with the Factory Backend. Publishing therefore continues while the Factory Backend is stopped and never calls its HTTP API. The snapshot carries no Vercel token. Cloudflare Pages, its CNAME, and the legacy `deploy-docs.sh` script remain temporarily for rollback until the Vercel project and domain are verified; see [deploying documentation](deploying-documentation.md).

### Factory reservations

A `dashboard` job holds the **Live Factory** reservation, and a `resources` job holds the **Factory Host** reservation, while it runs ([ADR 0188](../adr/0188-factory-reservations-serialize-live-staging-and-host-work.md)). If an operator or agent session holds a conflicting reservation, submission returns `409` and names the holder. A job already in the queue waits until that reservation is released.

A stale reservation, left by a crashed command or a lost session, blocks new work until it is taken over. Inspect it with `modal-sandbox reservation status`. After confirming the previous work has stopped, run `modal-sandbox reservation takeover <id> --purpose <text> --confirm-previous-work-stopped`. The ledger is `.data/state/factory-reservations.sqlite3`; it is separate from `deployment.sqlite3` and is not included in Deployment Backend backups. Until the Deployment Backend is installed there is no ledger. `infra deployment-backend bootstrap` creates it and runs with a warning, while other guarded commands are refused until it exists. Once it exists, an unreachable ledger stops them.

## Commit Comparison

Deployment Dashboard compares each Deploy Kind's live commit — the **Live Dashboard Commit**, **Live Resources Commit**, **Live Docs Commit**, and **Live Staging Commit** — with the **Latest Main Commit**. The API stores one saved result at `.data/state/commit-comparison.json`, written atomically and separate from the deployment SQLite database, so it is outside backup, export, and recovery guarantees and can be deleted safely. `GET /api/commits` returns it and never contacts GitHub. `POST /api/commits/refresh` takes the three live commits, calls GitHub's unauthenticated REST API for `${GH_ORG_NAME}/software-factory` (the head of `main` plus one compare call per Deploy Kind), and saves the result. It still accepts the older dashboard-only `live_commit` body and still returns that dashboard side at the top level for older dashboards. Overlapping refreshes share one lookup.

The saved record keeps the time of the last successful lookup. A failed refresh, such as a rate limit, an unreachable GitHub, or a missing repository, leaves the previous result in place and records the failure and its reason. A deployed commit missing from GitHub updates only that target's side. An existing saved file from the older dashboard-only shape reads as never checked; no migration is needed. Commit times are stored as UTC and displayed in IST by Deployment Dashboard.

The API container needs `GH_ORG_NAME` for this and holds no GitHub credential, so a private repository shows as unavailable. `modal-sandbox infra deployment-backend bootstrap` and `upgrade` write it into the host `.env` and fail early if it is missing or invalid. Upgrade the Core Deployment Stack together; against an older backend the Resources Dashboard and Factory Docs cards report that Deployment Backend needs upgrading while the **Deploy Core Factory Stack** card keeps working through the older dashboard-only response.

## Interrupted jobs and explicit recovery

Workers claim jobs transactionally and coordinate exclusive target ownership. Worker restart never automatically repeats an operation whose outcome is uncertain. A claim that fails before any target mutation is recorded as `failed` with the exception type, so it does not stall the target; a job that had already begun retains checkpoints and blocks another job touching that target until explicit recovery. Deployment Dashboard displays **Recovery required** and the command to run.

Inspect the recorded job, live target revision, and outstanding host commands. A lost SSH connection does not prove its remote command has stopped. Recovery refuses conflicting execution and reconciles the recorded result with the actual target state. Run the displayed recovery command through `modal-sandbox deployment recover`, selecting the verified outcome. Resources recovery does not restore old database migrations; Docs recovery must inspect the Vercel deployment and `https://docs.<APPS_BASE_DOMAIN>/deploy-info.json` (or the temporary Cloudflare Pages host during rollback) before selecting `published` or `not_published`.

```bash
modal-sandbox deployment status
modal-sandbox deployment recover dashboard <deploy-id> --outcome finalized
```

The command's help describes supported outcomes. Host outage recovery uses SSH or the VPS provider console to restore Docker/ingress and start the independent stack. Preserve its data directories; deleting the database or snapshots would discard recovery evidence.

## Manual encrypted backup and restore

Backup captures SQLite state, current configuration, and all referenced snapshots as a consistent set. Store an encrypted copy outside the Factory Host, and keep the age decryption identity separately available.

```bash
modal-sandbox deployment backup ./deployment-backup.zip.age --recipient <age-recipient>
modal-sandbox deployment restore ./deployment-backup.zip.age --identity <host-identity-file>
```

Restore validates identities and snapshot contents and leaves execution/submissions disabled. Rehearse against an isolated destination with no production execution before enabling a restored controller. Automatic recurring backups are outside the initial migration.

## Upgrades

**Deploy Core Deployment Stack** in the Factory Dashboard's **Factory Settings → Deployment** section upgrades the Core Deployment Stack in one action ([ADR 0215](../adr/0215-one-click-deploys-the-whole-factory-stack.md)). The section shows the running Deployment Backend and Deployment Dashboard commits against target `main` and enables the button only with a saved Factory Host connection and no active deployment job. The action uses a new Factory Backend route and the saved Factory Host connection to stage pinned files on the Factory Host and start a fixed detached host-side upgrade script (`deployment-backend/deployment-stack.sh`). The script replaces and verifies Deployment Backend and then the host Deployment Dashboard fallback, and the Factory Backend releases and verifies the Vercel Deployment Dashboard (`deployer` kind) through the existing `/api/vercel/dashboards/*` routes; progress is recorded in `factory.db` and the host log. The HTTP container gets no Docker socket and runs no arbitrary SSH command. The upgrade uses the same single-commit rollback-before-admission guarantee: admission stays closed through replacement and verification, the previous Deployment Backend files and images and host Deployment Dashboard fallback are restored on failure, and a Vercel failure reports partial with retry only when the host stack is verified healthy and compatibility is proven. It verifies `deploy.<domain>/api/status` at the pinned commit.

The CLI remains the bootstrap and recovery path: a fresh Factory Host is commissioned with the [Fresh Factory Host order](cli.md#fresh-factory-host-order) before either **Deploy Core Factory Stack** or **Deploy Core Deployment Stack** is available. The manual upgrade below is for the first installation and for recovery. Pause submissions and allow running work to finish first. The upgrade check refuses active deployment execution or maintenance. Preserve the separate state and snapshot directories, and verify the API and workers before reopening submissions. Update the Deployment Dashboard's Factory Host fallback with `modal-sandbox infra deployer` only when the Core Deployment Stack action cannot run.

```bash
modal-sandbox deployment pause
modal-sandbox deployment status
modal-sandbox infra deployment-backend upgrade --commit <40-character-commit>
modal-sandbox deployment resume
```

## Automation runtime and recovery

Automations run in the separate `automation-worker` service within the `/opt/sandbox-dashboard` Factory Backend Compose stack. The worker mounts `/opt/sandbox-dashboard/.data` and the Docker socket; it builds and runs isolated task containers from the `automation-runtime` base image. Those containers include T3 Code at the same version as Development Sandboxes, pinned in `sandboxes/shared/image/manifest.yaml` and exposed by `_versions.py` (see [ADR 0152](../adr/0152-t3-code-is-part-of-every-development-sandbox.md) and [ADR 0162](../adr/0162-the-sandbox-image-is-declared-in-one-manifest.md)). The Factory Backend API does not receive Docker access. Core Factory Stack deployment publishes the backend, worker, and base runtime images for the selected commit; `--local-build` builds the same images on the host. Ensure the base image is available before enabling tasks. Keep the worker running and check its container health/logs alongside `factory-backend`; a stopped worker leaves schedules queued and no task execution occurs.

SQLite stores task definitions/revisions, schedules, run state, and publication receipts in `.data/factory.db`. T3 usage records live beside it in `.data/t3-usage/` ([ADR 0169](../adr/0169-t3-usage-records-stored-on-factory-host.md)). Factory Settings → Backup & Transfer can also keep the newest 30 age-encrypted T3 usage snapshots in Google Drive every day at 03:00 UTC, using one shared `drive.file` connection and a dedicated **Software Factory Backups** folder; **Restore T3 usage** validates a Drive or uploaded archive, previews it, pauses usage writes, and replaces the store only after confirmation ([ADR 0172](../adr/0172-off-host-t3-usage-backups-in-google-drive.md)). The recovery passphrase should be kept in a password manager, outside the Factory Host. This protects usage records only; full host recovery still needs `factory.db` and the host artifacts described below. Host-side task build contexts and run state/workspaces live in `.data/automations/`; containers are disposable, but these host artifacts are needed for continuation after interruption. Pinned task image digests are held in Docker's local image store. The normal `modal-sandbox state backup` command backs up SQLite and (when present) writes a companion `.t3-usage.tar.gz[.age]` archive; it does not bundle `.data/automations/` or Docker images. For a host recovery that must preserve resumable runs, stop the worker, preserve the complete `.data/automations/` directory and a matching encrypted SQLite backup together, and make the referenced Docker images available again (rebuild or restore them before resuming). Do not restore only the database and assume a missing runtime/workspace can be recreated; the run must be explicitly resumed and may be unrecoverable if its workspace artifacts are lost.

The shared repository settings, selected-Issue snapshots, per-Issue claims, and pending questions/answers are also durable Factory state. **Awaiting Input** is a paused run, not an abandoned or terminal run: its remaining execution budget is preserved, and the worker can execute another queued run. Answering in the dashboard queues continuation of the same run. Preserve its runtime and workspace artifacts with the database when backing up waiting work; a database-only restore does not restore a T3 conversation or workspace. Cancel unwanted waiting runs explicitly instead of deleting their artifacts. See [ADR 0160](../adr/0160-manually-selected-github-issues-drive-automation-runs.md).

Use the bundled offline protocol fixture to check the base T3 runtime after an image change:

```bash
python sandboxes/scripts/verify_automation_runtime.py --build
python sandboxes/scripts/verify_automation_executor.py
```

This runs with Docker networking disabled and synthetic provider fixtures. It verifies protocol handling, typed quota handoff, workspace preservation, restart, and cancellation; The second command also runs the Factory executor, independent checks, and bundle delivery to a local publication sink. These checks do not exercise live provider authentication, GitHub PR creation, or inference requests. Codex and Claude automation credentials are Sign-ins in the Factory Host store, managed under **Providers**; they remain in host credential storage and must be re-established or securely transferred when restoring to another host. The Vercel Hosting connection lives in `factory.db`, so a database backup carries its tokens; treat that backup as a credential, and revoke the session from Vercel if a copy is exposed. The Deployment Backend docs worker mounts that database through the shared credential module to publish Factory Docs and refresh the same connection under a SQLite lease; no copy of the token enters a deployment snapshot. Modal-backed Sign-ins and shared Provider Account quotas are unaffected by this separation.

If Docker cannot confirm a runtime has stopped, the Codex and Claude Sign-in leases it held remain held for explicit recovery. New runtime containers refuse to start while another labeled Automation container is running. Restore Docker access and resume the affected run to stop its old container and reconcile credentials before continuing.

### Upgrading past the quota-cron retirement

Upgrade the **Core Deployment Stack** before using **Deploy Core Factory Stack** for a release that retires the `quota-cron` sidecar. Use **Deploy Core Deployment Stack** in Factory Settings → Deployment (or the independent upgrade commands below) at that commit; the running deployment workers determine which images to require, and checking out a newer application commit does not update those workers. An older worker still requires `software-factory-quota-cron:sha-<commit>`, while the newer `images.yml` correctly publishes only `factory-backend` and `dashboard-web` for the Core Factory Stack.

The symptom is a successful GitHub Actions build followed by `Workflow completed but GHCR manifest(s) remain missing` naming only `software-factory-quota-cron`. This failure happens before maintenance or application replacement. Upgrade the Core Deployment Stack at that commit (or use the independent upgrade commands above selecting the same full commit), then start a new **Deploy Core Factory Stack** job. Rebuilding the dashboard images alone cannot resolve the obsolete requirement. Keep the existing deployment configuration snapshot and history; no configuration refresh or state reset is needed for this upgrade.

The new Factory Backend schedules Quota Refresher runs in process. A still-running old sidecar is harmless because run claims prevent duplicates; the subsequent Factory Dashboard deployment removes the orphaned sidecar.

Private image pulls use the worker snapshot's `GHCR_TOKEN` (or `GH_TOKEN` when no separate registry token is configured). The Core Factory Stack deploy transfers it in a protected temporary `.ghcr.env`, which the host deploy script loads and deletes before starting Compose. Registry credentials are excluded from the application containers' `.env`.

## Testing worker and recovery

The `testing-worker` service in `dashboard/docker-compose.prod.yml` runs live Test Runs (ADR 0183). It uses the prepared `testing-runner` image, published by the manual **Container Images** workflow (`testing-runner`), and it receives only the variables listed in the [dashboard README](https://github.com/YoungMahesh/software-factory/blob/main/dashboard/README.md#testing-worker). The service is opt-in and starts only with `docker compose --profile testing up -d testing-worker`, so a deployment without its variables is unaffected. `FACTORY_TESTING_HOST_STATE_DIR` defaults to `/var/lib/factory-testing`; the same absolute path is mounted inside the container so automation runtime bind mounts resolve for the Docker daemon.

- **Docker access is root-equivalent.** The socket is mounted only into `testing-worker`, never into the Factory Backend or the dashboard.
- **Reports** live in `.data/testing-reports` beside `factory.db`. Back them up with the data directory when they must survive a restore; `factory.db` backups do not include them.
- **Interrupted runs.** After a worker restart or crash the Factory Backend marks an unfinished run `interrupted` once its lease expires. The run keeps its report, if one was written, and the Testing page offers deletion. Nothing resumes automatically.
- **Stale state.** The worker removes each run's temporary state when the run ends. If the host restarts mid-run, delete the leftover directories under `FACTORY_TESTING_HOST_STATE_DIR` after confirming that no Test Run is `running`, and remove any `software-factory.automation-run` containers they left behind.
- **Verification.** A fresh Factory Host deployment is verified by starting one Test Run from the Testing page and checking its report and video. A deployed run is operator-run because it spends live GitHub and model quota.

## Migration from the legacy Modal controller

The retired `sandbox-deployment-backend` App stores JSON jobs in `factory-deployment-state-v1` and configuration snapshots in named Modal Secrets. This is migration input, not the steady-state runtime. A record's Secret name alone is insufficient to preserve its configuration.

1. Implement and verify the host stack with execution disabled. Export and validate historical records and actual referenced snapshot values; report missing contents before proceeding.
2. Pause old submissions using its durable upgrade gate, wait for deployment workers to finish, and resolve outstanding maintenance or interrupted jobs. Keep applications and Development Sandboxes running.
3. Export final records and snapshot contents together to an encrypted archive. The exporter uses temporary processes attached to the historical Secrets and encrypts configuration before transferring it. It terminates those processes immediately after export.
4. Save the verified encrypted archive outside the Factory Host, import it into the disabled host controller, and rehearse restoration. Preserve IDs, history, timestamps and configuration identities; reconcile retired execution claims.
5. Point the relevant authenticated forwarding clients at private host HTTP. Confirm only the new controller can execute jobs, enable its workers, and reopen submissions.
6. Run controlled live deployments of all three targets at explicitly selected pinned revisions and verify their health, commits, logs and outcomes. These checks use normal deployment maintenance where applicable.
7. Retire the old Modal controller after successful verification. Preserve the verified backup and recovery instructions.

```bash
modal-sandbox deployment export-modal --output ./legacy-deployment.zip.age --recipient <age-recipient> --identity <local-identity-file>
```

Export requires drained and fenced legacy execution. Import and restore remain disabled until deliberate validation. Once the host has executed jobs, the old export is historical: returning to an old controller requires reconciling newer execution state before it can run jobs.
