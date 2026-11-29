# Deployment Backend

**Factory Backend** manages sandboxes, background workers (Launch Request, Quota Refresher, Codex Profile login), and SQLite state in `/opt/sandbox-dashboard` on the **Factory Host**. **Deployment Backend** remains on Modal (`sandboxes/sandbox/deployment_function.py`) to run combined Factory Backend/Dashboard deployments, single-unit Resources Dashboard deployments, and independent Factory Docs deployments. **Deployment Dashboard** is the browser interface to Deployment Backend. See [ADR 0105](../adr/0105-combined-factory-backend-and-dashboard-deployment.md), [ADR 0107](../adr/0107-resources-dashboard-deployment-and-naming.md), and [ADR 0111](../adr/0111-factory-host-backend-and-sqlite-state.md).

Deployment Backend is the Modal App `sandbox-deployment-backend`, defined in `sandboxes/sandbox/deployment_function.py`. Its single writer owns `factory-deployment-state-v1` (via `JsonVolumeStore`), whereas Factory Backend owns `/opt/sandbox-dashboard/.data/factory.db` on the Factory Host.

## Bootstrap

Use a clean, committed revision pushed to the configured GitHub repository containing `.github/workflows/images.yml`, maintenance routes, and SQLite state support. Install the [factory requirements](../getting-started/prerequisites.md).

1. Configure complete factory root `.env`, including shared `WEB_UI_USERNAME` / `WEB_UI_PASSWORD`, `GH_TOKEN` (with Actions write access if triggering on-demand image builds, plus `GH_ORG_NAME`), optional `GHCR_TOKEN` (if GHCR packages are private), VPS SSH settings, `APPS_BASE_DOMAIN`, and Cloudflare settings. `RESOURCE_PLANE_SSH_KEY` must point to the actual private key file during bootstrap; its contents are captured into `RESOURCE_PLANE_SSH_PRIVATE_KEY`.
2. Configure explicit deployment credentials with `MODAL_TOKEN_ID` / `MODAL_TOKEN_SECRET` and `MODAL_ENVIRONMENT` (default `main`), or select an active profile in `MODAL_TOKENS` using `MODAL_PROFILE` or its `active` field. A single configured profile can be selected automatically. Ambiguous multiple profiles fail validation.
3. Publish Deployment Backend on Modal:

   ```bash
   modal deploy sandboxes/sandbox/deployment_function.py
   ```

4. Set `DEPLOYMENT_BACKEND_URL` in root `.env` to its printed `fastapi_app` origin, and point `SANDBOX_CONTROL_PLANE_URL` at `https://<APPS_BASE_DOMAIN>` for remote callers (inside `/opt/sandbox-dashboard`, Compose uses `http://factory-backend:8000`). Deployment Dashboard needs `DEPLOYMENT_BACKEND_URL`, `SANDBOX_CONTROL_PLANE_URL`, `APPS_BASE_DOMAIN`, and the shared Basic credentials, but never VPS SSH or Modal deployment credentials.
5. Publish `:sha-<commit>` images for the target commit via the manual `.github/workflows/images.yml` GitHub Actions workflow (`workflow_dispatch`, or pass `--local-build` on CLI commands for dirty local edits).
6. If migrating from a legacy Modal `sandbox-control-plane` installation, stop accepting traffic on Modal and confirm old containers are finished, export/import `factory-state-v1` into `/opt/sandbox-dashboard/.data/factory.db` using `modal-sandbox state migrate`, and stop the legacy Modal App:

   ```bash
   modal app stop sandbox-control-plane
   modal-sandbox state migrate --volume factory-state-v1 --db-path /tmp/factory.db
   ```

7. Deploy the VPS stacks:

   ```bash
   modal-sandbox infra dashboard
   modal-sandbox infra deployer
   ```

Initial CLI publication populates `/opt/sandbox-dashboard/.env` and `/opt/dashboard-deployer/.env`. Subsequent **Deploy Factory Dashboard** clicks from **Deployment Dashboard** pin remote `main`, ensure/build GHCR images via `.github/workflows/images.yml` before entering maintenance, drain and replace the `/opt/sandbox-dashboard` containers over SSH while preserving `.env` and `.data/factory.db`, verify `factory-backend` before swapping `web` + `quota-cron`, and check live `/api/health`.

## Configuration snapshots

Deployment Backend captures the root factory configuration when published on Modal (`modal deploy sandboxes/sandbox/deployment_function.py`), including arbitrary keys and resolved VPS SSH key material. Refresh settings and credentials through an explicit Deployment Backend CLI upgrade.

