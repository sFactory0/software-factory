# Software Factory

Provision Modal development sandboxes, manage persistent PostgreSQL and S3 resources, and scaffold applications from a shared starter template.

| Subsystem | Purpose |
| :--- | :--- |
| `sandboxes/` | Python CLI, Factory Backend, independent Deployment Backend, images, snapshots, and deployment tools |
| [`dashboard/`](dashboard/README.md) | Next.js 16 / React 19 Factory Dashboard and same-origin BFF proxy fronting the Factory Backend |
| [`dashboard-deployer/`](dashboard-deployer/README.md) | Independent Next.js Deployment Dashboard for Factory Dashboard, Resources Dashboard, and Factory Docs upgrades |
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
    Template["app-template/"] --> Scaffold["create-app"]
    Scaffold --> App["Application repository"]
    App --> Deploy["deploy-app over SSH"]
    Deploy --> VPS["VPS: Hosted Apps, dashboard/, /opt/caddy"]
    Sandbox --> Resources["Resource Plane<br/>Resources Dashboard, MCP, PostgreSQL, S3"]
    App --> Resources
```

## Install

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

If you plan to run `create-app`, the Factory Dashboard (`dashboard/`), the Deployment Dashboard (`dashboard-deployer/`), or the Resource Plane (`resource-plane/`) locally, also install **Node.js 20+** and **pnpm 10.31.0**, then install workspace dependencies from the repository root:

```bash
pnpm install
```

## Launch a sandbox

```bash
# Standalone workspace, without Cloudflare ingress
modal-sandbox --name dev-box --no-cloudflare

# Repository workspace with T3 Code (also enables headless browser tooling)
modal-sandbox --repo my-org/my-repo --t3

# VM with Docker, or an interactive XFCE desktop
modal-sandbox --name vm-box --vm --no-cloudflare
modal-sandbox --name desktop-box --xfce
```

Standalone launches (`--name`) require only `modal setup`. Repository launches (`--repo`) require `GH_TOKEN`; shorthand repository names also require `GH_ORG_NAME`. Copy [`.env.example`](.env.example) to `.env` when configuring integrations.

The launcher authorizes the public key in [`sandboxes/shared/ssh-key.pub`](sandboxes/shared/ssh-key.pub) and configures SSH to look for `~/.ssh/modal-sandbox`. The repository ships the maintainer's public key only (no private key), so generate your own pair and update `sandboxes/shared/ssh-key.pub` before connecting over SSH (or use `modal shell <sandbox-id>` directly):

```bash
ssh-keygen -t ed25519 -f ~/.ssh/modal-sandbox
cp ~/.ssh/modal-sandbox.pub sandboxes/shared/ssh-key.pub
chmod 600 ~/.ssh/modal-sandbox
```

Redeploy the Factory Backend stack (`modal-sandbox infra dashboard --local-build` for local edits, or push and build via `.github/workflows/images.yml`) after changing files used by the launch host.

Each launch creates an instance such as `dev-box-a1b2c3d4`. Use the **printed SSH alias**, including the generated suffix, rather than the requested app name. Standalone workspaces live at `/root/<instance-name>`; repository workspaces use `/root/<repo>`. New sandboxes have a 22-hour maximum lifetime and a 4-hour idle timeout; the dashboard countdown uses the recorded timeout for each sandbox.

Cloudflare application ingress requires `CLOUDFLARE_TUNNEL_TOKEN` and a tunnel route configured for port 3000. Without a token, startup skips the tunnel (use `ssh -N -L 3000:127.0.0.1:3000 <alias>` for local forwarding). `MODAL_SANDBOX_TUNNEL_DOMAIN` controls only the displayed hostname; it does not provision DNS or a tunnel. T3 Code has a separate Modal HTTPS endpoint.

The Factory Dashboard's **Launch Fresh Sandbox** form previews the Claude and Codex Sign-ins and Provider Account details for the selected Modal Profile. It marks manual sign-in when needed. Preview reads reserve no Sign-ins; if the reviewed selection changes before launch claims it, launch stops and refreshes the Sign-ins for review before retrying.

T3 Code setup defaults new threads to isolated Git worktrees when `defaultThreadEnvMode` is unset, preserving an explicitly configured mode. This repository also sets the worktree default in its root `t3.json`. See [AI tooling](docs/guides/ai-tooling.md).

See [setup](docs/getting-started/prerequisites.md), [quickstart](docs/getting-started/quickstart.md), and the [CLI reference](docs/guides/cli.md).

## Snapshots

```bash
modal-sandbox --snapshot <sandbox-id> --snapshot-ttl 30 --terminate
modal-sandbox --from-snapshot <image-id> --name resumed-box
```

Snapshots preserve files, including any credentials written to the filesystem. Treat them as sensitive. Resumption skips repository cloning and package installation, so an older snapshot does not automatically acquire new dependencies. See [snapshots](docs/architecture/snapshots.md) and [secrets](docs/architecture/secrets.md).

In **Snapshots → Launch Sandbox**, the editable name starts with the recorded Source Sandbox name, without an added `resumed-` prefix. Older snapshots use a suggestion derived from their label. With T3 Code enabled, snapshot launches automatically allocate available Codex and Claude Sign-ins using the same rules as fresh launches; they do not reuse the Source Sandbox's claims. If no Sign-in is available, the sandbox can still launch for manual sign-in.

## Factory Backend

Set shared `WEB_UI_USERNAME` and `WEB_UI_PASSWORD`, complete factory configuration, and `RESOURCE_PLANE_SSH_*` in root `.env`. Bootstrap **Deployment Backend** on the Factory Host from a clean, committed checkout with published GHCR images:

```bash
modal-sandbox infra deployment-backend bootstrap
```

Deployment Backend runs in its own Compose project at `/opt/deployment-backend`, with separate HTTP and job-worker containers, its own SQLite database, and immutable configuration snapshots. Set `DEPLOYMENT_BACKEND_URL=http://deployment-backend-api:8000` for host-container callers. For local development, tunnel host loopback port `18001` and use `DEPLOYMENT_BACKEND_URL=http://127.0.0.1:18001`. Modal credentials remain necessary for Development Sandbox operations; deployment control itself uses the Factory Host.

