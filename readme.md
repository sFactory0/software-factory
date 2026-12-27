# Software Factory

Provision development sandboxes on Modal, Docker Cloud, or NVIDIA OpenShell, manage persistent PostgreSQL and S3 resources, and scaffold applications from a shared starter template.

| Subsystem | Purpose |
| :--- | :--- |
| `sandboxes/` | Python CLI, Factory Backend, independent Deployment Backend, images, snapshots, and deployment tools |
| [`installer/`](installer/README.md) | Linux x64 installer, `software-factory` launcher, and Local Factory Compose stack |
| [`landing/`](landing/index.html) | Static public landing page with the installation link, purpose, and features |
| [`dashboard/`](dashboard/README.md) | Next.js 16 / React 19 Factory Dashboard and same-origin BFF proxy fronting the Factory Backend |
| [`dashboard-deployer/`](dashboard-deployer/README.md) | Independent Next.js Deployment Dashboard for Core Factory Stack, Resources Dashboard, Factory Docs, and Preview Factory upgrades |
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

The Core Secrets Stack (`secrets-stack/`) keeps each repository's env files, prompts and scripts outside the Core Factory Stack: a Vercel-hosted Secrets Dashboard, a host-side Secrets Store API and its own SQLite file. See [secrets-stack/README.md](secrets-stack/README.md) and [ADR 0241](docs/adr/0241-core-secrets-stack-and-secrets-store.md).

## Install on your computer

Install a **Local Factory** on a Linux x64 computer with one command. It needs **Docker Engine with Compose v2** and internet; you need no Node, Python, Git, or `.env`:

```bash
curl -fsSL https://raw.githubusercontent.com/YoungMahesh/software-factory/main/installer/install.sh | bash
```

The installer starts the same Factory Backend and Factory Dashboard images the Factory Host runs, with both services bound to `127.0.0.1`, then opens `http://127.0.0.1:3000/setup`. Connect Modal, a GitHub Organization Connection (create or import a GitHub App), and Provider Sign-ins there; no GitHub token is needed. Credentials stay on your computer, and Development Sandboxes still run on Modal. The `software-factory` launcher starts, stops, upgrades, and diagnoses the stack; the [Local Factory guide](docs/guides/local-factory.md) covers the full lifecycle, data, backup, tunnel, and troubleshooting. The [installer README](installer/README.md) and [landing page guide](docs/guides/landing-page.md) describe the installer and what the landing page publishes.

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

`pnpm run dev` checks your tools (the *doctor* report), creates `.venv` and installs the backend (skipped while `pyproject.toml` is unchanged), starts the Factory Backend on `127.0.0.1:8000` and the Factory Dashboard on `127.0.0.1:3000` (the next free port when one is taken), waits for `/health`, and prints the dashboard URL and login. Press `Ctrl+C` to stop both. Configure Modal, GitHub, and Provider Sign-ins in the browser. The Setup page's checklist lists any provider CLI the doctor could not find and what it blocks.

