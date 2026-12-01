# Deployment Dashboard

Standalone Next.js 16 + React 19 deployment console for independently triggering and monitoring GitHub `main` deployments of:

- **Factory Backend and Factory Dashboard** (`dashboard/`) to the **App Base Domain** (`https://<APPS_BASE_DOMAIN>`)
- **Resources Dashboard and Resources API** (`resource-plane/`) to `https://resources.<APPS_BASE_DOMAIN>`
- **Factory Docs** (`docs/` built with Zensical) to Cloudflare Pages at `https://docs.<APPS_BASE_DOMAIN>`

## Routes & BFF

- **`/`**: Single-page deployment console with stacked **Factory Dashboard**, **Resources Dashboard**, and **Factory Docs** stack cards, live commit probes, **Factory Backend** commit badge, confirmation-guarded deploy buttons, `2.5s` status polling, and deployment log viewers.
- **`/api/health`**: Unauthenticated container health endpoint (`status`, `apps_base_domain`, `deployer_commit`).
- **`/api/status`**: Authenticated status endpoint aggregating Factory Backend `/api/version`, Deployment Backend `/api/dashboard/deploy`, `/api/resources/deploy`, and `/api/docs/deploy`, live `https://<APPS_BASE_DOMAIN>/api/health`, live `https://resources.<APPS_BASE_DOMAIN>/api/health`, and live `https://docs.<APPS_BASE_DOMAIN>/deploy-info.json`.
- **`/api/deploy`** (`POST`) and **`/api/deploy/[deployId]`** (`GET`): Authenticated BFF proxies to `POST /api/dashboard/deploy` and `GET /api/dashboard/deploy/{deploy_id}` on `DEPLOYMENT_BACKEND_URL`.
- **`/api/resources/deploy`** (`POST`) and **`/api/resources/deploy/[deployId]`** (`GET`): Authenticated BFF proxies to `POST /api/resources/deploy` and `GET /api/resources/deploy/{deploy_id}` on `DEPLOYMENT_BACKEND_URL`.
- **`/api/docs/deploy`** (`POST`) and **`/api/docs/deploy/[deployId]`** (`GET`): Authenticated BFF proxies to `POST /api/docs/deploy` and `GET /api/docs/deploy/{deploy_id}` on `DEPLOYMENT_BACKEND_URL`.

The dashboard action ensures/builds prebuilt `:sha-<commit>` GHCR images via `.github/workflows/images.yml` before entering maintenance, closes Factory Backend's HTTPS maintenance gate on `https://<APPS_BASE_DOMAIN>`, drains active in-process operations for up to 15 minutes without terminating Development Sandboxes, swaps `/opt/sandbox-dashboard` containers over SSH (`factory-backend` verified before `web` + `quota-cron`), and reopens admission. A failed backend replacement attempts restoration of the previous image tag; a later dashboard failure offers **Retry Dashboard** at the same commit. Deployment status lives in Deployment Backend's separate Factory Host SQLite database and remains available during Factory Backend replacement. Interrupted jobs show **Recovery required**, display the CLI command, and block conflicting deployment buttons.

- **`/api/deploy/[deployId]/retry`** (`POST`): Proxy to dashboard-only retry for a partial deployment.
- **`/api/commits`** (`GET`): Authenticated proxy to the saved **Commit Comparison** on `GET /api/commits`. It never contacts GitHub.
- **`/api/commits/refresh`** (`POST`): Reads the running Factory Dashboard's commit from `https://<APPS_BASE_DOMAIN>/api/health` and forwards it to `POST /api/commits/refresh`. This is the only route that causes a GitHub request.

## Commit Comparison

The **Factory Dashboard** card shows the **Live Dashboard Commit** (what the running dashboard reports) beside the **Latest Main Commit** (`main` of `${GH_ORG_NAME}/software-factory`). Each side has its 7-character hash linked to GitHub, the first line of its commit message, and its commit time in IST (Asia/Kolkata), whatever the browser's timezone. A badge reads "Up to date", "N commits behind main", "Diverged: N behind, M ahead", or "Ahead of main by M commits"; a deployment from a tree with local edits (`abc1234*`) is marked "local modifications".

Loading or reloading the page never contacts GitHub. Only the card's **Refresh from GitHub** button does, then Deployment Backend saves the result with the time of the last successful lookup. A failed lookup keeps the saved result and shows when the latest attempt failed and why (a rate-limit failure includes GitHub's reset time). If the live dashboard commit changes after a deployment, its card shows "Not checked for this commit" until the next refresh. Against a Deployment Backend that predates this feature, the card shows "Deployment Backend needs upgrading"; upgrade Deployment Backend first, then this dashboard.

## Local Development

Install workspace dependencies from the repository root:

```bash
pnpm install
```

Configure `SANDBOX_CONTROL_PLANE_URL`, `DEPLOYMENT_BACKEND_URL`, `APPS_BASE_DOMAIN`, `WEB_UI_USERNAME`, and `WEB_UI_PASSWORD` in `dashboard-deployer/.env` (see [dashboard-deployer/.env.example](.env.example)) or the root `.env`:

Use `DEPLOYMENT_BACKEND_URL=http://deployment-backend-api:8000` in production containers. For local development, create an SSH tunnel to Factory Host loopback port `18001` and use `http://127.0.0.1:18001`. Backend HTTP is private; its worker credentials and snapshot files are not available to this dashboard.

```bash
pnpm --dir dashboard-deployer dev
```

Run tests, typechecks, lint, and production build:

```bash
pnpm --dir dashboard-deployer test
pnpm --dir dashboard-deployer typecheck
pnpm --dir dashboard-deployer lint
pnpm --dir dashboard-deployer build
```

## Production Deployment

Deploy to `/opt/dashboard-deployer` on the VPS (`https://deploy.<APPS_BASE_DOMAIN>`):

```bash
# Pull prebuilt GHCR image and deploy to /opt/dashboard-deployer
modal-sandbox infra deployer

# Build uncommitted local changes directly on the VPS
modal-sandbox infra deployer --local-build
```

Bootstrap Deployment Backend first and configure its origin. See [deployment operations](../docs/guides/deployment-backend.md) for configuration snapshots, independent service upgrades, and interrupted-job recovery.
