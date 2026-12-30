# Software Factory

Provision development sandboxes on Modal, Docker Cloud, or NVIDIA OpenShell, manage persistent PostgreSQL and S3 resources, and scaffold applications from a shared starter template.

| Subsystem | Purpose |
| :--- | :--- |
| `sandboxes/` | Python CLI, Factory Backend, images, snapshots, and deployment commands |
| [`installer/`](installer/README.md) | Linux x64 installer, `software-factory` launcher, and Local Factory Compose stack |
| [`landing/`](landing/index.html) | Static public landing page with the installation link, purpose, and features |
| [`dashboard/`](dashboard/README.md) | Next.js 16 / React 19 Factory Dashboard and same-origin BFF proxy fronting the Factory Backend |
| [`resource-plane/`](resource-plane/README.md) | Resources Dashboard and Resources API, PostgreSQL 16, and SeaweedFS S3 |
| [`app-template/`](app-template/README.md) | Next.js 16 starter with optional Expo mobile client, database, authentication, and agent skills |

## Architecture

```mermaid
flowchart LR
    CLI["CLI"] --> Launcher["Sandbox launcher"]
    Dashboard["Factory Dashboard<br/>(dashboard/ BFF)"] --> ControlPlane["Factory Backend API<br/>(factory-backend + SQLite on Factory Host)"]
    CLI["modal-sandbox infra"] -- "SSH deploy and verify" --> ControlPlane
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

**Shared Agent Skills** live under `skills/` in the GitHub `config` repository and are edited from the Factory Dashboard **Skills** page (`/skills`). Each fresh launch reads and validates them host-side and injects them at `.agents/skills/` before agent services start; running sandboxes and Filesystem Snapshots keep their captured skills. The public `sandboxes/shared/skills/` tree is the Built-in Default seed. See [ADR 0253](docs/adr/0253-shared-agent-skills-live-in-the-config-repository.md).

## Install on your computer

Install a **Local Factory** on a Linux x64 computer with one command. It needs **Docker Engine with Compose v2**, **Python 3.11+** with `venv`, a user systemd session, and internet; you need no Node, Git, or `.env`:

```bash
curl -fsSL https://raw.githubusercontent.com/YoungMahesh/software-factory/main/installer/install.sh | bash
```

The installer runs the Factory Dashboard image in Docker on `127.0.0.1`, and runs the Factory Backend as a systemd user unit from a locked Python virtualenv, built from the backend image's source and bound only to a private Docker network gateway. It then opens `http://127.0.0.1:3000/setup`. Connect Modal, a GitHub Organization Connection (create or import a GitHub App), and Provider Sign-ins there; no GitHub token is needed. Credentials stay on your computer, and Development Sandboxes still run on Modal. The `software-factory` launcher starts, stops, upgrades, and diagnoses the stack; the [Local Factory guide](docs/guides/local-factory.md) covers the full lifecycle, data, backup, tunnel, and troubleshooting. The [installer README](installer/README.md) and [landing page guide](docs/guides/landing-page.md) describe the installer and what the landing page publishes.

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