Private GHCR pulls require a classic `GHCR_TOKEN` with `read:packages`; `GH_TOKEN` supplies GitHub repository and Actions access. Keep registry credentials in the worker configuration snapshot, outside the HTTP and dashboard containers.

**Factory Backend** runs alongside **Factory Dashboard** and `quota-cron` on the **Factory Host** (`/opt/sandbox-dashboard`) backed by a host-local WAL SQLite database (`/opt/sandbox-dashboard/.data/factory.db`). Prebuilt `:sha-<commit>` images are published on demand by the manual GitHub Actions workflow (`.github/workflows/images.yml`); `modal-sandbox infra <deploy|dashboard|deployer>` pulls those GHCR images by default and skips Docker builds on the VPS (pass `--local-build` to upload sources and build directly on the VPS for dirty local edits).

For the Sign-in Pool upgrade, deploy the Factory Backend first, refresh Caddy ingress with `modal-sandbox infra dashboard`, then upgrade CLI launchers. Both providers use authenticated `/api/<provider>-admin/sandbox/{reserve,bind,release}` endpoints so new launches bind their claims and failed launches can release them. See [ADR 0117](docs/adr/0117-profile-pool-behind-provider-adapters.md).

If upgrading from the retired Modal state volume (`factory-state-v1`), migrate records into SQLite before starting the host stack:

```bash
# Import JSON records from factory-state-v1 (or --from-dir <export>) into factory.db
modal-sandbox state migrate --volume factory-state-v1 --db-path /tmp/factory.db

# Online hot backup and integrity-checked restore
modal-sandbox state backup --output ./factory-backup.db
modal-sandbox state restore --input ./factory-backup.db --yes
```

Deployment Dashboard shows the live Factory Dashboard commit beside the latest `main` commit (hash, message, IST time, and commits behind). Page loads never contact GitHub; only its **Refresh from GitHub** button does, and the last successful lookup time is always shown. The Deployment Backend upgrade writes `GH_ORG_NAME` into the host `.env` for this and refuses to run without it; upgrade Deployment Backend before Deployment Dashboard.

The [deployment guide](docs/guides/deployment-backend.md) gives bootstrap, independent upgrades, encrypted backup/restore, migration from the legacy Modal controller, and explicit recovery for interrupted jobs. Deployment history and snapshots move together; execution stays disabled during import and restore. Recovery from a Factory Host outage uses SSH or the VPS provider's console.

