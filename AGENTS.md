# Software Factory

Toolkit for provisioning, managing, and snapshotting isolated Development Sandboxes on Modal or OpenShell, paired with stateful persistence infrastructure (PostgreSQL 16, SeaweedFS S3, and control console).

Software Factory is partitioned into cohesive subsystems:
- **`sandboxes/` (Execution Plane)**: Python sandbox engine and CLI (`modal-sandbox`, `create-app`, `create-db`, `create-s3`), covering Modal gVisor/VM sandboxes and OpenShell sandboxes on Trusted Devices; Factory Backend built with FastAPI (`sandboxes/sandbox/web.py` and `sandboxes/sandbox/server.py` running in Docker on the Factory Host); test suites; and agent harnesses. Consult the `modal` skill (`.agents/skills/modal/SKILL.md`) when writing or modifying Modal SDK code.
- **`deployment-backend/` (Deployment Backend)**: Independent Factory Host Compose project with private HTTP and separate workers, implemented in `sandboxes/sandbox/deployment_host/`. Owns deployment jobs, SQLite history, and configuration snapshots. For upgrades, backup/restore, or recovery, read [`docs/guides/deployment-backend.md`](docs/guides/deployment-backend.md).
- **`dashboard-deployer/` (Deployment Dashboard)**: Authenticated browser interface and same-origin proxy to Deployment Backend. See [`dashboard-deployer/README.md`](dashboard-deployer/README.md).
- **`dashboard/` (Factory Dashboard)**: Next.js 16 / React 19 web dashboard and same-origin Basic-Auth BFF proxy (`dashboard/apps/web`) deployed to `/opt/sandbox-dashboard` via `modal-sandbox infra dashboard` and backed by the Factory Backend API. See [`dashboard/README.md`](dashboard/README.md). For backend deployment, maintenance, or recovery, read [`docs/guides/deployment-backend.md`](docs/guides/deployment-backend.md).
- **`resource-plane/` (Resource Plane)**: TypeScript/React 19 Next.js 16 console, PostgreSQL 16, SeaweedFS S3, and Model Context Protocol (MCP) server. See [`resource-plane/AGENTS.md`](resource-plane/AGENTS.md) for Resource Plane conventions.
- **`app-template/` (App Template)**: Canonical Next.js 16 + optional Expo React Native starter blueprint materialized by `create-app` (excluded from root `pnpm-workspace.yaml`, with allowlisted skills tracked in `app-template/skills.json`).

## Agent skills

### Issue tracker

GitHub issues on `sFactory0/software-factory` (using `gh` CLI). See [`docs/agents/issue-tracker.md`](docs/agents/issue-tracker.md).

### Triage labels

Canonical five-role triage vocabulary. See [`docs/agents/triage-labels.md`](docs/agents/triage-labels.md).

### Vision

[`VISION.md`](VISION.md) states why the factory exists and the principles new work is checked against. Read it before design work, and when a request seems to pull the factory in a new direction. When you meet a problem that is likely to recur, ask the operator "Should we modify the codebase?" (principle 8). When you stop to ask a question or propose a patch, use the `grill-with-docs` question format (principle 9). Decisions that belong to the operator are taken in the Factory Dashboard, not in a sandbox or at a command line (principle 11); until a dashboard action exists for one, ask in the principle 9 format.

### Domain docs

Single-context layout (`GLOSSARY.md` and `docs/adr/` at repo root). See [`docs/agents/domain.md`](docs/agents/domain.md).

### External downloads

[`downloads.yaml`](downloads.yaml) is the registry of official image and archive sources. Before a large download, run `python sandboxes/scripts/check_downloads.py --id <id>`. If a source is `slow`, `broken`, or `auth`, report the measured result to the operator and use a listed trusted `alternative`; never use an untrusted mirror or proxy. See [`docs/agents/downloads.md`](docs/agents/downloads.md).

### GitHub and Vercel usage policy