Combined deployment records store Modal Secret references, target commit SHAs, and previous GHCR image tags (`factory-backend`, `web`, `quota-cron`) for restoration. Public job records never expose secrets.

## Maintenance and outcomes

Before opening maintenance, `ensure_stack_images` verifies `:sha-<commit>` GHCR manifests exist (and dispatches/waits on `.github/workflows/images.yml` if missing). Only once images are ready does Deployment Backend close admission:

- It closes both its durable `DeploymentState` gate and Factory Backend's HTTPS gate via `POST /api/internal/maintenance/close` (backed by the SQLite `maintenance` table in `factory.db`).
- Factory Backend's `MaintenanceMiddleware` blocks state-mutating HTTP routes and background dispatches while allowing pure read-only `GET` routes, `/health`, `/api/version`, and `/api/internal/maintenance/*` so polling works during drain.
- Deployment Backend polls `GET /api/internal/maintenance/status` until all in-process active request/worker tickets finish (up to 15 minutes; timeout aborts without swapping containers and reopens gates). Existing Modal sandboxes keep running.
- After draining, Deployment Backend pulls the `:sha-<commit>` GHCR images on the Factory Host over SSH (`docker compose -f docker-compose.prod.yml pull`), stops and recreates `factory-backend` (`docker compose stop factory-backend && docker compose up -d factory-backend`), verifies `GET /api/version` reports the target full SHA, then updates `web` and `quota-cron` and verifies `https://<APPS_BASE_DOMAIN>/api/health` before opening admission (`POST /api/internal/maintenance/open`).

- **Backend replacement/verification failure:** restore the previous pinned image tag for `factory-backend` over SSH, verify it, and reopen admission. The job remains `failed` even after successful restoration.
- **Restoration failure:** leave maintenance closed and retain job/recovery details for CLI intervention.
- **Dashboard failure after backend verification:** retain the verified new `factory-backend`, report `partial`, and offer **Retry Dashboard** at the same pinned commit. Releases must keep the previous dashboard UI compatible with the new backend during this interval.
- **Interrupted deployment worker:** keep its durable claim and checkpoints in `factory-deployment-state-v1`; use CLI recovery after confirming the worker is idle.

**Resources Dashboard** deployments (`POST /api/resources/deploy`, `GET /api/resources/deploy`, `GET /api/resources/deploy/{deploy_id}`, worker `run_resources_deploy`) run without closing Factory Backend maintenance admission (blocking only during `deployment-backend-upgrade`), require `/opt/resource-plane/.env` to already exist from an earlier `modal-sandbox infra deploy` bootstrap, ensure `:sha-<commit>` `resources-web` GHCR image availability (`RESOURCES_WEB_IMAGE`), preserve `.env` and `.data/`, sync `WEB_UI_USERNAME` / `WEB_UI_PASSWORD` and `RESOURCES_WEB_IMAGE`, run `./deploy.sh`, converge `/opt/caddy/conf/apps/resource-plane.caddy` (`resources-web:3000`), and verify `https://resources.<APPS_BASE_DOMAIN>/api/health` (`resources_commit`, `postgres.status === "healthy"`, `seaweedfs.status === "healthy"`). Active **Factory Dashboard** and **Resources Dashboard** VPS updates reject each other with `409 Conflict`. Failed Resources Dashboard deploys surface `docker compose logs --tail=40 web` without `partial` retry or automatic rollback.

Factory Docs deployments use their own worker and records in Deployment Backend, and remain available while Factory Backend is under maintenance.

## CLI recovery and independent upgrades

To recover a combined deployment whose worker exited or restoration failed, use the job ID shown in Deployment Dashboard:

```bash
modal run sandboxes/sandbox/deployment_function.py::recover --deploy-id dash-example
```

Recovery refuses to run while the deployment worker has running or queued inputs. Depending on which checkpoint completed, it restores the previous `factory-backend` image tag and opens maintenance, or verifies the new backend and leaves the job in `partial` for **Retry Dashboard**.

For a Deployment Backend upgrade or configuration refresh on Modal:

```bash
modal run sandboxes/sandbox/deployment_function.py::prepare_upgrade
modal deploy sandboxes/sandbox/deployment_function.py
modal run sandboxes/sandbox/deployment_function.py::finish_upgrade
```

Update Deployment Dashboard separately with `modal-sandbox infra deployer`.