If you plan to run `create-app`, the Factory Dashboard (`dashboard/`), or the Resource Plane (`resource-plane/`) locally, also install **Node.js 20+** and **pnpm 10.31.0**, then install workspace dependencies from the repository root (this also provisions the pinned `codex` and `claude-code` packages):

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
- **Instance role**: `pnpm run dev` sets `FACTORY_INSTANCE_ROLE=live` for both the Factory Backend and the Factory Dashboard, overriding any ambient value; no `.env` or operator role setup is needed.
- **Factory Host stacks**: each stack sets `FACTORY_INSTANCE_ROLE` (`live` for the Production Factory, `staging` for the Preview Factory) and `FACTORY_DATA_DIR` (that stack's `.data` directory) explicitly. Neither has a default, so a stack with either unset refuses to start. The Production Factory keeps `/opt/sandbox-dashboard/.data` until its cutover, and the Preview Factory's data is `/opt/factory-preview/.data`.
- **Login**: a random Basic Auth pair is generated on first run and reused afterwards. Set `WEB_UI_USERNAME` and `WEB_UI_PASSWORD` to use your own.
- **Ports**: `FACTORY_BACKEND_PORT` and `FACTORY_DASHBOARD_PORT` pin the ports. The backend binds to loopback only.
- **Tools**: *required* are Python 3.11+, Node, and `git`. `codex` and `claude-code` are pinned workspace dev dependencies installed by `pnpm install`, and `sops` is downloaded into the data directory with a checksum. `antigravity` (Linux x64 only) and `opencode` are detected; when missing, the report says how to install them and their features stay gated.
- **External downloads**: [`downloads.yaml`](downloads.yaml) is the registry of official image and archive sources. Before a large download, run `python sandboxes/scripts/check_downloads.py --id <id>`; a slow or broken source is reported to the operator rather than replaced with an untrusted mirror. See [`docs/agents/downloads.md`](docs/agents/downloads.md).
- **Platforms**: Linux x64, macOS, and WSL2. Native Windows is not supported.
- **Limits**: a `localhost` backend has no address a sandbox or device can call back to, so GitHub App repository access, Trusted Device access, and any other feature that reads `FACTORY_PUBLIC_URL` need the optional Cloudflare tunnel. Deploying a Factory Host from the dashboard is not available locally.

`pnpm run dev -- --doctor` prints the report and exits, and `pnpm run dev -- --no-reload` starts the backend without auto-reload. `pnpm run dev:resources` starts the Resource Plane console, which `pnpm run dev` ran before the Local Factory. `pnpm run test:dev` runs the runner's unit tests.

An Admin Sandbox agent can test the Factory Dashboard without the Basic Auth password by running `modal-sandbox agent-session start`, opening the returned one-time `login_url` in the T3 Code shared browser, and ending the workflow with `modal-sandbox agent-session end <workflow_id>`. Sessions last 30 minutes, renew automatically within the workflow deadline (at most eight hours), and keep operator confirmations; see [ADR 0232](docs/adr/0232-agent-sessions-for-autonomous-factory-dashboard-testing.md) and the [CLI reference](docs/guides/cli.md#agent-sessions-for-dashboard-testing-modal-sandbox-agent-session).

## Bootstrap Configuration

The root `.env.example` is for deploying a Factory Host. The Factory Host needs Docker Engine, Docker Compose V2, and Python 3.10 or newer (`python3`, used by the standalone Factory Reservation ledger) installed and usable by the SSH user. **Consumer Deployment Mode** (`FACTORY_DEPLOYMENT_CHANNEL=official-release`, normally installed or updated through `modal-sandbox onboard`) uses the public **Official Release Channel** and needs no `GH_TOKEN`, `GH_ORG_NAME`, `GHCR_TOKEN`, registry login, or GitHub App for deployment; it needs the dashboard login, App Base Domain, explicit SSH host/key, DNS certificate token, and temporary Cloudflare Pages rollback credentials. **Source Deployment Mode** (the default contributor/fork path) keeps deployment `GH_TOKEN`/`GH_ORG_NAME` and optional private-image `GHCR_TOKEN` in root `.env` only for deployment commands. Factory Docs publishes to Vercel using the host-held Vercel connection and `FACTORY_DOCS_VERCEL_PROJECT_ID`. Runtime Connections and Provider Sign-ins are managed in the Factory Dashboard; their variable names are listed in `.env.example` only for a one-time import. The [credentials map in AGENTS.md](AGENTS.md#factory-host-credentials) says what each Factory Host credential is for, where it lives, and who may hold it, and `modal-sandbox doctor credentials` prints each name as `set` or `unset` without a value. A Local Factory needs no root `.env`.

Deployment commands read the allowlisted host deployment configuration; [Bootstrap Configuration](docs/reference/environment.md#bootstrap-configuration) lists the deployment settings and what the Factory Backend receives and never sees.

Defaulted deployment overrides still work outside the template: `FACTORY_HOST_SSH_USER=root`, `FACTORY_HOST_SSH_PORT=22`, `CADDY_STORE_PROFILE=default`, `CLOUDFLARE_PAGES_PROJECT=modal-sandboxes-docs`, `CLOUDFLARE_PAGES_BRANCH=main`, `CLOUDFLARE_LANDING_PAGES_PROJECT=software-factory-landing`, and `CLOUDFLARE_LANDING_PAGES_BRANCH=main`. The Factory Host derives its public endpoint from `APPS_BASE_DOMAIN`; `FACTORY_PUBLIC_URL` overrides it for Trusted Device delivery on an isolated or staging host.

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

Standalone launches (`--name`) require `modal setup` plus GitHub access for the `config` repository's `skills/` (`GH_TOKEN`/`GH_ORG_NAME` or an authenticated `gh` CLI, with no Host connection needed outside a Factory Host). Repository launches (`--repo`) use the saved **GitHub Organization Connection**; a broad `GH_TOKEN` or `GH_ORG_NAME` is never copied into a sandbox. These direct launches are contributor-only; configure their host settings using the [local development variables](docs/reference/environment.md#local-development-and-migration-seeds) and **Factory Settings → Connections**. The root `.env.example` is for Factory Host deployment.

The launcher authorizes the public key in [`sandboxes/shared/ssh-key.pub`](sandboxes/shared/ssh-key.pub) and configures SSH to look for `~/.ssh/modal-sandbox`. The repository ships the maintainer's public key only (no private key), so generate your own pair and update `sandboxes/shared/ssh-key.pub` before connecting over SSH (or use `modal shell <sandbox-id>` directly):

```bash
ssh-keygen -t ed25519 -f ~/.ssh/modal-sandbox
cp ~/.ssh/modal-sandbox.pub sandboxes/shared/ssh-key.pub
chmod 600 ~/.ssh/modal-sandbox
```

For dashboard launches, save your sandbox SSH public key in Factory Settings → Host Defaults. No image rebuild is needed. Direct contributor CLI launches use the tracked file.

Each launch creates an instance such as `dev-box-a1b2c3d4`. Use the **printed SSH alias**, including the generated suffix, rather than the requested app name. Standalone workspaces live at `/root/<instance-name>`; repository workspaces use `/root/<repo>`. New sandboxes have a 24-hour maximum lifetime and a 24-hour idle timeout (equal on purpose; see [ADR 0133](https://github.com/YoungMahesh/software-factory/blob/main/docs/adr/0133-sandbox-idle-timeout-equals-lifetime.md)); the dashboard countdown uses the recorded timeout for each sandbox.

Cloudflare application ingress requires `CLOUDFLARE_TUNNEL_TOKEN` and a tunnel route configured for port 3000. Without a token, startup skips the tunnel (use `ssh -N -L 3000:127.0.0.1:3000 <alias>` for local forwarding). `MODAL_SANDBOX_TUNNEL_DOMAIN` controls only the displayed hostname; it does not provision DNS or a tunnel. T3 Code has a separate Modal HTTPS endpoint.

The Factory Dashboard's **Launch Fresh Sandbox** form offers **Automatic** for each Provider with a saved Sign-in, which marks manual sign-in when no Sign-in can be leased, or **Select accounts** to check one or more Provider Accounts of Codex, Claude, Antigravity, or OpenCode. Each checked account is leased as its own Sign-in, shows the reason when it is not eligible, and becomes its own T3 provider entry in the sandbox. The first checked account in account order is the primary: it takes the default entry, the default CLI home, and the Writing Model. A checked account that cannot be leased when the launch starts stops the launch, releases what it took, and keeps the selections on the form. A Sign-in is leased when the launch starts, so opening the form reserves nothing. Sign-ins are host-wide: the Modal Profile choice does not change which Sign-ins appear, only where a Modal sandbox's working copy is written. The form does not show Modal SDK or SOPS switches: it shows the **Is this admin sandbox?** checkbox checked by default for every repository and standalone launch. An Admin Sandbox fresh launch gets both toolings by default where supported (SOPS stays off on Docker Cloud and OpenShell); a non-admin launch gets neither regardless of repository name.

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

Set shared `WEB_UI_USERNAME` and `WEB_UI_PASSWORD`, the Bootstrap Configuration, and `FACTORY_HOST_SSH_*` in root `.env`. The single Vercel Factory Dashboard project needs `FACTORY_DASHBOARD_VERCEL_PROJECT_ID`; Factory Docs needs `FACTORY_DOCS_VERCEL_PROJECT_ID` and a connected Vercel account in Factory Settings; see [ADR 0200](docs/adr/0200-dashboards-use-an-authenticated-host-api-and-saved-provider-snapshots.md), [documentation deployment](docs/guides/deploying-documentation.md), and [Vercel dashboard releases](docs/guides/vercel-dashboards.md). For a consumer Factory Host, `modal-sandbox onboard` verifies and extracts the chosen Official Release and runs the host deployment sequence with `FACTORY_DEPLOYMENT_CHANNEL=official-release` and no GitHub or GHCR credentials. In Source Deployment Mode, run the retained `modal-sandbox infra` commands from the Factory Host or an Admin Sandbox; there is no Deployment Backend bootstrap. Development Sandboxes never receive the shared Dashboard login; each launch receives one revocable credential limited to its own repository environment records. On a fresh Factory Host the full order is in [Fresh Factory Host order](docs/guides/cli.md#fresh-factory-host-order):

```bash
modal-sandbox infra deploy --commit <40-character-commit>
modal-sandbox infra caddy --bootstrap --wildcard
modal-sandbox infra dashboard --commit <40-character-commit>
modal-sandbox infra dashboards --deploy --commit <40-character-commit>
modal-sandbox infra docs --commit <40-character-commit>
```

`modal-sandbox infra` is the only deployment CLI. `infra dashboard` deploys Factory Backend and host API/CLI routes to `/opt/sandbox-dashboard`; `infra dashboard --staging` deploys the isolated Preview Factory and owns its Vercel Preview release, alias, commit verification, and legacy web retirement; `infra dashboards` releases the single Vercel Factory Dashboard project; `infra docs` builds and publishes Factory Docs; `infra deploy`, `infra caddy`, and `infra t3-host` deploy the Resource Plane, Host Ingress Proxy, and Factory Host T3 Code Server. The removed `modal-sandbox deployment`, `modal-sandbox infra deployment-backend`, and `modal-sandbox infra deployer` command groups no longer exist (ADR 0247). `modal-sandbox host-service install|update|rollback|status|cutover --role live|staging` is the opt-in Factory Backend host-service path from a verified Official Release, committed `requirements-host.lock` and release-local checksum-verified pinned host CLIs; `cutover` (and `cutover --undo`) orchestrates the offline-tested role cutover/undo, stopping the old container before host-service activation and switching explicit host-service Caddy upstreams while preserving data, and it keeps the container-backed stack and manifest image set as the default until Preview/Production cutovers are authorized (ADR 0248).

The first host deployment or upgrade also idempotently removes the old **Core Deployment Stack** on the Factory Host: it stops and removes the `deployment-backend` Compose project containers and images, removes old `deploy.` Caddy routes, rewrites `factory-host-api.caddy` without `/deployment-api` through the validated ingress apply, and deletes `/opt/deployment-backend` without a backup. It never touches `/opt/factory-reservations`, and a host without the old stack changes nothing. Archive anything you need from `/opt/deployment-backend` before upgrading because no automatic backup is taken; retire the external `factory-deployer` Vercel project and DNS records manually. `FACTORY_DEPLOYER_VERCEL_PROJECT_ID` and `FACTORY_DEPLOYER_VERCEL_FINGERPRINT` are no longer read or removed.

In Source Deployment Mode, private GHCR pulls require a classic `GHCR_TOKEN` with `read:packages`; `GH_TOKEN` supplies GitHub repository and Actions access. Consumer Deployment Mode pulls only anonymously accessible digest-pinned Official Release images and needs no registry login. Modal credentials remain necessary for Development Sandbox operations; deployment commands use the Factory Host SSH connection.

**Factory Backend** runs on the **Factory Host** (`/opt/sandbox-dashboard`) backed by a host-local WAL SQLite database (`/opt/sandbox-dashboard/.data/factory.db`, moving to `/opt/factory-production/.data/factory.db` at the #765 Production cutover), serving the host API/CLI routes; the **Factory Dashboard** is hosted on Vercel, with no Factory Host dashboard web fallback. Prebuilt `:sha-<commit>` images are published on demand by the manual GitHub Actions workflow (`.github/workflows/images.yml`); `modal-sandbox infra <deploy|dashboard|t3-host>` pulls those GHCR images by default and skips Docker builds on the VPS (pass `--local-build` to upload sources and build directly on the VPS for dirty local edits). The Official Release manifest lists its 5 required images (three GHCR stack images and the two Docker Hub environment variants) and omits `dashboard-web` (CI still publishes it for the Installed Local Factory only). The installed Local Factory pulls `:latest`, promoted from a verified `:sha-<commit>` by the manual `.github/workflows/images-release.yml` workflow; promotion retags the built digest instead of rebuilding it. `modal-sandbox infra t3-host` pulls its pinned `software-factory-t3-host` image the same way.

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

**Historical:** the pre-upgrade step for the release that implements [ADR 0239](docs/adr/0239-retire-builder-and-model-fallback-from-the-core-factory-stack.md) was `modal-sandbox state settle-builder-workspaces` on the Factory Host. It paused each enrolled fallback worker in a running sandbox and settled each running Factory App's T3 thread through the [ADR 0129](docs/adr/0129-removing-a-builder-workspace-settles-its-thread.md) removal path. It deleted no Factory App record, worktree, branch, repository or T3 project, and running it again changed nothing already done. The [CLI reference](docs/guides/cli.md#settle-running-factory-apps-state-settle-builder-workspaces) describes its output and exit status.

You can run the Factory Backend and Next.js **Factory Dashboard** together with `pnpm run dev` (see [contributor Local development](#local-development)), or deploy the Factory Host and release the Vercel Factory Dashboard and Factory Docs once `FACTORY_HOST_SSH_HOST`, `FACTORY_HOST_SSH_KEY`, `APPS_BASE_DOMAIN`, and a Cloudflare DNS-01 token (`CLOUDFLARE_DNS_API_TOKEN` or `CLOUDFLARE_API_TOKEN`) are configured:

```bash
# Local Factory: Factory Backend and Factory Dashboard
pnpm run dev

# Deploy Factory Backend and host routes to /opt/sandbox-dashboard (https://<APPS_BASE_DOMAIN>)
modal-sandbox infra dashboard

# Release or verify the single Vercel-hosted Factory Dashboard
modal-sandbox infra dashboards --deploy --commit <40-character-commit>
modal-sandbox infra dashboards --refresh

# The Vercel dashboard project is intentionally not Git-connected (ADR 0203).
# The command exports tracked files only, so no .env, .secrets, untracked file,
# or build output reaches the deployment:
modal-sandbox infra dashboards --deploy --commit <40-character-commit>

# Explicitly resubmit after an uncertain prior submission (check Vercel first,
# or use --record to adopt a matching provider deployment):
modal-sandbox infra dashboards --deploy --commit <40-character-commit> --recover
modal-sandbox infra dashboards --record --commit <40-character-commit>

# Read or check the saved release record
modal-sandbox infra dashboards --status
modal-sandbox infra dashboards --refresh

# Build and publish Factory Docs (strict build, Vercel prebuilt upload, verify)
modal-sandbox infra docs --commit <40-character-commit>

# Deploy the Factory Host's own T3 Code Server to /opt/t3-host (https://t3.<APPS_BASE_DOMAIN>)
modal-sandbox infra t3-host

# Build and deploy the Factory Backend from local sources on the VPS
modal-sandbox infra dashboard --local-build

# Deploy an isolated Preview Factory to /opt/factory-staging (https://staging.<APPS_BASE_DOMAIN>)
# and own its Vercel Preview release, alias, and verification
modal-sandbox infra dashboard --staging --local-build

# Stop it and keep its .data; add --purge-data to remove Preview Factory state too
modal-sandbox infra dashboard --staging --down
```

See [Vercel dashboard releases](docs/guides/vercel-dashboards.md) for the quota and limits of the Vercel source upload above, verified 2026-12-13.

The **Preview Factory** is a second, isolated Factory Backend and dashboard set on the same Factory Host. It has its own `factory.db`, `t3-usage/`, state directories, Docker labels, and data directory `/opt/factory-preview/.data` (#765), so a candidate change can be exercised against the real host environment without touching the Production Factory at `https://<APPS_BASE_DOMAIN>`. Pass `--commit <sha>` to test prebuilt images and `--down` to stop it. Under #765 the Preview Factory's dashboard is the Vercel Preview environment at the alias `sf-factory-preview.vercel.app`; `infra dashboard --staging` publishes and aliases that release, verifies the pinned commit, and retires any legacy host Preview web container. The Preview backend's upstream defaults to `factory-staging-backend:8000` and is set with `FACTORY_STAGING_BACKEND_UPSTREAM` (see [environment reference](docs/reference/environment.md)). See [ADR 0184](docs/adr/0184-a-staging-factory-runs-beside-the-live-factory.md) and [ADR 0247](docs/adr/0247-remove-the-core-deployment-stack.md).

Before changing a factory or the shared Factory Host, agents and operators reserve it. Guarded commands reserve for themselves, and a second holder is refused with the first holder's owner and purpose. The standalone host ledger is `/opt/factory-reservations/factory-reservations.sqlite3` (`0700` directory, `0600` files), independent of both factories, and a fresh host's first guarded command creates it automatically:

```bash
# Hold the Preview Factory for a verification session, then run commands under it
modal-sandbox reservation acquire --scope staging --purpose "verify staging change"
export FACTORY_RESERVATION_ID=<id> FACTORY_RESERVATION_TOKEN=<token>
modal-sandbox infra dashboard --staging --local-build
modal-sandbox reservation release

# See what is held, including stale reservations that need an explicit takeover
modal-sandbox reservation status
```

Production and Preview reservations can coexist; a Factory Host reservation (`--scope host`) conflicts with both. A conflicting holder exits `3` and an unreachable ledger exits `1`; see [ADR 0188](docs/adr/0188-factory-reservations-serialize-live-staging-and-host-work.md) and the [CLI reference](docs/guides/cli.md#factory-reservations-modal-sandbox-reservation). Every SSH command verifies the confirmed Factory Host key pin from the local `known_hosts` copy or the Factory Config Store; run `modal-sandbox host pin` first if it is missing, and a changed host key fails without refreshing the pin.

The **Factory Host** card below the sandbox list opens the host's own T3 Code Server pairing links: view existing links, **Generate** a single-use 24-hour link, and **Copy** an active one. Sandbox launches and dialog loads never create a pairing link. The Next.js dashboard provides live sandbox inspection with accrued Modal costs and lifespan timers, snapshot management, a **Skills** page (`/skills`) for editing and atomically committing Shared Agent Skills under `skills/` in the GitHub `config` repository, a read-only **Database** page for the Factory Host's `factory.db` (ADR 0229), Factory Settings (Workspace sections for General Writing Model selection and its catalog, Default Repository, and the single **Apply to running sandboxes** control; Orchestration for T3 defaults and the whole-spec Raw YAML editor; OpenCode for non-secret OpenCode settings; Host Defaults; Factory Test User; Connections for the **GitHub Organization Connection** created through GitHub's App Manifest flow or verified import and used by every sandbox backend, **Sign in with Docker** for the Docker Connection, and the Staging Key delivered only to new Admin Sandboxes; and Modal for Modal Profiles including browser sign-in and live Modal Apps), and header links to the **Resources Dashboard** (`https://resources.<APPS_BASE_DOMAIN>`) and **Factory Docs** (`https://docs.<APPS_BASE_DOMAIN>`). Under **Settings → Connections → Factory Host**, fetch the host fingerprints, compare one with the host, then **Verify and activate** an address, SSH user, port, and private key. **Load from saved environment** fills the non-secret values from the `software-factory` environment and keeps the private key on the backend: the saved connection outranks `.env` and is delivered only to Admin Sandbox launches. **Settings → Devices** gives another computer that runs T3 Code the same Factory Host SSH access as an Admin Sandbox and Factory-brokered GitHub Organization Connection access without storing a broad GitHub token there. Its **Tailscale network** card signs the Factory Host in to the operator's tailnet with its own browser login and scans the host's visible netmap; no auth key or OAuth client is stored. **Scan devices** lists devices with direct or relayed reachability, and **Connect** mints a scanned device's enrollment Pairing URL over Tailscale SSH as the T3 user you confirm, moves it to the device's verified Tailscale IPv4 address, then consumes it itself; the device needs Tailscale SSH, the `t3` CLI, and LAN/tailnet connections in T3 Code. An installed device's **T3Code** button mints a separate single-use 24-hour Pairing URL for your own T3 client from the saved session. A Pairing URL can still be pasted directly (HTTPS, or a Tailscale IPv4 address over HTTP once the Factory Host's route to it is verified through Tailscale); confirm the two access rows, and Factory installs keys generated on that computer plus a format 2 bundle encrypted to them that contains the bound client credential, host connection, confirmed host key, and organization but no GitHub token or App key. **Test access**, **Refresh access**, and **Remove installed access** act through the installed device agent; the agent fetches short-lived GitHub installation tokens through its bound client token, and removal is cleanup rather than revocation of the shared Factory Host connection or GitHub Organization Connection. Test, Refresh, and Install also verify that the installed agent belongs to this Factory; an agent bound elsewhere is shown as **Agent bound to another Factory** instead of a generic failure. See [ADR 0205](docs/adr/0205-trusted-devices-connect-and-run-commands-over-tailscale.md), [ADR 0186](docs/adr/0186-trusted-devices-reach-the-factory-host-and-github.md), and [ADR 0219](docs/adr/0219-github-organization-connection-replaces-runtime-pats.md). See the [Factory Backend guide](docs/guides/control-plane.md), [documentation deployment guide](docs/guides/deploying-documentation.md), and [dashboard README](dashboard/README.md).

The **Sandboxes** page also shows **Modal Workspace usage**: recorded usage and applied credits reported directly by Modal's billing API for the whole workspace, with no assumed allowance. Remaining credits are unavailable because Modal's API does not expose that balance or payment-verification status. It loads on page entry or Modal Profile change, then updates only with **Refresh usage**. UTC month dates and last-updated times remain visible; failed refreshes keep matching prior values marked stale, while missing or invalid figures show unavailable. **All Profiles** shows one card per distinct Modal Workspace with its associated profiles, without adding figures together. Separate storage and network allowances are excluded, and the card links to Modal billing for verification. See the [Factory Backend guide](docs/guides/control-plane.md#modal-workspace-usage).

The **Sandboxes** page also shows saved **Docker Cloud usage** only while a Docker Connection is saved: account-wide recorded usage, credits applied, and every reported compute credit balance from Docker's Sandboxes billing API, with billing-cycle dates and a **Verify in Docker billing** link. Page entry reads the saved snapshot through `GET /api/docker-usage`; only **Refresh usage** (`POST /api/docker-usage/refresh`) contacts Docker. Missing or invalid figures show unavailable, a failed refresh keeps the last-good snapshot marked stale, and another Docker account never shows the previous account's figures. See [Docker Cloud usage](docs/guides/control-plane.md#docker-cloud-usage) and [ADR 0223](docs/adr/0223-docker-cloud-usage-is-a-saved-billing-snapshot.md).

The **Orchestration Spec** (Built-in Default in `sandboxes/shared/agent-config.yaml`) is managed across **Factory Settings**: **Workspace → General** edits Writing Model selection and its catalog, **Workspace → OpenCode** edits non-secret OpenCode settings, and **Workspace → Orchestration** edits T3 defaults and the whole-spec Raw YAML. It declares T3 thread/model defaults, the Writing Model catalog and selection, and non-secret OpenCode settings. It deliberately has no factory-wide Subagent Model default: a T3 `delegate_task` child inherits the caller's model unless the user selects one, and native Codex and Claude subagents are left unforced. The former `subagents` section and its Luna/Haiku defaults are retired, and saved copies are removed on read. The Factory Backend compiles the effective spec into `/etc/codex/config.toml`, `/etc/claude-code/CLAUDE.md`, `/etc/claude-code/managed-settings.json`, `/run/factory/t3-defaults.json`, and `opencode.json` at every launch and snapshot restore; **Apply to running sandboxes** in **Workspace → General** updates running containers explicitly and reports whether changes apply live or require a new session, relaunch, or new sandbox. See [Orchestration Spec](docs/guides/ai-tooling.md#orchestration-spec), [Codex subagent configuration](docs/guides/ai-tooling.md#codex-subagent-configuration), and [Delegated tasks](docs/guides/ai-tooling.md#delegated-tasks-in-t3-code).

The **Resources Dashboard → Host Ingress** page (`/ingress`) provides Caddy diagnostics, custom route management, and guarded configuration editing with validation and rollback. Production mounts `${CADDY_DIR:-/opt/caddy}` into `resources-web` at `/opt/caddy`; `CADDY_CONTAINER_NAME` defaults to `caddy`. Local development shows a not-detected state when Caddy is absent. Ingress controls use dashboard Basic Auth and are excluded from the Resources API. See [Host Ingress management](docs/guides/resource-plane-deployment.md).

The **Codex** and **Claude** tabs of the **Providers** section in Factory Settings (`/settings?section=providers&provider=codex` and `/settings?section=providers&provider=claude`) list each Provider Account as a card. **Add account** creates a card with its first Sign-in and starts that Sign-in's login: Codex uses an OpenAI device-code link and one-time code (enable device-code login in ChatGPT settings), and Claude uses Anthropic OAuth PKCE with a `code#state` paste. A card can hold several Sign-ins, named Sign-in 1, Sign-in 2, and so on. **Add sign-in** adds one once the card has an identity, and each Sign-in needs its own login. A Sign-in that a sandbox holds shows as in use and cannot be signed in again until that lease ends. A Sign-in whose refresh credential was revoked shows **Sign-in required**; **Sign in again** restores it. **Remove** takes effect at once for new leases: removal waits for active sandboxes to finish, and removing does not revoke the provider's access. Attempts resume when you return to the page, can be cancelled, and expire within 15 minutes; a failed, cancelled, or mismatched login keeps the previous credentials. See [Codex Sign-in login](docs/guides/ai-tooling.md#codex-sign-ins) and [Claude Sign-in login](docs/guides/ai-tooling.md#claude-sign-ins).

The **Antigravity** tab (`/settings?section=providers&provider=antigravity`) lists its Provider Accounts as cards. Each card holds one shared Sign-in, which every launch and the Quota Refresher may use at once. Add an account, open Google sign-in, and paste the returned code or final browser URL. Credentials persist in the Factory Host's private `factory.db`; each launch receives a copy of the environment it needs, which is never saved back. Existing `ANTIGRAVITY_TOKENS` entries are imported once; later restarts do not restore removed Sign-ins. The pinned CLI's published OAuth client is a repository constant, so no client variables are needed. Shared use across concurrent sandboxes awaits live verification, recorded in [ADR 0214](docs/adr/0214-sign-ins-are-held-on-the-factory-host-and-leased.md). Local CLI configuration, existing sandboxes, and snapshot behavior remain outside this migration. See [Antigravity Sign-ins](docs/guides/ai-tooling.md#antigravity-sign-ins).

The **OpenCode** tab (`/settings?section=providers&provider=opencode`) links to **Settings → Connections → OpenCode**, which manages the host-wide OpenCode Go key, the Exa web-search key, and the Context7 key. Factory verifies the OpenCode Go key through its usage endpoint without sending a model request; Context7 offers a browser **Connect** device flow. Fresh Dashboard, CLI `--remote`, and snapshot-restore launches read the current keys from the Factory Host's private store, where `OPENCODE_GO_API_KEY`, `EXA_API_KEY`, and `CONTEXT7_API_KEY` seed them once. The Quota Refresher also observes the OpenCode Sign-in; see the **Quotas** tab below. See [OpenCode credentials](docs/guides/ai-tooling.md#opencode-credentials).

In **Sandboxes → T3 Connect**, sign in through the verification page and one-time code, then use each sandbox's Connect toggle to make it available to the same account in the T3 Code Android app. One account is shared across all Modal Profiles and testing sandboxes. New T3 sandboxes launched from Sandboxes request linking only when **Link to T3 Connect** is checked while signed in; it starts unchecked. Signing in leaves existing sandboxes unchanged. Snapshots and CLI launches keep their existing launch behavior; their running sandboxes can be linked explicitly from Sandboxes. Capacity failures leave the sandbox running with its normal Pairing URL and an explicit Retry action. Factory cleans up its managed registrations on termination/expiry and retains failed cleanup across backend restarts. Disconnect account revokes managed links before removing the saved sign-in. Account OAuth credentials stay in the Factory Host's `factory.db`; only a sandbox-scoped credential reaches the sandbox. See [T3 Connect operation and recovery](docs/guides/control-plane.md#t3-connect).

Sign-ins are host-wide. Every Codex and Claude Sign-in is held in the Factory Host's `factory.db`, and a sandbox leases one Sign-in at a time. A Modal sandbox's working copy of a Codex or Claude Sign-in is written to a Volume of the selected Modal Profile's environment for the length of its lease. `CODEX_PROFILE_VOLUME_PREFIX` and `CLAUDE_PROFILE_VOLUME_PREFIX` name those working Volumes. `codexprofile status` and `claudeprofile status` report local authentication; the Factory Backend serves no status endpoint for them. Local CLI launches that use Codex or Claude Sign-ins need the Factory Backend endpoint (`MODAL_SANDBOX_ENDPOINT_URL`, defaulting to the host API on a Factory Host) and the dashboard login (`WEB_UI_USERNAME` and `WEB_UI_PASSWORD`). The Factory Backend acquires, stages, and saves each lease, and the CLI never receives a credential.

New sandbox images include Claude Code and the `claudeprofile current|login|status` utility. Inside a sandbox, `claudeprofile login` saves sign-in to the leased working copy attached to that sandbox, or locally when no Sign-in is leased. See the [CLI utility reference](docs/guides/cli.md#in-sandbox-claude-sign-in-utility).

The **Quotas** tab displays separate five-hour and weekly quotas (plus a monthly one for OpenCode), last-run timestamps, and provider errors. An in-process timer in the Factory Backend wakes every five minutes (wall-clock multiples of five), and the Quota Refresher starts a scheduled run only when the **Ping Interval** (default 30 minutes) has elapsed; pings skip weekly quota below 3% (for OpenCode, weekly or monthly) and already-started windows. The refresher takes an exclusive lease on one eligible Sign-in of each Codex and Claude Provider Account for each run, and skips an account with no eligible Sign-in, logging the reasons. Antigravity uses `gemini-4-hydrogen-low` across all configured Sign-ins. When an OpenCode Sign-in is saved, the refresher reads OpenCode's usage endpoint without a model request and shows its five-hour, weekly, and monthly windows; its Quota Ping is a minimal non-streaming request to the paid Go model `mimo-v2.6-flash`, sent only when the OpenCode Ping Setting is on, the five-hour window is unused, and at least 3% of both the weekly and monthly windows remain. OpenCode has no reserved slot: its allowance is shared with live sandboxes, and a ping spends real allowance. OpenCode quota and pings have been verified only with synthetic responses. The **Quota Refresher** section of Factory Settings (`/settings`) holds a **Ping Setting** per Provider (Codex, Claude, Antigravity, OpenCode), the global **Ping Interval** (5 to 360 minutes in steps of 5), and the **No-ping Period** (default 00:00–06:00 Asia/Kolkata), during which scheduled runs still check quotas but send no pings. The Quotas tab shows these settings read-only with the next scheduled run, and a separate log records the last 10 setting changes with timestamps. **Run Refresher Now** bypasses the No-ping Period but still honors each Provider's Ping Setting. Recent runs use responsive cards, retain all runs from the past 72 hours, and fetch 20 records per page. After a successful ping, missing reset times remain **Ping sent; reset pending** while bounded quota-only rechecks run; no reset time is inferred and the five-hour duplicate-ping cooldown remains in force. Ensure the account has a ready Sign-in that no sandbox is using, then use **Check Quotas** to verify observations. See [quota operation and controls](docs/guides/ai-tooling.md#quota-refresher).

The **Usage** tab (`/usage`) shows combined T3 Code usage stored on the Factory Host across Development Sandboxes and Modal Profiles. It reports total tokens, T3-reported USD cost, usage records, a daily token/cost trend, and provider/model token breakdowns. The default period is **Today** in the browser's time zone, with 7 days, 30 days, all retained history, and a custom range available. Opening the page or pressing **Refresh** recalculates the cached report; there is no timed refresh, and a failed refresh keeps the previous report visible with an error. The Factory Backend runs T3 Code's own reader over a staged snapshot, so its decoding, retention, pricing, and deduplication rules stay authoritative. See [ADR 0171](docs/adr/0171-factory-dashboard-reports-t3-usage-through-t3-code.md).

A Factory App record in the `apps` table is a legacy project-workspace launch record: its Development Sandbox, its T3 conversation and its Launch Request. Legacy records stay inert, and Hosted Apps have independent deployment lifecycles. The [glossary](GLOSSARY.md) defines these concepts.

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

`create-app` copies the selected starter source, glue, compose, Dockerfile, workspace and skill files from `app-template/` into the generated repository as ordinary project-owned files; `@repo/*` are local pnpm workspace modules compiled by `postinstall`, not release tarballs. `--github` creates and pushes the repository, `--deploy` (which requires `--github`) deploys it to the Factory Host, and `create-app` never launches a sandbox. `create-db` and `create-s3` print connection details and write no files; repository env files move through `push-repo-env` and `pull-repo-env` and the Secrets Store, and `env/<repo>/staging.env` holds Staging Credentials encrypted to the separate Staging Key. The Factory Host reads `staging_age_private_key` from Host Configuration, and Admin Sandboxes receive it as `STAGING_AGE_PRIVATE_KEY`.

Every SSH command to the Factory Host checks its key strictly. **First time on a new machine or sandbox**, make sure the key is pinned: run `modal-sandbox host pin` once (it shows the fingerprints and writes nothing until you confirm; the pin is stored in the Factory Config Store on the Factory Host, so other machines read it from there), then `modal-sandbox doctor credentials` to see each credential name and its `set`/`unset` state, whether the admin token is accepted, and the host key state (never a value; the map is in [AGENTS.md](AGENTS.md#factory-host-credentials)). On a Factory Host the operator may instead confirm the fingerprints and save the connection under Settings → Connections → Factory Host; that saved pin is authoritative for the host and Admin Sandboxes. Run `modal-sandbox doctor credential-locations` to find Resource Plane credentials outside `staging.env` and Factory App databases left on existing apps; it prints names only and writes nothing. For the Staging Key rollout, enter the key in Host Configuration, deploy S6 and S7 together, run `modal-sandbox host migrate-staging-key` on the Factory Host to review the dry run, then add `--apply`, relaunch sandboxes, and review the credential-locations report. Keep the old Age key in Host Configuration through the rollback window; retiring it is the operator's decision. Without a pin, SSH commands stop before connecting and name `modal-sandbox host pin`. See the [CLI reference](docs/guides/cli.md#factory-host-ssh-key-and-credentials-check-modal-sandbox-host-modal-sandbox-doctor).

Use [Resource Plane deployment](docs/guides/resource-plane-deployment.md) for SSH, local development, Caddy, and backups. Use [application creation and deployment](docs/guides/applications.md) for template options, cloud prerequisites, wildcard HTTPS, redeployment, and teardown.

Other installed commands include `push-repo-env`, `pull-repo-env`, `deploy-app`, `modal-sandbox state <migrate|backup|restore|settle-builder-workspaces>`, `modal-sandbox host-service <install|update|rollback|status|cutover>`, and `modal-sandbox infra <deploy|dashboard|dashboards|docs|caddy|t3-host>`. `deploy-app` deploys a GitHub repository with `--repo <name>` and optional `--branch`, pulling the GHCR image built by the project-owned `.github/workflows/factory-image.yml`; `--commit <sha>` pins the deployment to the exact commit checked, and `--build-on-host` selects the host-build fallback. Rollback selects an earlier GitHub ref whose image remains retained. `create-app --deploy` requires `--github` so the repository is pushed first. If a committed scaffold fails during GitHub creation or push, `create-app <name> --github --resume -y` reuses it and repeats only the push (and deploy when requested), without regenerating project files. `push-repo-env` refuses to put a Resource Plane credential in a config file outside `staging.env` when it targets the configured Resource Plane host or, for `DATABASE_URL`, carries the `sslrootcert=ca.crt` marker; external database URLs without the marker still pass. The [CLI reference](docs/guides/cli.md) describes their options.

Repository environment records live in the Factory Host's `factory.db` under `env/<repo>/` as age ciphertext (or the Secrets Store when enabled, ADR 0241), keeping repository `default.env`, `env.map`, `staging.env` and Git authorship. Removed feature, comparison, registration and per-app Vercel hosting code stops reading or writing its old `factory.db` rows; existing repositories and saved rows stay untouched, and no migration or deletion runs. `env/<repo>/` records remain available through `/api/project-records`, `push-repo-env` and `pull-repo-env`. Resource Plane resources stay available through `create-db` and `create-s3`, and the Vercel connection in **Factory Settings → Connections** serves the Factory Dashboard and Factory Docs releases.

For help choosing the right skill to create, run, modify, deploy, or report a problem in a project, see the [project workflow guide](docs/guides/project-workflows.md).

## Pending work and live verification

The eleven **Work-Item Lifecycle Skills** (defined in [`GLOSSARY.md`](GLOSSARY.md)) cover the full issue and pull-request lifecycle, from design alignment and triage through delivery, deployment acceptance, feedback and stale-claim recovery. Within that group, [`align-design`](.agents/skills/align-design/SKILL.md) refines and confirms a design, then offers **Create GitHub issue** or **Implement now**. [`create-issue`](.agents/skills/create-issue/SKILL.md) publishes the agreed scope with queue labels, so unblocked designs enter pending work as `ready-for-agent`. [`implement-work`](.agents/skills/implement-work/SKILL.md) is the shared implementation, repair, check, review and merge procedure used by Align Design and Complete Pending Work. Design agreement alone starts neither action; merging does not satisfy a required live acceptance check.

[`complete-pending-work`](.agents/skills/complete-pending-work/SKILL.md) accepts `$complete-pending-work [count | #<id> ...] [deploy]`: either an optional positive count as a run-wide hard cap shared across both phases OR one or more explicit `#<id>` GitHub IDs (mutually exclusive), plus an optional additive `deploy` flag in either order; invalid, mixed, duplicate, malformed (`#0`, `#abc`), or repeated `count` or `deploy` arguments print `Usage: complete-pending-work [count | #<id> ...] [deploy]` and change nothing. Targeted `#<id>` runs use a fail-all pre-claim check (`claim-ids`: `--select ready-for-agent` without `deploy`, `--select ready-or-deploy` with `deploy`), redirect any ineligible item to `$create-pending-work #<id> ...` first, and execute one bounded round with no refill and no repeat pass. Phase 1 delivery always runs when arguments are valid: with an explicit count it fills it in bounded claim rounds, each claiming the oldest remaining free `ready-for-agent` PRs and issues (FIFO) first ([work claims](docs/agents/pending-work.md#work-claims)), and stops at the cap or when a walk claims nothing without starting a repeat pass beyond it. When count is omitted, each bounded claim round claims every currently free `ready-for-agent` PR and issue and repeats in the same run only when the pass made durable progress (updates or closures created or freed new ready work, or a walk claimed at least one item) and free ready work exists; a full pass that makes no durable progress stops even if a failed walk left a free ready item, reporting failed and held items. Phase 1 implements, checks and merges, never deploys or verifies live, runs the post-merge checks it can run without a deployment, never asks or verifies operator steps, never clears `needs-operator-decision` or `needs-operator-action`, and relabels the open items its rounds' merges or closures unblock, releasing relabel-only claims before refilling remaining count capacity when a count was given or before the next omitted-count round. It fixes settled in-scope defects in the current PR or within the run's bounded repair budget of at most two consolidated repair + focused re-review rounds shared with review repairs, files an individual ordinary bug issue only for evidenced out-of-scope defects, and reports closed items, follow-up issues by kind, net issue change and read-only open label counts ([bugs found during the run](docs/agents/pending-work.md#bugs-found-during-the-run), [progress report](docs/agents/pending-work.md#progress-report)). Post-merge checks stay in their origin issue's live checks section: Phase 1 runs the ones it can after merging, an item stays open until its checks pass, and a check it cannot run stays on the item with the cause that gates it.

When `deploy` is passed, Phase 2 runs once after Phase 1 completes in the same invocation: carried-over Phase 1 items stay held into Phase 2 without taking a second slot (with `waiting-for-deployment` kept on items heading into Phase 2), and targeted deploy-set-only items skip Phase 1 implementation and enter Phase 2 directly. On queue runs, if count is omitted or `total_claimed < count`, Phase 2 claims only remaining free deploy-set items (`waiting-for-deployment` issues and `approved-action-pending` PRs and issues, ready or blocked) via `walk --select deploy` (passing `--count <remaining>` when count was given), which stays deploy-set-only so Phase 2 never grabs an undelivered `ready-for-agent` item ([work claims](docs/agents/pending-work.md#work-claims)). Phase 2 pins latest remote `main` once after Phase 1's merges (never starting a useless rollout for an item whose required code failed to merge in Phase 1; its dependent checks stay `blocked` and it keeps `waiting-for-deployment`). It never asks the operator, verifies or performs operator steps, or clears `needs-operator-decision` or `needs-operator-action`; it runs approved actions, deploys once (at most one coordinated rollout) through `deploy-core-factory-stack` when a runnable check or rollout-dependent approved action exists, runs the live checks with the T3 Code shared browser for UI, fixes only deployment bugs through `implement-work`, and files one individual bug issue for each failed non-deployment check. It clears `approved-action-pending` when its action is done or obsolete, and `waiting-for-deployment` after its rollout or a failed rollout with a blocker (except items whose Phase 1 code failed to merge); it never applies `approved-action-pending` itself. With count omitted, Phase 2 repeats only Phase 2 while another free item in its deploy claim sets can make progress now, within the one coordinated rollout and its declared deadline, request and retry budgets; a pass whose remaining items only wait on operator steps, open bug fixes, unmerged Phase 1 code, missing prerequisites or exhausted budgets stops and reports them, and a failed check's ready bug issue waits for a later `complete-pending-work` run, not the same invocation. Run-level outcomes stay singular across both phases: one final report, at most one pending decision issue batch, one Agent Feedback submission after the final merge across both phases, and one final claim release. See the [pending-work contract](docs/agents/pending-work.md#live-verification), [ADR 0242](docs/adr/0242-complete-live-verification-deploys-and-verifies.md), [ADR 0244](docs/adr/0244-operator-actions-are-approved-once-and-blocked-means-nothing-can-start.md) and [ADR 0252](docs/adr/0252-merge-complete-live-verification-into-complete-pending-work.md).

[`create-pending-work`](.agents/skills/create-pending-work/SKILL.md) accepts `$create-pending-work [count | #<id> ...]`: it takes the newest `count` free ones in any state (`blocked`, unlabeled or ready), exact named `#<id>` items in one bounded pass (`--select open`), or every currently free one when count is omitted; when count is omitted it repeats only its own procedure when a pass created or freed new free work it can make progress on now, never re-asking an unanswered or declined decision or re-handling an unchanged item in the same invocation, and an explicit count or `#<id>` is one bounded pass. `create-pending-work` is the only operator-facing pending-work skill: it records operator decisions, approvals and operator steps, verifies reported-done operator steps read-only, owns clearing `needs-operator-decision` and `needs-operator-action`, applies `approved-action-pending` when an approval is answered yes, and labels each item `ready-for-agent` when an agent can start any part of it, else `blocked` ([labels](docs/agents/pending-work.md#labels-and-live-gates)). Both check for conflicting work items: `create-pending-work` among its selection, `complete-pending-work` Phase 1 against every open ready item, filing one decision issue per conflict that needs the operator and continuing with the rest. Omitted-count repeat passes have no cross-skill handoff: each skill repeats only its own active procedure, a repeat pass stays in the same run and never resets repair rounds, the single coordinated rollout and its declared deadline, request and retry budgets, the final report, pending-decision issue batch, Agent Feedback submission or final claim release, and no skill waits, sleeps or polls for future work ([repeat rules](docs/agents/pending-work.md#repeat-rules)). Runs may overlap in one sandbox. [`release-claims`](.agents/skills/release-claims/SKILL.md) releases claims on named items, or on all of them, only when the operator asks.

## Verification and documentation

Ensure `.venv` is activated (`source .venv/bin/activate`) and `pnpm install` has been run at the repository root. In a fresh Development Sandbox worktree, run `repo-bootstrap --include python` from the worktree root to create its Worktree Virtualenv and install workspace dependencies; on a contributor host, follow [Install the contributor CLI](#install-the-contributor-cli) to create `.venv` with `python3 -m venv .venv` and install `requirements.txt`. `pnpm check --list` and each incomplete result name any missing prerequisite's exact setup command. Then run the developer checks from the repository root:

```bash
pnpm check                        # affected: checks and test files the branch's changes reach (origin/main; --base REF changes it)
pnpm check --all                  # complete: every check, each run once (use for broad or uncertain changes or the check runner)
pnpm check --regular              # affected regular-tier checks only
pnpm check --on-demand            # affected on-demand checks only
pnpm check --on-demand dashboard  # the named on-demand checks or subsystems, in full
pnpm check dashboard              # focused: the named subsystems (sandboxes, scripts, docs, dashboard, resource-plane, app-template) or check ids, both tiers, in full
pnpm check --list                 # the declared checks, their tier and paths, and what the current change selects
pnpm check --step-timeout 600 --prepare-timeout 180  # override the per-step and per-preparation timeouts (defaults 300s and 120s)
zensical serve              # documentation preview, run by hand
```

Each declared check has a tier ([ADR 0187](docs/adr/0187-developer-checks-and-prepared-test-run-builds.md), amended 2026-12-28; the declarations are in [`scripts/checks/registry.mjs`](scripts/checks/registry.mjs)). **Regular** checks cover inexpensive logic, contract checks and typechecks: the sandbox suite without its on-demand sections (its guards and its cheapest test files), and the Factory Dashboard tests and typechecks. **On-demand** checks cover the native T3 journeys, the slow sandbox tests moved out of the regular tier by measured time, the documentation and dashboard builds, Resource Plane, and the App Template packages and integration suite. By default `pnpm check` selects affected checks from the branch and working tree against the merge base with `origin/main` (`--base` changes the base): it follows imports, path literals, conftest fixtures and declared reads to the tests they reach, narrows the Python and `scripts/` Node checks to the reached test files, and runs whole-project checks whose paths changed. A changed code file with no reached dependent widens to its subsystem, an unowned file with no specific dependency widens to every check, and shared configuration or the check runner selects every check in full. The run prints why each check was selected and any widening; a file outside every subsystem is listed as not covered. `pnpm check --regular` and `pnpm check --on-demand` restrict affected selection to one tier; naming a check or subsystem runs it in full. A check reports `COVERED` only when another selected check confirmed in the same run that it executes its covering tests. Checks run concurrently up to `--jobs` (default the CPU count, at most 4); checks that share a resource, such as the sandbox suite or the App Template packages, run in turn. Every run ends with an `On-demand tests:` line that names each on-demand check with its time, or `On-demand tests: none (0s).` The complete run covers the sandbox Python suite, the Node tests of `scripts/`, the strict documentation build, the Factory Dashboard and Resource Plane tests, typechecks and builds, and the App Template packages and integration suite. The sandbox suite already runs the dev runner's Node tests and the documentation contracts, so those report `COVERED` in complete mode. The Docker steps pull through an empty Docker configuration (`.cache/checks/docker-anonymous`), so the operator's Docker login cannot change their result. A check is **incomplete**, not passed, when a declared prerequisite is missing (Docker, pnpm 12.25.1 for the App Template, the `.venv`, or installed dependencies) or when a test is skipped, because a skipped test is missing evidence. Each step and preparation runs in its own process group with a bounded timeout (default 300 s per step and 120 s per preparation; `--step-timeout` and `--prepare-timeout` override them in whole seconds). A timed-out step fails its check, naming the timed-out command and exit status 124; a timed-out preparation makes its check incomplete; both terminate the whole process group, and SIGINT or SIGTERM cancels active groups and reports a normal failed verdict with exit status 1. A step fails and a preparation makes its check incomplete when an outside signal ends the command or a wrapper (including a shell exit status 128 + n for a known signal, such as 143 for SIGTERM), naming the signal; a background descendant that outlives the command and ends before completion is also classified as non-pass, without relying on stdout close alone. Only an observable external signal clears the step timeout for prompt cleanup; a plain non-zero exit keeps the existing wait/timeout behavior, so a lingering descendant at the timeout is still exit 124, and runner SIGINT/SIGTERM still cancels during remaining-group cleanup. On Linux, live process-group membership is read from `/proc` and unreaped zombies are not alive; other platforms fall back to the process-group kill probe. The exit status is 0 when every check passed, 1 when one failed, and 2 when one is incomplete. Each check's output is kept in `.cache/checks/`. Complete checks and Next.js builds are supported on a Docker Cloud `medium` sandbox (4 CPU / 8 GiB), the built-in Docker Cloud size default; `small` (2 CPU / 4 GiB) can OOM-kill builds (exit 137), and all named sizes remain selectable.

`pytest` runs the sandbox Python suite with four worker processes and work stealing (`pytest-xdist`, included in the `dev` extra). Use `pytest -n 0` for a serial run or debugging, and override the worker count with `-n 2` on smaller machines. The registry runs the `sandboxes:native-t3` section with `-n 0` because its real T3 Code servers contend under parallel workers; other checks keep the worker defaults. For a focused module, use `pytest -n 0 sandboxes/tests/test_standards.py` to avoid worker startup overhead. Docker and native T3 integration checks still run when their tools are available.

The System Map's amended-by rule requires each entry to cite the ADRs that amend its citations, and those amenders' amenders, so one ADR amendment fans out through the map. After an amendment, `python -m sandboxes.tests.system_map_validator.fixer --check` lists the missing amenders for each entry's `adrs:` list; running it without `--check` appends them in place and changes no other line. It is an on-demand tool, not a Developer Check: `pnpm check` does not run it ([ADR 0187](docs/adr/0187-developer-checks-and-prepared-test-run-builds.md)). An amender with no `docs/adr` file is reported, not cited.

The Device Sign-in browser workflow check starts an isolated local dashboard with synthetic API responses and verifies discovery, approval, login callbacks, replacement, cancellation, sign-out, removal, and mobile layout. It needs an installed Chromium executable: `pnpm --dir dashboard/apps/web exec node scripts/verify-device-sign-ins.mjs --browser /path/to/chromium`. Add `--screenshots /path/to/output` to retain desktop/mobile images. It does not use real Connect or OpenAI credentials.

Every fresh Development Sandbox runs the shared repository bootstrap: `pnpm install` or `npm install` from the lockfile/package manifest, plus the `requirements.txt` install into `.venv` with `uv` when Modal tooling is enabled (`--modal`, or by default for a fresh Admin Sandbox launch). The Software Factory repository's requirements include the documentation dependencies. Host verification always requests the Python part of that declaration explicitly. Host preparation stages use a disposable executable home directory for downloaded package-manager versions, while keeping `/tmp` non-executable. `--modal` still requires valid `MODAL_TOKENS`. Existing or resumed sandboxes can install the current requirements manually. Inside a sandbox, `check-sf --context` (or `check-sf --json`) reports the launch, current worktree versus main checkout, selected Python environment, preview port, credential sources, and persistence boundaries without installing or contacting anything; see [AI tooling](docs/guides/ai-tooling.md#sandbox-orientation-report).

The [documentation homepage](docs/index.md) links the guides and architecture references. [Testing policy](testing.md), [Contributing](CONTRIBUTING.md), [security policy](SECURITY.md), [code of conduct](CODE_OF_CONDUCT.md), and [ADRs](docs/adr/index.md) describe project practices and decision history.

For every PR, follow the [PR evidence policy](https://github.com/YoungMahesh/software-factory/blob/main/.agents/skills/pr/SKILL.md#pr-evidence-policy) for UI screenshots, Before/After code logic flowcharts, and missing-evidence notes.

### Google Drive usage backups and restore

Factory Settings → Backup & Transfer connects one Google Drive account for the Factory Host. Create a Google Cloud OAuth **Web application** client, add the redirect URI shown in the card, then paste its client ID and secret and press **Connect Google Drive**. Only the `drive.file` scope is requested. The Factory Backend keeps the refresh token, OAuth client secret, and recovery passphrase age-encrypted with `<state_root>/.drive-backup.key`, so a copy of `factory.db` alone cannot reach Drive or open a backup.

The backend writes a complete age-encrypted T3 usage snapshot to the dedicated **Software Factory Backups** folder every day at 03:00 UTC, catches up after downtime, retries temporary failures, and keeps the newest 30 successful snapshots. **Back up now** runs the same path manually. A failed attempt never removes an older snapshot. **Show recovery passphrase** displays the operator copy to save in a password manager; it is the copy that survives losing the host.

**Restore T3 usage** accepts a Drive archive or an uploaded `.tar.gz.age` file and its recovery passphrase. It validates the whole archive, shows a summary, and pauses usage uploads until you confirm or cancel. A cancelled or invalid archive leaves the current usage store untouched. This protects T3 usage records only; full Factory Host recovery still uses `modal-sandbox state backup`/`restore` and the guides linked above. See [ADR 0172](docs/adr/0172-off-host-t3-usage-backups-in-google-drive.md).

### State backup and moving to another Factory

Factory Settings → Backup & Transfer offers a secret-free **Settings Export** and Google Drive T3 usage backup and restore. Credentials are not exported: to move to another Factory, import the Settings Export, refresh the Repository Catalog, then reconnect each Connection and Sign-in manually under **Settings → Connections** and **Providers**. Retrieve or recreate values such as the GitHub App private key, the Cloudflare tunnel token, the decryption keys, and the Resource Plane admin token; a new GitHub App may be needed if its private key was not kept. Codex and Claude Sign-ins are signed in again on the target Factory, and Device Sign-in provider credentials stay on their selected T3 hosts. Device management keys and sessions belong to protected Factory state backups, and generated callback secrets stay with each Factory Backend. See [ADR 0245](docs/adr/0245-retire-credentials-transfer.md).

`modal-sandbox state backup --output ./factory-backup.db` writes mode 0600 (along with a companion `.t3-usage.tar.gz` archive when `t3-usage/` exists beside `factory.db`) and warns that the unencrypted database contains credentials. Use `modal-sandbox state backup --output ./factory-backup.age --encrypt` for an age-encrypted backup; it prompts privately and confirms the passphrase. Restore with `modal-sandbox state restore --input ./factory-backup.age --yes`. The `--passphrase-file /path/to/private-file` option selects the passphrase (and implies encryption for backup); otherwise `FACTORY_BACKUP_PASSPHRASE` or a hidden prompt supplies it. No passphrase is accepted as a command-line value.