Before changing GitHub/Vercel integrations, dashboard data loading or refresh, background synchronization, or hosting/proxy routes, read [ADR 0199](docs/adr/0199-manual-external-data-refresh-and-direct-bulk-transfers.md). It defines manual external-data refresh and direct bulk transfers that bypass Vercel. Apply the policy to affected code and identify existing implementation gaps explicitly.

## Sandbox orientation

A Development Sandbox has four contexts that must not be conflated: the Sandbox Virtualenv and main checkout (`/root/software-factory`), the T3 Worktree a conversation edits, the image it was launched from, and the Factory Host. The **Workstation Context** (`/etc/factory/workstation.json`, or `WORKSTATION_CONTEXT_FILE`) names the workstation kind, isolation, capabilities, and access. Run `check-sf --context` (or `check-sf --json`) before relying on environment facts; plain `check-sf` remains the provenance summary. The report is read-only: it never installs dependencies, creates a virtualenv, or contacts an external service. It adds the launch flags and recorded commit, the current and main Git revisions, the Python environment the current worktree selects, the preview port, credential names and their owning surface, and what a snapshot or T3 Usage Persistence keeps. Missing facts are labelled unknown; investigate them instead of inferring them. On a snapshot, compare the recorded origin and resumed commits before assuming a worktree reflects the launch revision. A credential delivered by the Dashboard is a launch-time copy: refresh it in Factory Settings > Connections and relaunch; `modal-sandbox doctor credentials` shows names and states, never values.

## Factory Host credentials

The Factory Host's SSH settings still use the `RESOURCE_PLANE_SSH_*` prefix: they are the host's deploy credentials, not a database host. Read the map below before guessing a name, then run `modal-sandbox doctor credentials` to see each name and its `set`/`unset` state (never a value). Credentials whose location says Host Configuration live in the Factory Host's `factory.db`; on an operator machine the process environment and factory-root `.env` are the fallback.

<!-- generated:factory-host-credentials - edit the registry, then run python -m sandbox.docgen -->
### Factory Host SSH

| Credential | Purpose | Lives in | Who may hold it |
| :--- | :--- | :--- | :--- |
| `RESOURCE_PLANE_SSH_HOST` (fallback `DEPLOYMENT_HOST_SSH_HOST`) | Hostname or IP that `modal-sandbox infra`, `deploy-app` and `projects verify` SSH to. | Factory-root `.env` for bootstrap; after activation, the Factory Host connection in Factory Settings. Copied into the Deployment Backend's protected configuration snapshot. | Operator machine, Factory Host and factory-repository sandboxes. Never a project sandbox. |
| `RESOURCE_PLANE_SSH_USER` (fallback `DEPLOYMENT_HOST_SSH_USER`) | SSH user for Factory Host commands. | Factory-root `.env` for bootstrap; after activation, the Factory Host connection in Factory Settings. Defaults to `root`. | Operator machine, Factory Host and factory-repository sandboxes. Never a project sandbox. |
| `RESOURCE_PLANE_SSH_PORT` (fallback `DEPLOYMENT_HOST_SSH_PORT`) | SSH port for Factory Host commands. | Factory-root `.env` for bootstrap; after activation, the Factory Host connection in Factory Settings. Defaults to `22`. | Operator machine, Factory Host and factory-repository sandboxes. Never a project sandbox. |
| `RESOURCE_PLANE_SSH_KEY` (fallback `RESOURCE_PLANE_SSH_PRIVATE_KEY`, `DEPLOYMENT_HOST_SSH_KEY`) | Path to the Factory Host SSH private key; `RESOURCE_PLANE_SSH_PRIVATE_KEY` is the resolved key material a Deployment Backend worker reads. | Factory-root `.env` for the bootstrap path, normally `.secrets/resource_plane_ssh`; after activation, the write-only Factory Host connection in Factory Settings. Key material is also in the Deployment Backend's protected configuration snapshot. | Operator machine, the Factory Backend, Factory Host deployment workers and factory-repository sandboxes. Never a project sandbox. |
| Factory Host SSH host key | Public host key checked strictly on every SSH command; pin it once on the CLI or confirm it when activating the Factory Host connection. | Central Config Store at `factory-host/known_hosts`, or the Factory Host connection in Factory Settings; copied to `~/.config/software-factory/known_hosts` and delivered to factory-repository sandboxes. | Public key only; every machine and factory-repository sandbox that runs SSH commands to the Factory Host. |

