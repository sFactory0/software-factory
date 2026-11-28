# Resource Plane Architecture

The Resource Plane provides persistent PostgreSQL databases and S3 buckets for applications developed in Modal sandboxes or on workstations. The Next.js 16 / React 19 application provides the Resources Dashboard and Resource Plane Management API over MCP, alongside PostgreSQL 16 and SeaweedFS containers. Resource Plane Projects group application databases and object storage independently of T3 Projects and Builder Workspaces.

## Topology

```mermaid
flowchart LR
    Browser["Browser"] -->|"HTTPS + Basic auth"| Caddy["/opt/caddy"]
    Agent["Factory CLI or MCP client"] -->|"HTTPS + bearer token"| Caddy
    Caddy --> Console["Resources Dashboard &<br/>Resource Plane Management API<br/>db-host-web:3000"]
    Console --> SystemDB["PostgreSQL<br/>neon_control_plane metadata"]
    Console --> S3["SeaweedFS S3:8333"]
    App["Application"] -->|"TLS + database role"| Postgres["PostgreSQL published port"]
    App -->|"HTTPS + bucket credentials"| Caddy
    Caddy --> S3
```

Production runs `web`, `postgres`, and `seaweedfs` from `docker-compose.prod.yml` on the external `dbhost-network`. Caddy is a sibling stack at `/opt/caddy` (exposing Resources Dashboard at `https://resources.<APPS_BASE_DOMAIN>`); the Resource Plane defaults to `/opt/resource-plane`. Local development runs the Next.js process on the host and lets its bootstrapper manage service containers through the Docker socket.

The default `docker-compose.yml` contains only PostgreSQL and SeaweedFS. It does not launch the Resources Dashboard or perform the full production preflight. Follow [deployment](../guides/resource-plane-deployment.md) for complete local or production setup.

## Authentication and API

The Resources Dashboard enforces HTTP Basic Authentication strictly against `WEB_UI_USERNAME` and `WEB_UI_PASSWORD` (shared with Factory Dashboard and Dashboard Deployer, with no legacy credential fallback and fail-closed `500` in production if unset). `modal-sandbox infra deploy` synchronizes `WEB_UI_USERNAME` and `WEB_UI_PASSWORD` from the factory `.env` into `/opt/resource-plane/.env`; local development must configure them in `resource-plane/apps/web/.env.local` to require Basic authentication. See [ADR 0103](../adr/0103-factory-ui-consolidation-and-resources-dashboard-auth.md).

The Resource Plane Management API endpoints `POST /api/mcp` and the compatibility `POST /mcp` route use the server's `ADMIN_TOKEN` (fallback `NEON_ADMIN_TOKEN`). Factory clients supply that value through `RESOURCE_PLANE_ADMIN_TOKEN` or the legacy `DB_HOST_ADMIN_TOKEN`.

The server in `apps/web/mcp/server.ts` registers these eight tools:

| Tool | Purpose |
| :--- | :--- |
| `list_projects` | List Resource Plane Projects |
| `create_project` | Create a Resource Plane Project |
| `create_database` | Create a database with a dedicated role |
| `list_databases` | List a Resource Plane Project's databases |
| `get_database_credentials` | Retrieve a database connection and credentials |
| `create_object_storage` | Create an S3 bucket with dedicated credentials |
| `list_object_storages` | List a Resource Plane Project's buckets |
| `get_storage_credentials` | Retrieve bucket access and endpoint details |

The HTTP route handles JSON-RPC POST requests; it does not expose a GET SSE stream. A separate stdio entrypoint is available through `pnpm --filter @repo/web mcp`. Public `GET /api/ca.crt` serves the PostgreSQL root CA; `GET /api/health` reports PostgreSQL and SeaweedFS status without Basic authentication.

## Host Ingress Proxy management

On the **Factory Host**, `docker-compose.prod.yml` mounts `/opt/caddy` (`CADDY_DIR`, default `/opt/caddy`) into `db-host-web` alongside `/var/run/docker.sock` so operators can inspect and manage Caddy under `/ingress` (**Host Ingress Proxy (Caddy)**):

- **Browser UI only**: All Host Ingress Proxy routes, diagnostics, and `/api/ingress/summary` are gated strictly by `WEB_UI_USERNAME` / `WEB_UI_PASSWORD` HTTP Basic authentication and are excluded from `/api/mcp` and unauthenticated `/api/health`.
- **Read/write boundary**: Declarative files under `/opt/caddy/conf/` are editable through structured custom-route forms (`conf/apps/*.caddy` and `conf/sites/*.caddy`) or the guarded raw editor. `docker-compose.override.yml`, `caddy` container status/modules/networks/logs, and `CLOUDFLARE_DNS_API_TOKEN` configured/missing status in `.env` are strictly read-only (secret values are never exposed or edited).
- **Locking and rollback**: Dashboard writes serialize on `/opt/caddy/.factory-ingress.lock`, pause when `.factory-ingress-pending/ready` indicates interrupted CLI recovery, preserve bind-mounted `Caddyfile` inodes, validate with `caddy validate`, roll back automatically on failure before `caddy reload`, and remind operators to run `modal-sandbox infra caddy backup` to sync edits to `config/caddy/`.
- **Local development**: When `CADDY_DIR` is absent locally, `/ingress` reports `"Host Ingress Proxy not detected"` without auto-spawning a local Caddy container.

## Database and storage isolation

The System Database is `neon_control_plane`. Databases in Resource Plane Projects have individual Resource Roles and passwords, with names generated from the database name and a random suffix. Public PostgreSQL access uses TLS and client connection strings with `sslmode=verify-full` and a root CA certificate. Configure `PUBLIC_POSTGRES_HOST` to match the hostname or IP used by clients.

SeaweedFS provides per-bucket IAM access and secret keys. Port 8333 serves the S3 HTTP API; public HTTPS requires a configured proxy hostname. Its internal filer port 8888 is not published by the Compose stacks.

## Ports and storage

Fresh production setup writes `POSTGRES_PORT=5432`, `WEB_PORT=3000`, and `S3_PORT=8333` to its `.env`. Existing installations can use other values, including PostgreSQL port 54320. Read the actual Compose binding and generated connection details rather than assuming one external PostgreSQL port. The bare production Compose file's public-port metadata fallback differs from its binding fallback; running `deploy.sh` produces explicit settings for both.

Production data lives under `/opt/resource-plane/.data/`, including `postgres/`, `seaweedfs/`, and `certs/`. Host development defaults to `.data/` relative to the web process working directory (`resource-plane/apps/web/`). Caddy certificates and configuration have their own volumes and backup lifecycle.

## Deployment boundary

Host deployment commands use `RESOURCE_PLANE_SSH_KEY` over SSH. Runtime clients use the Resource Plane Management API Admin Token, database Resource Roles, and bucket-scoped Storage Credentials. Keep deployment keys on the deployment host; avoid mapping them into application repositories through `config/env/`. See [secrets](secrets.md) for actual injection and filesystem behavior.
