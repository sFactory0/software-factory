# Deployment Dashboard

Standalone Next.js 16 + React 19 deployment console for independently triggering and monitoring GitHub `main` deployments of:

- **Core Factory Stack** (Factory Backend and Factory Dashboard, plus the Development Sandbox Environment Images) from one pinned commit on `main` to the **App Base Domain** (`https://<APPS_BASE_DOMAIN>`). The **Deploy Core Factory Stack** button (Deploy Kind `dashboard`) deploys only this stack: Factory Backend first, verified, then Factory Dashboard (Vercel). It does not deploy or upgrade Deployment Backend or Deployment Dashboard; out-of-date deployment machinery is refused in preflight and points to **Factory Settings → Deployment** in the Factory Dashboard, where booking or upgrading the Core Deployment Stack is done with the **Deploy Core Deployment Stack** button.
- **Resources Dashboard and Resources API** (`resource-plane/`) to `https://resources.<APPS_BASE_DOMAIN>`
- **Factory Docs** (`docs/` built with Zensical) to Vercel at `https://docs.<APPS_BASE_DOMAIN>`
- **Preview Factory** (`dashboard/`, isolated at `/opt/factory-staging`) to `https://staging.<APPS_BASE_DOMAIN>`, from the latest `main` commit pinned when the job is created ([ADR 0212](../docs/adr/0212-staging-factory-deploys-from-the-deployment-dashboard.md))

## Routes & BFF

- **`/`**: Single-page deployment console with stacked **Core Factory Stack**, **Resources Dashboard**, **Factory Docs**, and **Preview Factory** stack cards, live commit probes, **Factory Backend** commit badge, confirmation-guarded deploy buttons, conditional `2.5s` active-job status polling (`If-None-Match`; an unchanged record returns `304` with no log tail), and deployment log viewers.
- **`/api/health`**: Unauthenticated container health endpoint (`status`, `apps_base_domain`, `deployer_commit`).
- **`/api/status`**: Authenticated status endpoint aggregating Factory Backend `/api/version`, Deployment Backend `/api/dashboard/deploy`, `/api/resources/deploy`, `/api/docs/deploy`, `/api/staging/deploy`, and `/api/status` (worker liveness and host free space), live `https://<APPS_BASE_DOMAIN>/api/health`, live `https://resources.<APPS_BASE_DOMAIN>/api/health`, live `https://docs.<APPS_BASE_DOMAIN>/deploy-info.json`, and live `https://staging.<APPS_BASE_DOMAIN>/api/health`. A stale worker or a host below the 8 GiB minimum is shown as a health warning and blocks submissions that would not start.
- **`/api/deploy`** (`POST`) and **`/api/deploy/[deployId]`** (`GET`): Authenticated BFF proxies to `POST /api/dashboard/deploy` and `GET /api/dashboard/deploy/{deploy_id}` on `DEPLOYMENT_BACKEND_URL`.
- **`/api/resources/deploy`** (`POST`) and **`/api/resources/deploy/[deployId]`** (`GET`): Authenticated BFF proxies to `POST /api/resources/deploy` and `GET /api/resources/deploy/{deploy_id}` on `DEPLOYMENT_BACKEND_URL`.
- **`/api/docs/deploy`** (`POST`) and **`/api/docs/deploy/[deployId]`** (`GET`): Authenticated BFF proxies to `POST /api/docs/deploy` and `GET /api/docs/deploy/{deploy_id}` on `DEPLOYMENT_BACKEND_URL`.
- **`/api/staging/deploy`** (`POST`) and **`/api/staging/deploy/[deployId]`** (`GET`): Authenticated BFF proxies to `POST /api/staging/deploy` and `GET /api/staging/deploy/{deploy_id}`. The POST request carries no body; Deployment Backend pins `main` itself, so the browser cannot choose the commit.