### Dashboard and deployment

| Credential | Purpose | Lives in | Who may hold it |
| :--- | :--- | :--- | :--- |
| `WEB_UI_USERNAME` | Shared Basic-auth user for the Factory Dashboard, Deployment Dashboard, Factory Backend and Resources Dashboard. | Factory-root `.env`; `/opt/*/.env` on the Factory Host. | Operator machine and Factory Host. Never a Development Sandbox or a project's deployed runtime; a sandbox receives a repository-scoped Factory API credential instead. |
| `WEB_UI_PASSWORD` | Shared Basic-auth password for the Factory Dashboard, Deployment Dashboard, Factory Backend and Resources Dashboard. | Factory-root `.env`; `/opt/*/.env` on the Factory Host. | Operator machine and Factory Host. Never a Development Sandbox or a project's deployed runtime; a sandbox receives a repository-scoped Factory API credential instead. |
| `STAGING_WEB_UI_USERNAME` | Optional Basic-auth user for the Staging Factory; falls back to `WEB_UI_USERNAME`. | Factory-root `.env`; copied into `/opt/factory-staging/.env` on the Factory Host. | Operator machine and Factory Host. Never a project's deployed runtime. |
| `STAGING_WEB_UI_PASSWORD` | Optional Basic-auth password for the Staging Factory; falls back to `WEB_UI_PASSWORD`. | Factory-root `.env`; copied into `/opt/factory-staging/.env` on the Factory Host. | Operator machine and Factory Host. Never a project's deployed runtime. |
| `APPS_BASE_DOMAIN` | Root DNS domain for `https://<domain>` and the `deploy.`, `docs.`, `resources.` and hosted-app subdomains. | Factory-root `.env`. | Operator machine and Factory Host. Not a secret. |
| `FACTORY_PUBLIC_URL` | Optional public origin another device uses to reach the Factory Backend for Trusted Device access; defaults to `https://APPS_BASE_DOMAIN`. | Factory-root `.env`; the Staging Factory Compose file sets `https://staging.<APPS_BASE_DOMAIN>`. | Operator machine and Factory Host. Not a secret. |
| `GH_TOKEN` (fallback `GITHUB_TOKEN`) | GitHub and Central Config Store access for clones, pushes, issues and deployment workers. | Factory-root `.env` for the deployment copy; Host Configuration key `gh_token` for the runtime copy. | Operator machine, Factory Host and Development Sandboxes that work on repositories. Never a project's deployed runtime. |
| `GH_ORG_NAME` (fallback `GH_ORG`) | GitHub organization that owns the repositories and the Central Config Store. | Factory-root `.env` for the deployment copy; Host Configuration key `gh_org_name` for the runtime copy. | Operator machine, Factory Host and Development Sandboxes. Not a secret. |
| `GHCR_TOKEN` (fallback `GH_TOKEN`) | Optional GitHub Container Registry token for private images; `GH_TOKEN` is the fallback. `GHCR_USERNAME` names the registry user. | Factory-root `.env`; used by Deployment Backend workers for image pulls. | Operator machine and Factory Host deployment workers. Never a sandbox. |
| `GHCR_USERNAME` | Optional GitHub Container Registry user for private image pulls. | Factory-root `.env`; used with `GHCR_TOKEN` or `GH_TOKEN` by Deployment Backend workers. | Operator machine and Factory Host deployment workers. Never a sandbox. |
| `CLOUDFLARE_DNS_API_TOKEN` (fallback `CLOUDFLARE_API_TOKEN`) | DNS-01 token for the wildcard TLS certificate; `CLOUDFLARE_API_TOKEN` is the fallback. | Factory-root `.env`; written to `/opt/caddy/.env` on the Factory Host. | Operator machine and Factory Host. Never a sandbox. |
| `CLOUDFLARE_ACCOUNT_ID` | Cloudflare account ID for Factory Docs publishing. | Factory-root `.env`. | Operator machine and Factory Host. Never a sandbox. |
| `CLOUDFLARE_API_TOKEN` | Cloudflare API token for Factory Docs publishing; also a fallback for wildcard DNS. | Factory-root `.env`. | Operator machine and Factory Host. Never a sandbox. |

