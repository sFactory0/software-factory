# Software Factory

Provision development sandboxes on Modal, Docker Cloud, or NVIDIA OpenShell, manage persistent PostgreSQL and S3 resources, and scaffold applications from a shared starter template.

| Subsystem | Purpose |
| :--- | :--- |
| `sandboxes/` | Python CLI, Factory Backend, independent Deployment Backend, images, snapshots, and deployment tools |
| [`installer/`](installer/README.md) | Linux x64 installer, `software-factory` launcher, and Local Factory Compose stack |
| [`landing/`](landing/index.html) | Static public landing page with the installation link, purpose, and features |
| [`dashboard/`](dashboard/README.md) | Next.js 16 / React 19 Factory Dashboard and same-origin BFF proxy fronting the Factory Backend |
| [`dashboard-deployer/`](dashboard-deployer/README.md) | Independent Next.js Deployment Dashboard for Core Factory Stack, Resources Dashboard, Factory Docs, and Staging Factory upgrades |
| [`deployment-backend/`](deployment-backend/README.md) | Independent Factory Host deployment HTTP interface and workers with durable SQLite jobs and protected configuration snapshots |
| [`resource-plane/`](resource-plane/README.md) | Resources Dashboard and Resources API, PostgreSQL 16, and SeaweedFS S3 |
| [`app-template/`](app-template/README.md) | Next.js 16 starter with optional Expo mobile client, database, authentication, and agent skills |

## Architecture

```mermaid
flowchart LR
    CLI["CLI"] --> Launcher["Sandbox launcher"]
    Dashboard["Factory Dashboard<br/>(dashboard/ BFF)"] --> ControlPlane["Factory Backend API<br/>(factory-backend + SQLite on Factory Host)"]
    Deployer["Deployment Dashboard"] --> DeploymentBackend["Deployment Backend<br/>(independent Factory Host stack + SQLite)"]
    DeploymentBackend --> ControlPlane
    DeploymentBackend --> Dashboard
    DeploymentBackend --> Resources
    ControlPlane --> Launcher
    Launcher --> Sandbox["Modal container or VM<br/>SSH, T3 Code, optional Cloudflare ingress"]
    Launcher --> OpenShell["OpenShell sandbox<br/>on a Trusted Device"]
    Launcher --> DockerCloud["Docker Cloud sandbox<br/>Docker-managed, T3 Code, 24h delete"]
    Template["app-template/"] --> Scaffold["create-app"]
    Scaffold --> App["Application repository"]
    App --> Deploy["deploy-app over SSH"]
    Deploy --> VPS["VPS: Hosted Apps, dashboard/, /opt/caddy"]
    Sandbox --> Resources["Resource Plane<br/>Resources Dashboard, MCP, PostgreSQL, S3"]
    App --> Resources
```

## Install on your computer

Install a **Local Factory** on a Linux x64 computer with one command. It needs **Docker Engine with Compose v2** and internet; you need no Node, Python, Git, or `.env`:

```bash
curl -fsSL https://raw.githubusercontent.com/YoungMahesh/software-factory/main/installer/install.sh | bash
```

The installer starts the same Factory Backend and Factory Dashboard images the Factory Host runs, with both services bound to `127.0.0.1`, then opens `http://127.0.0.1:3000/setup`. Connect Modal, a GitHub token, and Provider Sign-ins there. Credentials stay on your computer, and Development Sandboxes still run on Modal. The `software-factory` launcher starts, stops, upgrades, and diagnoses the stack; the [Local Factory guide](docs/guides/local-factory.md) covers the full lifecycle, data, backup, tunnel, and troubleshooting. The [installer README](installer/README.md) and [landing page guide](docs/guides/landing-page.md) describe the installer and what the landing page publishes.

## Install the contributor CLI