- **Data directory**: `~/.software-factory/` (mode `0700`), or `FACTORY_DATA_DIR`. It holds `factory.db`, the generated login (`login.json`, mode `0600`), and downloaded tools. It must be outside the repository, and git worktrees share it.
- **Factory Host stacks**: each stack sets `FACTORY_INSTANCE_ROLE` (`live` for the Production Factory, `staging` for the Preview Factory) and `FACTORY_DATA_DIR` (that stack's `.data` directory) explicitly. Neither has a default, so a stack with either unset refuses to start. The Production Factory keeps `/opt/sandbox-dashboard/.data` until its cutover, and the Preview Factory's data is `/opt/factory-preview/.data`.
- **Login**: a random Basic Auth pair is generated on first run and reused afterwards. Set `WEB_UI_USERNAME` and `WEB_UI_PASSWORD` to use your own.
- **Ports**: `FACTORY_BACKEND_PORT` and `FACTORY_DASHBOARD_PORT` pin the ports. The backend binds to loopback only.
- **Tools**: *required* are Python 3.11+, Node, and `git`. `codex` and `claude-code` are pinned workspace dev dependencies installed by `pnpm install`, and `sops` is downloaded into the data directory with a checksum. `antigravity` (Linux x64 only) and `opencode` are detected; when missing, the report says how to install them and their features stay gated.
- **External downloads**: [`downloads.yaml`](downloads.yaml) is the registry of official image and archive sources. Before a large download, run `python sandboxes/scripts/check_downloads.py --id <id>`; a slow or broken source is reported to the operator rather than replaced with an untrusted mirror. See [`docs/agents/downloads.md`](docs/agents/downloads.md).
- **Platforms**: Linux x64, macOS, and WSL2. Native Windows is not supported.
- **Limits**: a `localhost` backend has no address a sandbox or device can call back to, so GitHub App repository access, Trusted Device access, and any other feature that reads `FACTORY_PUBLIC_URL` need the optional Cloudflare tunnel. Deploying a Factory Host from the dashboard is not available locally.

`pnpm run dev -- --doctor` prints the report and exits, and `pnpm run dev -- --no-reload` starts the backend without auto-reload. `pnpm run dev:resources` starts the Resource Plane console, which `pnpm run dev` ran before the Local Factory. `pnpm run test:dev` runs the runner's unit tests.

A factory-repository agent can test the Factory Dashboard without the Basic Auth password by running `modal-sandbox agent-session start`, opening the returned one-time `login_url` in the T3 Code shared browser, and ending the workflow with `modal-sandbox agent-session end <workflow_id>`. Sessions last 30 minutes, renew automatically within the workflow deadline (at most eight hours), and keep existing password re-entry checks and operator confirmations; see [ADR 0232](docs/adr/0232-agent-sessions-for-autonomous-factory-dashboard-testing.md) and the [CLI reference](docs/guides/cli.md#agent-sessions-for-dashboard-testing-modal-sandbox-agent-session).

## Bootstrap Configuration

The root `.env.example` is for deploying a Factory Host. **Consumer Deployment Mode** (`FACTORY_DEPLOYMENT_CHANNEL=official-release`, normally installed or updated through `modal-sandbox onboard`) uses the public **Official Release Channel** and needs no `GH_TOKEN`, `GH_ORG_NAME`, `GHCR_TOKEN`, registry login, or GitHub App for deployment; it needs the dashboard login, App Base Domain, explicit SSH host/key, DNS certificate token, and temporary Cloudflare Pages rollback credentials. **Source Deployment Mode** (the default contributor/fork path) keeps deployment `GH_TOKEN`/`GH_ORG_NAME` and optional private-image `GHCR_TOKEN` in root `.env` only for deployment workers. Factory Docs publishes to Vercel using the host-held Vercel connection, `FACTORY_DOCS_VERCEL_PROJECT_ID`, and a deployment configuration refresh. Runtime Connections and Provider Sign-ins are managed in the Factory Dashboard; their variable names are listed in `.env.example` only for a one-time import. The [credentials map in AGENTS.md](AGENTS.md#factory-host-credentials) says what each Factory Host credential is for, where it lives, and who may hold it, and `modal-sandbox doctor credentials` prints each name as `set` or `unset` without a value. A Local Factory needs no root `.env`.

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

`--backend modal` is the default. `--backend openshell` runs the same published environment image on a qualified Linux x86_64 Trusted Device and starts T3 Code inside the sandbox. All three backends pull that image by digest from one public Docker Hub repository; it is published ahead of use by the manually dispatched **Development Sandbox Environment Image** workflow (`modal-sandbox openshell reference` prints the reference a launch pulls), which builds once and pushes directly to Docker Hub using the repository's `DOCKERHUB_USERNAME` and `DOCKERHUB_TOKEN` secrets, and a launch refuses until that revision's image is published ([ADR 0201](docs/adr/0201-one-published-environment-image-for-all-development-sandboxes.md), [ADR 0221](docs/adr/0221-docker-hub-is-the-only-published-environment-image-registry.md)); the Factory Dashboard's Fresh Launch dialog offers the same backend choice, plus a device for OpenShell. OpenShell is initially limited to the repository, browser, T3, and Modal tooling layers: VM, XFCE, React Native, SOPS, snapshots, and Modal Profiles remain Modal-only and are refused with a clear message. Provider access matches Modal: Antigravity accounts and the OpenCode Go, Exa, and Context7 keys arrive from the Factory Host, and the launch leases an eligible Sign-in for Codex and Claude (the automatic choice, or the Sign-in you name), stages it into the sandbox, and saves rotated credentials back at termination; without an eligible Sign-in, T3 offers manual sign-in. The Fresh Launch dialog shows the Provider Plan ([ADR 0206](docs/adr/0206-openshell-sandboxes-attach-provider-credentials-through-a-provider-plan.md)). On every backend — Modal, OpenShell, and Docker Cloud — private repositories are read and written through the Factory's **GitHub Organization Connection** configured in **Factory Settings → Connections**; each sandbox receives only a one-repository **Launch Capability**, never the App key, a broad `GH_TOKEN`, or a long-lived token, and a push still follows the repository's branch protection; the exchanged installation token writes code, workflow files, issues, and pull requests and can dispatch workflows manually in that repository, while repository workflows run only by manual dispatch (`workflow_dispatch`) with no automatic or scheduled trigger ([ADR 0179](docs/adr/0179-github-workflows-run-only-by-manual-dispatch.md), [ADR 0202](docs/adr/0202-development-sandboxes-read-one-repository-through-a-factory-github-app.md), [ADR 0219](docs/adr/0219-github-organization-connection-replaces-runtime-pats.md)). Launches and cancellation use Tailscale SSH from the Factory Host, and the Dashboard keeps the complete redacted transcript across a refresh ([ADR 0205](docs/adr/0205-trusted-devices-connect-and-run-commands-over-tailscale.md)). Readiness (Linux x86_64, running Docker, OpenShell CLI, Landlock, Tailscale SSH) appears under **Factory Settings → Devices**. `modal-sandbox workstation` prints the Workstation Context (`--json` for the machine-readable document) that every agent receives: kind, backend, isolation, parent device, repository, Image Manifest revision, capabilities, and access.

`--backend docker` launches a Docker Cloud Sandbox managed by Docker's Agentic Platform, with no Trusted Device. Sign in with Docker once in **Factory Settings → Connections**; the Factory Host keeps that Docker Connection, refreshes it, and never delivers it to a sandbox. The launch pulls the same public Docker Hub environment image by digest as Modal and OpenShell, starts T3 Code in the sandbox, and reuses the Provider Plan and the repository-scoped Launch Capability; Modal, OpenShell, and Docker Cloud launches all use a one-repository Launch Capability and never receive a broad `GH_TOKEN` ([ADR 0206](docs/adr/0206-openshell-sandboxes-attach-provider-credentials-through-a-provider-plan.md), [ADR 0202](docs/adr/0202-development-sandboxes-read-one-repository-through-a-factory-github-app.md), [ADR 0219](docs/adr/0219-github-organization-connection-replaces-runtime-pats.md)). Every Docker sandbox deletes itself 24 hours after launch: the Fresh Launch dialog states the deadline before you confirm, the Sandboxes list shows it while the sandbox runs, there is no renewal, and unpushed files are lost. `--docker-size micro|small|medium|large|xl` picks one of Docker Cloud's CPU and memory pairs for that launch. The built-in **Docker Cloud size** Host Default is `medium` (4 CPU / 8 GiB), the supported size for a complete `pnpm check` and Next.js builds; `small` (2 CPU / 4 GiB) can OOM-kill builds (exit 137). All five sizes remain selectable, a saved Host Default overrides the built-in default, and a running sandbox keeps the size it started with. A Docker sandbox also takes the T3 Connect link, the T3Code Pairing Links modal, and View context like a Modal sandbox. Snapshots, pause and resume, local Docker sandboxes, and cross-backend migration are not offered ([ADR 0210](docs/adr/0210-docker-cloud-sandboxes-are-a-third-sandbox-backend.md)).

With `--vm`, `--memory N` sizes the swapfile to 2 x N GB (2 GB by default); VM RAM is burstable up to the VM memory limit saved under Factory Settings → Host Defaults (16 GB by default).

Standalone launches (`--name`) require only `modal setup`. Repository launches (`--repo`) use the saved **GitHub Organization Connection**; a broad `GH_TOKEN` or `GH_ORG_NAME` is never copied into a sandbox. These direct launches are contributor-only; configure their host settings using the [local development variables](docs/reference/environment.md#local-development-and-migration-seeds) and **Factory Settings → Connections**. The root `.env.example` is for Factory Host deployment.

The launcher authorizes the public key in [`sandboxes/shared/ssh-key.pub`](sandboxes/shared/ssh-key.pub) and configures SSH to look for `~/.ssh/modal-sandbox`. The repository ships the maintainer's public key only (no private key), so generate your own pair and update `sandboxes/shared/ssh-key.pub` before connecting over SSH (or use `modal shell <sandbox-id>` directly):

```bash
ssh-keygen -t ed25519 -f ~/.ssh/modal-sandbox
cp ~/.ssh/modal-sandbox.pub sandboxes/shared/ssh-key.pub
chmod 600 ~/.ssh/modal-sandbox
```

For dashboard launches, save your sandbox SSH public key in Factory Settings → Host Defaults. No image rebuild is needed. Direct contributor CLI launches use the tracked file.

Each launch creates an instance such as `dev-box-a1b2c3d4`. Use the **printed SSH alias**, including the generated suffix, rather than the requested app name. Standalone workspaces live at `/root/<instance-name>`; repository workspaces use `/root/<repo>`. New sandboxes have a 24-hour maximum lifetime and a 24-hour idle timeout (equal on purpose; see [ADR 0133](https://github.com/YoungMahesh/software-factory/blob/main/docs/adr/0133-sandbox-idle-timeout-equals-lifetime.md)); the dashboard countdown uses the recorded timeout for each sandbox.

Cloudflare application ingress requires `CLOUDFLARE_TUNNEL_TOKEN` and a tunnel route configured for port 3000. Without a token, startup skips the tunnel (use `ssh -N -L 3000:127.0.0.1:3000 <alias>` for local forwarding). `MODAL_SANDBOX_TUNNEL_DOMAIN` controls only the displayed hostname; it does not provision DNS or a tunnel. T3 Code has a separate Modal HTTPS endpoint.

The Factory Dashboard's **Launch Fresh Sandbox** form offers **Automatic** for each Provider with a saved Sign-in, which marks manual sign-in when no Sign-in can be leased, or **Select accounts** to check one or more Provider Accounts of Codex, Claude, Antigravity, or OpenCode. Each checked account is leased as its own Sign-in, shows the reason when it is not eligible, and becomes its own T3 provider entry in the sandbox. The first checked account in account order is the primary: it takes the default entry, the default CLI home, and the Writing Model. A checked account that cannot be leased when the launch starts stops the launch, releases what it took, and keeps the selections on the form. A Sign-in is leased when the launch starts, so opening the form reserves nothing. Sign-ins are host-wide: the Modal Profile choice does not change which Sign-ins appear, only where a Modal sandbox's working copy is written. The form does not show Modal SDK or SOPS switches: a fresh launch of the `software-factory` repository gets both toolings by default, while other repositories and standalone launches do not.

Launch success waits for repository dependency installation and sandbox startup to finish, with a ten-minute startup timeout. Startup failures are shown in the launch dialog. Dependency installation uses a 4 GiB Node.js heap ceiling so fresh launches can use Modal's burst memory; an explicit heap setting in `NODE_OPTIONS` takes precedence.

T3 Code setup defaults new threads to isolated Git worktrees when `defaultThreadEnvMode` is unset, preserving an explicitly configured mode. It also fills T3 Code's Auto-settle settings from the Orchestration Spec's `t3.auto_settle` block; the Built-in Default turns both switches off, and values already saved in a sandbox win. This repository also sets the worktree default in its root `t3.json`. See [AI tooling](docs/guides/ai-tooling.md).

See [setup](docs/getting-started/prerequisites.md), [quickstart](docs/getting-started/quickstart.md), and the [CLI reference](docs/guides/cli.md).

## List sandboxes

```bash
python sandboxes/scripts/manage_sandboxes.py --list
```

With no action, or with `--list`, the script lists the sandboxes of the active Modal Profile under the `software-factory` App. A default listing prints a `Profiles:` line naming each configured profile it leaves out. Pass `--profile all` to list every configured profile, and `--all-apps` to list every live App in the environment. Stopped sandboxes and stopped Apps are excluded from `--all-apps` listings. See the [CLI reference](docs/guides/cli.md#sandbox-listing).

## Check a sandbox by ID

```bash
python sandboxes/scripts/manage_sandboxes.py --check <sandbox-id>
```

`--check` is read-only. It asks every configured Modal Profile about the one sandbox ID, using only that profile's credentials, and prints JSON with `found`, `absent` (only when every profile reports the ID not found), or `inconclusive`. It never lists sandboxes, so only Modal's not-found answer to the per-ID lookup counts as absence; a profile list that cannot be loaded is inconclusive. The check never terminates a sandbox ([ADR 0238](docs/adr/0238-agents-never-terminate-sandboxes-they-did-not-create.md)). The exit status is `0` for found or absent and `2` for inconclusive. See the [CLI reference](docs/guides/cli.md#sandbox-check-by-id).

## Terminate listed sandboxes

```bash
python sandboxes/scripts/manage_sandboxes.py --terminate <sandbox-id-or-name>
```

`--terminate` and `--keep` act only on sandboxes the listing returns, matched by sandbox ID or instance name. If any target is not in the listing, the command exits `1`, names it, and terminates nothing, so a listed target in the same command is not terminated either. A termination that fails exits `1` and names the failed target. `--list` cannot be combined with `--terminate` or `--keep`, and `--terminate` cannot be combined with `--keep`; such a combination exits `2` and terminates nothing. Use `--check` to ask every profile about one ID; `--check` never terminates. See the [CLI reference](docs/guides/cli.md#terminate-listed-sandboxes).

## Snapshots

```bash
modal-sandbox --snapshot <sandbox-id> --snapshot-ttl 30 --terminate
modal-sandbox --from-snapshot <image-id> --name resumed-box
```

Snapshots preserve files, including any credentials written to the filesystem. Treat them as sensitive. Resumption skips repository cloning and package installation, so an older snapshot does not automatically acquire new dependencies. See [snapshots](docs/architecture/snapshots.md) and [secrets](docs/architecture/secrets.md).

In **Snapshots → Launch Sandbox**, the editable name starts with the recorded Source Sandbox name, without an added `resumed-` prefix. Older snapshots use a suggestion derived from their label. Snapshot launches that contain T3 Code choose Codex and Claude Sign-ins by the same rules as fresh launches and take new leases; they never inherit the Source Sandbox's leases. If no Sign-in is eligible, the sandbox can still launch for manual sign-in.

## Factory Backend

Set shared `WEB_UI_USERNAME` and `WEB_UI_PASSWORD`, the Bootstrap Configuration, and `FACTORY_HOST_SSH_*` in root `.env`. Vercel-hosted dashboards also need the two project IDs and the `https://api.<APPS_BASE_DOMAIN>` origin; Factory Docs needs `FACTORY_DOCS_VERCEL_PROJECT_ID` and a connected Vercel account in Factory Settings; see [ADR 0200](docs/adr/0200-dashboards-use-an-authenticated-host-api-and-saved-provider-snapshots.md) and [documentation deployment](docs/guides/deploying-documentation.md). For a consumer Factory Host, `modal-sandbox onboard` verifies and extracts the chosen Official Release and runs the full host deployment sequence with `FACTORY_DEPLOYMENT_CHANNEL=official-release` and no GitHub or GHCR credentials. In Source Deployment Mode, bootstrap **Deployment Backend** on the Factory Host from a clean, committed checkout with published GHCR images. Development Sandboxes never receive the shared Dashboard login; each launch receives one revocable credential limited to its own repository environment records. On a fresh Factory Host the full order is in [Fresh Factory Host order](docs/guides/cli.md#fresh-factory-host-order):

```bash
modal-sandbox infra deployment-backend bootstrap
```

Deployment Backend runs in its own Compose project at `/opt/deployment-backend`, with separate HTTP and job-worker containers, its own SQLite database, and immutable configuration snapshots. Set `DEPLOYMENT_BACKEND_URL=http://deployment-backend-api:8000` for host-container callers. For local development, tunnel host loopback port `18001` and use `DEPLOYMENT_BACKEND_URL=http://127.0.0.1:18001`. Modal credentials remain necessary for Development Sandbox operations; deployment control itself uses the Factory Host. The Core Deployment Stack upgrade writes `DEPLOYMENT_BACKEND_REVISION` and `DEPLOYMENT_BACKEND_FINGERPRINT` so the Deployment Backend reports the build and artifact fingerprint it runs; leave them unset for a manual bootstrap. Missing image builds and submitted Vercel dashboard or Factory Docs releases persist a durable waiting checkpoint and advance only on explicit **Refresh build status** / **Refresh deployment status** (or `modal-sandbox deployment refresh <kind> <job-id> --action build|deployment`); `modal-sandbox deployment` also lists the waiting checkpoint fields and no job polls providers while waiting ([ADR 0200](docs/adr/0200-dashboards-use-an-authenticated-host-api-and-saved-provider-snapshots.md)). The `deploy-core-factory-stack` skill records the Accepted Core Factory Stack Deployment with `modal-sandbox deployment accept dashboard <deploy-id> --evidence <file>` once its acceptance checklist passes, and `modal-sandbox deployment rollback dashboard <candidate-deploy-id>` restores that deployment after a release regression ([ADR 0233](docs/adr/0233-core-factory-stack-acceptance-drives-redeployment-and-rollback.md)).

In Source Deployment Mode, private GHCR pulls require a classic `GHCR_TOKEN` with `read:packages`; `GH_TOKEN` supplies GitHub repository and Actions access. Keep registry credentials in the worker configuration snapshot, outside the HTTP and dashboard containers. Image deploys transfer registry credentials through a protected temporary `.ghcr.env` that the host script consumes and deletes before starting Compose. Consumer Deployment Mode pulls only anonymously accessible digest-pinned Official Release images and needs no registry login.

**Factory Backend** runs on the **Factory Host** (`/opt/sandbox-dashboard`) backed by a host-local WAL SQLite database (`/opt/sandbox-dashboard/.data/factory.db`, moving to `/opt/factory-production/.data/factory.db` at the #765 Production cutover), serving the host API/CLI routes; the **Factory Dashboard** and **Deployment Dashboard** are hosted on Vercel, with no Factory Host dashboard web fallback. Prebuilt `:sha-<commit>` images are published on demand by the manual GitHub Actions workflow (`.github/workflows/images.yml`); `modal-sandbox infra <deploy|deployment-backend|dashboard|t3-host>` pulls those GHCR images by default and skips Docker builds on the VPS (pass `--local-build` to upload sources and build directly on the VPS for dirty local edits). `modal-sandbox infra deployer` is retired and refused with guidance to the Core Deployment Stack action and `modal-sandbox infra dashboards`; the Official Release manifest lists its 7 required images (five GHCR stack images and the two Docker Hub environment variants), omits `dashboard-web` (CI still publishes it for the Installed Local Factory only), and retires `deployer-web`. The installed Local Factory pulls `:latest`, promoted from a verified `:sha-<commit>` by the manual `.github/workflows/images-release.yml` workflow; promotion retags the built digest instead of rebuilding it. `modal-sandbox infra t3-host` pulls its pinned `software-factory-t3-host` image the same way.

For the Sign-in upgrade, deploy the Factory Backend first, refresh Caddy ingress with `modal-sandbox infra dashboard`, then upgrade CLI launchers. The Factory Backend's first start after the upgrade moves the existing Codex, Claude, Antigravity, and OpenCode Sign-ins into the Factory Host store (`factory.db`) and leaves the legacy tables in place for one release. Saved Modal Volume logins are not moved automatically; import them once per Modal Profile environment with `POST /api/sign-in-accounts/import-modal-volumes`. The retired `/api/<provider>-admin` routes are removed, so older CLI launchers must be upgraded with the backend. See [ADR 0214](docs/adr/0214-sign-ins-are-held-on-the-factory-host-and-leased.md).

**Settings → Providers → Codex → Device Sign-ins** requires Node.js 22+ on the Factory Backend (the Factory Host image supplies Node.js 24). It manages a separate Codex connection on each selected non-Modal T3 host in the saved T3 Connect account. Login runs on the target and its reusable credentials stay there; Device Sign-ins are outside the Sign-in store and keep their separate role. T3 Connect is the sole transport. The device must be online, and its new-client approval setting may require a one-time approval in T3. These are T3-managed ChatGPT connections, separate from standalone Codex CLI login and without Fast/Ultrafast speed options. Removing Factory management preserves the Codex login; signing out of Codex is a separate action. See [device Sign-in setup and removal](docs/guides/ai-tooling.md#device-sign-ins-on-non-modal-t3-hosts).

If upgrading from the retired Modal state volume (`factory-state-v1`), migrate records into SQLite before starting the host stack:

```bash
# Import JSON records from factory-state-v1 (or --from-dir <export>) into factory.db
modal-sandbox state migrate --volume factory-state-v1 --db-path /tmp/factory.db

# Online hot backup and integrity-checked restore (includes companion t3-usage archive when present)
modal-sandbox state backup --output ./factory-backup.db
modal-sandbox state restore --input ./factory-backup.db --yes

# Import existing Modal usage volumes across one or more profiles into the host store
modal-sandbox t3-usage import --volume t3code-usage-v2 --profile default --profile work

# Merge a preserved baseline and recovered directories into a verified archive
modal-sandbox t3-usage merge --baseline-dir /tmp/host-t3-usage --from-dir /tmp/recovered --output /tmp/recovered-usage.tar.gz
```

Before upgrading to the release that implements [ADR 0239](docs/adr/0239-retire-builder-and-model-fallback-from-the-core-factory-stack.md), run `modal-sandbox state settle-builder-workspaces` on the Factory Host. It pauses each enrolled fallback worker in a running sandbox and settles each running Factory App's T3 thread through the [ADR 0129](docs/adr/0129-removing-a-builder-workspace-settles-its-thread.md) removal path. It deletes no Factory App record, worktree, branch, repository or T3 project, and running it again changes nothing already done. The [CLI reference](docs/guides/cli.md#settle-running-factory-apps-state-settle-builder-workspaces) describes its output and exit status.

Deployment Dashboard shows each live target commit — Core Factory Stack (Factory Dashboard), Resources Dashboard, and Factory Docs — beside the latest `main` commit (hash, message, IST time, and commits behind). Page loads never contact GitHub; only a card's **Refresh from GitHub** button does, which refreshes all three, and the last successful lookup time is always shown. In Source Deployment Mode the Core Deployment Stack upgrade writes `GH_ORG_NAME` into the host `.env` for this and refuses to run without it; Consumer Deployment Mode requires no `GH_ORG_NAME` and reports Commit Comparison refresh as not configured when it is unset. The upgrade updates Deployment Backend only; the Factory Backend then releases and verifies the Vercel Deployment Dashboard.

Before deploying a release that retires `quota-cron`, upgrade the **Core Deployment Stack** to that release from **Factory Settings → Deployment → Deploy Core Deployment Stack** or the [upgrade procedure](docs/guides/deployment-backend.md#upgrades); **Deploy Core Factory Stack** then updates the Core Factory Stack in one click. An older deployment worker still requires the retired image and fails with `Workflow completed but GHCR manifest(s) remain missing` even after a successful build. The upgrade preserves deployment history and configuration snapshots; the subsequent Core Factory Stack deployment removes the old sidecar.

The [deployment guide](docs/guides/deployment-backend.md) gives bootstrap, one-click upgrades with the manual upgrade for recovery, encrypted backup/restore, migration from the legacy Modal controller, and explicit recovery for interrupted jobs. Deployment history and snapshots move together; execution stays disabled during import and restore. Recovery from a Factory Host outage uses SSH or the VPS provider's console.

The **Deployment Dashboard** shows durable `waiting` status and checkpoint fields for image builds and Vercel releases, with kind-scoped **Refresh build status** / **Refresh deployment status** actions ([Deployment Backend guide](docs/guides/deployment-backend.md#waiting-checkpoints-and-explicit-refresh)); waiting is not treated as an automatically active poll. You can run the Factory Backend and Next.js **Factory Dashboard** together with `pnpm run dev` (see [contributor Local development](#local-development)), or run the standalone **Deployment Dashboard** (`dashboard-deployer/`) locally (set `SANDBOX_CONTROL_PLANE_URL`, `DEPLOYMENT_BACKEND_URL`, `APPS_BASE_DOMAIN`, `WEB_UI_USERNAME`, and `WEB_UI_PASSWORD` in `.env` or the app's `.env`), or deploy the Factory Host and release the Vercel dashboards once `FACTORY_HOST_SSH_HOST`, `FACTORY_HOST_SSH_KEY`, `APPS_BASE_DOMAIN`, and a Cloudflare DNS-01 token (`CLOUDFLARE_DNS_API_TOKEN` or `CLOUDFLARE_API_TOKEN`) are configured:

```bash
# Local Factory: Factory Backend and Factory Dashboard
pnpm run dev

# Local Deployment Dashboard
pnpm --dir dashboard-deployer dev

# Deploy Factory Backend and Factory Dashboard to /opt/sandbox-dashboard (https://<APPS_BASE_DOMAIN>)
modal-sandbox infra dashboard

# Release or verify the Vercel-hosted Factory and Deployment Dashboards
modal-sandbox infra dashboards --deploy --commit <40-character-commit>
modal-sandbox infra dashboards --refresh

# The Vercel dashboard projects are intentionally not Git-connected (ADR 0203).
# The manual CLI releases both at one pinned commit; the Core Factory Stack job
# releases only Factory Dashboard and the Core Deployment Stack action only
# Deployment Dashboard. The command exports tracked files only,
# so no .env, .secrets, untracked file, or build output reaches the deployment:
modal-sandbox infra dashboards --deploy --commit <40-character-commit>

# Explicitly resubmit a project after an uncertain prior submission (check
# Vercel first, or use --record to adopt a matching provider deployment):
modal-sandbox infra dashboards --deploy --commit <40-character-commit> --recover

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

# Deploy an isolated Preview Factory to /opt/factory-staging (https://staging.<APPS_BASE_DOMAIN>)
modal-sandbox infra dashboard --staging --local-build

# Stop it and keep its .data; add --purge-data to remove Preview Factory state too
modal-sandbox infra dashboard --staging --down
```

See [Vercel dashboard releases](docs/guides/vercel-dashboards.md) for the quota and limits of the Vercel source upload above, verified 2026-12-13.

The **Preview Factory** is a second, isolated Factory Backend and dashboard set on the same Factory Host. It has its own `factory.db`, `t3-usage/`, state directories, Docker labels, and data directory `/opt/factory-preview/.data` (#765), so a candidate change can be exercised against the real host environment without touching the Production Factory at `https://<APPS_BASE_DOMAIN>`. Pass `--commit <sha>` to test prebuilt images and `--down` to stop it. Under #765 the Preview Factory's dashboard is the Vercel Preview environment at the alias `sf-factory-preview.vercel.app`, released by the Deploy Preview Factory job; the host `staging` web container retires after that move. The Deployment Dashboard's **Deploy Preview Factory** card deploys the latest `main` commit through the Deployment Backend ([ADR 0212](docs/adr/0212-staging-factory-deploys-from-the-deployment-dashboard.md)). The Preview backend's upstream defaults to `factory-staging-backend:8000` and is set with `FACTORY_STAGING_BACKEND_UPSTREAM` (see [environment reference](docs/reference/environment.md)). See [ADR 0184](docs/adr/0184-a-staging-factory-runs-beside-the-live-factory.md).

Before changing a factory or the shared Factory Host, agents and operators reserve it. Guarded commands reserve for themselves, and a second holder is refused with the first holder's owner and purpose:

```bash
# Hold the Preview Factory for a verification session, then run commands under it
modal-sandbox reservation acquire --scope staging --purpose "verify staging change"
export FACTORY_RESERVATION_ID=<id> FACTORY_RESERVATION_TOKEN=<token>
modal-sandbox infra dashboard --staging --local-build
modal-sandbox reservation release

# See what is held, including stale reservations that need an explicit takeover
modal-sandbox reservation status
```

Production and Preview reservations can coexist; a Factory Host reservation (`--scope host`) conflicts with both. See [ADR 0188](docs/adr/0188-factory-reservations-serialize-live-staging-and-host-work.md) and the [CLI reference](docs/guides/cli.md#factory-reservations-modal-sandbox-reservation).

`refresh-config` includes the confirmed Factory Host SSH pin from the local `known_hosts` copy or the Factory Config Store. Run `modal-sandbox host pin` first if it is missing; deployment jobs verify against that snapshot pin and fail without refreshing it if the host key changes. After a connection is activated under Settings → Connections → Factory Host, the Factory Backend updates the active snapshot automatically; `refresh-config` remains the explicit recovery path that reads `.env`.

The **Factory Host** card below the sandbox list opens the host's own T3 Code Server pairing links: view existing links, **Generate** a single-use 24-hour link, and **Copy** an active one. Sandbox launches and dialog loads never create a pairing link. The Next.js dashboard provides live sandbox inspection with accrued Modal costs and lifespan timers, snapshot management, a read-only **Database** page for the Factory Host's `factory.db` (ADR 0229), Scratchpad (shared `Issues` drafts, open GitHub issues, plus `Raw` notes), Factory Settings (the Orchestration Spec `Orchestration` section, the Writing Model, Default Repository, Issue Improvement Prompt, and Connections including Modal Profile browser sign-in, the **GitHub Organization Connection** created through GitHub's App Manifest flow or verified import and used by every sandbox backend, **Sign in with Docker** for the Docker Connection, and the Staging Key delivered only to new sandboxes for the `software-factory` repository, plus Factory Settings → Deployment for the running Core Deployment Stack commits and the **Deploy Core Deployment Stack** button), and header links to the **Resources Dashboard** (`https://resources.<APPS_BASE_DOMAIN>`), **Deployment Dashboard** (`https://deploy.<APPS_BASE_DOMAIN>`), and **Factory Docs** (`https://docs.<APPS_BASE_DOMAIN>`). Under **Settings → Connections → Factory Host**, fetch the host fingerprints, compare one with the host, then **Verify and activate** an address, SSH user, port, and private key. **Load from saved environment** fills the non-secret values from the `software-factory` environment and keeps the private key on the backend: the saved connection outranks `.env`, is delivered only to `software-factory` launches, and updates the Deployment Backend's active snapshot while running jobs keep theirs. **Settings → Devices** gives another computer that runs T3 Code the Factory Host SSH access and GitHub Organization Connection access without storing a broad GitHub token there. Its **Tailscale network** card signs the Factory Host in to the operator's tailnet with its own browser login and scans the host's visible netmap; no auth key or OAuth client is stored. **Scan devices** lists devices with direct or relayed reachability, and **Connect** mints a scanned device's enrollment Pairing URL over Tailscale SSH as the T3 user you confirm, moves it to the device's verified Tailscale IPv4 address, then consumes it itself; the device needs Tailscale SSH, the `t3` CLI, and LAN/tailnet connections in T3 Code. An installed device's **T3Code** button mints a separate single-use 24-hour Pairing URL for your own T3 client from the saved session. A Pairing URL can still be pasted directly (HTTPS, or a Tailscale IPv4 address over HTTP once the Factory Host's route to it is verified through Tailscale); confirm the two access rows, and Factory installs keys generated on that computer plus a format 2 bundle encrypted to them that contains the bound client credential, host connection, confirmed host key, and organization but no GitHub token or App key. **Test access**, **Refresh access**, and **Remove installed access** act through the installed device agent; the agent fetches short-lived GitHub installation tokens through its bound client token, and removal is cleanup rather than revocation of the shared Factory Host connection or GitHub Organization Connection. Test, Refresh, and Install also verify that the installed agent belongs to this Factory; an agent bound elsewhere is shown as **Agent bound to another Factory** instead of a generic failure. See [ADR 0205](docs/adr/0205-trusted-devices-connect-and-run-commands-over-tailscale.md), [ADR 0186](docs/adr/0186-trusted-devices-reach-the-factory-host-and-github.md), and [ADR 0219](docs/adr/0219-github-organization-connection-replaces-runtime-pats.md). The standalone **Deployment Dashboard** (`https://deploy.<APPS_BASE_DOMAIN>`) provides **Deploy Core Factory Stack** (`https://<APPS_BASE_DOMAIN>`), **Deploy Resources Dashboard** (`https://resources.<APPS_BASE_DOMAIN>`), **Deploy Factory Docs** (Vercel at `https://docs.<APPS_BASE_DOMAIN>`), and **Deploy Preview Factory** buttons backed by **Deployment Backend**. **Deploy Core Factory Stack** deploys only the Core Factory Stack (Factory Backend, Vercel Factory Dashboard release, both Development Sandbox Environment Image variants, and the apex and `api.` Host Ingress Proxy routes) at one pinned remote `main` commit. It refuses in preflight when Deployment Backend or Deployment Dashboard inputs changed, naming the Factory Dashboard's **Deploy Core Deployment Stack** button and the `modal-sandbox infra deployment-backend upgrade` CLI fallback; the Deployment Dashboard marker is the verified Factory Backend's saved deployer Vercel release snapshot (`input_fingerprints.deployer` via `GET /api/vercel/dashboards`, treating missing/unverified/mismatch as stale). It builds or verifies its GHCR images via `.github/workflows/images.yml` (`ensure_stack_images`) and the factory and Development Sandbox Environment Images for the same commit (`ensure_factory_images`, built by the factory stack of `.github/workflows/images.yml`) before maintenance starts, runs the compatibility preflight between the target backend and the previously published Vercel dashboard, closes admission via HTTPS `/api/internal/maintenance/{close,status,open}`, drains active in-process requests/workers for up to 15 minutes, swaps only changed Factory Backend over SSH without terminating running Modal sandboxes, verifies health and the public usage canary, and reopens admission. Admission stays closed through replacement and verification: any failure before reopening restores the previous Factory Backend and fails the job, and a Vercel release failure reports partial with retry only when the host stack is verified healthy and compatibility is proven. There is no Factory Host dashboard web fallback; `modal-sandbox infra deployer` is retired and refused. **Factory Settings → Deployment** in the Factory Dashboard shows the running Deployment Backend and Deployment Dashboard commits against target `main` and the **Deploy Core Deployment Stack** button, available only with a saved Factory Host connection and no active deployment job; it stages pinned files and starts the fixed detached host-side upgrade script (replacing and verifying Deployment Backend), and the Factory Backend releases and verifies the Vercel Deployment Dashboard through the existing host Vercel routes. **Deploy Resources Dashboard** builds and deploys the single-unit `resource-plane` stack from `main` without interrupting **Factory Backend** (requires prior `modal-sandbox infra deploy` bootstrap; mutually exclusive with Core Factory Stack updates). Factory Docs deployments run independently. Fresh-host commissioning remains CLI-bootstrapped before either stack button is available. The CLI can also use the backend through `--remote --endpoint-url <url>`. See the [Factory Backend guide](docs/guides/control-plane.md), [documentation deployment guide](docs/guides/deploying-documentation.md), [dashboard README](dashboard/README.md), and [Deployment Dashboard README](dashboard-deployer/README.md).

The **Sandboxes** page also shows **Modal Workspace usage**: recorded usage and applied credits reported directly by Modal's billing API for the whole workspace, with no assumed allowance. Remaining credits are unavailable because Modal's API does not expose that balance or payment-verification status. It loads on page entry or Modal Profile change, then updates only with **Refresh usage**. UTC month dates and last-updated times remain visible; failed refreshes keep matching prior values marked stale, while missing or invalid figures show unavailable. **All Profiles** shows one card per distinct Modal Workspace with its associated profiles, without adding figures together. Separate storage and network allowances are excluded, and the card links to Modal billing for verification. See the [Factory Backend guide](docs/guides/control-plane.md#modal-workspace-usage).

The **Sandboxes** page also shows saved **Docker Cloud usage** only while a Docker Connection is saved: account-wide recorded usage, credits applied, and every reported compute credit balance from Docker's Sandboxes billing API, with billing-cycle dates and a **Verify in Docker billing** link. Page entry reads the saved snapshot through `GET /api/docker-usage`; only **Refresh usage** (`POST /api/docker-usage/refresh`) contacts Docker. Missing or invalid figures show unavailable, a failed refresh keeps the last-good snapshot marked stale, and another Docker account never shows the previous account's figures. See [Docker Cloud usage](docs/guides/control-plane.md#docker-cloud-usage) and [ADR 0223](docs/adr/0223-docker-cloud-usage-is-a-saved-billing-snapshot.md).

The **Orchestration Spec** in **Factory Settings → Orchestration** (Built-in Default in `sandboxes/shared/agent-config.yaml`; edited via structured controls or raw YAML) declares T3 thread/model defaults, catalogs, Writing Model selection, prompts, and non-secret OpenCode settings. It deliberately has no factory-wide Subagent Model default: a T3 `delegate_task` child inherits the caller's model unless the user selects one, and native Codex and Claude subagents are left unforced. The former `subagents` section and its Luna/Haiku defaults are retired, and saved copies are removed on read. The Factory Backend compiles the effective spec into `/etc/codex/config.toml`, `/etc/claude-code/CLAUDE.md`, `/etc/claude-code/managed-settings.json`, `/run/factory/t3-defaults.json`, and `opencode.json` at every launch and snapshot restore; **Apply to running sandboxes** updates running containers explicitly and reports whether changes apply live or require a new session, relaunch, or new sandbox. See [Orchestration Spec](docs/guides/ai-tooling.md#orchestration-spec), [Codex subagent configuration](docs/guides/ai-tooling.md#codex-subagent-configuration), and [Delegated tasks](docs/guides/ai-tooling.md#delegated-tasks-in-t3-code).

In **Scratchpad → Issues**, select a repository, enter a bug or feature request, and click **Improve** to prepare an editable GitHub issue template. Improve follows the **Issue Improvement Prompt** in Factory Settings, an editable text shared by every operator and repository whose default omits unknown template values and empty sections; the reply format is fixed and no cleanup is applied to the result. Issues uses only Scratchpad’s primary model, without fallback to other models. Review and revise the title/body, answer follow-ups or explicitly acknowledge unknown details, then click **Create GitHub issue**. Drafts auto-save across reloads, detect stale edits, and retain publication receipts; uncertain outcomes block duplicate creation until verified. The section links to the repository’s Issues page for browsing. To list published issues, switch **Issues** to **Open on GitHub**, which shows the repository's open issues five per page (**Load more** fetches the next five). See the [Issues workflow and recovery details](dashboard/README.md#scratchpad-issues).

The **Resources Dashboard → Host Ingress** page (`/ingress`) provides Caddy diagnostics, custom route management, and guarded configuration editing with validation and rollback. Production mounts `${CADDY_DIR:-/opt/caddy}` into `resources-web` at `/opt/caddy`; `CADDY_CONTAINER_NAME` defaults to `caddy`. Local development shows a not-detected state when Caddy is absent. Ingress controls use dashboard Basic Auth and are excluded from the Resources API. See [Host Ingress management](docs/guides/resource-plane-deployment.md).

The **Codex** and **Claude** tabs of the **Providers** section in Factory Settings (`/settings?section=providers&provider=codex` and `/settings?section=providers&provider=claude`) list each Provider Account as a card. **Add account** creates a card with its first Sign-in and starts that Sign-in's login: Codex uses an OpenAI device-code link and one-time code (enable device-code login in ChatGPT settings), and Claude uses Anthropic OAuth PKCE with a `code#state` paste. A card can hold several Sign-ins, named Sign-in 1, Sign-in 2, and so on. **Add sign-in** adds one once the card has an identity, and each Sign-in needs its own login. A Sign-in that a sandbox holds shows as in use and cannot be signed in again until that lease ends. A Sign-in whose refresh credential was revoked shows **Sign-in required**; **Sign in again** restores it. **Remove** takes effect at once for new leases: removal waits for active sandboxes to finish, and removing does not revoke the provider's access. Attempts resume when you return to the page, can be cancelled, and expire within 15 minutes; a failed, cancelled, or mismatched login keeps the previous credentials. See [Codex Sign-in login](docs/guides/ai-tooling.md#codex-sign-ins) and [Claude Sign-in login](docs/guides/ai-tooling.md#claude-sign-ins).

The **Antigravity** tab (`/settings?section=providers&provider=antigravity`) lists its Provider Accounts as cards. Each card holds one shared Sign-in, which every launch and the Quota Refresher may use at once. Add an account, open Google sign-in, and paste the returned code or final browser URL. Credentials persist in the Factory Host's private `factory.db`; each launch receives a copy of the environment it needs, which is never saved back. Existing `ANTIGRAVITY_TOKENS` entries are imported once; later restarts do not restore removed Sign-ins. The pinned CLI's published OAuth client is a repository constant, so no client variables are needed. Shared use across concurrent sandboxes awaits live verification, recorded in [ADR 0214](docs/adr/0214-sign-ins-are-held-on-the-factory-host-and-leased.md). Local CLI configuration, existing sandboxes, and snapshot behavior remain outside this migration. See [Antigravity Sign-ins](docs/guides/ai-tooling.md#antigravity-sign-ins).

The **OpenCode** tab (`/settings?section=providers&provider=opencode`) links to **Settings → Connections → OpenCode**, which manages the host-wide OpenCode Go key, the Exa web-search key, and the Context7 key. Factory verifies the OpenCode Go key through its usage endpoint without sending a model request; Context7 offers a browser **Connect** device flow. Fresh Dashboard, CLI `--remote`, and snapshot-restore launches read the current keys from the Factory Host's private store, where `OPENCODE_GO_API_KEY`, `EXA_API_KEY`, and `CONTEXT7_API_KEY` seed them once. The Quota Refresher also observes the OpenCode Sign-in; see the **Quotas** tab below. See [OpenCode credentials](docs/guides/ai-tooling.md#opencode-credentials).

In **Sandboxes → T3 Connect**, sign in through the verification page and one-time code, then use each sandbox's Connect toggle to make it available to the same account in the T3 Code Android app. One account is shared across all Modal Profiles and testing sandboxes. New T3 sandboxes launched from Sandboxes request linking by default, with an opt-out. Signing in leaves existing sandboxes unchanged. Snapshots and CLI launches keep their existing launch behavior; their running sandboxes can be linked explicitly from Sandboxes. Capacity failures leave the sandbox running with its normal Pairing URL and an explicit Retry action. Factory cleans up its managed registrations on termination/expiry and retains failed cleanup across backend restarts. Disconnect account revokes managed links before removing the saved sign-in. Account OAuth credentials stay in the Factory Host's `factory.db`; only a sandbox-scoped credential reaches the sandbox. See [T3 Connect operation and recovery](docs/guides/control-plane.md#t3-connect).

Sign-ins are host-wide. Every Codex and Claude Sign-in is held in the Factory Host's `factory.db`, and a sandbox leases one Sign-in at a time. A Modal sandbox's working copy of a Codex or Claude Sign-in is written to a Volume of the selected Modal Profile's environment for the length of its lease. `CODEX_PROFILE_VOLUME_PREFIX` and `CLAUDE_PROFILE_VOLUME_PREFIX` name those working Volumes. `codexprofile status` and `claudeprofile status` report local authentication; the Factory Backend serves no status endpoint for them. Local CLI launches that use Codex or Claude Sign-ins need the Factory Backend endpoint (`MODAL_SANDBOX_ENDPOINT_URL`, defaulting to the host API on a Factory Host) and the dashboard login (`WEB_UI_USERNAME` and `WEB_UI_PASSWORD`). The Factory Backend acquires, stages, and saves each lease, and the CLI never receives a credential.

New sandbox images include Claude Code and the `claudeprofile current|login|status` utility. Inside a sandbox, `claudeprofile login` saves sign-in to the leased working copy attached to that sandbox, or locally when no Sign-in is leased. See the [CLI utility reference](docs/guides/cli.md#in-sandbox-claude-sign-in-utility).

The **Quotas** tab displays separate five-hour and weekly quotas (plus a monthly one for OpenCode), last-run timestamps, and provider errors. An in-process timer in the Factory Backend wakes every five minutes (wall-clock multiples of five), and the Quota Refresher starts a scheduled run only when the **Ping Interval** (default 30 minutes) has elapsed; pings skip weekly quota below 3% (for OpenCode, weekly or monthly) and already-started windows. The refresher takes an exclusive lease on one eligible Sign-in of each Codex and Claude Provider Account for each run, and skips an account with no eligible Sign-in, logging the reasons. Antigravity uses `gemini-4-hydrogen-low` across all configured Sign-ins. When an OpenCode Sign-in is saved, the refresher reads OpenCode's usage endpoint without a model request and shows its five-hour, weekly, and monthly windows; its Quota Ping is a minimal non-streaming request to the paid Go model `mimo-v2.6-flash`, sent only when the OpenCode Ping Setting is on, the five-hour window is unused, and at least 3% of both the weekly and monthly windows remain. OpenCode has no reserved slot: its allowance is shared with live sandboxes, and a ping spends real allowance. OpenCode quota and pings have been verified only with synthetic responses. The **Quota Refresher** section of Factory Settings (`/settings`) holds a **Ping Setting** per Provider (Codex, Claude, Antigravity, OpenCode), the global **Ping Interval** (5 to 360 minutes in steps of 5), and the **No-ping Period** (default 00:00–06:00 Asia/Kolkata), during which scheduled runs still check quotas but send no pings. The Quotas tab shows these settings read-only with the next scheduled run, and a separate log records the last 10 setting changes with timestamps. **Run Refresher Now** bypasses the No-ping Period but still honors each Provider's Ping Setting. Recent runs use responsive cards, retain all runs from the past 72 hours, and fetch 20 records per page. After a successful ping, missing reset times remain **Ping sent; reset pending** while bounded quota-only rechecks run; no reset time is inferred and the five-hour duplicate-ping cooldown remains in force. Ensure the account has a ready Sign-in that no sandbox is using, then use **Check Quotas** to verify observations. See [quota operation and controls](docs/guides/ai-tooling.md#quota-refresher).

The **Usage** tab (`/usage`) shows combined T3 Code usage stored on the Factory Host across Development Sandboxes and Modal Profiles. It reports total tokens, T3-reported USD cost, usage records, a daily token/cost trend, and provider/model token breakdowns. The default period is **Today** in the browser's time zone, with 7 days, 30 days, all retained history, and a custom range available. Opening the page or pressing **Refresh** recalculates the cached report; there is no timed refresh, and a failed refresh keeps the previous report visible with an error. The Factory Backend runs T3 Code's own reader over a staged snapshot, so its decoding, retention, pricing, and deduplication rules stay authoritative. See [ADR 0171](docs/adr/0171-factory-dashboard-reports-t3-usage-through-t3-code.md).

A Factory App record tracks one Projects integration launch: its Development Sandbox and its T3 conversation. Hosted Apps have independent deployment lifecycles. The [glossary](GLOSSARY.md) defines these concepts.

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
create-app my-app --github
```

`create-app` copies the selected starter source, glue, compose, Dockerfile, workspace and skill files from `app-template/` into the generated repository as ordinary project-owned files; `@repo/*` are local pnpm workspace modules compiled by `postinstall`, not release tarballs. `--github` creates and pushes the repository, `--deploy` (which requires `--github`) deploys it to the Factory Host, and `create-app` never launches a sandbox. `create-db` and `create-s3` print connection details and write no files; repository env files move through `push-repo-env` and `pull-repo-env` and the Secrets Store, and `env/<repo>/staging.env` holds Staging Credentials encrypted to the separate Staging Key. The Factory Host reads `staging_age_private_key` from Host Configuration, and factory-repository sandboxes receive it as `STAGING_AGE_PRIVATE_KEY`.

Every SSH command to the Factory Host checks its key strictly. **First time on a new machine or sandbox**, make sure the key is pinned: run `modal-sandbox host pin` once (it shows the fingerprints and writes nothing until you confirm; the pin is stored in the Factory Config Store on the Factory Host, so other machines read it from there), then `modal-sandbox doctor credentials` to see each credential name and its `set`/`unset` state, whether the admin token is accepted, and the host key state (never a value; the map is in [AGENTS.md](AGENTS.md#factory-host-credentials)). On a Factory Host the operator may instead confirm the fingerprints and save the connection under Settings → Connections → Factory Host; that saved pin is authoritative for the host and factory-repository sandboxes. Run `modal-sandbox doctor credential-locations` to find Resource Plane credentials outside `staging.env` and Builder databases left on existing apps; it prints names only and writes nothing. For the Staging Key rollout, enter the key in Host Configuration, deploy S6 and S7 together, run `modal-sandbox host migrate-staging-key` on the Factory Host to review the dry run, then add `--apply`, relaunch sandboxes, and review the credential-locations report. Keep the old Age key in Host Configuration through the rollback window; retiring it is the operator's decision. Without a pin, SSH commands stop before connecting and name `modal-sandbox host pin`. See the [CLI reference](docs/guides/cli.md#factory-host-ssh-key-and-credentials-check-modal-sandbox-host-modal-sandbox-doctor).

Use [Resource Plane deployment](docs/guides/resource-plane-deployment.md) for SSH, local development, Caddy, and backups. Use [application creation and deployment](docs/guides/applications.md) for template options, cloud prerequisites, wildcard HTTPS, redeployment, and teardown.

Other installed commands include `push-repo-env`, `pull-repo-env`, `deploy-app`, `modal-sandbox state <migrate|backup|restore|settle-builder-workspaces>`, and `modal-sandbox infra <deploy|dashboard|dashboards|caddy>` (`infra deployer` is retired and refused). `deploy-app` deploys a GitHub repository with `--repo <name>` and optional `--branch`, pulling the GHCR image built by the project-owned `.github/workflows/factory-image.yml`; `--commit <sha>` pins the deployment to the exact commit checked, and `--build-on-host` selects the host-build fallback. Rollback selects an earlier GitHub ref whose image remains retained. `create-app --deploy` requires `--github` so the repository is pushed first. If a committed scaffold fails during GitHub creation or push, `create-app <name> --github --resume -y` reuses it and repeats only the push (and deploy when requested), without regenerating project files. `push-repo-env` refuses to put a Resource Plane credential in a config file outside `staging.env` when it targets the configured Resource Plane host or, for `DATABASE_URL`, carries the `sslrootcert=ca.crt` marker; external database URLs without the marker still pass. The [CLI reference](docs/guides/cli.md) describes their options.

Repository environment records live in the Factory Host's `factory.db` under `env/<repo>/` as age ciphertext (or the Secrets Store when enabled, ADR 0241), keeping repository `default.env`, `env.map`, `staging.env` and Git authorship. Removed feature, comparison, registration and per-app Vercel hosting code stops reading or writing its old `factory.db` rows; existing repositories and saved rows stay untouched, and no migration or deletion runs. `env/<repo>/` records remain available through `/api/project-records`, `push-repo-env` and `pull-repo-env`. Resource Plane resources stay available through `create-db` and `create-s3`, and the Vercel connection in **Factory Settings → Connections** serves the factory's own dashboards and docs.

For help choosing the right skill to create, run, modify, deploy, or report a problem in a project, see the [project workflow guide](docs/guides/project-workflows.md).

## Pending work and live verification

[`align-design`](.agents/skills/align-design/SKILL.md) refines and confirms a design, then offers **Create GitHub issue** or **Implement now**. [`create-issue`](.agents/skills/create-issue/SKILL.md) publishes the agreed scope with queue labels, so unblocked designs enter pending work as `ready-for-agent`. [`implement-work`](.agents/skills/implement-work/SKILL.md) is the shared implementation, repair, check, review and merge procedure used by Align Design and Complete Pending Work. Design agreement alone starts neither action; merging does not satisfy a required live acceptance check.

[`complete-pending-work`](.agents/skills/complete-pending-work/SKILL.md) accepts an optional positive count (default `1`) and takes the oldest `count` `ready-for-agent` PRs and issues that no live claim holds (FIFO), and claims them first ([work claims](docs/agents/pending-work.md#work-claims)); [`create-pending-work`](.agents/skills/create-pending-work/SKILL.md) takes the newest `count` free ones in any state (`blocked`, unlabeled or ready), records operator decisions and actions, and labels each item `ready-for-agent` when an agent can start any part of it, else `blocked` ([labels](docs/agents/pending-work.md#labels-and-live-gates)). Both check for conflicting work items: `create-pending-work` among its selection, `complete-pending-work` against every open ready item, filing one decision issue per conflict that needs the operator and continuing with the rest. Runs may overlap in one sandbox. [`release-claims`](.agents/skills/release-claims/SKILL.md) releases claims on named items, or on all of them, only when the operator asks. `complete-pending-work` implements, checks and merges; it never deploys or verifies live, and relabels the open items its merges unblock. It fixes settled in-scope defects in the current PR or bounded repair pass, files an individual ordinary bug issue only for evidenced out-of-scope defects, and reports closed items, follow-up issues by kind, net issue change and read-only open label counts ([bugs found during the run](docs/agents/pending-work.md#bugs-found-during-the-run), [progress report](docs/agents/pending-work.md#progress-report)). All pending post-merge checks of items with nothing else left, including blocked ones, move into one issue labeled `only-live-verification`, and those items close. Both queue skills skip such issues. [`complete-live-verification`](.agents/skills/complete-live-verification/SKILL.md) takes no arguments and runs only when the operator invokes it: it claims every free one plus every other item labeled `needs-operator`, asks for every [operator action](docs/agents/pending-work.md#operator-actions) approval once at the start, runs the approved actions, deploys the latest `main` once (at most one coordinated rollout), runs the checks with the T3 Code shared browser for UI, and files an individual bug issue for each failed check (only deployment bugs are fixed during the run). See the [pending-work contract](docs/agents/pending-work.md#live-verification), [ADR 0242](docs/adr/0242-complete-live-verification-deploys-and-verifies.md) and [ADR 0244](docs/adr/0244-operator-actions-are-approved-once-and-blocked-means-nothing-can-start.md).

## Verification and documentation

Ensure `.venv` is activated (`source .venv/bin/activate`) and `pnpm install` has been run at the repository root. In a fresh Development Sandbox worktree, run `repo-bootstrap --include python` from the worktree root to create its Worktree Virtualenv and install workspace dependencies; on a contributor host, follow [Install the contributor CLI](#install-the-contributor-cli) to create `.venv` with `python3 -m venv .venv` and install `requirements.txt`. `pnpm check --list` and each incomplete result name any missing prerequisite's exact setup command. Then run the developer checks from the repository root:

```bash
pnpm check                        # affected: checks and test files the branch's changes reach (origin/main; --base REF changes it)
pnpm check --all                  # complete: every check, each run once (use for broad or uncertain changes or the check runner)
pnpm check --regular              # affected regular-tier checks only
pnpm check --on-demand            # affected on-demand checks only
pnpm check --on-demand dashboard  # the named on-demand checks or subsystems, in full
pnpm check dashboard              # focused: the named subsystems (sandboxes, scripts, docs, dashboard, dashboard-deployer, resource-plane, app-template) or check ids, both tiers, in full
pnpm check --list                 # the declared checks, their tier and paths, and what the current change selects
pnpm check --step-timeout 600 --prepare-timeout 180  # override the per-step and per-preparation timeouts (defaults 300s and 120s)
zensical serve              # documentation preview, run by hand
```

Each declared check has a tier ([ADR 0187](docs/adr/0187-developer-checks-and-prepared-test-run-builds.md), amended 2026-12-19; the declarations are in [`scripts/checks/registry.mjs`](scripts/checks/registry.mjs)). **Regular** checks cover inexpensive logic, contract checks and typechecks: the sandbox suite without its on-demand sections, and the Factory Dashboard and Deployment Dashboard tests and typechecks. **On-demand** checks cover the native T3 journeys, the slow sandbox tests moved out of the regular tier, the documentation and dashboard builds, Resource Plane, and the App Template packages and integration suite. By default `pnpm check` selects affected checks from the branch and working tree against the merge base with `origin/main` (`--base` changes the base): it follows imports, path literals, conftest fixtures and declared reads to the tests they reach, narrows the Python and `scripts/` Node checks to the reached test files, and runs whole-project checks whose paths changed. A changed code file with no reached dependent widens to its subsystem, an unowned file with no specific dependency widens to every check, and shared configuration or the check runner selects every check in full. The run prints why each check was selected and any widening; a file outside every subsystem is listed as not covered. `pnpm check --regular` and `pnpm check --on-demand` restrict affected selection to one tier; naming a check or subsystem runs it in full. A check reports `COVERED` only when another selected check confirmed in the same run that it executes its covering tests. Checks run concurrently up to `--jobs` (default the CPU count, at most 4); checks that share a resource, such as the sandbox suite or the App Template packages, run in turn. Every run ends with an `On-demand tests:` line that names each on-demand check with its time, or `On-demand tests: none (0s).` The complete run covers the sandbox Python suite, the Node tests of `scripts/`, the strict documentation build, the Factory Dashboard, Deployment Dashboard and Resource Plane tests, typechecks and builds, and the App Template packages and integration suite. The sandbox suite already runs the dev runner's Node tests and the documentation contracts, so those report `COVERED` in complete mode. The Docker steps pull through an empty Docker configuration (`.cache/checks/docker-anonymous`), so the operator's Docker login cannot change their result. While the Clean-Room Run is frozen ([ADR 0144](docs/adr/0144-a-factory-project-carries-a-portable-core-and-runs-without-the-factory.md) amendment), the sandbox suite leaves its real-Docker test file out by name, and the check output names it. A check is **incomplete**, not passed, when a declared prerequisite is missing (Docker, pnpm 12.25.1 for the App Template, the `.venv`, or installed dependencies) or when a test is skipped, because a skipped test is missing evidence. Before the sandbox suite runs, the check fetches the App Template release tags (`app-template/*`) from origin, since three of its tests skip without them and a shallow clone has none; when origin cannot be reached, the tags already in the clone are used if they include `app-template/web/v1.0.0`, and otherwise the check is incomplete. Each step and preparation runs in its own process group with a bounded timeout (default 300 s per step and 120 s per preparation; `--step-timeout` and `--prepare-timeout` override them in whole seconds). A timed-out step fails its check, naming the timed-out command and exit status 124; a timed-out preparation makes its check incomplete; both terminate the whole process group, and SIGINT or SIGTERM cancels active groups and reports a normal failed verdict with exit status 1. The exit status is 0 when every check passed, 1 when one failed, and 2 when one is incomplete. Each check's output is kept in `.cache/checks/`. Complete checks and Next.js builds are supported on a Docker Cloud `medium` sandbox (4 CPU / 8 GiB), the built-in Docker Cloud size default; `small` (2 CPU / 4 GiB) can OOM-kill builds (exit 137), and all named sizes remain selectable.

`pytest` runs the sandbox Python suite with four worker processes and work stealing (`pytest-xdist`, included in the `dev` extra). Use `pytest -n 0` for a serial run or debugging, and override the worker count with `-n 2` on smaller machines. The registry runs the `sandboxes:native-t3` section with `-n 0` because its real T3 Code servers contend under parallel workers; other checks keep the worker defaults. For a focused module, use `pytest -n 0 sandboxes/tests/test_standards.py` to avoid worker startup overhead. Docker and native T3 integration checks still run when their tools are available.

The System Map's amended-by rule requires each entry to cite the ADRs that amend its citations, and those amenders' amenders, so one ADR amendment fans out through the map. After an amendment, `python -m sandboxes.tests.system_map_validator.fixer --check` lists the missing amenders for each entry's `adrs:` list; running it without `--check` appends them in place and changes no other line. It is an on-demand tool, not a Developer Check: `pnpm check` does not run it ([ADR 0187](docs/adr/0187-developer-checks-and-prepared-test-run-builds.md)). An amender with no `docs/adr` file is reported, not cited.

The Device Sign-in browser workflow check starts an isolated local dashboard with synthetic API responses and verifies discovery, approval, login callbacks, replacement, cancellation, sign-out, removal, and mobile layout. It needs an installed Chromium executable: `pnpm --dir dashboard/apps/web exec node scripts/verify-device-sign-ins.mjs --browser /path/to/chromium`. Add `--screenshots /path/to/output` to retain desktop/mobile images. It does not use real Connect or OpenAI credentials.

Every fresh Development Sandbox runs the shared repository bootstrap: `pnpm install` or `npm install` from the lockfile/package manifest, plus the `requirements.txt` install into `.venv` with `uv` when launched with `--modal`. For the factory repository those requirements include the documentation dependencies. Host verification always requests the Python part of that declaration explicitly. Host preparation stages use a disposable executable home directory for downloaded package-manager versions, while keeping `/tmp` non-executable. `--modal` still requires valid `MODAL_TOKENS`. Existing or resumed sandboxes can install the current requirements manually. Inside a sandbox, `check-sf --context` (or `check-sf --json`) reports the launch, current worktree versus main checkout, selected Python environment, preview port, credential sources, and persistence boundaries without installing or contacting anything; see [AI tooling](docs/guides/ai-tooling.md#sandbox-orientation-report).

The [documentation homepage](docs/index.md) links the guides and architecture references. [Testing policy](testing.md), [Contributing](CONTRIBUTING.md), [security policy](SECURITY.md), [code of conduct](CODE_OF_CONDUCT.md), and [ADRs](docs/adr/index.md) describe project practices and decision history.

For every PR, follow the [PR evidence policy](https://github.com/YoungMahesh/software-factory/blob/main/.agents/skills/pr/SKILL.md#pr-evidence-policy) for UI screenshots, Before/After code logic flowcharts, and missing-evidence notes.

### Google Drive usage backups and restore

Factory Settings → Backup & Transfer connects one Google Drive account for the Factory Host. Create a Google Cloud OAuth **Web application** client, add the redirect URI shown in the card, then paste its client ID and secret and press **Connect Google Drive**. Only the `drive.file` scope is requested. The Factory Backend keeps the refresh token, OAuth client secret, and recovery passphrase age-encrypted with `<state_root>/.drive-backup.key`, so a copy of `factory.db` alone cannot reach Drive or open a backup.

The backend writes a complete age-encrypted T3 usage snapshot to the dedicated **Software Factory Backups** folder every day at 03:00 UTC, catches up after downtime, retries temporary failures, and keeps the newest 30 successful snapshots. **Back up now** runs the same path manually. A failed attempt never removes an older snapshot. **Show recovery passphrase** displays the operator copy to save in a password manager; it is the copy that survives losing the host.

**Restore T3 usage** accepts a Drive archive or an uploaded `.tar.gz.age` file and its recovery passphrase. It validates the whole archive, shows a summary, and pauses usage uploads until you confirm or cancel. A cancelled or invalid archive leaves the current usage store untouched. This protects T3 usage records only; full Factory Host recovery still uses `modal-sandbox state backup`/`restore` and the guides linked above. See [ADR 0172](docs/adr/0172-off-host-t3-usage-backups-in-google-drive.md).

### Credentials Transfer and state backup

Factory Settings → Backup and Transfer offers an encrypted **Credentials Transfer** for Connections and the Antigravity and OpenCode Sign-ins. Re-enter the dashboard password and choose a passphrase of at least 12 characters. Import verifies items independently and reports failures without storing those items. Remove successfully moved Antigravity Sign-ins from the source Factory. The Factory Host connection is host-specific and is not transferred; verify its fingerprints and SSH access on the target Factory. Codex and Claude Sign-ins are not part of the transfer; sign them in again on the target Factory. Device Sign-in provider credentials stay on their selected T3 hosts. Device management keys/sessions belong to protected Factory state backups, not Credentials Transfer. Generated callback secrets stay with each Factory Backend.

For a move, import credentials first, refresh the Repository Catalog, then import the secret-free Settings Export. Keep the encrypted file private and send its passphrase separately.

`modal-sandbox state backup --output ./factory-backup.db` writes mode 0600 (along with a companion `.t3-usage.tar.gz` archive when `t3-usage/` exists beside `factory.db`) and warns that the unencrypted database contains credentials. Use `modal-sandbox state backup --output ./factory-backup.age --encrypt` for an age-encrypted backup; it prompts privately and confirms the passphrase. Restore with `modal-sandbox state restore --input ./factory-backup.age --yes`. The `--passphrase-file /path/to/private-file` option selects the passphrase (and implies encryption for backup); otherwise `FACTORY_BACKUP_PASSPHRASE` or a hidden prompt supplies it. No passphrase is accepted as a command-line value.