### Resource Plane

| Credential | Purpose | Lives in | Who may hold it |
| :--- | :--- | :--- | :--- |
| `RESOURCE_PLANE_DOMAIN` (fallback `RESOURCE_PLANE_URL`, `DB_HOST_URL`) | Resource Plane API hostname; derived from `APPS_BASE_DOMAIN` when unset. | Factory-root `.env`; Host Configuration key `resource_plane_domain` on a Factory Host. | Operator machine, Factory Host and Development Sandboxes. Not a secret. |
| `RESOURCE_PLANE_ADMIN_TOKEN` (fallback `RESOURCE_PLANE_TOKEN`, `DB_HOST_TOKEN`) | Bearer token for Resource Plane administration (`create-db`, `create-s3`, `projects provision`). | Host Configuration key `resource_plane_admin_token`; an existing `.env` value seeds it once. The other names are retired aliases the doctor still recognises. | Factory Host and factory-repository Development Sandboxes only. Never a project sandbox. |

### Host-held runtime credentials

| Credential | Purpose | Lives in | Who may hold it |
| :--- | :--- | :--- | :--- |
| `AGE_PRIVATE_KEY` (fallback `SOPS_AGE_KEY`) | Configuration-store decryption key for repository environment files. | Host Configuration key `age_private_key`; an existing `.env` value seeds it once. | Operator machine, Factory Host and Development Sandboxes that request SOPS. Never a project sandbox. |
| `STAGING_AGE_PRIVATE_KEY` | Staging Key that decrypts `staging.env`. | Host Configuration key `staging_age_private_key`; delivered only to factory-repository sandboxes. | Factory Host and factory-repository Development Sandboxes only. Never a project sandbox. |
| `MODAL_TOKENS` | JSON list of Modal Profiles for Development Sandbox launches and `--modal`. | Host Configuration Modal Profiles on a Factory Host; `~/.modal.toml` or this variable locally. | Operator machine, Factory Host and Development Sandboxes launched with `--modal`. |
| `EXA_API_KEY` | Native Exa web search in OpenCode. | Host Configuration key `exa_api_key`; an existing `.env` value seeds it once. | Operator machine, Factory Host and Development Sandboxes. Never a project's deployed runtime. |
| `CONTEXT7_API_KEY` | Context7 MCP documentation lookups in OpenCode. | Host Configuration key `context7_api_key`; an existing `.env` value seeds it once. | Operator machine, Factory Host and Development Sandboxes. Never a project's deployed runtime. |
| `CLOUDFLARE_TUNNEL_TOKEN` | Token for the preconfigured sandbox application tunnel. | Host Configuration key `tunnel_token`; an existing `.env` value seeds it once. | Operator machine, Factory Host and Development Sandboxes that start an application tunnel. |
<!-- /generated:factory-host-credentials -->

Never copy a Factory Host credential into a project's sandbox, repository or deployed runtime. `modal-sandbox projects verify` may run on the operator machine, the Factory Host, or a sandbox launched for the factory repository; project sandboxes remain refused. Staged deploys run only from the operator machine or the Factory Host. This rule covers Live deploys too. Exception (2026-12-11): the Live Factory dashboard was deployed for commit `aa07511a` from a factory-repository sandbox at the operator's direction; future Live deploys run from the operator machine or the Factory Host.

## Factory Host setup order