The **Deploy Core Factory Stack** action (Deploy Kind `dashboard`, `POST /api/dashboard/deploy`) deploys only the Core Factory Stack. It ensures/builds prebuilt `:sha-<commit>` GHCR images via the factory stack of `.github/workflows/images.yml`, which also builds the Development Sandbox Environment Image, then deploys Factory Backend first, verifies it, and deploys Factory Dashboard (Vercel) from the same pinned `main` commit. It does not deploy or upgrade Deployment Backend or Deployment Dashboard; when deployment machinery is out of date, the backend refuses the deploy in preflight and points to **Factory Settings → Deployment** in the Factory Dashboard, where the Core Deployment Stack is booked or upgraded with **Deploy Core Deployment Stack**. The Deployment Dashboard input preflight reads the verified Factory Backend's saved deployer Vercel dashboard release marker (`input_fingerprints.deployer` through `GET /api/vercel/dashboards`); missing, unverified, or mismatched state is stale. Before entering maintenance the action removes unused Factory stack image tags from the Factory Host while keeping images in use or pinned for the release and fails before maintenance when less than 8 GiB remains on Docker's storage filesystem. It closes Factory Backend's HTTPS maintenance gate on `https://<APPS_BASE_DOMAIN>`, drains active in-process operations for up to 15 minutes without terminating Development Sandboxes, swaps the Factory Backend over SSH, and reopens admission. There is no host Factory Dashboard web fallback container to update, health-check, or roll back. A failed backend replacement attempts restoration of the previous image tag before admission reopens; a later Vercel release failure offers **Retry Core Factory Stack** at the same commit. Deployment status lives in Deployment Backend's separate Factory Host SQLite database and remains available during Factory Backend replacement. Interrupted jobs show **Recovery required**, display the CLI command, and block conflicting deployment buttons.

- **`/api/deploy/[deployId]/retry`** (`POST`): Proxy to dashboard-only retry for a partial Core Factory Stack deployment.
- **`/api/commits`** (`GET`): Authenticated proxy to the saved **Commit Comparison** on `GET /api/commits`. It never contacts GitHub.
- **`/api/commits/refresh`** (`POST`): Reads the running Factory Dashboard, Resources Dashboard, Factory Docs, and Preview Factory commits from their public health and `deploy-info.json` endpoints and forwards them to `POST /api/commits/refresh`. This is the only route that causes a GitHub request.

## Commit Comparison

Every stack card shows a **Commit Comparison** panel. The **Core Factory Stack**, **Resources Dashboard**, **Factory Docs**, and **Preview Factory** cards show their own live commit — the **Live Dashboard Commit**, **Live Resources Commit**, **Live Docs Commit**, and **Live Staging Commit** — beside the same **Latest Main Commit** (`main` of `${GH_ORG_NAME}/software-factory`). Each side has its 7-character hash linked to GitHub, the first line of its commit message, and its commit time in IST (Asia/Kolkata), whatever the browser's timezone. A badge reads "Up to date", "N commits behind main", "Diverged: N behind, M ahead", or "Ahead of main by M commits"; a deployment from a tree with local edits (`abc1234*`) is marked "local modifications". The Factory Docs probe sends its full `commit` SHA from `deploy-info.json`.

Loading or reloading the page never contacts GitHub. Only a card's **Refresh from GitHub** button does, and it refreshes all four live commits, then Deployment Backend saves the result with the time of the last successful lookup. A failed lookup keeps the saved result and shows when the latest attempt failed and why (a rate-limit failure includes GitHub's reset time). If a live commit changes after a deployment, that card shows "Not checked for this commit" until the next refresh. Against a Deployment Backend that predates per-target comparisons, the Resources Dashboard and Factory Docs panels show "Deployment Backend needs upgrading" while the Core Factory Stack panel keeps working through the older dashboard-only response; upgrade Deployment Backend first, then this dashboard.

## Installable App (PWA)

The Deployment Dashboard installs to a phone or desktop home screen with its own icon and standalone window ([ADR 0213](../docs/adr/0213-factory-dashboard-installs-as-a-pwa.md)). The header's **Install app** button starts the browser's install prompt where one is offered, and shows the Share sheet steps on iPhone and iPad Safari or **File → Add to Dock** on macOS Safari. Installation requires HTTPS or localhost; the Vercel-hosted Deployment Dashboard is the only production deployment (the Factory Host web fallback is retired).

The manifest, service worker, offline page, and icons carry no deployment data and are the only paths exempt from Basic Auth. The service worker handles one case: a page navigation that cannot reach the network shows **Connection unavailable** with a **Retry** link, and it caches only `/offline.html`. It never caches deployment status, logs, commits, pages, `/api/` responses, or assets, and registers no push, background sync, or periodic sync handlers, so it cannot show stale deployment state or refresh in the background. Installed-window CSS keeps the header and content inside the iOS safe areas.

