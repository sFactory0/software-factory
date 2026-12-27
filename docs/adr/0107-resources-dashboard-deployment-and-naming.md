# Resources Dashboard Deployment, Container Renames, and Naming Consolidation

**Status**: Accepted. Confirmed after the design interview. Amends [ADR 0099](0099-standalone-dashboard-deployer-and-staging-removal.md), [ADR 0100](0100-cloudflare-documentation-deployer-and-modal-docs-retirement.md), [ADR 0103](0103-factory-ui-consolidation-and-resources-dashboard-auth.md), and [ADR 0105](0105-combined-factory-backend-and-dashboard-deployment.md). **Amended by** [ADR 0247](0247-remove-the-core-deployment-stack.md) (Core Deployment Stack removal).

Add a single-unit **Resources Dashboard** deployment trigger to **Deployment Dashboard** (`dashboard-deployer/`) backed by **Deployment Backend** (`sandboxes/sandbox/deployment_function.py`), consolidate UI/API naming on **Deployment Dashboard** and **Resources API**, and rename Resource Plane containers from legacy `db-host-*` / `neon-*` names to `resources-*`.

## Context

`resource-plane/apps/web` serves both **Resources Dashboard** and its MCP/HTTP endpoints in a single Next.js 16 application alongside PostgreSQL 16 and SeaweedFS inside `/opt/resource-plane`. Unlike **Factory Dashboard**, there is no separate Modal backend service, yet operators previously had to deploy **Resources Dashboard** via `modal-sandbox infra deploy` over SSH rather than from the browser deployment console. Meanwhile, **Dashboard Deployer** had outgrown its name after gaining **Factory Docs** and **Resources Dashboard** targets, **Resource Plane Management API** remained verbose and misaligned with **Resources Dashboard**, and legacy `db-host-web`, `neon-postgres`, and `neon-seaweedfs` container names remained in Compose and Caddy configs.

## Decisions

1. **Single-Unit Resources Dashboard Deployment (`resources-deploys/`)**:
   - Add `/api/resources/deploy` (`POST`, `GET`) and `/api/resources/deploy/{deploy_id}` (`GET`) on **Deployment Backend** (proxied by **Deployment Dashboard**), backed by `run_resources_deploy` (`max_containers=1`) and `resources-deploys/` state records.
   - Render **Resources Dashboard** as a stacked card between **Factory Dashboard** and **Factory Docs** in **Deployment Dashboard** with confirmation modal, live commit display, status polling, and deployment logs.
   - Pin one 40-char commit from remote `main`, require `/opt/resource-plane/.env` to already exist (prior CLI bootstrap via `modal-sandbox infra deploy` is required because initial setup generates `ADMIN_TOKEN` and syncs `RESOURCE_PLANE_ADMIN_TOKEN`), preserve `.env` and `.data/`, sync `WEB_UI_USERNAME` / `WEB_UI_PASSWORD`, run `./deploy.sh` (`docker compose -f docker-compose.prod.yml up -d --build`), and idempotently converge `/opt/caddy/conf/apps/resource-plane.caddy` (`https://resources.<APPS_BASE_DOMAIN>` → `resources-web:3000`).
   - Run **Resources Dashboard** deployments without closing **Factory Backend** maintenance admission (blocking only during `deployment-backend-upgrade`).
   - Reject overlapping **Factory Dashboard** and **Resources Dashboard** deployments with `409 Conflict` so two Next.js Docker builds never contend on the same minimum 2-CPU / 4-GB VPS (while **Factory Docs** runs independently). Apply the `20`-minute `STALE_DEPLOY_MINUTES` timeout to `resources-deploys/` so a crashed worker cannot permanently wedge deployments, and fail fast with container logs surfaced rather than `partial` retry or automatic rollback after migrations.

2. **Live Commit and Service Health Verification**:
   - Embed `NEXT_PUBLIC_RESOURCES_COMMIT` on `resource-plane` builds (supplied by **Deployment Backend** and `modal-sandbox infra deploy`) and expose `resources_commit` on unauthenticated `/api/health`.
   - Require `https://resources.<APPS_BASE_DOMAIN>/api/health` to report `resources_commit === commit`, `postgres.status === "healthy"`, and `seaweedfs.status === "healthy"` before marking the deployment `ready`.

3. **Naming Consolidation (`Deployment Dashboard` and `Resources API`)**:
   - Rename **Dashboard Deployer** → **Deployment Dashboard** and **Resource Plane Management API** → **Resources API** across `GLOSSARY.md`, `resource-plane/GLOSSARY.md`, current documentation, and visible UI labels/links.
   - Choose **Resources API** over **Resources Backend** so readers do not assume a separate deployable backend service exists alongside **Factory Backend** and **Deployment Backend**.
   - Preserve directory, CLI, hostname, environment variable, and HTTP route identifiers (`dashboard-deployer/`, `modal-sandbox infra deployer`, `/opt/dashboard-deployer`, `deploy.<APPS_BASE_DOMAIN>`, `ADMIN_TOKEN`, `RESOURCE_PLANE_ADMIN_TOKEN`, `/api/mcp`) and historical ADRs.

4. **Container Renames (`resources-web`, `resources-postgres`, `resources-seaweedfs`)**:
   - Rename `db-host-web` → `resources-web`, `neon-postgres` → `resources-postgres`, and `neon-seaweedfs` → `resources-seaweedfs` across `resource-plane/`, Caddy upstreams (`DEFAULT_WEB_UPSTREAM`, `DEFAULT_S3_UPSTREAM`), `bootstrap.ts`, and current docs while keeping the internal System Database name `neon_control_plane`.
   - Clean up legacy `db-host-web`, `neon-postgres`, and `neon-seaweedfs` containers during deploy/bootstrap, retain `DNS:neon-postgres` alongside `DNS:resources-postgres` in TLS SANs, and retain `dbhost-network` Compose aliases (`db-host-web`, `neon-seaweedfs`) so existing Caddy routes or restored `config/caddy/` backups continue resolving during transition. Changing `container_name` causes a one-time Postgres/SeaweedFS container recreation on the first deploy with `.data/` preserved.
