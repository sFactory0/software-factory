# ADR 0103: Factory UI Naming Consolidation, `resources.<APPS_BASE_DOMAIN>` Routing, and Shared `WEB_UI_*` Auth

**Status**: Accepted (Amends [ADR 0081](0081-monorepo-architecture-for-execution-and-resource-planes.md), [ADR 0088](0088-wildcard-host-ingress-and-hosted-app-deployment.md), [ADR 0096](0096-nextjs-sandbox-dashboard-and-bff.md), [ADR 0099](0099-standalone-dashboard-deployer-and-staging-removal.md), and [ADR 0100](0100-cloudflare-documentation-deployer-and-modal-docs-retirement.md); supersedes `resource-plane/docs/adr/0015-control-plane-basic-auth.md` credential variables). **Amended by**: [ADR 0107](0107-resources-dashboard-deployment-and-naming.md) (the Resources Dashboard deployment and the container renames) and [ADR 0200](0200-dashboards-use-an-authenticated-host-api-and-saved-provider-snapshots.md) (the dashboards are served from Vercel through the authenticated host API); the naming and the shared `WEB_UI_*` authentication are unchanged.

Standardize the factory's browser UI naming around **Factory Dashboard** (`https://<APPS_BASE_DOMAIN>`), **Resources Dashboard** (`https://resources.<APPS_BASE_DOMAIN>`), **Dashboard Deployer** (`https://deploy.<APPS_BASE_DOMAIN>`), and **Factory Docs** (`https://docs.<APPS_BASE_DOMAIN>`), host **Resources Dashboard** strictly under the wildcard **App Base Domain**, and unify browser HTTP Basic Authentication across all three authenticated UIs on `WEB_UI_USERNAME` and `WEB_UI_PASSWORD` with zero fallback to legacy credentials.

## Context

1. The previous names (**Sandbox Web Dashboard**, **Resource Plane Console**, and **Documentation Web App**) were wordy, inconsistent across `Dashboard` vs `Console` vs `Web App`, and failed to convey that `dashboard/` is the central UI of Software Factory. Meanwhile, stale `"DB Host Control Plane"` and template titles remained in `resource-plane/apps/web/`.
2. **Dashboard Deployer** (`deploy.<APPS_BASE_DOMAIN>`) and **Factory Docs** (`docs.<APPS_BASE_DOMAIN>`) already derived their public URLs from `APPS_BASE_DOMAIN`, whereas **Resource Plane Console** required remembering a separate `RESOURCE_PLANE_DOMAIN` and a separate auto-generated `CONTROL_PLANE_PASSWORD` in `/opt/resource-plane/.env`.
3. Operators using **Factory Dashboard** at the apex had no direct navigation links to **Resources Dashboard**, **Dashboard Deployer**, and **Factory Docs**.

## Decision

1. **Canonical UI Naming**:
   - **Sandbox Web Dashboard** → **Factory Dashboard** (`dashboard/`, hosted at the bare `APPS_BASE_DOMAIN`).
   - **Resource Plane Console** → **Resources Dashboard** (`resource-plane/apps/web/`, hosted at `resources.<APPS_BASE_DOMAIN>`).
   - **Documentation Web App** → **Factory Docs** (`docs/`, hosted on Cloudflare Pages at `docs.<APPS_BASE_DOMAIN>`).
   - **Dashboard Deployer** (`dashboard-deployer/`, hosted at `deploy.<APPS_BASE_DOMAIN>`) keeps its name.
   - Update both [the factory glossary](../reference/glossary.md) and [the Resource Plane glossary](https://github.com/YoungMahesh/software-factory/blob/main/resource-plane/GLOSSARY.md), current documentation, and user-facing UI titles, buttons, and HTTP Basic Auth realms while preserving filesystem/CLI identifiers (`dashboard/`, `modal-sandbox infra dashboard`, `/opt/sandbox-dashboard`) and historical ADRs.

2. **`resources.<APPS_BASE_DOMAIN>` Hosting & Factory Dashboard Links**:
   - Reserve `"resources"` in `RESERVED_APP_SUBDOMAINS` (`{"deploy", "docs", "resources"}`) so `deploy-app` cannot claim it for a **Hosted App**.
   - Have `modal-sandbox infra caddy --wildcard` automatically wire `resources.<APPS_BASE_DOMAIN>` → `db-host-web:3000` inside `/opt/caddy/conf/apps/resource-plane.caddy` whenever `--domain` is omitted.
   - Render links to **Resources Dashboard** (`https://resources.<APPS_BASE_DOMAIN>`), **Dashboard Deployer** (`https://deploy.<APPS_BASE_DOMAIN>`), and **Factory Docs** (`https://docs.<APPS_BASE_DOMAIN>`) directly in the authenticated **Factory Dashboard** header (`dashboard/apps/web/app/layout.tsx` → `DashboardShell`), derived strictly from `APPS_BASE_DOMAIN` with no `RESOURCE_PLANE_DOMAIN` override for UI hosting or dashboard links.
   - Retain `RESOURCE_PLANE_DOMAIN` solely for backend/CLI/sandbox API clients (`create-db`, `create-s3`, `deploy-app`, `startup.sh`, and local `http://127.0.0.1:3000` development), defaulting it to `resources.<APPS_BASE_DOMAIN>` during `modal-sandbox infra deploy` and client resolution when `APPS_BASE_DOMAIN` is configured.

3. **Shared `WEB_UI_USERNAME` / `WEB_UI_PASSWORD` Authentication (No Fallback)**:
   - Update `resource-plane/apps/web/middleware.ts`, `resource-plane/docker-compose.prod.yml`, and `resource-plane/deploy.sh` to authenticate browser requests **exclusively** against `WEB_UI_USERNAME` and `WEB_UI_PASSWORD` (matching `dashboard/` and `dashboard-deployer/`), returning HTTP `500` in `NODE_ENV=production` if unset and removing all fallbacks to `CONTROL_PLANE_*`, `BASIC_AUTH_*`, or an implicit `"admin"` username.
   - Update `modal-sandbox infra deploy` (`sandboxes/sandbox/infra_deploy.py`) to require `WEB_UI_USERNAME` and `WEB_UI_PASSWORD` from the factory environment and sync them directly into `/opt/resource-plane/.env` over SSH stdin on every deploy.
   - Keep `ADMIN_TOKEN` (Bearer auth on `/api/mcp` and `/mcp`) and public `/api/health` / `/api/ca.crt` unchanged.

## Consequences

- Operators manage one set of browser UI credentials (`WEB_UI_USERNAME` / `WEB_UI_PASSWORD`) and one base DNS domain (`APPS_BASE_DOMAIN`) for **Factory Dashboard**, **Resources Dashboard**, **Dashboard Deployer**, and **Factory Docs** (browsers still prompt once per origin for HTTP Basic Auth across subdomains).
- Existing `/opt/resource-plane/.env` files using legacy `CONTROL_PLANE_*` credentials are migrated seamlessly to `WEB_UI_USERNAME` / `WEB_UI_PASSWORD` on the next `modal-sandbox infra deploy`; standalone `resource-plane` deployments must set `WEB_UI_USERNAME` and `WEB_UI_PASSWORD` explicitly.
