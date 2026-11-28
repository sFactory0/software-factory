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

The dashboard action deploys Factory Backend first, verifies it, then deploys Factory Dashboard from one pinned remote `main` commit. Maintenance drains active backend operations for up to 15 minutes without terminating Development Sandboxes. A failed backend replacement attempts restoration; a later dashboard failure offers **Retry Dashboard** at the same commit. Deployment status remains available independently of Factory Backend.

- **`/api/deploy/[deployId]/retry`** (`POST`): Proxy to dashboard-only retry for a partial deployment.

## Local Development

Install workspace dependencies from the repository root:

```bash
pnpm install
```

Configure `SANDBOX_CONTROL_PLANE_URL`, `DEPLOYMENT_BACKEND_URL`, `APPS_BASE_DOMAIN`, `WEB_UI_USERNAME`, and `WEB_UI_PASSWORD` in `dashboard-deployer/.env` (see [dashboard-deployer/.env.example](.env.example)) or the root `.env`:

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
modal-sandbox infra deployer
```

Bootstrap Deployment Backend first and configure its origin. See [deployment operations](../docs/guides/deployment-backend.md) for configuration snapshots, independent service upgrades, and interrupted-job recovery.