Use **Python 3.11+**, **Git**, and **OpenSSH** on Linux, macOS, or WSL2, with an authenticated [Modal](https://modal.com) account:

```bash
git clone https://github.com/YoungMahesh/software-factory.git
cd software-factory
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
modal setup
modal-sandbox --help
```

`requirements.txt` installs the package with `dev` and `docs` extras, including pytest and Zensical. For just the runtime CLI, use `python -m pip install -e .`.

If you plan to run `create-app`, the Factory Dashboard (`dashboard/`), the Deployment Dashboard (`dashboard-deployer/`), or the Resource Plane (`resource-plane/`) locally, also install **Node.js 20+** and **pnpm 10.31.0**, then install workspace dependencies from the repository root (this also provisions the pinned `codex` and `claude-code` packages):

```bash
pnpm install
```

## Local development (contributor checkout)

<a id="local-development" name="local-development"></a>

This path is for changing the factory: it runs the code from your checkout instead of the published images. Run the whole factory on your own machine as a **Local Factory**: the Factory Dashboard, the Factory Backend, and a local SQLite database. Development Sandboxes still launch on Modal by default; a Trusted Device registered to the Local Factory can also host an OpenShell sandbox, a Docker Connection in the Local Factory launches Docker Cloud sandboxes, and the VPS **Factory Host** stays the way to run the factory always-on. You need **Python 3.11+**, **Node.js 20+**, **pnpm 10.31.0**, and **Git**; no `.env` is needed.

```bash
git clone https://github.com/YoungMahesh/software-factory.git
cd software-factory
pnpm install
pnpm run dev
```

`pnpm run dev` checks your tools (the *doctor* report), creates `.venv` and installs the backend (skipped while `pyproject.toml` is unchanged), starts the Factory Backend on `127.0.0.1:8000` and the Factory Dashboard on `127.0.0.1:3000` (the next free port when one is taken), waits for `/health`, and prints the dashboard URL and login. Press `Ctrl+C` to stop both. Configure Modal, GitHub, and Provider Sign-ins in the browser. The Setup Checklist there lists any provider CLI the doctor could not find and what it blocks.

- **Data directory**: `~/.software-factory/` (mode `0700`), or `FACTORY_DATA_DIR`. It holds `factory.db`, the generated login (`login.json`, mode `0600`), and downloaded tools. It must be outside the repository, and git worktrees share it.
- **Login**: a random Basic Auth pair is generated on first run and reused afterwards. Set `WEB_UI_USERNAME` and `WEB_UI_PASSWORD` to use your own.
- **Ports**: `FACTORY_BACKEND_PORT` and `FACTORY_DASHBOARD_PORT` pin the ports. The backend binds to loopback only.
- **Tools**: *required* are Python 3.11+, Node, and `git`. `codex` and `claude-code` are pinned workspace dev dependencies installed by `pnpm install`, and `sops` is downloaded into the data directory with a checksum. `antigravity` (Linux x64 only) and `opencode` are detected; when missing, the report says how to install them and their features stay gated.
- **External downloads**: [`downloads.yaml`](downloads.yaml) is the registry of official image and archive sources. Before a large download, run `python sandboxes/scripts/check_downloads.py --id <id>`; a slow or broken source is reported to the operator rather than replaced with an untrusted mirror. See [`docs/agents/downloads.md`](docs/agents/downloads.md).
- **Platforms**: Linux x64, macOS, and WSL2. Native Windows is not supported.
- **Limits**: a `localhost` backend has no address a sandbox or device can call back to, so GitHub App repository access, Trusted Device access, and any other feature that reads `FACTORY_PUBLIC_URL` need the optional Cloudflare tunnel. Deploying a Factory Host from the dashboard is not available locally.

Local Automation execution and runtime checks additionally require Docker, an available automation base image, and the separate worker using the same data directory. `pnpm run dev` starts the API and dashboard; start the worker as described in the [dashboard local-development guide](dashboard/README.md#local-development).

`pnpm run dev -- --doctor` prints the report and exits, and `pnpm run dev -- --no-reload` starts the backend without auto-reload. `pnpm run dev:resources` starts the Resource Plane console, which `pnpm run dev` ran before the Local Factory. `pnpm run test:dev` runs the runner's unit tests.

## Bootstrap Configuration

The root `.env.example` is only for deploying a Factory Host: dashboard login, App Base Domain, explicit SSH host/key, deployment GitHub access, DNS certificate token, and (temporarily) the Cloudflare Pages rollback credentials. Factory Docs publishes to Vercel using the host-held Vercel connection, `FACTORY_DOCS_VERCEL_PROJECT_ID`, and a deployment configuration refresh. `GHCR_TOKEN` is optional. Runtime Connections and Provider Sign-ins are managed in the Factory Dashboard; their variable names are listed in `.env.example` only for a one-time import. The [credentials map in AGENTS.md](AGENTS.md#factory-host-credentials) says what each Factory Host credential is for, where it lives, and who may hold it, and `modal-sandbox doctor credentials` prints each name as `set` or `unset` without a value. A Local Factory needs no root `.env`.

Deployment workers receive an allowlisted snapshot of deployment configuration; [Bootstrap Configuration](docs/reference/environment.md#bootstrap-configuration) lists what workers and the Factory Backend receive and what they never see.

Defaulted deployment overrides still work outside the template: `FACTORY_HOST_SSH_USER=root`, `FACTORY_HOST_SSH_PORT=22`, `CADDY_STORE_PROFILE=default`, `CLOUDFLARE_PAGES_PROJECT=modal-sandboxes-docs`, `CLOUDFLARE_PAGES_BRANCH=main`, `CLOUDFLARE_LANDING_PAGES_PROJECT=software-factory-landing`, and `CLOUDFLARE_LANDING_PAGES_BRANCH=main`. The Factory Host derives its public endpoint from `APPS_BASE_DOMAIN`; `FACTORY_PUBLIC_URL` overrides it for Trusted Device delivery on an isolated or staging host, and the private Deployment Backend defaults to `http://deployment-backend-api:8000`.

## Launch a sandbox (contributor CLI)

```bash
# Standalone workspace, without Cloudflare ingress
modal-sandbox --name dev-box --no-cloudflare

# Repository workspace (includes T3 Code and headless browser tooling)
modal-sandbox --repo my-org/my-repo

# VM with Docker, or an interactive XFCE desktop
modal-sandbox --name vm-box --vm --no-cloudflare
modal-sandbox --name desktop-box --xfce
modal-sandbox --remote --backend openshell --backend-device <trusted-device> --repo my-org/my-repo
modal-sandbox --remote --backend docker --repo my-org/my-repo
modal-sandbox workstation --json
```

`--backend modal` is the default. `--backend openshell` runs the same published environment image on a qualified Linux x86_64 Trusted Device and starts T3 Code inside the sandbox. All three backends pull that image by digest; it is published ahead of use by the manually dispatched **Development Sandbox Environment Image** workflow (`modal-sandbox openshell reference` prints the reference a launch pulls), and a launch refuses until that revision's image is published ([ADR 0201](docs/adr/0201-one-published-environment-image-for-all-development-sandboxes.md)); the Factory Dashboard's Fresh Launch dialog offers the same backend choice, plus a device for OpenShell. OpenShell is initially limited to the repository, browser, T3, and Modal tooling layers: VM, XFCE, React Native, SOPS, snapshots, and Modal Profiles remain Modal-only and are refused with a clear message. Provider access matches Modal: Antigravity accounts and the OpenCode Go, Exa, and Context7 keys arrive from the Factory Host, and the launch leases an eligible Sign-in for Codex and Claude (the automatic choice, or the Sign-in you name), stages it into the sandbox, and saves rotated credentials back at termination; without an eligible Sign-in, T3 offers manual sign-in. The Fresh Launch dialog shows the Provider Plan ([ADR 0206](docs/adr/0206-openshell-sandboxes-attach-provider-credentials-through-a-provider-plan.md)). Private repositories are read and written through a Factory-owned GitHub App configured in **Factory Settings → Connections**; the sandbox receives a launch-scoped capability, never the App key or a long-lived token, and a push still follows the repository's branch protection ([ADR 0202](docs/adr/0202-development-sandboxes-read-one-repository-through-a-factory-github-app.md)). Launches and cancellation use Tailscale SSH from the Factory Host, and the Dashboard keeps the complete redacted transcript across a refresh ([ADR 0205](docs/adr/0205-trusted-devices-connect-and-run-commands-over-tailscale.md)). Readiness (Linux x86_64, running Docker, OpenShell CLI, Landlock, Tailscale SSH) appears under **Factory Settings → Devices**. `modal-sandbox workstation` prints the Workstation Context (`--json` for the machine-readable document) that every agent receives: kind, backend, isolation, parent device, repository, Image Manifest revision, capabilities, and access.

`--backend docker` launches a Docker Cloud Sandbox managed by Docker's Agentic Platform, with no Trusted Device. Sign in with Docker once in **Factory Settings → Connections**; the Factory Host keeps that Docker Connection, refreshes it, and never delivers it to a sandbox. The launch pulls the same published environment image by digest from the public Docker Hub mirror named by `docker_image_repository`, starts T3 Code in the sandbox, and reuses the Provider Plan and the repository-scoped GitHub App capability. Every Docker sandbox deletes itself 24 hours after launch: the Fresh Launch dialog states the deadline before you confirm, the Sandboxes list shows it while the sandbox runs, there is no renewal, and unpushed files are lost. The Builder, snapshots, pause and resume, local Docker sandboxes, and cross-backend migration are not offered ([ADR 0210](docs/adr/0210-docker-cloud-sandboxes-are-a-third-sandbox-backend.md)).

With `--vm`, `--memory N` sizes the swapfile to 2 x N GB (2 GB by default); VM RAM is burstable up to the VM memory limit saved under Factory Settings → Host Defaults (16 GB by default).

Standalone launches (`--name`) require only `modal setup`. Repository launches (`--repo`) require `GH_TOKEN`; shorthand repository names also require `GH_ORG_NAME`. These direct launches are contributor-only; configure their environment using the [local development variables](docs/reference/environment.md#local-development-and-migration-seeds). The root `.env.example` is for Factory Host deployment.

The launcher authorizes the public key in [`sandboxes/shared/ssh-key.pub`](sandboxes/shared/ssh-key.pub) and configures SSH to look for `~/.ssh/modal-sandbox`. The repository ships the maintainer's public key only (no private key), so generate your own pair and update `sandboxes/shared/ssh-key.pub` before connecting over SSH (or use `modal shell <sandbox-id>` directly):

```bash
ssh-keygen -t ed25519 -f ~/.ssh/modal-sandbox
cp ~/.ssh/modal-sandbox.pub sandboxes/shared/ssh-key.pub
chmod 600 ~/.ssh/modal-sandbox
```

For dashboard launches, save your sandbox SSH public key in Factory Settings → Host Defaults. No image rebuild is needed. Direct contributor CLI launches use the tracked file.

Each launch creates an instance such as `dev-box-a1b2c3d4`. Use the **printed SSH alias**, including the generated suffix, rather than the requested app name. Standalone workspaces live at `/root/<instance-name>`; repository workspaces use `/root/<repo>`. New sandboxes have a 24-hour maximum lifetime and a 24-hour idle timeout (equal on purpose; see [ADR 0133](https://github.com/YoungMahesh/software-factory/blob/main/docs/adr/0133-sandbox-idle-timeout-equals-lifetime.md)); the dashboard countdown uses the recorded timeout for each sandbox.

Cloudflare application ingress requires `CLOUDFLARE_TUNNEL_TOKEN` and a tunnel route configured for port 3000. Without a token, startup skips the tunnel (use `ssh -N -L 3000:127.0.0.1:3000 <alias>` for local forwarding). `MODAL_SANDBOX_TUNNEL_DOMAIN` controls only the displayed hostname; it does not provision DNS or a tunnel. T3 Code has a separate Modal HTTPS endpoint.

The Factory Dashboard's **Launch Fresh Sandbox** form offers **Automatic** for each Provider, which marks manual sign-in when no Sign-in can be leased, or **Select accounts** to check one or more Provider Accounts of Codex, Claude, Antigravity, or OpenCode. Each checked account is leased as its own Sign-in, shows the reason when it is not eligible, and becomes its own T3 provider entry in the sandbox. The first checked account in account order is the primary: it takes the default entry, the default CLI home, and the Writing Model. A checked account that cannot be leased when the launch starts stops the launch, releases what it took, and keeps the selections on the form. A Sign-in is leased when the launch starts, so opening the form reserves nothing. Sign-ins are host-wide: the Modal Profile choice does not change which Sign-ins appear, only where a Modal sandbox's working copy is written. The form does not show Modal SDK or SOPS switches: a fresh launch of the `software-factory` repository gets both toolings by default, while other repositories and standalone launches do not.

Launch success waits for repository dependency installation and sandbox startup to finish, with a ten-minute startup timeout. Startup failures are shown in the launch dialog. Dependency installation uses a 4 GiB Node.js heap ceiling so fresh launches can use Modal's burst memory; an explicit heap setting in `NODE_OPTIONS` takes precedence.

T3 Code setup defaults new threads to isolated Git worktrees when `defaultThreadEnvMode` is unset, preserving an explicitly configured mode. It also fills T3 Code's Auto-settle settings from the Orchestration Spec's `t3.auto_settle` block; the Built-in Default turns both switches off, and values already saved in a sandbox win. This repository also sets the worktree default in its root `t3.json`. See [AI tooling](docs/guides/ai-tooling.md).

See [setup](docs/getting-started/prerequisites.md), [quickstart](docs/getting-started/quickstart.md), and the [CLI reference](docs/guides/cli.md).

## Snapshots

```bash
modal-sandbox --snapshot <sandbox-id> --snapshot-ttl 30 --terminate
modal-sandbox --from-snapshot <image-id> --name resumed-box
```

Snapshots preserve files, including any credentials written to the filesystem. Treat them as sensitive. Resumption skips repository cloning and package installation, so an older snapshot does not automatically acquire new dependencies. See [snapshots](docs/architecture/snapshots.md) and [secrets](docs/architecture/secrets.md).

In **Snapshots → Launch Sandbox**, the editable name starts with the recorded Source Sandbox name, without an added `resumed-` prefix. Older snapshots use a suggestion derived from their label. Snapshot launches that contain T3 Code choose Codex and Claude Sign-ins by the same rules as fresh launches and take new leases; they never inherit the Source Sandbox's leases. If no Sign-in is eligible, the sandbox can still launch for manual sign-in.

## Factory Backend

Set shared `WEB_UI_USERNAME` and `WEB_UI_PASSWORD`, the Bootstrap Configuration, and `FACTORY_HOST_SSH_*` in root `.env`. Vercel-hosted dashboards also need the two project IDs and the `https://api.<APPS_BASE_DOMAIN>` origin; Factory Docs needs `FACTORY_DOCS_VERCEL_PROJECT_ID` and a connected Vercel account in Factory Settings; see [ADR 0200](docs/adr/0200-dashboards-use-an-authenticated-host-api-and-saved-provider-snapshots.md) and [documentation deployment](docs/guides/deploying-documentation.md). Bootstrap **Deployment Backend** on the Factory Host from a clean, committed checkout with published GHCR images. Development Sandboxes never receive the shared Dashboard login; each launch receives one revocable credential limited to its own Project Records. On a fresh Factory Host this is the first step; the full order is in [Fresh Factory Host order](docs/guides/cli.md#fresh-factory-host-order):

```bash
modal-sandbox infra deployment-backend bootstrap
```

Deployment Backend runs in its own Compose project at `/opt/deployment-backend`, with separate HTTP and job-worker containers, its own SQLite database, and immutable configuration snapshots. Set `DEPLOYMENT_BACKEND_URL=http://deployment-backend-api:8000` for host-container callers. For local development, tunnel host loopback port `18001` and use `DEPLOYMENT_BACKEND_URL=http://127.0.0.1:18001`. Modal credentials remain necessary for Development Sandbox operations; deployment control itself uses the Factory Host. The Core Deployment Stack upgrade writes `DEPLOYMENT_BACKEND_REVISION` and `DEPLOYMENT_BACKEND_FINGERPRINT` so the Deployment Backend reports the build and artifact fingerprint it runs; leave them unset for a manual bootstrap.

Private GHCR pulls require a classic `GHCR_TOKEN` with `read:packages`; `GH_TOKEN` supplies GitHub repository and Actions access. Keep registry credentials in the worker configuration snapshot, outside the HTTP and dashboard containers. Image deploys transfer registry credentials through a protected temporary `.ghcr.env` that the host script consumes and deletes before starting Compose.

**Factory Backend** runs alongside **Factory Dashboard** on the **Factory Host** (`/opt/sandbox-dashboard`) backed by a host-local WAL SQLite database (`/opt/sandbox-dashboard/.data/factory.db`). Prebuilt `:sha-<commit>` images are published on demand by the manual GitHub Actions workflow (`.github/workflows/images.yml`); `modal-sandbox infra <deploy|dashboard|deployer>` pulls those GHCR images by default and skips Docker builds on the VPS (pass `--local-build` to upload sources and build directly on the VPS for dirty local edits). The installed Local Factory pulls `:latest`, promoted from a verified `:sha-<commit>` by the manual `.github/workflows/images-release.yml` workflow; promotion retags the built digest instead of rebuilding it. `modal-sandbox infra t3-host` pulls its pinned `software-factory-t3-host` image the same way.

For the Sign-in upgrade, deploy the Factory Backend first, refresh Caddy ingress with `modal-sandbox infra dashboard`, then upgrade CLI launchers. The Factory Backend's first start after the upgrade moves the existing Codex, Claude, Antigravity, and OpenCode Sign-ins into the Factory Host store (`factory.db`) and leaves the legacy tables in place for one release. Saved Modal Volume logins are not moved automatically; import them once per Modal Profile environment with `POST /api/sign-in-accounts/import-modal-volumes`. The retired `/api/<provider>-admin` routes are removed, so older CLI launchers must be upgraded with the backend. See [ADR 0214](docs/adr/0214-sign-ins-are-held-on-the-factory-host-and-leased.md).

**Settings → Providers → Codex → Device Sign-ins** requires Node.js 22+ on the Factory Backend (the Factory Host image supplies Node.js 24). It manages a separate Codex connection on each selected non-Modal T3 host in the saved T3 Connect account. Login runs on the target and its reusable credentials stay there; Device Sign-ins are outside the Sign-in store and keep their separate role. T3 Connect is the sole transport. The device must be online, and its new-client approval setting may require a one-time approval in T3. These are T3-managed ChatGPT connections, separate from standalone Codex CLI login and without Fast/Ultrafast speed options. Removing Factory management preserves the Codex login; signing out of Codex is a separate action. See [device Sign-in setup and removal](docs/guides/ai-tooling.md#device-sign-ins-on-non-modal-t3-hosts).

If upgrading from the retired Modal state volume (`factory-state-v1`), migrate records into SQLite before starting the host stack:

```bash
# Import JSON records from factory-state-v1 (or --from-dir <export>) into factory.db
modal-sandbox state migrate --volume factory-state-v1 --db-path /tmp/factory.db

# One-time, idempotent import of legacy decisions/*.yml into factory.db
modal-sandbox state import-decisions --db-path /tmp/factory.db

# Online hot backup and integrity-checked restore (includes companion t3-usage archive when present)
modal-sandbox state backup --output ./factory-backup.db
modal-sandbox state restore --input ./factory-backup.db --yes

# Import existing Modal usage volumes across one or more profiles into the host store
modal-sandbox t3-usage import --volume t3code-usage-v2 --profile default --profile work

# Merge a preserved baseline and recovered directories into a verified archive
modal-sandbox t3-usage merge --baseline-dir /tmp/host-t3-usage --from-dir /tmp/recovered --output /tmp/recovered-usage.tar.gz
```

Deployment Dashboard shows each live target commit — Core Factory Stack (Factory Dashboard), Resources Dashboard, and Factory Docs — beside the latest `main` commit (hash, message, IST time, and commits behind). Page loads never contact GitHub; only a card's **Refresh from GitHub** button does, which refreshes all three, and the last successful lookup time is always shown. The Core Deployment Stack upgrade writes `GH_ORG_NAME` into the host `.env` for this and refuses to run without it; it updates Deployment Backend and then the host Deployment Dashboard fallback.

Before deploying a release that retires `quota-cron`, upgrade the **Core Deployment Stack** to that release from **Factory Settings → Deployment → Deploy Core Deployment Stack** or the [upgrade procedure](docs/guides/deployment-backend.md#upgrades); **Deploy Core Factory Stack** then updates the Core Factory Stack in one click. An older deployment worker still requires the retired image and fails with `Workflow completed but GHCR manifest(s) remain missing` even after a successful build. The upgrade preserves deployment history and configuration snapshots; the subsequent Core Factory Stack deployment removes the old sidecar.

The [deployment guide](docs/guides/deployment-backend.md) gives bootstrap, one-click upgrades with the manual upgrade for recovery, encrypted backup/restore, migration from the legacy Modal controller, and explicit recovery for interrupted jobs. Deployment history and snapshots move together; execution stays disabled during import and restore. Recovery from a Factory Host outage uses SSH or the VPS provider's console.

You can run the Factory Backend and Next.js **Factory Dashboard** together with `pnpm run dev` (see [contributor Local development](#local-development)), or run the standalone **Deployment Dashboard** (`dashboard-deployer/`) locally (set `SANDBOX_CONTROL_PLANE_URL`, `DEPLOYMENT_BACKEND_URL`, `APPS_BASE_DOMAIN`, `WEB_UI_USERNAME`, and `WEB_UI_PASSWORD` in `.env` or the app's `.env`) or deploy both stacks to the VPS once `FACTORY_HOST_SSH_HOST`, `FACTORY_HOST_SSH_KEY`, `APPS_BASE_DOMAIN`, and a Cloudflare DNS-01 token (`CLOUDFLARE_DNS_API_TOKEN` or `CLOUDFLARE_API_TOKEN`) are configured:

```bash
# Local Factory: Factory Backend and Factory Dashboard
pnpm run dev

# Local Deployment Dashboard
pnpm --dir dashboard-deployer dev

# Deploy Factory Backend and Factory Dashboard to /opt/sandbox-dashboard (https://<APPS_BASE_DOMAIN>)
modal-sandbox infra dashboard

# Deploy standalone Deployment Dashboard to /opt/dashboard-deployer (https://deploy.<APPS_BASE_DOMAIN>)
modal-sandbox infra deployer

# The Vercel dashboard projects are intentionally not Git-connected (ADR 0203).
# The manual CLI releases both at one pinned commit; the Core Factory Stack job
# releases only Factory Dashboard and the Core Deployment Stack action only
# Deployment Dashboard. The command exports tracked files only,
# so no .env, .secrets, untracked file, or build output reaches the deployment:
modal-sandbox infra dashboards --deploy --commit <40-character-commit>

# Record a production release made manually with the Vercel CLI:
modal-sandbox infra dashboards --record --commit <40-character-commit>

# Check both deployment states and the public production domains; only ready
# deployments serving the recorded commit mark the release complete:
modal-sandbox infra dashboards --refresh

# Read the saved release record without contacting Vercel:
modal-sandbox infra dashboards --status

# Deploy the Factory Host's own T3 Code Server to /opt/t3-host (https://t3.<APPS_BASE_DOMAIN>)
modal-sandbox infra t3-host

# Inspect the independent deployment controller and explicitly refresh its configuration
modal-sandbox deployment status
modal-sandbox deployment refresh-config --env-file .env

# Build and deploy uncommitted local changes on the VPS instead of pulling GHCR images
modal-sandbox infra dashboard --local-build

# Deploy an isolated Staging Factory to /opt/factory-staging (https://staging.<APPS_BASE_DOMAIN>)
modal-sandbox infra dashboard --staging --local-build

# Stop it and keep its .data; add --purge-data to remove staging state too
modal-sandbox infra dashboard --staging --down
```

See [Vercel dashboard releases](docs/guides/vercel-dashboards.md) for the quota and limits of the Vercel source upload above, verified 2026-12-13.

The **Staging Factory** is a second, isolated Factory Backend, dashboard, and worker set on the same Factory Host. It has its own `factory.db`, state directories, Docker labels, and Caddy split route, so a candidate change can be exercised against the real host environment without touching the Live Factory at `https://<APPS_BASE_DOMAIN>`. Pass `--commit <sha>` to test prebuilt images, `--with-testing-worker` to include the dedicated Testing Worker, and `--down` to stop it. The Deployment Dashboard's **Deploy Staging Factory** card deploys the latest `main` commit through the Deployment Backend ([ADR 0212](docs/adr/0212-staging-factory-deploys-from-the-deployment-dashboard.md)). See [ADR 0184](docs/adr/0184-a-staging-factory-runs-beside-the-live-factory.md).

Before changing a factory or the shared Factory Host, agents and operators reserve it. Guarded commands reserve for themselves, and a second holder is refused with the first holder's owner and purpose:

```bash
# Hold the Staging Factory for a verification session, then run commands under it
modal-sandbox reservation acquire --scope staging --purpose "verify staging change"
export FACTORY_RESERVATION_ID=<id> FACTORY_RESERVATION_TOKEN=<token>
modal-sandbox infra dashboard --staging --local-build
modal-sandbox reservation release

# See what is held, including stale reservations that need an explicit takeover
modal-sandbox reservation status
```

Live and Staging reservations can coexist; a Factory Host reservation (`--scope host`) conflicts with both. See [ADR 0188](docs/adr/0188-factory-reservations-serialize-live-staging-and-host-work.md) and the [CLI reference](docs/guides/cli.md#factory-reservations-modal-sandbox-reservation).

`refresh-config` includes the confirmed Factory Host SSH pin from the local `known_hosts` copy or the Factory Config Store. Run `modal-sandbox host pin` first if it is missing; deployment jobs verify against that snapshot pin and fail without refreshing it if the host key changes. After a connection is activated under Settings → Connections → Factory Host, the Factory Backend updates the active snapshot automatically; `refresh-config` remains the explicit recovery path that reads `.env`.

The **Factory Host** card below the sandbox list opens the host's own T3 Code Server pairing links: view existing links, **Generate** a single-use 24-hour link, and **Copy** an active one. Sandbox launches and dialog loads never create a pairing link. The Next.js dashboard provides the Builder for launching Builder Workspaces (choosing a running sandbox that has the selected features or launching a new one, Repository Catalog selection, and model selection), live sandbox inspection with accrued Modal costs and lifespan timers, snapshot management, Scratchpad (shared `Issues` drafts, open GitHub issues to hand to the Builder, plus `Raw` notes), Factory Settings (the Orchestration Spec `Orchestration` section, the Writing Model, Default Repository, Work on Issues Template, Issue Improvement Prompt, Model Fallback defaults, and Connections including Modal Profile browser sign-in, **Sign in with Docker** for the Docker Connection, and the Staging Key delivered only to new sandboxes for the `software-factory` repository, plus Factory Settings → Deployment for the running Core Deployment Stack commits and the **Deploy Core Deployment Stack** button), and header links to the **Resources Dashboard** (`https://resources.<APPS_BASE_DOMAIN>`), **Deployment Dashboard** (`https://deploy.<APPS_BASE_DOMAIN>`), and **Factory Docs** (`https://docs.<APPS_BASE_DOMAIN>`). Under **Settings → Connections → Factory Host**, fetch the host fingerprints, compare one with the host, then **Verify and activate** an address, SSH user, port, and private key. **Load from Project Store** fills the non-secret values from the `software-factory` environment and keeps the private key on the backend: the saved connection outranks `.env`, is delivered only to `software-factory` launches, and updates the Deployment Backend's active snapshot while running jobs keep theirs. **Settings → Devices** gives another computer that runs T3 Code the same Factory Host SSH and GitHub access. Its **Tailscale network** card signs the Factory Host in to the operator's tailnet with its own browser login and scans the host's visible netmap; no auth key or OAuth client is stored. **Scan devices** lists devices with direct or relayed reachability, and **Connect** mints a scanned device's enrollment Pairing URL over Tailscale SSH as the T3 user you confirm, moves it to the device's verified Tailscale IPv4 address, then consumes it itself; the device needs Tailscale SSH, the `t3` CLI, and LAN/tailnet connections in T3 Code. An installed device's **T3Code** button mints a separate single-use 24-hour Pairing URL for your own T3 client from the saved session. A Pairing URL can still be pasted directly (HTTPS, or a Tailscale IPv4 address over HTTP once the Factory Host's route to it is verified through Tailscale); confirm the two access rows, and Factory installs keys generated on that computer plus a bundle encrypted to them. **Test access**, **Refresh access**, and **Remove installed access** act through the installed device agent, and removal is cleanup rather than revocation of the shared credentials. Test, Refresh, and Install also verify that the installed agent belongs to this Factory; an agent bound elsewhere is shown as **Agent bound to another Factory** instead of a generic failure. See [ADR 0205](docs/adr/0205-trusted-devices-connect-and-run-commands-over-tailscale.md) and [ADR 0186](docs/adr/0186-trusted-devices-reach-the-factory-host-and-github.md). The standalone **Deployment Dashboard** (`https://deploy.<APPS_BASE_DOMAIN>`) provides **Deploy Core Factory Stack** (`https://<APPS_BASE_DOMAIN>`), **Deploy Resources Dashboard** (`https://resources.<APPS_BASE_DOMAIN>`), **Deploy Factory Docs** (Vercel at `https://docs.<APPS_BASE_DOMAIN>`), and **Deploy Staging Factory** buttons backed by **Deployment Backend**. **Deploy Core Factory Stack** deploys only the Core Factory Stack (Factory Backend, Factory Dashboard Vercel release and host fallback, both Development Sandbox Environment Image variants, and the apex and `api.` Host Ingress Proxy routes) at one pinned remote `main` commit. It refuses in preflight when Deployment Backend or Deployment Dashboard inputs changed, naming the Factory Dashboard's **Deploy Core Deployment Stack** button and the CLI fallback; it builds or verifies its GHCR images via `.github/workflows/images.yml` (`ensure_stack_images`) and the factory and Development Sandbox Environment Images for the same commit (`ensure_factory_images`, built by the factory stack of `.github/workflows/images.yml`) before maintenance starts, runs the compatibility preflight between the target backend and the previously published Vercel dashboard, closes admission via HTTPS `/api/internal/maintenance/{close,status,open}`, drains active in-process requests/workers for up to 15 minutes, swaps only changed `/opt/sandbox-dashboard` components over SSH without terminating running Modal sandboxes, verifies health and the public usage canary, and reopens admission. Admission stays closed through replacement and verification: any failure before reopening restores the previous Factory Backend and host Factory Dashboard fallback and fails the job, and a Vercel release failure reports partial with retry only when the host stack is verified healthy and compatibility is proven. **Factory Settings → Deployment** in the Factory Dashboard shows the running Deployment Backend and Deployment Dashboard commits against target `main` and the **Deploy Core Deployment Stack** button, available only with a saved Factory Host connection and no active deployment job; it stages pinned files and starts the fixed detached host-side upgrade script (replacing and verifying Deployment Backend then the host Deployment Dashboard fallback), and the Factory Backend releases and verifies the Vercel Deployment Dashboard through the existing host Vercel routes. **Deploy Resources Dashboard** builds and deploys the single-unit `resource-plane` stack from `main` without interrupting **Factory Backend** (requires prior `modal-sandbox infra deploy` bootstrap; mutually exclusive with Core Factory Stack updates). Factory Docs deployments run independently. Fresh-host commissioning remains CLI-bootstrapped before either stack button is available. The CLI can also use the backend through `--remote --endpoint-url <url>`. See the [Factory Backend guide](docs/guides/control-plane.md), [documentation deployment guide](docs/guides/deploying-documentation.md), [dashboard README](dashboard/README.md), and [Deployment Dashboard README](dashboard-deployer/README.md).

**Factory Settings → Model Fallback** configures an ordered fallback sequence per starting Provider/model, including the Sign-in and thinking level. Builder offers **Use Factory default**, **Off**, or **Custom** and previews the sequence. To adopt work already running in T3, select its sandbox in Builder, click **Open T3 threads**, select an eligible conversation, and **Add as Factory App**. Registration retains its thread and worktree without replaying a prompt; quota-limited conversations remain eligible, while settled, archived, delegated, and waiting conversations are hidden. An enrolled sandbox-local worker continues only confirmed quota failures, uses Sign-ins already available there, and waits for known resets when choices are exhausted. Cards show actual task/recovery state and history. Manual model changes pause enrollment; uncertain outcomes require review. Existing enrollments change only through an explicit Apply action and end with their sandbox. See [Model Fallback operation and limits](docs/guides/model-fallback.md).

The **Sandboxes** page also shows **Modal Workspace usage**: recorded usage and applied credits reported directly by Modal's billing API for the whole workspace, with no assumed allowance. Remaining credits are unavailable because Modal's API does not expose that balance or payment-verification status. It loads on page entry or Modal Profile change, then updates only with **Refresh usage**. UTC month dates and last-updated times remain visible; failed refreshes keep matching prior values marked stale, while missing or invalid figures show unavailable. **All Profiles** shows one card per distinct Modal Workspace with its associated profiles, without adding figures together. Separate storage and network allowances are excluded, and the card links to Modal billing for verification. See the [Factory Backend guide](docs/guides/control-plane.md#modal-workspace-usage).

The **Orchestration Spec** in **Factory Settings → Orchestration** (Built-in Default in `sandboxes/shared/agent-config.yaml`; edited via structured controls or raw YAML) declares T3 thread/model defaults, catalogs, Writing Model selection, Model Fallback defaults, prompts, and non-secret OpenCode settings. It deliberately has no factory-wide Subagent Model default: a T3 `delegate_task` child inherits the caller's model unless the user or an Automation Run selects one, and native Codex and Claude subagents are left unforced. The former `subagents` section and its Luna/Haiku defaults are retired, and saved copies are removed on read. The Factory Backend compiles the effective spec into `/etc/codex/config.toml`, `/etc/claude-code/CLAUDE.md`, `/etc/claude-code/managed-settings.json`, `/run/factory/t3-defaults.json`, and `opencode.json` at every launch and snapshot restore (and per-run read-only mounts for Automation Runs); **Apply to running sandboxes** updates running containers explicitly and reports whether changes apply live or require a new session, relaunch, or new sandbox. See [Orchestration Spec](docs/guides/ai-tooling.md#orchestration-spec), [Codex subagent configuration](docs/guides/ai-tooling.md#codex-subagent-configuration), and [Delegated tasks](docs/guides/ai-tooling.md#delegated-tasks-in-t3-code).

In **Scratchpad → Issues**, select a repository, enter a bug or feature request, and click **Improve** to prepare an editable GitHub issue template. Improve follows the **Issue Improvement Prompt** in Factory Settings, an editable text shared by every operator and repository whose default omits unknown template values and empty sections; the reply format is fixed and no cleanup is applied to the result. Issues uses only Scratchpad’s primary model, without fallback to other models. Review and revise the title/body, answer follow-ups or explicitly acknowledge unknown details, then click **Create GitHub issue**. Drafts auto-save across reloads, detect stale edits, and retain publication receipts; uncertain outcomes block duplicate creation until verified. The section links to the repository’s Issues page for browsing. To work on published issues, switch **Issues** to **Open on GitHub**, select issues (five per page, **Load more** for the next five), and click **Open in Builder**: the Builder receives the repository, a prompt rendered from the **Work on Issues Template** in Factory Settings, and a workspace name; review the prompt and sandbox there and launch. See the [Issues workflow and recovery details](dashboard/README.md#scratchpad-issues).

The **Resources Dashboard → Host Ingress** page (`/ingress`) provides Caddy diagnostics, custom route management, and guarded configuration editing with validation and rollback. Production mounts `${CADDY_DIR:-/opt/caddy}` into `resources-web` at `/opt/caddy`; `CADDY_CONTAINER_NAME` defaults to `caddy`. Local development shows a not-detected state when Caddy is absent. Ingress controls use dashboard Basic Auth and are excluded from the Resources API. See [Host Ingress management](docs/guides/resource-plane-deployment.md).

The **Codex** and **Claude** tabs of the **Providers** section in Factory Settings (`/settings?section=providers&provider=codex` and `/settings?section=providers&provider=claude`) list each Provider Account as a card. **Add account** creates a card with its first Sign-in and starts that Sign-in's login: Codex uses an OpenAI device-code link and one-time code (enable device-code login in ChatGPT settings), and Claude uses Anthropic OAuth PKCE with a `code#state` paste. A card can hold several Sign-ins, named Sign-in 1, Sign-in 2, and so on. **Add sign-in** adds one once the card has an identity, and each Sign-in needs its own login. A Sign-in that a sandbox or run holds shows as in use and cannot be signed in again until that lease ends. A Sign-in whose refresh credential was revoked shows **Sign-in required**; **Sign in again** restores it. **Remove** takes effect at once for new leases: removal waits for active sandboxes and runs to finish, and removing does not revoke the provider's access. Attempts resume when you return to the page, can be cancelled, and expire within 15 minutes; a failed, cancelled, or mismatched login keeps the previous credentials. See [Codex Sign-in login](docs/guides/ai-tooling.md#codex-sign-ins) and [Claude Sign-in login](docs/guides/ai-tooling.md#claude-sign-ins).

The **Antigravity** tab (`/settings?section=providers&provider=antigravity`) lists its Provider Accounts as cards. Each card holds one shared Sign-in, which every launch, automation run, and the Quota Refresher may use at once. Add an account, open Google sign-in, and paste the returned code or final browser URL. Credentials persist in the Factory Host's private `factory.db`; each launch receives a copy of the environment it needs, which is never saved back. Existing `ANTIGRAVITY_TOKENS` entries are imported once; later restarts do not restore removed Sign-ins. The pinned CLI's published OAuth client is a repository constant, so no client variables are needed. Shared use across concurrent sandboxes awaits live verification, recorded in [ADR 0214](docs/adr/0214-sign-ins-are-held-on-the-factory-host-and-leased.md). Local CLI configuration, existing sandboxes, and snapshot behavior remain outside this migration. See [Antigravity Sign-ins](docs/guides/ai-tooling.md#antigravity-sign-ins).

The **OpenCode** tab (`/settings?section=providers&provider=opencode`) links to **Settings → Connections → OpenCode**, which manages the host-wide OpenCode Go key, the Exa web-search key, and the Context7 key. Factory verifies the OpenCode Go key through its usage endpoint without sending a model request; Context7 offers a browser **Connect** device flow. Fresh Dashboard, Builder, CLI `--remote`, and snapshot-restore launches read the current keys from the Factory Host's private store, where `OPENCODE_GO_API_KEY`, `EXA_API_KEY`, and `CONTEXT7_API_KEY` seed them once. The Quota Refresher also observes the OpenCode Sign-in; see the **Quotas** tab below. See [OpenCode credentials](docs/guides/ai-tooling.md#opencode-credentials).

In **Sandboxes → T3 Connect**, sign in through the verification page and one-time code, then use each sandbox's Connect toggle to make it available to the same account in the T3 Code Android app. One account is shared across all Modal Profiles and testing sandboxes; a sandbox hosting several Builder Workspaces uses the same toggle. New T3 sandboxes launched from Sandboxes request linking by default, with an opt-out. Signing in leaves existing sandboxes unchanged. Builder, Snapshots, and CLI launches keep their existing launch behavior; their running sandboxes can be linked explicitly from Sandboxes. Capacity failures leave the sandbox running with its normal Pairing URL and an explicit Retry action. Factory cleans up its managed registrations on termination/expiry and retains failed cleanup across backend restarts. Disconnect account revokes managed links before removing the saved sign-in. Account OAuth credentials stay in the Factory Host's `factory.db`; only a sandbox-scoped credential reaches the sandbox. See [T3 Connect operation and recovery](docs/guides/control-plane.md#t3-connect).

Sign-ins are host-wide. Every Codex and Claude Sign-in is held in the Factory Host's `factory.db`, and a sandbox or run leases one Sign-in at a time. A Modal sandbox's working copy of a Codex or Claude Sign-in is written to a Volume of the selected Modal Profile's environment for the length of its lease. `CODEX_PROFILE_VOLUME_PREFIX` and `CLAUDE_PROFILE_VOLUME_PREFIX` name those working Volumes. `codexprofile status` and `claudeprofile status` report local authentication; the Factory Backend serves no status endpoint for them. Local CLI launches that use Codex or Claude Sign-ins need the Factory Backend endpoint (`MODAL_SANDBOX_ENDPOINT_URL`, defaulting to the host API on a Factory Host) and the dashboard login (`WEB_UI_USERNAME` and `WEB_UI_PASSWORD`). The Factory Backend acquires, stages, and saves each lease, and the CLI never receives a credential.

New sandbox images include Claude Code and the `claudeprofile current|login|status` utility. Builder offers **Claude Code · Default** when a Claude Sign-in is available to new launches (the default on a Factory Host). Inside a sandbox, `claudeprofile login` saves sign-in to the leased working copy attached to that sandbox, or locally when no Sign-in is leased. See the [CLI utility reference](docs/guides/cli.md#in-sandbox-claude-sign-in-utility).

The **Quotas** tab displays separate five-hour and weekly quotas (plus a monthly one for OpenCode), last-run timestamps, and provider errors. An in-process timer in the Factory Backend wakes every five minutes (wall-clock multiples of five), and the Quota Refresher starts a scheduled run only when the **Ping Interval** (default 30 minutes) has elapsed; pings skip weekly quota below 3% (for OpenCode, weekly or monthly) and already-started windows. The refresher takes an exclusive lease on one eligible Sign-in of each Codex and Claude Provider Account for each run, and skips an account with no eligible Sign-in, logging the reasons. Antigravity uses `gemini-4-hydrogen-low` across all configured Sign-ins. When an OpenCode Sign-in is saved, the refresher reads OpenCode's usage endpoint without a model request and shows its five-hour, weekly, and monthly windows; its Quota Ping is a minimal non-streaming request to the paid Go model `mimo-v2.6-flash`, sent only when the OpenCode Ping Setting is on, the five-hour window is unused, and at least 3% of both the weekly and monthly windows remain. OpenCode has no reserved slot: its allowance is shared with live sandboxes, and a ping spends real allowance. OpenCode quota and pings have been verified only with synthetic responses. The **Quota Refresher** section of Factory Settings (`/settings`) holds a **Ping Setting** per Provider (Codex, Claude, Antigravity, OpenCode), the global **Ping Interval** (5 to 360 minutes in steps of 5), and the **No-ping Period** (default 00:00–06:00 Asia/Kolkata), during which scheduled runs still check quotas but send no pings. The Quotas tab shows these settings read-only with the next scheduled run, and a separate log records the last 10 setting changes with timestamps. **Run Refresher Now** bypasses the No-ping Period but still honors each Provider's Ping Setting. Recent runs use responsive cards, retain all runs from the past 72 hours, and fetch 20 records per page. After a successful ping, missing reset times remain **Ping sent; reset pending** while bounded quota-only rechecks run; no reset time is inferred and the five-hour duplicate-ping cooldown remains in force. Ensure the account has a ready Sign-in that no sandbox is using, then use **Check Quotas** to verify observations. See [quota operation and controls](docs/guides/ai-tooling.md#quota-refresher).

The **Usage** tab (`/usage`) shows combined T3 Code usage stored on the Factory Host across Development Sandboxes and Modal Profiles. It reports total tokens, T3-reported USD cost, usage records, a daily token/cost trend, and provider/model token breakdowns. The default period is **Today** in the browser's time zone, with 7 days, 30 days, all retained history, and a custom range available. Opening the page or pressing **Refresh** recalculates the cached report; there is no timed refresh, and a failed refresh keeps the previous report visible with an error. The Factory Backend runs T3 Code's own reader over a staged snapshot, so its decoding, retention, pricing, and deduplication rules stay authoritative. See [ADR 0171](docs/adr/0171-factory-dashboard-reports-t3-usage-through-t3-code.md).

A Builder Workspace is a development workspace with its own coding conversation. Multiple Builder Workspaces can use the same Target Repository and share a Development Sandbox; Hosted Apps have independent deployment lifecycles. The [glossary](GLOSSARY.md) defines these concepts.

## Automations

Use **Automations → Issues** for one repository from the Repository Catalog. **List** and **Dependencies** are two views of the same retained, manually refreshed snapshot of every open Issue, its labels, and its native GitHub blocking relationships. One **Refresh Issues** action replaces the complete snapshot only after a successful GitHub read; a failed refresh keeps the previous snapshot and timestamp. Opening or reloading the page does not contact GitHub, and viewing either list never starts work.

Select any Issue in either view to open its **Issue Workspace**. **Review issue** examines the recorded Issue against the latest remote `main`, records findings and evidence, and asks numbered **Questions** with a recommended answer when a decision is missing. Reviewing alone never edits GitHub, opens a pull request, or implements code. Close and Update apply exactly the reviewed payload after an explicit confirmation and freshness check; a changed Issue or main commit requires re-review.

**Implement** is available for ready findings with no pending question round. It requires an Orchestrator Model and a Subagent Model, both chosen from supported Provider, Sign-in, model, and option combinations, and a repository runtime with at least one required check. Implementation is explicit authorization and does not require `ready-for-agent`, but the open-Issue, native-blocker, runtime-readiness, per-Issue claim, active-run, and open-PR guards still apply. Issue implementation publishes one PR and one completion comment after the host runs the repository-owned required checks; it keeps the Issue open with `Refs #<n>` and never merges or deploys. See [ADR 0170](docs/adr/0170-issue-verification-sessions-precede-reviewed-actions.md) and [ADR 0176](docs/adr/0176-one-issues-browser-and-shared-repository-settings.md).

Each repository also has **Repository settings**, shared by Issue work and Saved tasks: base branch, runtime requirements and checked image readiness, required checks, execution deadline, and saved model/Sign-in defaults. Repository settings are not a runnable or scheduled task. Saved tasks may override the shared values, and every run records its exact effective configuration, so later edits never change active work. Settings and run progress live in the Factory Host's SQLite database; active workspaces remain under `/opt/sandbox-dashboard/.data/automations/`.

### Saved tasks

**Automations → Saved tasks** keeps reusable manual, scheduled, and non-Issue work and its run history. Author tasks in a Development Sandbox with a repository-scoped registration credential, or manage them in the dashboard:

```bash
modal-sandbox automations register task.json
modal-sandbox automations check <task-id>
```

Registration saves a draft and requests a host check; `check` repeats it. The Factory Host builds the task image from the pinned automation base image, runs tool checks inside it, and pins the checked revision's image digest. Schedules run daily in Asia/Kolkata; enabling a task never starts it immediately. A single worker runs one task at a time, applies one deadline across model attempts, pauses the budget for Awaiting Input, and supports explicit cancellation and resume.

Automation runs lease Sign-ins from the same store as sandboxes, managed on the **Providers** tabs. A task names a Sign-in for each model or leaves it on automatic. Codex and Claude runs take an exclusive lease on one Sign-in; Antigravity and OpenCode runs take a shared lease. The OpenCode key is staged only to the run container and is never returned to the browser. OpenCode Go · DeepSeek V4.1 Flash 1214 is available in Review issue, Orchestrator, and Subagent model choices with `low`, `high`, and `max` variants. A required Provider that has no Sign-in to lease for a busy, not-ready, held, or unconfigured reason makes the run wait, queued with the reason, and retried. A named Sign-in that is missing or being removed ends the run and records the reason: a run-selected orchestrator or subagent model ends as needs decision, and the primary model of a fallback chain ends as failed. It never substitutes another Sign-in, Provider, or model.

Legacy tasks that used `issue_labels` to select a batch of Issues are migrated to keep their instructions, files, revisions, and history, but the labels are cleared and the task is paused. Label-selected batches are retired because they bypassed the one Issue review and authorization path; use **Issues** to review and implement Issue work.

For a reproducible offline check of the bundled T3 runtime, run `python sandboxes/scripts/verify_automation_runtime.py --build` and `python sandboxes/scripts/verify_automation_executor.py`. It uses protocol fixtures with network access disabled and makes no live provider requests; it does not verify live provider authentication. Factory Backend SQLite backup covers settings, task and run records, while recovery of active work also requires the persistent automation workspace artifacts and the referenced Docker images. See the [Automations dashboard guide](dashboard/README.md#automations) and [runtime recovery notes](docs/guides/deployment-backend.md#automation-runtime-and-recovery).

## Persistence and applications

Scaffold a new Next.js (and optional Expo) application locally with zero cloud prerequisites:

```bash
create-app my-app -y
```

To provision persistent PostgreSQL 16 and SeaweedFS S3 on a Linux VPS with Docker and wire cloud apps, configure `.env` with `FACTORY_HOST_SSH_HOST` and an explicit `FACTORY_HOST_SSH_KEY` (canonically `.secrets/resource_plane_ssh`):

```bash
modal-sandbox infra deploy --check-only
modal-sandbox infra deploy
modal-sandbox infra caddy --bootstrap --wildcard

create-db app-db
create-s3 app-assets
create-app my-app --github --provision-db
```

`create-db` and `create-s3` print connection details and write no files. For a scaffolded project, `create-app --github --provision-db` pushes and adopts the GitHub repository, then provisions database credentials into that project's `staging.env` in the Project Store, encrypted to the separate Staging Key; its local `.env` keeps localhost Postgres and SeaweedFS values. The Factory Host reads `staging_age_private_key` from Host Configuration, and factory-repository sandboxes receive it as `STAGING_AGE_PRIVATE_KEY`. It requires GitHub access, configured Git authorship, and the deployed Resource Plane. `create-app` never launches a sandbox. If the scaffold includes auth, run `modal-sandbox projects provision <repo> auth` on the Factory Host or in a sandbox launched for the `software-factory` repository; staging sign-up is open by default, and `--no-signup-open` with `--signup-email` closes it to the allowlist.

Every SSH command to the Factory Host checks its key strictly. **First time on a new machine or sandbox**, make sure the key is pinned: run `modal-sandbox host pin` once (it shows the fingerprints and writes nothing until you confirm; the pin is stored in the Factory Config Store on the Factory Host, so other machines read it from there), then `modal-sandbox doctor credentials` to see each credential name and its `set`/`unset` state, whether the admin token is accepted, and the host key state (never a value; the map is in [AGENTS.md](AGENTS.md#factory-host-credentials)). On a Factory Host the operator may instead confirm the fingerprints and save the connection under Settings → Connections → Factory Host; that saved pin is authoritative for the host and factory-repository sandboxes. Run `modal-sandbox doctor credential-locations` to find Resource Plane credentials outside `staging.env` and Builder databases left on existing apps; it prints names only and writes nothing. For the Staging Key rollout, enter the key in Host Configuration, deploy S6 and S7 together, run `modal-sandbox host migrate-staging-key` on the Factory Host to review the dry run, then add `--apply`, relaunch sandboxes, and review the credential-locations report. Keep the old Age key in Host Configuration through the rollback window; retiring it is the operator's decision. Without a pin, SSH commands stop before connecting and name `modal-sandbox host pin`. See the [CLI reference](docs/guides/cli.md#factory-host-ssh-key-and-credentials-check-modal-sandbox-host-modal-sandbox-doctor).

Use [Resource Plane deployment](docs/guides/resource-plane-deployment.md) for SSH, local development, Caddy, and backups. Use [application creation and deployment](docs/guides/applications.md) for template options, cloud prerequisites, wildcard HTTPS, redeployment, and teardown.

Other installed commands include `push-repo-env`, `pull-repo-env`, `deploy-app`, `modal-sandbox state <migrate|import-decisions|backup|restore>`, and `modal-sandbox infra <deploy|dashboard|deployer|dashboards|caddy>`. `deploy-app` deploys a GitHub repository with `--repo <name>` and optional `--branch`, pulling the GHCR image built by the synced `web` workflow; `--commit <sha>` pins the deployment to the exact commit verification checked, and `--build-on-host` selects the host-build fallback. Rollback selects an earlier GitHub ref whose image remains retained. `create-app --deploy` requires `--github` so the repository is pushed first. If a committed scaffold fails during GitHub creation, push or registration, `create-app <name> --github --resume -y` verifies and reuses it and repeats only those steps, without regenerating project files. A Factory Project linked to **Vercel hosting** instead deploys one selected commit on request from the Factory Dashboard, and `projects verify` then reports its Factory Host deploy and health steps as skipped ([ADR 0196](docs/adr/0196-vercel-hosting-deploys-only-when-requested.md)). `push-repo-env` refuses to put a Resource Plane credential in a config file outside `staging.env` when it targets the configured Resource Plane host or, for `DATABASE_URL`, carries the `sslrootcert=ca.crt` marker; external database URLs without the marker still pass. The [CLI reference](docs/guides/cli.md) describes their options.

Factory Projects are registered in the Factory Host's Project Store at `projects/<repo>/features.yml` inside `factory.db`, where the manifest records the Factory Features a project has adopted, each with its version and verified commit. The Project Store also holds Comparison Reports, Pending Decisions, and project environments as age ciphertext. The dashboard's Projects page shows the seven-step Project Adoption Workflow and publishes the packaged `adopt-project` skill at the bottom, and the guided skill can run the same workflow from a Development Sandbox. Adopt an existing repository explicitly with `modal-sandbox projects connect <repo>`; a GitHub repository newly created through the App Scaffolder enrolls automatically. `create-app` records locally verified features (`web`, `styling`, and `mobile`, `agent-skills` as selected) only when the starter matches its immutable `app-template/v<VERSION>` tag and the install, installed-version/URL, payload-file, typecheck, build, and default-branch checks pass. Database and authentication remain pending until the printed `modal-sandbox projects verify <repo> <feature>...` command passes the staging deploy and health gate from the operator machine, Factory Host, or a sandbox launched for the factory repository (project sandboxes are refused). A scaffold depends on the factory's packages by GitHub Release URL under `@repo/*` (no registry or token), so `pnpm install` needs github.com; `--auth` requires `--db`. A saved inventory retry receipt makes `create-app` return status 2; use the printed `modal-sandbox projects retry <receipt>` command to complete only that update. `modal-sandbox projects provision <repo> <feature>...` creates a connected project's Resource Plane database, bucket or authentication settings and records their Staging Credentials in `env/<repo>/staging.env` of the Project Store, which sandboxes never receive and `deploy-app --repo` reads using the separate Staging Key. Global Age recipient overrides do not apply to this file. The guided skill may run the command from any Development Sandbox: the CLI sends it to the Factory Backend, and the Resource Plane admin token stays on the host. See the [CLI reference](docs/guides/cli.md#projects-provision). `modal-sandbox projects status <repo> [--dir <path>] [--json] [--offline]` is the one read-only starting report: it prints the installed instruction contract, recorded features, GitHub default branch, local checkout, installed packages, payload check, and the deployed app's state and health (Factory Host or Vercel, including the latest Vercel deployment's commit, state, URL and `/api/health`), naming the source of each and printing `unknown` for a fact it cannot read. `modal-sandbox projects sync <repo> [--dir <path>] [--check] [--overwrite <path>]...` copies the payload files (Dockerfile, compose files, workspace file, Drizzle config) of the factory packages a project has installed into its checkout, never on install; `--check` changes nothing and exits non-zero when a file differs or is missing. Sync never silently replaces a project's own file: an existing file that differs from the factory's and does not start with the "Factory-owned" header stops the run before anything is written and is named (`--check` lists it as `not-factory`); move the project's own content into its own file and run sync again, or pass `--overwrite <path>` for each file to replace it (see the [CLI reference](docs/guides/cli.md#projects-sync)). `modal-sandbox projects detect <repo> [--json]` reads the default branch without writing anything and lists the services its code uses (a recognized client library declared and imported by non-test source), the adopted features, and stale or behind entries; `modal-sandbox projects verify <repo> [feature...]` runs from the operator machine, Factory Host, or a sandbox launched for the factory repository (project sandboxes are refused): it checks out the default branch head, installs with the project lockfile (pnpm 12 or npm 11), runs typecheck and production build, confirms payload files match, deploys the exact checked commit with `deploy-app` (or reports deploy and health as skipped for a Vercel-hosted project), requires `/api/health` resource checks for the selected features, and records installed versions plus `mobile`/`agent-skills` presence-marker versions and `verified_commit` after success. The gate does not run project tests. The Clean-Room Run is frozen by [ADR 0144](docs/adr/0144-a-factory-project-carries-a-portable-core-and-runs-without-the-factory.md) and appears as `clean-room SKIPPED frozen (ADR 0144 amendment)`; Docker is no longer required. A failed manifest write saves a retry receipt (see the [CLI reference](docs/guides/cli.md#projects-verify)); `modal-sandbox projects compare areas|save|show|decide|check|file` stores the private Comparison Report of a project's own implementations against the factory's, with the operator's decision on each proposal, in the Factory Host's Project Store at `projects/<repo>/comparison.yml`: `areas [--json]` prints the fixed checklist, `save <repo> <report-file>` validates a YAML or JSON report (at most five proposals, a declined proposal is refused if proposed again) and writes it conditionally, `show <repo> [--json]` reads it back, `decide <repo> <proposal-id> declined|deferred` records the operator's decision and never runs inside a sandbox, `check <repo> <proposal-id>` composes the public Project Absorption Proposal from the stored proposal and refuses it if it contains the project's name, text copied from the project's default branch (a line of 40 characters or a run of 8 words not also in the factory's public repository) or any secret value from the project's environment files, and `file <repo> <proposal-id> [--confirm <sha256>]` re-checks it, prints the exact text and its sha256, files it as a new public issue on the repository named in `distribution.repository` only when `--confirm` matches, records the filing, and runs in a sandbox only through the guided skill's backend path (see the [CLI reference](docs/guides/cli.md#projects-compare) and [ADR 0142](docs/adr/0142-the-factory-absorbs-better-practices-from-the-projects-it-connects.md)); `modal-sandbox projects preview` and `approve` show and record the exact adoption text before provisioning; `modal-sandbox projects import` is the one-time import of the old `projects/`, `env/`, and `decisions/` files into the host stores; `modal-sandbox projects migrate-manifests` is the explicit one-time command that rewrites legacy `app-template` entries into the feature entries (`web`, `database`, `auth` and so on) of `app-template/features.json`. See [ADR 0135](docs/adr/0135-app-template-as-separately-versioned-factory-features.md), [ADR 0138](docs/adr/0138-connecting-an-existing-repository-to-the-factory.md) and [ADR 0181](docs/adr/0181-project-adoption-and-project-absorption-replace-connection-and-absorption.md) for details.

For help choosing the right skill to create, adopt, run, inspect, modify, maintain, or deploy a Factory Project, see the [Factory Project workflow guide](docs/guides/project-workflows.md). The shared [`current-state` skill](https://github.com/YoungMahesh/software-factory/blob/main/sandboxes/shared/skills/current-state/SKILL.md) shows a deployed project's website as desktop and mobile screenshots without changing it. For the full manual sequence, see the [guide to adopting existing projects](docs/guides/connecting-projects.md). The shared [`adopt-project` skill](https://github.com/YoungMahesh/software-factory/blob/main/sandboxes/shared/skills/adopt-project/SKILL.md) follows the same Implementation Comparison, approval, integration, and post-merge verification flow.

## Verification and documentation

Ensure `.venv` is activated (`source .venv/bin/activate`) and `pnpm install` has been run at the repository root. Then run the developer checks from the repository root:

```bash
pnpm check                        # affected: checks and test files the branch's changes reach (origin/main; --base REF changes it)
pnpm check --all                  # complete: every check, each run once (use for broad or uncertain changes or the check runner)
pnpm check --regular              # affected regular-tier checks only
pnpm check --on-demand            # affected on-demand checks only
pnpm check --on-demand dashboard  # the named on-demand checks or subsystems, in full
pnpm check dashboard              # focused: the named subsystems (sandboxes, scripts, docs, dashboard, dashboard-deployer, resource-plane, app-template) or check ids, both tiers, in full
pnpm check --list                 # the declared checks, their tier and paths, and what the current change selects
zensical serve              # documentation preview, run by hand
```

Each declared check has a tier ([ADR 0187](docs/adr/0187-developer-checks-and-prepared-test-run-builds.md), amended 2026-12-15; the declarations are in [`scripts/checks/registry.mjs`](scripts/checks/registry.mjs)). **Regular** checks cover inexpensive logic, contract checks and typechecks: the sandbox suite without its on-demand sections, and the Factory Dashboard and Deployment Dashboard tests and typechecks. **On-demand** checks cover the native T3 journeys, the shipped automation runtime image, the documentation and dashboard builds, Resource Plane, and the App Template packages and integration suite. By default `pnpm check` selects affected checks from the branch and working tree against the merge base with `origin/main` (`--base` changes the base): it follows imports, path literals, conftest fixtures and declared reads to the tests they reach, narrows the Python and `scripts/` Node checks to the reached test files, and runs whole-project checks whose paths changed. A changed code file with no reached dependent widens to its subsystem, an unowned file with no specific dependency widens to every check, and shared configuration or the check runner selects every check in full. The run prints why each check was selected and any widening; a file outside every subsystem is listed as not covered. `pnpm check --regular` and `pnpm check --on-demand` restrict affected selection to one tier; naming a check or subsystem runs it in full. A check reports `COVERED` only when another selected check confirmed in the same run that it executes its covering tests. Checks run concurrently up to `--jobs` (default the CPU count, at most 4); checks that share a resource, such as the sandbox suite or the App Template packages, run in turn. Every run ends with an `On-demand tests:` line that names each on-demand check with its time, or `On-demand tests: none (0s).` The complete run covers the sandbox Python suite, the Node tests of `scripts/`, the strict documentation build, the Factory Dashboard, Deployment Dashboard and Resource Plane tests, typechecks and builds, and the App Template packages and integration suite. The sandbox suite already runs the dev runner's Node tests and the documentation contracts, so those report `COVERED` in complete mode. The Docker steps pull through an empty Docker configuration (`.cache/checks/docker-anonymous`), so the operator's Docker login cannot change their result. While the Clean-Room Run is frozen ([ADR 0144](docs/adr/0144-a-factory-project-carries-a-portable-core-and-runs-without-the-factory.md) amendment), the sandbox suite leaves its real-Docker test file out by name, and the check output names it. A check is **incomplete**, not passed, when a declared prerequisite is missing (Docker, pnpm 12.25.1 for the App Template, the `.venv`, or installed dependencies) or when a test is skipped, because a skipped test is missing evidence. The exit status is 0 when every check passed, 1 when one failed and 2 when one is incomplete. Each check's output is kept in `.cache/checks/`.

`pytest` runs the sandbox Python suite with four worker processes and work stealing (`pytest-xdist`, included in the `dev` extra). Use `pytest -n 0` for a serial run or debugging, and override the worker count with `-n 2` on smaller machines. For a focused module, use `pytest -n 0 sandboxes/tests/test_standards.py` to avoid worker startup overhead. Docker and native T3 integration checks still run when their tools are available; parallel execution does not exclude them.

The Device Sign-in browser workflow check starts an isolated local dashboard with synthetic API responses and verifies discovery, approval, login callbacks, replacement, cancellation, sign-out, removal, and mobile layout. It needs an installed Chromium executable: `pnpm --dir dashboard/apps/web exec node scripts/verify-device-sign-ins.mjs --browser /path/to/chromium`. Add `--screenshots /path/to/output` to retain desktop/mobile images. It does not use real Connect or OpenAI credentials.

The Issue workspace browser workflow check uses the same isolated dashboard with synthetic Issues snapshot, Issue, review, and implementation responses to verify internal SVG-node navigation, keyboard focus, Back to Issues repository restoration, single-Issue refresh, Review issue start/findings/reload rendering, reviewed actions, implementation progress, and not-found/access-denied rendering: `pnpm --dir dashboard/apps/web verify:issue-workspace --browser /path/to/chromium`. Add `--screenshots /path/to/output` to retain desktop/mobile images. This is a manual check, not a CI job, and it does not contact GitHub.

The live automation E2E check runs one real Issue journey through an isolated Local Factory: `pnpm --dir dashboard/apps/web verify:automation-e2e --browser /path/to/chromium`. It needs live GitHub access (`GH_TOKEN` or `GITHUB_TOKEN`), a verified OpenCode Go key (`OPENCODE_GO_API_KEY`), Docker, the automation base image, and a reusable fixture repository (default `$GH_ORG_NAME/automation-e2e-fixture`). The browser refreshes Issues, opens a unique test Issue, reviews it with OpenCode Go · DeepSeek V4.1 Flash `max`, answers any questions, and starts implementation with the same model for both roles. Passing requires one fixed pull request, one completion comment, the repository-owned check passing, a real T3 subagent recorded at the same model and `max` variant, and the completed publication surviving a reload. It provisions a temporary data directory and worker, and on success closes the test Issue and PR and deletes the branch; on failure it retains the Issue, PR, logs, and screenshots. Add `--screenshots /path/to/output` to retain images or `--keep-artifacts`/`--keep-data` to inspect a passing run. This is a manual live check, not CI, and it spends live inference and GitHub quota. The Factory Dashboard **Testing** page runs the same live Issues journey as a persistent Test Run with a recorded video, through the Testing Worker described in the [dashboard README](dashboard/README.md#testing-worker). Testing is live and consumes the same quota; see [ADR 0183](docs/adr/0183-test-runs-execute-on-a-dedicated-testing-worker.md). Before the journey starts, an execution preflight reports every missing prerequisite at once, and the dashboard runs as a prepared production build named by its inputs: an unchanged dashboard reuses that build, while every run keeps its own fresh state. The report's `preparation` says whether the build was reused, and its `timings` separate preflight, setup, execution and cleanup time ([ADR 0187](docs/adr/0187-developer-checks-and-prepared-test-run-builds.md)).

Every fresh Development Sandbox runs the same shared repository bootstrap as Issue verification: `pnpm install` or `npm install` from the lockfile/package manifest, plus the `requirements.txt` install into `.venv` with `uv` when launched with `--modal`. For the factory repository those requirements include the documentation dependencies. Host verification always requests the Python part of that declaration explicitly. Host preparation stages use a disposable executable home directory for downloaded package-manager versions, while keeping `/tmp` non-executable. `--modal` still requires valid `MODAL_TOKENS`. Existing or resumed sandboxes can install the current requirements manually. Inside a sandbox, `check-sf --context` (or `check-sf --json`) reports the launch, current worktree versus main checkout, selected Python environment, preview port, credential sources, and persistence boundaries without installing or contacting anything; see [AI tooling](docs/guides/ai-tooling.md#sandbox-orientation-report).

The [documentation homepage](docs/index.md) links the guides and architecture references. [Testing policy](testing.md), [Contributing](CONTRIBUTING.md), [security policy](SECURITY.md), [code of conduct](CODE_OF_CONDUCT.md), and [ADRs](docs/adr/index.md) describe project practices and decision history.

For every PR, follow the [PR evidence policy](https://github.com/YoungMahesh/software-factory/blob/main/.agents/skills/pr/SKILL.md#pr-evidence-policy) for UI screenshots, Before/After code logic flowcharts, and missing-evidence notes.

### Google Drive usage backups and restore

Factory Settings → Backup & Transfer connects one Google Drive account for the Factory Host. Create a Google Cloud OAuth **Web application** client, add the redirect URI shown in the card, then paste its client ID and secret and press **Connect Google Drive**. Only the `drive.file` scope is requested. The Factory Backend keeps the refresh token, OAuth client secret, and recovery passphrase age-encrypted with `<state_root>/.drive-backup.key`, so a copy of `factory.db` alone cannot reach Drive or open a backup.

The backend writes a complete age-encrypted T3 usage snapshot to the dedicated **Software Factory Backups** folder every day at 03:00 UTC, catches up after downtime, retries temporary failures, and keeps the newest 30 successful snapshots. **Back up now** runs the same path manually. A failed attempt never removes an older snapshot. **Show recovery passphrase** displays the operator copy to save in a password manager; it is the copy that survives losing the host.

**Restore T3 usage** accepts a Drive archive or an uploaded `.tar.gz.age` file and its recovery passphrase. It validates the whole archive, shows a summary, and pauses usage uploads until you confirm or cancel. A cancelled or invalid archive leaves the current usage store untouched. This protects T3 usage records only; full Factory Host recovery still uses `modal-sandbox state backup`/`restore` and the guides linked above. See [ADR 0172](docs/adr/0172-off-host-t3-usage-backups-in-google-drive.md).

### Credentials Transfer and state backup

Factory Settings → Backup and Transfer offers an encrypted **Credentials Transfer** for Connections and the Antigravity and OpenCode Sign-ins. Re-enter the dashboard password and choose a passphrase of at least 12 characters. Import verifies items independently and reports failures without storing those items. Remove successfully moved Antigravity Sign-ins from the source Factory. The Factory Host connection is host-specific and is not transferred; verify its fingerprints and SSH access on the target Factory. Codex and Claude Sign-ins are not part of the transfer; sign them in again on the target Factory. Device Sign-in provider credentials stay on their selected T3 hosts. Device management keys/sessions belong to protected Factory state backups, not Credentials Transfer. Generated callback secrets stay with each Factory Backend.

For a move, import credentials first, refresh the Repository Catalog, then import the secret-free Settings Export. Keep the encrypted file private and send its passphrase separately.

`modal-sandbox state backup --output ./factory-backup.db` writes mode 0600 (along with a companion `.t3-usage.tar.gz` archive when `t3-usage/` exists beside `factory.db`) and warns that the unencrypted database contains credentials. Use `modal-sandbox state backup --output ./factory-backup.age --encrypt` for an age-encrypted backup; it prompts privately and confirms the passphrase. Restore with `modal-sandbox state restore --input ./factory-backup.age --yes`. For automation, `--passphrase-file /path/to/private-file` selects the passphrase (and implies encryption for backup); otherwise `FACTORY_BACKUP_PASSPHRASE` or a hidden prompt supplies it. No passphrase is accepted as a command-line value.
