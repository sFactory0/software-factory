# Architecture Overview

Software Factory partitions cloud execution environments, the Factory Dashboard, persistent database and storage infrastructure, and the App Template (see [ADR 0081](../adr/0081-monorepo-architecture-for-execution-and-resource-planes.md), [ADR 0087](../adr/0087-app-template-and-scaffolder-integration.md), and [ADR 0096](../adr/0096-nextjs-sandbox-dashboard-and-bff.md)):

1. **Sandbox Engine (`sandboxes/`)**: Standard Sandboxes and VM Sandboxes running on [Modal](https://modal.com) with OpenSSH, Cloudflare ingress, integrated AI developer tooling, and the Python App Scaffolder (`create-app`), coordinated by the **Factory Backend** built with FastAPI (`sandboxes/sandbox/web.py` and `sandboxes/sandbox/server.py`) running on the Factory Host.
2. **Factory Dashboard (`dashboard/`)**: Modular Next.js 16 + React 19 browser interface and same-origin Basic-Auth BFF proxy (`dashboard/apps/web`) served from Vercel at `https://<APPS_BASE_DOMAIN>` and calling the authenticated host API at `https://api.<APPS_BASE_DOMAIN>`. The Factory Host keeps the Factory Backend and host API/CLI routes in `/opt/sandbox-dashboard`, with no host dashboard web fallback.
3. **Deployment Backend (`deployment-backend/`, `sandboxes/sandbox/deployment_host/`)**: Independent Factory Host deployment API and workers with durable SQLite jobs and protected configuration snapshots; see [deployment operations](../guides/deployment-backend.md).
4. **Deployment Dashboard (`dashboard-deployer/`)**: Separate browser interface hosted on Vercel at `https://deploy.<APPS_BASE_DOMAIN>` for Factory Dashboard, Resources Dashboard, and Factory Docs upgrades through Deployment Backend, with no host web fallback.
5. **Resource Plane (`resource-plane/`)**: Persistent application resource subsystem hosted on a dedicated Linux VPS or local Docker environment, providing isolated PostgreSQL 16 databases, SeaweedFS S3 object storage buckets, root TLS CA generation, the Resources Dashboard (`https://resources.<APPS_BASE_DOMAIN>`), and the Resources API over MCP (`POST /api/mcp`).
6. **App Template (`app-template/`)**: Canonical Next.js 16 + optional Expo React Native starter blueprint materialized by `create-app` (and staged into `/opt/app-template` inside Modal sandboxes).

---

## System Topology

```mermaid
flowchart TD
    subgraph VercelProjects["Vercel Dashboard Projects"]
        DashboardWeb["Factory Dashboard & BFF<br/>(dashboard/apps/web, apex domain)"]
        DeployerWeb["Deployment Dashboard & BFF<br/>(dashboard-deployer/, deploy. domain)"]
    end

    subgraph ControlSurfaces["Factory Host (APIs, workers and ingress)"]
        CLI["modal-sandbox CLI<br/>(sandboxes/sandbox/main.py)"]
        Dashboard["Factory Backend API & Workers<br/>(sandboxes/sandbox/server.py + SQLite)<br/>api. domain"]
        RPConsole["Resources Dashboard &<br/>Resources API<br/>(resource-plane/apps/web)"]
        Deployment["Deployment Backend<br/>(private HTTP + workers + separate SQLite)"]
    end

    subgraph SandboxEngine["Sandbox Engine (Modal Cloud Infrastructure)"]
        Launcher["Unified Launcher<br/>(sandboxes/sandbox/launcher.py)"]
        ImageBuilder["Image Factory<br/>(sandboxes/shared/image/)"]
        ProfileManager["Modal Profile Manager<br/>(sandboxes/sandbox/profiles.py)"]
        EnvStore["Host-Side Secrets Decryption<br/>(sandboxes/sandbox/env_store.py)"]

        subgraph SandboxRuntime["Modal Sandbox (Container or VM)"]
            direction TB
            Init["startup.sh Bootstrapper"]
            SSHd["OpenSSH Daemon (:2222)"]
            CF["Optional Cloudflared (:3000)<br/>Configured tunnel token required"]
            WorkspaceDir["/root/<workspace>"]
            AIStack["T3 Code providers<br/>Antigravity / OpenCode / Codex / Claude"]
        end
        Volumes["Modal working Volumes (leased Codex and Claude Sign-in copies)"]
        SnapshotStorage["Modal Image Registry (from_id)"]
    end

    subgraph ResourcePlane["Resource Plane (Linux VPS / Docker Host)"]
        RPDeploy["Turnkey VPS Deploy Pipeline<br/>(sandboxes/sandbox/infra_deploy.py)"]
        RPPostgres["PostgreSQL 16 Cluster<br/>(configured port, TLS)"]
        RPStorage["SeaweedFS S3 Engine<br/>(:8333 S3 API)"]
        RPCA["Root CA Authority<br/>(/api/ca.crt)"]
    end

    CLI --> Launcher
    CLI -- "SSH Automation (deploy)" --> RPDeploy
    RPDeploy --> RPConsole
    DashboardWeb -- "authenticated host API" --> Dashboard
    DeployerWeb -- "deployment API via host API" --> Deployment
    Deployment -- "SSH replacement and verification" --> Dashboard
    Deployment -- "SSH replacement and verification" --> RPConsole
    Dashboard --> Launcher
    Launcher --> ImageBuilder
    Launcher --> ProfileManager
    Launcher --> EnvStore
    Launcher --> SandboxRuntime
    SandboxRuntime -.-> Volumes
    SandboxRuntime -.-> SnapshotStorage

    SandboxRuntime -- "TLS Connection (configured port)" --> RPPostgres
    SandboxRuntime -- "S3 API (:8333)" --> RPStorage
    Launcher -- "JSON-RPC (POST /api/mcp)" --> RPConsole
```

---

## Architectural Subsystems

### 1. Sandbox Engine (`sandboxes/`)

Every new Development Sandbox includes T3 Code on port `3775`; its SSH alias is the instance name, and usage records persist on the **Factory Host** (`<state_root>/t3-usage/`), including for `--testing` launches, which sync usage like any other launch ([snapshots](snapshots.md#persistent-volumes)). The store keeps usage records only, not conversation history, so sandboxes across Modal profiles share combined history. Factory Settings → Backup & Transfer can keep daily age-encrypted usage snapshots in Google Drive and restore them through a validated preview ([ADR 0172](../adr/0172-off-host-t3-usage-backups-in-google-drive.md)). Restores preserve the saved image, so a snapshot made without T3 remains without it and the launch log reports that state. See [ADR 0152](../adr/0152-t3-code-is-part-of-every-development-sandbox.md), [ADR 0156](../adr/0156-the-t3-code-persistent-storage-volume-keeps-usage-records-not-conversations.md), and [ADR 0169](../adr/0169-t3-usage-records-stored-on-factory-host.md).

- **`sandboxes/sandbox/main.py`**: The primary CLI entrypoint (`modal-sandbox`). Parses runtime flags, resolves local configuration, triggers snapshots, and dispatches subcommands (including `modal-sandbox infra deploy`).
- **`sandboxes/sandbox/web.py` & `sandboxes/sandbox/server.py`**: **Factory Backend** FastAPI service run as a single-worker uvicorn container (`factory-backend:8000`) in `/opt/sandbox-dashboard`. Exposes the REST API (`POST /api/apps`, `GET /api/sandboxes`, `GET /api/github/repos`, `GET /api/sandboxes/costs`, `POST /api/sandboxes`, `POST /launch`, `/api/internal/maintenance/*`, etc.), runs Launch Request, Quota Refresher, and Codex/Claude Sign-in login and Antigravity Sign-in login handlers in-process, and persists state in a single host-local WAL SQLite database (`/opt/sandbox-dashboard/.data/factory.db` today; `/opt/factory-production/.data/factory.db` after the #765 Production cutover).
- **`sandboxes/sandbox/launcher.py`**: Unified sandbox runner orchestrating container and Linux VM creation via the Modal client SDK.
- **`sandboxes/shared/image/`**: Composable base and runtime image definitions. `manifest.yaml` declares the pinned versions, apt packages, install steps, staged tools and optional layers; a typed loader compiles it into Modal image calls (ADR 0162).
- **`sandboxes/sandbox/env_store.py`**: Retrieves and decrypts target repository environment records (`env/<repo>/` in `factory.db`) before injecting them into sandboxes via `modal.Secret`.
- **`sandboxes/shared/startup.sh`**: Runs as the entrypoint inside the sandbox container. Starts `sshd`, executes cloudflared ingress, configures AI developer harnesses, clones target repositories, and materializes local `.env` files.
- **Sign-ins**: Every LLM Sign-in (Codex, Claude, Antigravity, and OpenCode) is held in Factory Backend's host-local SQLite state (`factory.db`) and leased to consumers. A Modal sandbox receives a per-lease working Volume for an exclusive Sign-in, and launches receive a launch-time environment copy of a shared one ([ADR 0214](../adr/0214-sign-ins-are-held-on-the-factory-host-and-leased.md)).
- **Filesystem Snapshots & Volumes**: Copy-on-write image capture using `modal.Image.from_id()`, Factory Host `t3-usage/` storage for cross-profile T3 usage records, and the per-lease working Modal Volumes that hold Codex and Claude Sign-in copies while their leases are active.

### 2. Factory Dashboard (`dashboard/`) & Deployment Dashboard (`dashboard-deployer/`)

- **`dashboard/apps/web`**: Next.js 16 + React 19 UI providing Sandboxes (`/sandboxes`), Snapshots (`/snapshots`), Scratchpad (`/scratchpad` Issues and Raw), Providers (`/settings?section=providers&provider=codex|claude|antigravity|opencode`), Quotas (`/quotas`), and Factory Settings (`/settings`) views, plus header links to Resources Dashboard, Deployment Dashboard, and Factory Docs when `APPS_BASE_DOMAIN` is configured. Issue Drafts and publication receipts are persisted in Factory Backend's SQLite database; GitHub remains the published issue browser. It is hosted on Vercel at the apex; no Factory Host dashboard web fallback runs.
- **`deployment-backend/` and `sandboxes/sandbox/deployment_host/`**: Independent Factory Host Deployment Backend at `/opt/deployment-backend`, with private authenticated HTTP, separate job workers, a dedicated WAL SQLite database, and protected immutable configuration snapshots. Ensures GitHub Actions/GHCR images before maintenance, drains and replaces Factory Backend over SSH at one pinned commit, deploys Resources Dashboard without Factory Backend maintenance, and publishes Factory Docs independently. Its stacks release the Vercel dashboards through the verified Factory Backend's Vercel connection; the Core Factory Stack job releases the Factory Dashboard and the Core Deployment Stack releases the Deployment Dashboard without host web fallback deploy, update, health check, or rollback. Interrupted running jobs require explicit CLI recovery. Manual encrypted backup/restore includes deployment records and referenced snapshots. See [deployment operations](../guides/deployment-backend.md) and [ADR 0112](../adr/0112-factory-host-deployment-backend.md).
- **`dashboard-deployer/`**: Standalone Next.js 16 + React 19 deployment console hosted on Vercel at `https://deploy.<APPS_BASE_DOMAIN>`, with no host web fallback (`modal-sandbox infra deployer` is retired and refused), that independently triggers async GitHub `main` combined Factory Backend and Vercel Factory Dashboard deploys (`POST /api/dashboard/deploy`), single-unit **Resources Dashboard** deploys to `https://resources.<APPS_BASE_DOMAIN>` (`POST /api/resources/deploy`), **Factory Docs** to Vercel at `https://docs.<APPS_BASE_DOMAIN>` (`POST /api/docs/deploy`), and the **Preview Factory** at `https://staging.<APPS_BASE_DOMAIN>` (`POST /api/staging/deploy`, [ADR 0212](../adr/0212-staging-factory-deploys-from-the-deployment-dashboard.md)). The docs worker publishes a strict Zensical build as a Vercel prebuilt static upload through the shared host-side Vercel connection ([documentation deployment](../guides/deploying-documentation.md)); Cloudflare Pages remains temporarily for rollback.
- **Same-Origin BFF Proxy**: Next.js middleware enforces HTTP Basic Authentication (`WEB_UI_USERNAME` / `WEB_UI_PASSWORD`) and forwards `/api/[...path]` (with SSE streaming support in `dashboard/`) to `SANDBOX_CONTROL_PLANE_URL` (`http://factory-backend:8000` for the Preview Factory and Local Factory). On Vercel the BFF reaches the exact `FACTORY_HOST_API_ORIGIN` (`https://api.<APPS_BASE_DOMAIN>`) and rejects the dashboard's own origin and every other base-domain subdomain. Deployment Dashboard sends deployment/status requests to the deployment backend through that origin (`/deployment-api/*`) independently of Factory Backend availability.
- **VPS Stack**: **Factory Backend** (`factory-backend:8000`) and its workers are deployed to `/opt/sandbox-dashboard` via `modal-sandbox infra dashboard` (pulling GHCR images by default or `--local-build` on the VPS). That stack serves the authenticated `https://api.<APPS_BASE_DOMAIN>` host API origin and routes apex CLI/internal backend paths (`/launch`, `/snapshot`, `/health`, `/api/version`, `/api/sign-ins/sandbox/*`, `/api/t3-usage/*`, `/api/device-access/*`, `/api/internal/maintenance/*`) directly to `factory-backend:8000` via Caddy, with no host web upstream or apex fallback; `--staging` still runs the Preview Factory on the host and `/opt/sandbox-dashboard/.data` is preserved; under #765, Production data moves to `/opt/factory-production/.data` and Preview data to `/opt/factory-preview/.data`.
- **Vercel Dashboards**: The apex Factory Dashboard and `deploy.` Deployment Dashboard are Vercel projects. Under #765 the Factory Dashboard stays one project, `factory-dashboard`, with its Production environment at the apex and a Preview environment aliased to `sf-factory-preview.vercel.app`. `modal-sandbox infra dashboards --deploy --commit <sha>` exports tracked files only and releases both through the Vercel CLI; `--record` saves a manual CLI release, and `--refresh` verifies both production domains. Vercel builds require `NEXT_PUBLIC_FACTORY_HOST_API_ORIGIN`, and bulk transfers bypass Vercel for the direct host API. See [ADR 0200](../adr/0200-dashboards-use-an-authenticated-host-api-and-saved-provider-snapshots.md) and [ADR 0203](../adr/0203-vercel-dashboards-deploy-through-the-vercel-cli.md).

### 3. Resource Plane (`resource-plane/`)

- **Resource Plane Projects**: Named groups of databases and object storage, managed through the Resources Dashboard (`https://resources.<APPS_BASE_DOMAIN>`) and Resources API.
- **Dedicated Persistence Architecture**: Outlined in detail in the [Resource Plane Architecture](resource-plane.md).
- **Turnkey Infrastructure Deployment**: Automated remote VPS provisioning via `modal-sandbox infra deploy` (see [Resource Plane VPS Deployment Guide](../guides/resource-plane-deployment.md)).
- **Dual Runtimes**: Production deployment to Linux VPS over SSH, or a local Next.js development server whose Auto-Bootstrapper manages Docker services. Default Compose alone provides only PostgreSQL and SeaweedFS.

### 4. App Template and Hosted Apps

`app-template/` is excluded from the factory pnpm workspace and copied into independent application workspaces by `create-app` as ordinary project-owned files. Cloud wiring can create and push a GitHub repository and optionally deploy it; `create-app` never launches a sandbox. Host-side `deploy-app` pulls the pushed GitHub source to `/root/<repo-name>` on the VPS, builds or pulls its image, and routes it through wildcard Caddy ingress at `/opt/caddy`.

Hosted App ownership and lifetime are independent of Factory App tracking and sandbox lifetime. See [application creation and deployment](../guides/applications.md). The Caddy and app deployment configuration is separate from sandbox Cloudflare tunnels. Filesystem snapshots and persistent volumes may retain credentials; see [secrets](secrets.md) before sharing them.