## WebMCP tools (experimental)

When the browser exposes `document.modelContext` (or the legacy `navigator.modelContext`), the console registers three read-only WebMCP tools (the `target` enum includes `staging`):

- **`get_deployment_status`** — domains, deployer and Factory Backend versions, live commits and reachability, each target's latest deployment summary, `deployable`/`blocked_reasons`, backend errors, and `poll_after_ms` (2500 while a job is active).
- **`get_deployment`** — one target's latest or specified deployment, with status, current step, commit, error, recovery flag, and optional bounded logs (`include_logs`, `log_tail` capped at 200).
- **`get_commit_comparison`** — the saved per-target live-vs-main comparisons and lookup freshness. It never contacts GitHub.

The tools are read-only: they cannot deploy, retry, or refresh commits. They use the page's existing Basic Auth session, return the same facts the console renders, and share `getDeploymentBlockers` with the deploy buttons so an agent's blocked reason matches the disabled state. Tool results mark logs, backend errors, commit messages, and recovery commands as untrusted content; the recovery command is for operator review, not execution.

WebMCP is an early-preview draft, not a W3C standard. Chrome runs it as an origin trial from Chrome 149, and this dashboard deliberately ships no origin-trial token, so ordinary Chrome users see no change. For local verification, launch a headed Chrome for Testing 159 with `--enable-features=WebMCP` (the API was absent in the headless probe) and inspect `document.modelContext.getTools()`; with the flag, the list should contain the three tools above. The T3 desktop browser cannot be launched with that flag and only exercises the no-API fallback.

## Local Development

Install workspace dependencies from the repository root:

```bash
pnpm install
```

Configure `SANDBOX_CONTROL_PLANE_URL`, `DEPLOYMENT_BACKEND_URL`, `APPS_BASE_DOMAIN`, `WEB_UI_USERNAME`, and `WEB_UI_PASSWORD` in `dashboard-deployer/.env` (see [dashboard-deployer/.env.example](.env.example)) or the root `.env`:

Use `DEPLOYMENT_BACKEND_URL=http://deployment-backend-api:8000` in production containers. For local development, create an SSH tunnel to Factory Host loopback port `18001` and use `http://127.0.0.1:18001`. When the console is served from Vercel, use `DEPLOYMENT_BACKEND_URL=https://api.<APPS_BASE_DOMAIN>` with `DEPLOYMENT_BACKEND_PATH_PREFIX=/deployment-api` and `FACTORY_HOST_API_ORIGIN=https://api.<APPS_BASE_DOMAIN>` so release control stays available while the Factory Backend is replaced. Backend HTTP is private; its worker credentials and snapshot files are not available to this dashboard.

```bash
pnpm --dir dashboard-deployer dev
```

Installs use `dashboard-deployer/pnpm-lock.yaml` with `--frozen-lockfile`. After changing this package's dependencies, refresh that lockfile with `pnpm --dir dashboard-deployer install --lockfile-only`.

Run tests, typechecks, lint, and production build:

```bash
pnpm --dir dashboard-deployer test
pnpm --dir dashboard-deployer typecheck
pnpm --dir dashboard-deployer lint
pnpm --dir dashboard-deployer build
```

## Production Deployment

The Deployment Dashboard is hosted on Vercel at `https://deploy.<APPS_BASE_DOMAIN>`. The Factory Host web fallback at `/opt/dashboard-deployer` and the `modal-sandbox infra deployer` command are retired; the command is refused with guidance. Release and verify the Vercel project through the **Deploy Core Deployment Stack** action in **Factory Settings → Deployment** of the Factory Dashboard, or manually with `modal-sandbox infra dashboards --deploy --commit <sha>` and `--refresh`.

Bootstrap Deployment Backend first and configure its origin. See [deployment operations](../docs/guides/deployment-backend.md) for configuration snapshots, independent service upgrades, and interrupted-job recovery. The `deployer-web` image is retired: it is neither built nor listed in the 7-image Official Release manifest (ADR 0200, ADR 0215, ADR 0221), and the Deployment Dashboard releases to Vercel from source. See [Vercel dashboard releases](../docs/guides/vercel-dashboards.md) for how the dashboards are released to Vercel and which Vercel limits and quotas apply (verified 2026-12-13).
