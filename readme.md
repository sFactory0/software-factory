# Software Factory

Provision Modal development sandboxes, manage persistent PostgreSQL and S3 resources, and scaffold applications from a shared starter template.

| Subsystem | Purpose |
| :--- | :--- |
| `sandboxes/` | Python CLI, Factory Backend, independent Deployment Backend, images, snapshots, and deployment tools |
| [`dashboard/`](dashboard/README.md) | Next.js 16 / React 19 Factory Dashboard and same-origin BFF proxy fronting the Factory Backend |
| [`resource-plane/`](resource-plane/README.md) | Resources Dashboard and Resources API, PostgreSQL 16, and SeaweedFS S3 |
| [`app-template/`](app-template/README.md) | Next.js 16 starter with optional Expo mobile client, database, authentication, and agent skills |

## Architecture

```mermaid
flowchart LR
    CLI["CLI"] --> Launcher["Sandbox launcher"]
    Dashboard["Factory Dashboard<br/>(dashboard/ BFF)"] --> ControlPlane["Factory Backend API<br/>(sandboxes/sandbox/function.py)"]
    Deployer["Deployment Dashboard"] --> DeploymentBackend["Deployment Backend<br/>(sandboxes/sandbox/deployment_function.py)"]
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

If you plan to run `create-app`, the Factory Dashboard (`dashboard/`), or the Resource Plane (`resource-plane/`) locally, also install **Node.js 20+** and **pnpm 10.31.0**, then install workspace dependencies from the repository root:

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

Redeploy the Factory Backend after changing files on the launch host.

Each launch creates an instance such as `dev-box-a1b2c3d4`. Use the **printed SSH alias**, including the generated suffix, rather than the requested app name. Standalone workspaces live at `/root/<instance-name>`; repository workspaces use `/root/<repo>`.

Cloudflare application ingress requires `CLOUDFLARE_TUNNEL_TOKEN` and a tunnel route configured for port 3000. Without a token, startup skips the tunnel (use `ssh -N -L 3000:127.0.0.1:3000 <alias>` for local forwarding). `MODAL_SANDBOX_TUNNEL_DOMAIN` controls only the displayed hostname; it does not provision DNS or a tunnel. T3 Code has a separate Modal HTTPS endpoint.

T3 Code setup defaults new threads to isolated Git worktrees when `defaultThreadEnvMode` is unset, preserving an explicitly configured mode. This repository also sets the worktree default in its root `t3.json`. See [AI tooling](docs/guides/ai-tooling.md).

See [setup](docs/getting-started/prerequisites.md), [quickstart](docs/getting-started/quickstart.md), and the [CLI reference](docs/guides/cli.md).

## Snapshots

```bash
modal-sandbox --snapshot <sandbox-id> --snapshot-ttl 30 --terminate
modal-sandbox --from-snapshot <image-id> --name resumed-box
```

Snapshots preserve files, including any credentials written to the filesystem. Treat them as sensitive. Resumption skips repository cloning and package installation, so an older snapshot does not automatically acquire new dependencies. See [snapshots](docs/architecture/snapshots.md) and [secrets](docs/architecture/secrets.md).

## Factory Backend

Set `WEB_UI_USERNAME` and `WEB_UI_PASSWORD` in root `.env` and bootstrap **Deployment Backend** from a clean, committed checkout:

```bash
modal deploy sandboxes/sandbox/deployment_function.py
```

Use the same Modal workspace/environment for both backends. Configure `MODAL_TOKEN_ID` / `MODAL_TOKEN_SECRET`, or explicitly select an active profile in `MODAL_TOKENS`, for Deployment Backend's deployment identity. Set `DEPLOYMENT_BACKEND_URL` in root `.env` to the new app's printed `fastapi_app` origin.

Before the first migration or any manual Factory Backend redeployment, drain old requests/workers and stop the old backend App so state-authority revisions cannot overlap. Then publish Factory Backend:

```bash
modal deploy sandboxes/sandbox/function.py
```

The [deployment guide](docs/guides/deployment-backend.md) gives bootstrap, independent service upgrades, and interrupted-job recovery steps.

For local edits without committing first, run `ALLOW_DIRTY_DEPLOY=1 modal serve sandboxes/sandbox/function.py`. When `RESOURCE_PLANE_SSH_KEY` is configured in `.env`, `modal deploy` reads its key material into `RESOURCE_PLANE_SSH_PRIVATE_KEY` for deployment configuration snapshots.

You can run the Next.js Factory Dashboard (`dashboard/`) and standalone **Deployment Dashboard** (`dashboard-deployer/`) locally (set `SANDBOX_CONTROL_PLANE_URL`, `DEPLOYMENT_BACKEND_URL`, `APPS_BASE_DOMAIN`, `WEB_UI_USERNAME`, and `WEB_UI_PASSWORD` in `.env` or the app's `.env`) or deploy both to the VPS once `RESOURCE_PLANE_SSH_HOST`, `RESOURCE_PLANE_SSH_KEY`, `APPS_BASE_DOMAIN`, and a Cloudflare DNS-01 token (`CLOUDFLARE_DNS_API_TOKEN` or `CLOUDFLARE_API_TOKEN`) are configured:

```bash
# Local dashboard development server
pnpm --dir dashboard dev

# Local Deployment Dashboard development server
pnpm --dir dashboard-deployer dev

# Build and deploy production Factory Dashboard to https://<APPS_BASE_DOMAIN>
modal-sandbox infra dashboard

