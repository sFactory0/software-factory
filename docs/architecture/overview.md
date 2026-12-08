# Architecture Overview

Software Factory partitions cloud execution environments, the Factory Dashboard, persistent database and storage infrastructure, and the App Template (see [ADR 0081](../adr/0081-monorepo-architecture-for-execution-and-resource-planes.md), [ADR 0087](../adr/0087-app-template-and-scaffolder-integration.md), and [ADR 0096](../adr/0096-nextjs-sandbox-dashboard-and-bff.md)):

1. **Execution Plane (`sandboxes/`)**: Standard Sandboxes and VM Sandboxes running on [Modal](https://modal.com) with OpenSSH, Cloudflare ingress, integrated AI developer tooling, and the Python App Scaffolder (`create-app`), coordinated by the **Factory Backend** built with FastAPI (`sandboxes/sandbox/web.py` and `sandboxes/sandbox/server.py`) running on the Factory Host.
2. **Factory Dashboard (`dashboard/`)**: Modular Next.js 16 + React 19 browser interface and same-origin Basic-Auth BFF proxy (`dashboard/apps/web`) co-located with `factory-backend` on the Factory Host (`/opt/sandbox-dashboard`) behind Caddy (`https://<APPS_BASE_DOMAIN>`).
3. **Deployment Backend (`deployment-backend/`, `sandboxes/sandbox/deployment_host/`)**: Independent Factory Host deployment API and workers with durable SQLite jobs and protected configuration snapshots; see [deployment operations](../guides/deployment-backend.md).
4. **Deployment Dashboard (`dashboard-deployer/`)**: Separate browser interface at `https://deploy.<APPS_BASE_DOMAIN>` for Factory Dashboard, Resources Dashboard, and Factory Docs upgrades through Deployment Backend.
5. **Resource Plane (`resource-plane/`)**: Persistent application resource subsystem hosted on a dedicated Linux VPS or local Docker environment, providing isolated PostgreSQL 16 databases, SeaweedFS S3 object storage buckets, root TLS CA generation, the Resources Dashboard (`https://resources.<APPS_BASE_DOMAIN>`), and the Resources API over MCP (`POST /api/mcp`).
6. **App Template (`app-template/`)**: Canonical Next.js 16 + optional Expo React Native starter blueprint materialized by `create-app` (and staged into `/opt/app-template` inside Modal sandboxes).

---

## System Topology

```mermaid
flowchart TD
    subgraph ControlSurfaces["Control Surfaces (Factory Host)"]
        CLI["modal-sandbox CLI<br/>(sandboxes/sandbox/main.py)"]
        DashboardWeb["Factory Dashboard & BFF<br/>(dashboard/ -> /opt/sandbox-dashboard)"]
        Dashboard["Factory Backend API & Workers<br/>(sandboxes/sandbox/server.py + SQLite)"]
        RPConsole["Resources Dashboard &<br/>Resources API<br/>(resource-plane/apps/web)"]
        DeployerWeb["Deployment Dashboard & BFF<br/>(dashboard-deployer/ -> /opt/dashboard-deployer)"]
        Deployment["Deployment Backend<br/>(private HTTP + workers + separate SQLite)"]
    end

    subgraph ExecutionPlane["Execution Plane (Modal Cloud Infrastructure)"]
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
        Volumes["Modal Volumes (Codex and Claude Sign-ins)"]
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
    DashboardWeb --> Dashboard
    DeployerWeb --> Deployment
    Deployment -- "SSH replacement and verification" --> Dashboard
    Deployment -- "SSH replacement and verification" --> DashboardWeb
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

### 1. Execution Plane (`sandboxes/`)

Every new Development Sandbox includes T3 Code on port `3775`; its SSH alias is the instance name, and usage records persist on the **Factory Host** (`<state_root>/t3-usage/`) except in `--testing` launches, which disable persistence and receive no usage credentials. The store keeps usage records only, not conversation history, so sandboxes across Modal profiles share combined history. Factory Settings → Backup & Transfer can keep daily age-encrypted usage snapshots in Google Drive and restore them through a validated preview ([ADR 0172](../adr/0172-off-host-t3-usage-backups-in-google-drive.md)). Restores preserve the saved image, so a snapshot made without T3 remains without it and the launch log reports that state. Automation Run containers also carry T3 at the shared pinned version. See [ADR 0152](../adr/0152-t3-code-is-part-of-every-development-sandbox.md), [ADR 0156](../adr/0156-the-t3-code-persistent-storage-volume-keeps-usage-records-not-conversations.md), and [ADR 0169](../adr/0169-t3-usage-records-stored-on-factory-host.md).

- **`sandboxes/sandbox/main.py`**: The primary CLI entrypoint (`modal-sandbox`). Parses runtime flags, resolves local configuration, triggers snapshots, and dispatches subcommands (including `modal-sandbox infra deploy`).
- **`sandboxes/sandbox/web.py` & `sandboxes/sandbox/server.py`**: **Factory Backend** FastAPI service run as a single-worker uvicorn container (`factory-backend:8000`) in `/opt/sandbox-dashboard`. Exposes the REST API (`POST /api/apps`, `GET /api/sandboxes`, `GET /api/github/repos`, `GET /api/sandboxes/costs`, `POST /api/sandboxes`, `POST /launch`, `/api/internal/maintenance/*`, etc.), runs Launch Request, Quota Refresher, and Codex/Claude Sign-in login and Antigravity Sign-in login handlers in-process, and persists state in a single host-local WAL SQLite database (`/opt/sandbox-dashboard/.data/factory.db`).
- **`sandboxes/sandbox/launcher.py`**: Unified sandbox runner orchestrating container and Linux VM creation via the Modal client SDK.
- **`sandboxes/shared/image/`**: Composable base and runtime image definitions. `manifest.yaml` declares the pinned versions, apt packages, install steps, staged tools and optional layers; a typed loader compiles it into Modal image calls (ADR 0162).
- **`sandboxes/sandbox/env_store.py`**: Retrieves and decrypts target repository secrets host-side from the Central Config Store (`config` under `env/<repo>/`) before injecting them into sandboxes via `modal.Secret`.
- **`sandboxes/shared/startup.sh`**: Runs as the entrypoint inside the sandbox container. Starts `sshd`, executes cloudflared ingress, configures AI developer harnesses, clones target repositories, and materializes local `.env` files.
- **Antigravity Sign-ins**: Shared saved identities and OAuth credentials persist in Factory Backend's host-local SQLite state, instead of dedicated Modal Volumes; fresh hosted T3 launches receive runtime credential copies.
- **Filesystem Snapshots & Volumes**: Copy-on-write image capture using `modal.Image.from_id()`, Factory Host `t3-usage/` storage for cross-profile T3 usage records, and persistent Modal Volumes for Codex Sign-ins (`-a`/`-b`/`-c`) and Claude Sign-ins (`-a`/`-b`/`-c`).

### 2. Factory Dashboard (`dashboard/`) & Deployment Dashboard (`dashboard-deployer/`)

- **`dashboard/apps/web`**: Next.js 16 + React 19 UI providing the Builder (`/`), Sandboxes (`/sandboxes`), Snapshots (`/snapshots`), Scratchpad (`/scratchpad` Issues and Raw), Providers (`/providers?provider=codex|claude|antigravity|opencode`), Quotas (`/quotas`), and Factory Settings (`/settings`) views, plus header links to Resources Dashboard, Deployment Dashboard, and Factory Docs when `APPS_BASE_DOMAIN` is configured. Issue Drafts and publication receipts are persisted in Factory Backend's SQLite database; GitHub remains the published issue browser.
- **`deployment-backend/` and `sandboxes/sandbox/deployment_host/`**: Independent Factory Host Deployment Backend at `/opt/deployment-backend`, with private authenticated HTTP, separate job workers, a dedicated WAL SQLite database, and protected immutable configuration snapshots. Ensures GitHub Actions/GHCR images before maintenance, drains and replaces Factory Backend before Factory Dashboard over SSH at one pinned commit, deploys Resources Dashboard without Factory Backend maintenance, and publishes Factory Docs independently. Interrupted running jobs require explicit CLI recovery. Manual encrypted backup/restore includes deployment records and referenced snapshots. See [deployment operations](../guides/deployment-backend.md) and [ADR 0112](../adr/0112-factory-host-deployment-backend.md).
- **`dashboard-deployer/`**: Standalone Next.js 16 + React 19 deployment console (`/opt/dashboard-deployer`, `https://deploy.<APPS_BASE_DOMAIN>`, deployed via `modal-sandbox infra deployer`) that independently triggers async GitHub `main` combined Factory Backend and Factory Dashboard deploys to `https://<APPS_BASE_DOMAIN>` (`POST /api/dashboard/deploy`), single-unit **Resources Dashboard** deploys to `https://resources.<APPS_BASE_DOMAIN>` (`POST /api/resources/deploy`), and **Factory Docs** to Cloudflare Pages at `https://docs.<APPS_BASE_DOMAIN>` (`POST /api/docs/deploy`).
- **Same-Origin BFF Proxy**: Next.js middleware enforces HTTP Basic Authentication (`WEB_UI_USERNAME` / `WEB_UI_PASSWORD`) and forwards `/api/[...path]` (with SSE streaming support in `dashboard/`) to `SANDBOX_CONTROL_PLANE_URL` (`http://factory-backend:8000` in Compose). Deployment Dashboard sends deployment/status requests to `DEPLOYMENT_BACKEND_URL` independently of Factory Backend availability.
- **VPS Stack**: **Factory Backend** (`factory-backend:8000`) and **Factory Dashboard** (`sandbox-dashboard-web:3000`) are deployed together to `/opt/sandbox-dashboard` (`https://<APPS_BASE_DOMAIN>`) via `modal-sandbox infra dashboard` (pulling GHCR images by default or `--local-build` on the VPS), routing CLI/internal backend paths (`/launch`, `/snapshot`, `/health`, `/api/version`, `/api/codex/profiles`, `/api/claude/profiles`, `/api/codex-admin/sandbox/{reserve,bind,release}`, `/api/claude-admin/sandbox/{reserve,bind,release}`, `/api/internal/maintenance/*`) directly to `factory-backend:8000` via Caddy.

### 3. Resource Plane (`resource-plane/`)

- **Resource Plane Projects**: Named groups of databases and object storage, managed through the Resources Dashboard (`https://resources.<APPS_BASE_DOMAIN>`) and Resources API.
- **Dedicated Persistence Architecture**: Outlined in detail in the [Resource Plane Architecture](resource-plane.md).
- **Turnkey Infrastructure Deployment**: Automated remote VPS provisioning via `modal-sandbox infra deploy` (see [Resource Plane VPS Deployment Guide](../guides/resource-plane-deployment.md)).
- **Dual Runtimes**: Production deployment to Linux VPS over SSH, or a local Next.js development server whose Auto-Bootstrapper manages Docker services. Default Compose alone provides only PostgreSQL and SeaweedFS.

### 4. App Template and Hosted Apps

`app-template/` is excluded from the factory pnpm workspace and copied into independent application workspaces by `create-app`. Cloud wiring can create GitHub repositories, persistence resources, vault files, and a development sandbox. Host-side `deploy-app` transfers a generated app or pulls its GitHub source to `/root/<repo-name>` on the VPS, builds it, and routes it through wildcard Caddy ingress at `/opt/caddy`.

Hosted App ownership and lifetime are independent of Builder Workspace tracking and sandbox lifetime. See [application creation and deployment](../guides/applications.md). The Caddy and app deployment configuration is separate from sandbox Cloudflare tunnels. Filesystem snapshots and persistent volumes may retain credentials; see [secrets](secrets.md) before sharing them.
