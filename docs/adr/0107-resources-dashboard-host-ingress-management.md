# Resources Dashboard Host Ingress Proxy Management

**Status**: Accepted (Amends [ADR 0085](0085-host-ingress-proxy-in-opt-caddy.md), [ADR 0088](0088-wildcard-host-ingress-and-hosted-app-deployment.md), and [ADR 0103](0103-factory-ui-consolidation-and-resources-dashboard-auth.md)).

Previously, inspecting or changing the **Host Ingress Proxy** (`/opt/caddy` on the **Factory Host**) required SSH access and host-side CLI commands (`modal-sandbox infra caddy`, `deploy-app`), while the **Resources Dashboard** (`resource-plane/apps/web`) only exposed PostgreSQL databases and SeaweedFS object storage despite running on the same host with `/var/run/docker.sock` mounted.

We decided to add **Host Ingress Proxy (Caddy)** visibility and hybrid editing directly inside the **Resources Dashboard** (`/ingress`) while enforcing strict host-security and CLI-coordination boundaries:

- **Basic-Auth UI only (excluded from MCP)**: All Host Ingress Proxy inspection, structured route CRUD, guarded raw `conf/` editing, and manual `caddy validate` / `caddy reload` controls live strictly behind operator `WEB_UI_USERNAME` / `WEB_UI_PASSWORD` HTTP Basic Authentication (`resource-plane/apps/web/middleware.ts`). Host Ingress Proxy operations are never exposed over the **Resource Plane Management API** (`/api/mcp` or `/mcp`), because its `ADMIN_TOKEN` is distributed to ephemeral **Development Sandboxes** and project `.env` files.
- **Full `/opt/caddy` mount and non-bootstrapping local fallback**: `resource-plane/docker-compose.prod.yml` mounts `${CADDY_DIR:-/opt/caddy}:/opt/caddy` into `db-host-web` (alongside `/var/run/docker.sock`) rather than only `conf/`, so the dashboard can read `docker-compose.override.yml`, check `.env` for `CLOUDFLARE_DNS_API_TOKEN` presence without ever exposing or editing secret values, inspect `.factory-apps/` **Hosted App** ownership metadata, and coordinate locks. In local development without `CADDY_DIR` / `/opt/caddy`, the dashboard shows an explicit "not detected" state and never auto-spawns Caddy.
- **Shared lock, inode preservation, and recovery safety**: Dashboard writes acquire `/opt/caddy/.factory-ingress.lock`, refuse mutations while `.factory-ingress-pending/ready` indicates an interrupted CLI deployment, update files under `conf/` in place to preserve bind-mounted `Caddyfile` inodes, validate via `docker exec caddy caddy validate`, roll back automatically on failure before `caddy reload`, and refresh `.factory-ingress-active`. Structured CRUD stays scoped to **Custom** routes (`conf/apps/*.caddy` and `conf/sites/*.caddy`), while **Factory Core** and **Hosted App** files require explicit warning/confirmation gates in the guarded raw editor.
- **No Compose lifecycle or GitHub credentials on the Factory Host**: `db-host-web` omits `docker compose` and `GH_TOKEN`; container start/stop/recreate remain CLI responsibilities, and saved UI edits display a reminder to run `modal-sandbox infra caddy backup` to sync changes to the **Central Config Store** (`config/caddy/`).

## Considered Options

- **Expose Host Ingress tools on `/api/mcp`**: Rejected because a compromised sandbox or leaked project `ADMIN_TOKEN` could hijack `*.<APPS_BASE_DOMAIN>` routing and TLS.
- **Mount `/opt/caddy/conf` alone or write without `.factory-ingress.lock`**: Rejected because `rename()` breaks Caddy's single-file `Caddyfile` bind mount inode, uncoordinated writes risk racing `deploy-app` or clobbering `.factory-ingress-pending`, and `conf/` alone lacks `.factory-apps/` ownership records, `docker-compose.override.yml`, and `.env` presence state.
- **Add `GH_TOKEN` to `/opt/resource-plane/.env` for automatic backup**: Rejected to keep long-lived GitHub write credentials off the **Resource Plane** runtime container.

## Consequences

- Operators can inspect Caddy runtime health, modules, attached Docker networks, logs, and routes—and safely add or edit reverse-proxy configurations—from the **Resources Dashboard** browser UI without SSH, while preserving zero-downtime `caddy reload` and automatic rollback.
- Changes made through the **Resources Dashboard** modify the live **Factory Host** state and must be explicitly backed up from a host with Central Config Store credentials (`modal-sandbox infra caddy backup`) when persistence in `config/caddy/` is desired.