A fresh Factory Host is set up in one order: `infra deployment-backend bootstrap` first, because it creates the shared Docker network and the Factory Reservation ledger. Then `infra deploy`, `infra caddy --bootstrap --wildcard`, `infra dashboard`, `infra deployer`, and `infra t3-host`. Guarded host commands are refused until the backend is installed. The full order and what each step needs: [Fresh Factory Host order](docs/guides/cli.md#fresh-factory-host-order).

## Delegation

All work on this repository runs in T3 Code threads. Delegated children inherit the caller's model unless the operator or task names one; there is no factory-wide subagent model default.

- **Coordinate, delegate the legwork.** Fan independent work out as parallel children (`isolation:"worktree"` when they write). Each brief names its ADRs and its exit criterion. Do a trivial one-step task yourself.
- **Review before merge.** Check each child's result against the code and its ADR. The coordinator owns `VISION.md`, `GLOSSARY.md`, ADR numbers and merges.
- **Children do the work.** A delegated child starts no further children.

## Code & Verification standards

### Python edits and formatting

This repository does not run a formatter over Python files, so existing modules keep long lines and their original layout. An editor or agent tool that auto-formats on save with the globally installed `ruff` rewrites whole files and turns a focused change into a review-wide diff. When editing an existing Python file, apply the change as a targeted patch (`git apply`, or a small string-replacement script) and check `git diff --stat`. If a tool rewrote the file, restore it with `git checkout -- <file>` and reapply only the focused edit. New files may be written whole.

### Testing policy

Before creating, changing, reviewing, or removing tests, changing test configuration, or choosing verification, read and follow [`testing.md`](testing.md). It defines test-value criteria, methods, isolation, performance, and completion requirements for every subsystem.

### Pull request evidence

For every PR, follow the [PR evidence policy](.agents/skills/pr/SKILL.md#pr-evidence-policy): desktop/mobile screenshots for UI changes, Before/After Mermaid flowcharts for code logic changes, explanations for unchanged logic, and explicit notes for missing evidence and known reasons. This applies when creating or updating a PR in any subsystem.

### Verification

- **Automated tests**: Follow `testing.md`; `pnpm check` is the required complete run before finalizing changes. All tests and line budgets must pass cleanly.
- **Public repository URL**: Use `https://github.com/YoungMahesh/software-factory` for user-facing links, documentation, and GHCR defaults.
- **Development Repository**: `sFactory0/software-factory` is the working repository where issues, PRs, and latest changes land first, and it hosts the anonymous `app-template` release tarballs. Set `APP_TEMPLATE_REPOSITORY` to another `owner/repository` only when testing tarballs from a fork.
- **Public Repository**: `YoungMahesh/software-factory` is the public mirror for user-facing links, documentation, and GHCR defaults.
- **Root README ([`readme.md`](readme.md))**: Whenever changing CLI commands or flags, environment variables, subsystem structure, repository URLs, or setup/verification steps, update [`readme.md`](readme.md) (and [`docs/guides/cli.md`](docs/guides/cli.md) when CLI options change) and re-test any modified commands in `readme.md`.
- **Sandbox live verification**: Target `${GH_ORG_NAME}/software-factory` with `modal-sandbox --testing --repo software-factory` or `sandboxes/scripts/test_live_sandbox.py`. Terminate test sandboxes immediately after verification.
- **GitHub workflows are manual**: Every workflow in `.github/workflows/` runs only by `workflow_dispatch` (ADR 0179). When a change touches the package workflow inputs, run `gh workflow run app-template-packages.yml --ref <branch>` before handing off and name the run in the PR evidence. Release with `gh workflow run app-template-release.yml -f tag=app-template/<name>/vX.Y.Z` after pushing the tag.

### Universal file line budget and ratchet

- **Limit**: All production code files and executable automated test files (`.py`) in `sandboxes/` must not exceed 500 physical lines (`wc -l`), verified by `sandboxes/tests/test_standards.py`.
- **Exemptions**: Shell scripts (`.sh`), external static fixture data files (e.g. raw JSON fixtures, plain text data files, and environment templates), and `resource-plane/` are exempt.
- **Decomposition pattern**: Decompose large files into directory modules with private internal files behind a single small public interface (`__init__.py`), adhering to deep module principles. Test suites approaching or exceeding 500 lines must be decomposed into modular directory packages or subsystem test modules. Do not create shallow pass-through modules.