# Build and deploy standalone Deployment Dashboard to https://deploy.<APPS_BASE_DOMAIN>
modal-sandbox infra deployer
```

The Next.js dashboard provides the Builder for launching Builder Workspaces (including Prime Sandbox reuse, Repository Catalog selection, and model selection), live sandbox inspection with accrued Modal costs and lifespan timers, snapshot management, Scratchpad (`Ideas` and `Raw` notes plus shared `Issues` drafts), and header links to the **Resources Dashboard** (`https://resources.<APPS_BASE_DOMAIN>`), **Deployment Dashboard** (`https://deploy.<APPS_BASE_DOMAIN>`), and **Factory Docs** (`https://docs.<APPS_BASE_DOMAIN>`). The standalone **Deployment Dashboard** (`https://deploy.<APPS_BASE_DOMAIN>`) provides **Deploy Factory Dashboard** (`https://<APPS_BASE_DOMAIN>`), **Deploy Resources Dashboard** (`https://resources.<APPS_BASE_DOMAIN>`), and **Deploy Factory Docs** (Cloudflare Pages at `https://docs.<APPS_BASE_DOMAIN>`) buttons backed by **Deployment Backend**. **Deploy Factory Dashboard** pins one commit from remote `main`, drains backend operations for up to 15 minutes, deploys/verifies **Factory Backend**, then deploys **Factory Dashboard** from that same commit. Backend replacement uses a maintenance window; existing sandboxes keep running. A failed replacement attempts restoration of the previous backend; a failed dashboard offers dashboard-only retry while retaining the verified backend. **Deploy Resources Dashboard** builds and deploys the single-unit `resource-plane` stack from `main` without interrupting **Factory Backend** (requires prior `modal-sandbox infra deploy` bootstrap; mutually exclusive with **Factory Dashboard** VPS builds). Factory Docs deployments run independently. The CLI can also use the backend through `--remote --endpoint-url <url>`. See the [Factory Backend guide](docs/guides/control-plane.md), [documentation deployment guide](docs/guides/deploying-documentation.md), [dashboard README](dashboard/README.md), and [Deployment Dashboard README](dashboard-deployer/README.md).

In **Scratchpad → Issues**, select a repository, enter a bug or feature request, and click **Improve** to prepare an editable GitHub issue template. Issues uses only Scratchpad’s primary model, without fallback to other models. Review and revise the title/body, answer follow-ups or explicitly acknowledge unknown details, then click **Create GitHub issue**. Drafts auto-save across reloads, detect stale edits, and retain publication receipts; uncertain outcomes block duplicate creation until verified. The section links to the repository’s Issues page for browsing. See the [Issues workflow and recovery details](dashboard/README.md#scratchpad-issues).

The **Resources Dashboard → Host Ingress** page (`/ingress`) provides Caddy diagnostics, custom route management, and guarded configuration editing with validation and rollback. Production mounts `${CADDY_DIR:-/opt/caddy}` into `resources-web` at `/opt/caddy`; `CADDY_CONTAINER_NAME` defaults to `caddy`. Local development shows a not-detected state when Caddy is absent. Ingress controls use dashboard Basic Auth and are excluded from the Resources API. See [Host Ingress management](docs/guides/resource-plane-deployment.md).

The **Codex Profiles** page provides Login and Re-login for A/B/C through an OpenAI sign-in link and one-time code. Select a Modal Profile in the header and check the destination environment; testing volumes have a separate switch. Busy profiles cannot be changed. Attempts resume when you return to the page, can be cancelled, and expire within 15 minutes; failed or cancelled re-login keeps the previous credentials. Enable device-code login in your ChatGPT account or workspace settings. Existing dashboard operators manage these shared profiles. See [Codex Profile login](docs/guides/ai-tooling.md#codex-profiles).

When `CODEX_PROFILE_VOLUME_PREFIX` is enabled, local CLI launches also require `MODAL_SANDBOX_ENDPOINT_URL` and the existing `WEB_UI_USERNAME` / `WEB_UI_PASSWORD` to reserve a profile through the Factory Backend. The prefix must match the backend configuration. Update the backend and CLI launchers together before enabling dashboard login: older launchers do not honor login reservations. An unreachable backend blocks shared-profile attachment; launches with an unconfigured profile pool retain local sign-in behavior.

The **Quotas** tab displays separate five-hour and weekly quotas, last-run timestamps, and provider errors. A VPS `quota-cron` sidecar dispatches the Modal Quota Refresher every 30 minutes; automatic requests skip 00:00–06:00 IST, weekly quota below 3%, and already-started windows. Codex **B** is reserved for the refresher, while **A/C** serve sandboxes. Antigravity uses `gemini-4-hydrogen-low` across all configured profiles. The combined dashboard action updates Factory Backend before the dashboard; ensure B has a saved independent sign-in and no active sandbox owner, then use **Check Quotas** to verify observations. See [quota operation and controls](docs/guides/ai-tooling.md#quota-refresher).

A Builder Workspace is a development workspace with its own coding conversation. Multiple Builder Workspaces can use the same Target Repository and share a Prime Sandbox; Hosted Apps have independent deployment lifecycles. The [glossary](GLOSSARY.md) defines these concepts.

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

Other installed commands include `push-repo-env`, `pull-repo-env`, and `deploy-app` alongside `modal-sandbox infra <deploy|dashboard|deployer|caddy>`. The [CLI reference](docs/guides/cli.md) describes their options.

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