You can run the Factory Backend (`FACTORY_BACKEND_LOCAL=1 uvicorn sandbox.server:app --host 127.0.0.1 --port 8000` from `sandboxes/`), Next.js **Factory Dashboard** (`dashboard/`), and standalone **Deployment Dashboard** (`dashboard-deployer/`) locally (set `SANDBOX_CONTROL_PLANE_URL`, `DEPLOYMENT_BACKEND_URL`, `APPS_BASE_DOMAIN`, `WEB_UI_USERNAME`, and `WEB_UI_PASSWORD` in `.env` or the app's `.env`) or deploy both stacks to the VPS once `RESOURCE_PLANE_SSH_HOST`, `RESOURCE_PLANE_SSH_KEY`, `APPS_BASE_DOMAIN`, and a Cloudflare DNS-01 token (`CLOUDFLARE_DNS_API_TOKEN` or `CLOUDFLARE_API_TOKEN`) are configured:

```bash
# Local dashboard development servers
pnpm --dir dashboard dev
pnpm --dir dashboard-deployer dev

# Deploy Factory Backend, Factory Dashboard, and quota-cron to /opt/sandbox-dashboard (https://<APPS_BASE_DOMAIN>)
modal-sandbox infra dashboard

# Deploy standalone Deployment Dashboard to /opt/dashboard-deployer (https://deploy.<APPS_BASE_DOMAIN>)
modal-sandbox infra deployer

# Inspect the independent deployment controller and explicitly refresh its configuration
modal-sandbox deployment status
modal-sandbox deployment refresh-config --env-file .env

# Build and deploy uncommitted local changes on the VPS instead of pulling GHCR images
modal-sandbox infra dashboard --local-build
```

The Next.js dashboard provides the Builder for launching Builder Workspaces (choosing a running sandbox that has the selected features or launching a new one, Repository Catalog selection, and model selection), live sandbox inspection with accrued Modal costs and lifespan timers, snapshot management, Scratchpad (shared `Issues` drafts, open GitHub issues to hand to the Builder, plus `Raw` notes), Factory Settings (the Writing Model, Default Repository, Work on Issues Template, and Issue Improvement Prompt), and header links to the **Resources Dashboard** (`https://resources.<APPS_BASE_DOMAIN>`), **Deployment Dashboard** (`https://deploy.<APPS_BASE_DOMAIN>`), and **Factory Docs** (`https://docs.<APPS_BASE_DOMAIN>`). The standalone **Deployment Dashboard** (`https://deploy.<APPS_BASE_DOMAIN>`) provides **Deploy Factory Dashboard** (`https://<APPS_BASE_DOMAIN>`), **Deploy Resources Dashboard** (`https://resources.<APPS_BASE_DOMAIN>`), and **Deploy Factory Docs** (Cloudflare Pages at `https://docs.<APPS_BASE_DOMAIN>`) buttons backed by **Deployment Backend**. **Deploy Factory Dashboard** pins one commit from remote `main`, builds or verifies its GHCR images via `.github/workflows/images.yml` (`ensure_stack_images`) before maintenance starts, closes admission via HTTPS `/api/internal/maintenance/{close,status,open}`, drains active in-process requests/workers for up to 15 minutes, swaps the `/opt/sandbox-dashboard` containers over SSH without terminating running Modal sandboxes, and verifies health before reopening traffic. Failed replacements restore the previous image tag; partial dashboard failures retain the verified backend for retry. **Deploy Resources Dashboard** builds and deploys the single-unit `resource-plane` stack from `main` without interrupting **Factory Backend** (requires prior `modal-sandbox infra deploy` bootstrap; mutually exclusive with **Factory Dashboard** VPS builds). Factory Docs deployments run independently. The CLI can also use the backend through `--remote --endpoint-url <url>`. See the [Factory Backend guide](docs/guides/control-plane.md), [documentation deployment guide](docs/guides/deploying-documentation.md), [dashboard README](dashboard/README.md), and [Deployment Dashboard README](dashboard-deployer/README.md).

The **Sandboxes** page also shows a **Starter credit estimate**: estimated monthly credits used and remaining, assuming $30/month and no promotional credits. It loads on page entry or Modal Profile change, then updates only with **Refresh credits**. UTC month dates and last-updated times remain visible; failed refreshes keep matching prior values marked stale, while missing or inconsistent deductions show unavailable. **All Profiles** shows one card per distinct Modal Workspace with its associated profiles, without adding balances together. Storage and network allowances are excluded, and the card links to Modal billing for verification. See the [Factory Backend guide](docs/guides/control-plane.md#monthly-free-credits).

Factory provisions sandbox-wide native Codex subagent defaults of **GPT-6 Luna** (`gpt-6-luna`) with **`xhigh` reasoning** in `/etc/codex/config.toml` before startup, including snapshot restores. T3's `delegate_task` inherits the caller's model unless the call names a `target`, so the same file and `/etc/claude-code/CLAUDE.md` also instruct Codex and Claude to delegate to Luna and Haiku 5.5 unless you name a model. That instruction is advisory, not enforced. The main model is unchanged, and no persistent Codex or Claude Sign-in is written. Updated defaults reach new Dashboard launches after updating Factory Backend. See [Codex subagent defaults](docs/guides/ai-tooling.md#codex-subagent-defaults) and [Delegated tasks](docs/guides/ai-tooling.md#delegated-tasks-in-t3-code).

In **Scratchpad → Issues**, select a repository, enter a bug or feature request, and click **Improve** to prepare an editable GitHub issue template. Improve follows the **Issue Improvement Prompt** in Factory Settings, an editable text shared by every operator and repository whose default omits unknown template values and empty sections; the reply format is fixed and no cleanup is applied to the result. Issues uses only Scratchpad’s primary model, without fallback to other models. Review and revise the title/body, answer follow-ups or explicitly acknowledge unknown details, then click **Create GitHub issue**. Drafts auto-save across reloads, detect stale edits, and retain publication receipts; uncertain outcomes block duplicate creation until verified. The section links to the repository’s Issues page for browsing. To work on published issues, switch **Issues** to **Open on GitHub**, select issues (five per page, **Load more** for the next five), and click **Open in Builder**: the Builder receives the repository, a prompt rendered from the **Work on Issues Template** in Factory Settings, and a workspace name; review the prompt and sandbox there and launch. See the [Issues workflow and recovery details](dashboard/README.md#scratchpad-issues).

The **Resources Dashboard → Host Ingress** page (`/ingress`) provides Caddy diagnostics, custom route management, and guarded configuration editing with validation and rollback. Production mounts `${CADDY_DIR:-/opt/caddy}` into `resources-web` at `/opt/caddy`; `CADDY_CONTAINER_NAME` defaults to `caddy`. Local development shows a not-detected state when Caddy is absent. Ingress controls use dashboard Basic Auth and are excluded from the Resources API. See [Host Ingress management](docs/guides/resource-plane-deployment.md).

The **Codex** and **Claude** tabs of the **Providers** page (`/providers?provider=codex` and `/providers?provider=claude`) provide Login and Re-login for A/B/C: Codex uses an OpenAI device-code link and one-time code (enable device-code login in ChatGPT settings), while Claude uses Anthropic OAuth PKCE with `code#state` paste. Select a Modal Profile in the header (hidden on the host-wide Antigravity tab) and check the destination environment. The old `/codex-profiles`, `/claude-profiles`, and `/antigravity-profiles` routes were removed without redirects. Testing Mode sandboxes use the same production pool (a Sandbox Claim on A or C); any old `test-<prefix>-a/b/c` volumes are no longer used and can be deleted manually. Busy Sign-ins cannot be changed. Attempts resume when you return to the page, can be cancelled, and expire within 15 minutes; failed or cancelled re-login keeps previous credentials. Existing dashboard operators manage these shared Sign-ins. See [Codex Sign-in login](docs/guides/ai-tooling.md#codex-sign-ins) and [Claude Sign-in login](docs/guides/ai-tooling.md#claude-sign-ins).

The **Antigravity** tab (`/providers?provider=antigravity`) manages named Google Sign-ins shared across all Modal Profiles and launches, without exclusive credential Volumes. Add a sign-in, open Google sign-in, and paste the returned code or final browser URL. Credentials persist in the Factory Host's private `factory.db`; fresh Dashboard, Builder, and CLI `--remote` T3 launches receive runtime copies, while the Quota Refresher and Issue Draft writing use the same host Sign-ins. Existing `ANTIGRAVITY_TOKENS` entries are imported once; later restarts do not restore removed Sign-ins. Configure `ANTIGRAVITY_CLIENT_ID` and `ANTIGRAVITY_CLIENT_SECRET` for the pinned CLI's OAuth client. Local CLI configuration, existing sandboxes, and snapshot behavior remain outside this migration. See [Antigravity Sign-ins](docs/guides/ai-tooling.md#antigravity-sign-ins).

The **OpenCode** tab (`/providers?provider=opencode`) manages one host-wide OpenCode Sign-in, a saved OpenCode Go API key. Paste the key; Factory verifies it through OpenCode's usage endpoint without sending a model request, and the key is never displayed again. Fresh Dashboard, Builder, and CLI `--remote` T3 launches read the key from the Factory Host's private store, where `OPENCODE_GO_API_KEY` seeds it once. The Quota Refresher also observes this Sign-in; see the **Quotas** tab below. See [OpenCode Sign-in](docs/guides/ai-tooling.md#opencode-sign-in).

In **Sandboxes → T3 Connect**, sign in through the verification page and one-time code, then use each sandbox's Connect toggle to make it available to the same account in the T3 Code Android app. One account is shared across all Modal Profiles and testing sandboxes; a sandbox hosting several Builder Workspaces uses the same toggle. New T3 sandboxes launched from Sandboxes request linking by default, with an opt-out. Signing in leaves existing sandboxes unchanged. Builder, Snapshots, and CLI launches keep their existing launch behavior; their running sandboxes can be linked explicitly from Sandboxes. Capacity failures leave the sandbox running with its normal Pairing URL and an explicit Retry action. Factory cleans up its managed registrations on termination/expiry and retains failed cleanup across backend restarts. Disconnect account revokes managed links before removing the saved sign-in. Account OAuth credentials stay in the Factory Host's `factory.db`; only a sandbox-scoped credential reaches the sandbox. See [T3 Connect operation and recovery](docs/guides/control-plane.md#t3-connect).

When `CODEX_PROFILE_VOLUME_PREFIX` or `CLAUDE_PROFILE_VOLUME_PREFIX` is enabled, local CLI launches also require `MODAL_SANDBOX_ENDPOINT_URL` and `WEB_UI_USERNAME` / `WEB_UI_PASSWORD` to reserve a Sign-in through the Factory Backend. The prefix must match the backend configuration. Update the backend and CLI launchers together before enabling dashboard login: older launchers do not honor login reservations. An unreachable backend blocks shared Sign-in attachment; launches with an unconfigured Sign-in Pool retain local sign-in behavior.

New `--t3` images include Claude Code and the `claudeprofile current|login|status` utility. Builder offers **Claude Code · Default** when `CLAUDE_PROFILE_VOLUME_PREFIX` is configured. Inside a sandbox, `claudeprofile login` saves sign-in on its attached A/C volume, or locally when no Sign-in is available. See the [CLI utility reference](docs/guides/cli.md#in-sandbox-claude-sign-in-utility).

The **Quotas** tab displays separate five-hour and weekly quotas (plus a monthly one for OpenCode), last-run timestamps, and provider errors. The `quota-cron` sidecar ticks `POST /api/quotas/refresh` against `factory-backend:8000` every five minutes, and the in-process Quota Refresher starts a scheduled run only when the **Ping Interval** (default 30 minutes) has elapsed; pings skip weekly quota below 3% (for OpenCode, weekly or monthly) and already-started windows. Codex **B** and Claude **B** (when `CLAUDE_PROFILE_VOLUME_PREFIX` is set) are reserved for the refresher, while **A/C** serve sandboxes. Antigravity uses `gemini-4-hydrogen-low` across all configured Sign-ins. When an OpenCode Sign-in is saved, the refresher reads OpenCode's usage endpoint without a model request and shows its five-hour, weekly, and monthly windows; its Quota Ping is a minimal non-streaming request to the paid Go model `mimo-v2.6-flash`, sent only when the OpenCode Ping Setting is on, the five-hour window is unused, and at least 3% of both the weekly and monthly windows remain. OpenCode has no reserved slot: its allowance is shared with live sandboxes, and a ping spends real allowance. OpenCode quota and pings have been verified only with synthetic responses. The **Quota Refresher** section of Factory Settings (`/settings`) holds a **Ping Setting** per Provider (Codex, Claude, Antigravity, OpenCode), the global **Ping Interval** (5 to 360 minutes in steps of 5), and the **No-ping Period** (default 00:00–06:00 Asia/Kolkata), during which scheduled runs still check quotas but send no pings. The Quotas tab shows these settings read-only with the next scheduled run, and a separate log records the last 10 setting changes with timestamps. **Run Refresher Now** bypasses the No-ping Period but still honors each Provider's Ping Setting. Recent runs use responsive cards, retain all runs from the past 72 hours, and fetch 20 records per page. After a successful ping, missing reset times remain **Ping sent; reset pending** while bounded quota-only rechecks run; no reset time is inferred and the five-hour duplicate-ping cooldown remains in force. Ensure B has a saved independent sign-in and no active sandbox owner, then use **Check Quotas** to verify observations. See [quota operation and controls](docs/guides/ai-tooling.md#quota-refresher).

A Builder Workspace is a development workspace with its own coding conversation. Multiple Builder Workspaces can use the same Target Repository and share a Development Sandbox; Hosted Apps have independent deployment lifecycles. The [glossary](GLOSSARY.md) defines these concepts.

## Persistence and applications

Scaffold a new Next.js (and optional Expo) application locally with zero cloud prerequisites:

```bash
create-app my-app -y
```

To provision persistent PostgreSQL 16 and SeaweedFS S3 on a Linux VPS with Docker and wire cloud apps, configure `.env` with `RESOURCE_PLANE_SSH_HOST` and an explicit `RESOURCE_PLANE_SSH_KEY` (canonically `.secrets/resource_plane_ssh`):

```bash
modal-sandbox infra deploy --check-only
modal-sandbox infra deploy
modal-sandbox infra caddy --bootstrap --wildcard

create-db app-db --write-env
create-s3 app-assets --write-env
create-app my-app --cloud
```

`create-app --cloud` requires `GH_TOKEN`, `GH_ORG_NAME`, configured Git authorship (`user.name`/`user.email`), a deployed Resource Plane, `sops` on the host, and a private `${GH_ORG_NAME}/config` repository for encrypted environment secrets.

Use [Resource Plane deployment](docs/guides/resource-plane-deployment.md) for SSH, local development, Caddy, and backups. Use [application creation and deployment](docs/guides/applications.md) for template options, cloud prerequisites, wildcard HTTPS, redeployment, and teardown.

Other installed commands include `push-repo-env`, `pull-repo-env`, `deploy-app`, `modal-sandbox state <migrate|backup|restore>`, and `modal-sandbox infra <deploy|dashboard|deployer|caddy>`. The [CLI reference](docs/guides/cli.md) describes their options.

Factory Projects are registered in the Central Config Store at `projects/<repo>/features.yml`, where the manifest records implemented factory capabilities and the applied App Template release. Connect an existing repository explicitly with `modal-sandbox projects connect <repo>`; a GitHub repository newly created through the App Scaffolder enrolls automatically. App Template recording requires its immutable `app-template/v<VERSION>` tag and successful install, typecheck, build, and default-branch checks. A saved inventory retry receipt makes `create-app` return status 2; use the printed `modal-sandbox projects retry <receipt>` command to complete only that update. See [ADR 0102](docs/adr/0102-factory-project-inventory-and-app-template-releases.md) for details.

## Verification and documentation

Ensure `.venv` is activated (`source .venv/bin/activate`) and `pnpm install` has been run at the repository root:

```bash
pytest
zensical build --strict
zensical serve
pnpm --dir dashboard test
pnpm --dir dashboard typecheck
pnpm --dir dashboard build
pnpm --dir dashboard-deployer test
pnpm --dir dashboard-deployer typecheck
pnpm --dir dashboard-deployer build
```

For a fresh Software Factory repository sandbox with Modal tooling enabled, startup installs `requirements.txt`, including documentation dependencies. `--modal` requires valid `MODAL_TOKENS`. Existing or resumed sandboxes can install the current requirements manually.

The [documentation homepage](docs/index.md) links the guides and architecture references. [Contributing](CONTRIBUTING.md), [security policy](SECURITY.md), [code of conduct](CODE_OF_CONDUCT.md), and [ADRs](docs/adr/index.md) describe project practices and decision history.
