# CLI Reference (`modal-sandbox`)

The `modal-sandbox` CLI is the primary developer interface for provisioning, managing, and snapshotting cloud sandboxes.

## Command Syntax

```bash
modal-sandbox [OPTIONS]
```

---

## Command Options

| Flag | Type | Default | Description |
| :--- | :--- | :--- | :--- |
| `-n, --name` | string | `None` | Modal App name for standalone runs; the instance gets a generated suffix. Mutually exclusive with `--repo`. |
| `-r, --repo` | string | `None` | Target GitHub repository (`<owner>/<repo>` or shorthand `<repo>`). |
| `-b, --github-branch` | string | `main` | Git branch to clone and checkout. |
| `--full-clone` | flag | `False` | Perform a full Git clone (default is shallow clone with depth 50). |
| `--vm` | flag | `False` | Provision a Linux VM Sandbox with Docker daemon instead of standard container. |
| `--xfce` | flag | `False` | Provision an interactive XFCE 4 desktop and Google Chrome (automatically enforces `--vm`). |
| `--xfce-port` | integer | `3000` | Port for the noVNC websockify desktop bridge. |
| `--xfce-password` | string | `None` | Optional password for VNC session authentication (defaults to passwordless). |
| `--testing` | flag | `False` | Use testing mode. The `${GH_ORG_NAME}/software-factory` baseline keeps its repository name. Other targets receive a `test-` prefix if needed. |
| `--t3` | flag | `False` | Launch T3 Code server with encrypted pairing URL and ASCII QR code. |
| `--browser` | flag | `False` | Pre-bake headless Playwright Chromium for browser automation (implied by `--t3`). |
| `--react-native` | flag | `False` | Install Android SDK/NDK, OpenJDK 17, Watchman, and Metro bundler tunnel. |
| `--modal` | flag | `False` | Create the sandbox virtualenv, install Modal and requirements.txt, and configure Modal Profiles from required `MODAL_TOKENS`. |
| `--no-cloudflare` | flag | `False` | Disable Cloudflare application ingress; without a tunnel token startup also skips initialization. |
| `--no-ssh-config` | flag | `False` | Do not automatically append SSH connection details to `~/.ssh/config`. |
| `--sops` | flag | `False` | Retain Age private key in `~/.config/sops` for interactive debugging. |
| `--remote` | flag | `False` | Send launch or snapshot requests to the Factory Backend HTTP API. |
| `--snapshot <id>` | string | `None` | Capture a filesystem snapshot of a running sandbox ID. |
| `--from-snapshot <img-id>` | string | `None` | Launch a fresh sandbox from an existing filesystem snapshot image ID. |
| `--snapshot-ttl <days>` | integer | `30` | Snapshot retention period in days (used with `--snapshot`). |
| `--terminate` | flag | `False` | Terminate the sandbox immediately after taking a snapshot. |
| `--endpoint-url` | URL | `MODAL_SANDBOX_ENDPOINT_URL` | Factory Backend URL; only valid with `--remote`. |
| `--snapshot-timeout` | integer | `180` | Capture timeout in seconds; only valid with `--snapshot`, must be positive. |
| `--profile` | string | `None` | Modal Profile for launch and in-sandbox tooling. |
| `--t3-port` | integer | `3775` | T3 server port, used with `--t3`. |
| `--t3-ssh-host` | string | Instance name | Override SSH alias used by T3 and CLI connection registration; requires `--t3`. |
| `--t3-usage-volume` | string | `t3code-usage-v1` | History/transcript volume; requires `--t3`, incompatible with `--no-t3-persist`. |
| `--no-t3-persist` | flag | `False` | Disable T3 history/transcript synchronization; requires `--t3`. |
| `--metro-port` | integer | `8081` | Metro port, used with `--react-native`. |
| `--memory` | integer | `None` | Deprecated: with `--vm`, sets swap to twice this value in GB; does not set VM RAM. |

`--testing` also accepts `--test`, and `--t3` accepts `--t3code`. `--t3` implies browser tooling. Capture-only flags cannot be combined with launch configuration. `--name` and `--repo` are mutually exclusive; restoring without `--repo` requires `--name`. See [setup](../getting-started/prerequisites.md) for SSH keys and [ingress](../architecture/ingress.md) for tunnel prerequisites.


---

## Common Usage Examples

### 1. Launch a Standalone Development Sandbox
```bash
modal-sandbox --name dev-box
```

### 2. Clone a Target Repository with AI Agent Stack
```bash
modal-sandbox -r my-service -b feature-auth --t3 --browser
```

### 3. Launch a Full Linux VM with Docker Daemon
```bash
modal-sandbox --name integration-box --vm
```

### 4. Launch an Interactive Cloud Desktop with Google Chrome
```bash
# Automatically launches XFCE 4 desktop, noVNC on port 3000, and Google Chrome in VM mode
modal-sandbox --name desktop-box --xfce

# Optional: specify a password to protect the remote VNC session
modal-sandbox --name secure-desktop --xfce --xfce-password "my-secret-pass"
```

### 5. Capture a Snapshot and Terminate
```bash
modal-sandbox --snapshot sb-abcdef123456 --terminate
```

### 6. Resume from Snapshot
```bash
modal-sandbox --from-snapshot im-9876543210 --name resumed-dev
```

---

## In-Sandbox Claude Profile Utility

New `--t3` images include `claudeprofile`:

```bash
claudeprofile current
claudeprofile login
claudeprofile status
```

`current` prints the attached A/C profile, or `none`. `login` runs Claude Code sign-in and saves it on the attached profile volume; without a profile, sign-in stays local to the sandbox. `status` reports local authentication and, when `CLAUDE_STATUS_SECRET` and the HTTPS `MODAL_SANDBOX_ENDPOINT_URL` are configured, read-only pool status. Profile B is reserved for quota refresh. See [Claude Profiles](ai-tooling.md#claude-profiles) for dashboard login and coordinated allocation.

## Central Config Store CLI Utilities (`config/env/`)

### `modal-sandbox projects`

Registers repositories explicitly in `config/projects/<repo>/features.yml` and retries pending inventory writes. A connected project can have an empty `features` mapping until a factory capability has been verified.

```bash
# Explicitly connect one existing repository in GH_ORG_NAME
modal-sandbox projects connect my-service

# Retry only an inventory write after scaffolding or registration reported a receipt
modal-sandbox projects retry a1b2c3d4e5f6
```

`connect` requires `GH_ORG_NAME` and a GitHub repository-write token (`GH_TOKEN` or `--token`). Existing project names are bare repository names in that organization. Retry receipts live under `$XDG_STATE_HOME/software-factory/project-retries/` (default `~/.local/state/software-factory/project-retries/`) and contain no GitHub token. App Template retry verifies that the default branch still points to the checked commit; rerun verification if it changed.

| Option | Command | Description |
| :--- | :--- | :--- |
| `--org` | `connect` | Organization containing the selected repository and Central Config Store (defaults to `GH_ORG_NAME`). |
| `--token` | `connect`, `retry` | GitHub token (defaults to `GH_TOKEN`). |

### `push-repo-env`
Encrypts and commits repository secrets or Git authorship into the centralized `config` repository under `env/<repo>/` without leaving sensitive unencrypted keys in the workspace. Checks `env/<repo>/env.map` in `config` before pushing so monorepo `.env` files at paths other than `.env` are discovered and synchronized cleanly.

```bash
# Sync all local files listed in env/<repo>/env.map (plus unmapped root .env -> default.env)
# Prompts [y/N] per file when multiple or non-root paths exist; auto-pushes when only root .env exists
push-repo-env [-r <repo>] [-o <org>] [-t <token>] [--recipient <key>]

# Non-interactive sync of all existing local files listed in env/<repo>/env.map
push-repo-env --all [-r <repo>] [-o <org>] [-t <token>] [--recipient <key>]

# Push a single mapped file (reuses existing vault filename from env/<repo>/env.map automatically)
push-repo-env -e apps/web/.env [-r <repo>] [-o <org>] [-t <token>] [--recipient <key>]

# Register and push a new custom or subpath environment file (e.g. .env.local -> env/<repo>/local.env)
# NOTE: -d/--dest is REQUIRED when -e is not yet in env.map and is not repo-root .env
push-repo-env -e .env.local -d local.env [-r <repo>] [-o <org>] [-t <token>] [--recipient <key>]

# Push repository-specific Git authorship to env/<repo>/git.env
push-repo-env git --name "Jane Doe" --email "jane@example.com" [-r <repo>] [-o <org>] [-t <token>] [--recipient <key>]
```

#### `push-repo-env` Options

| Flag | Type | Default | Description |
| :--- | :--- | :--- | :--- |
| `-r, --repo` | string | Origin remote | Target repository name. |
| `-o, --org` | string | `GH_ORG_NAME` | Target GitHub organization hosting `config`. |
| `-t, --token` | string | `GH_TOKEN` | GitHub Personal Access Token with repository write permissions. |
| `-e, --env` | path | — | Push a single local source environment file (if omitted, checks `env/<repo>/env.map`). |
| `-d, --dest` | string | Mapped or `default.env` | Destination filename in vault for single-file push. **Required for new unmapped files other than repo-root `.env`**. Automatically creates or updates `env/<repo>/env.map` in `config`. |
| `--all` | flag | `False` | Push all existing local files mapped in `env/<repo>/env.map` (plus unmapped root `.env`) without prompting. Mutually exclusive with `-e` and `-d`. |
| `--allow-binary` | flag | `False` | Allow encrypting new destination files with unknown/binary extensions (existing `env.map` entries are allowed implicitly). |
| `--recipient` | string | Default key | Age public recipient key for SOPS encryption. |

#### `push-repo-env git` Options

| Flag | Type | Default | Description |
| :--- | :--- | :--- | :--- |
| `--name` | string | `GIT_AUTHOR_NAME` | Git author and committer name (or configured `git config user.name`). |
| `--email` | string | `GIT_AUTHOR_EMAIL` | Git author and committer email (or configured `git config user.email`). |
| `-r, --repo` | string | Origin remote | Target repository name. |
| `-o, --org` | string | `GH_ORG_NAME` | Target GitHub organization hosting `config`. |
| `-t, --token` | string | `GH_TOKEN` | GitHub Personal Access Token with repository write permissions. |
| `--recipient` | string | Default key | Age public recipient key for SOPS encryption. |

### `pull-repo-env`
Pulls and decrypts environment secrets from `config` (`env/<repo>/`) into the local directory (mode `0600`) and applies repository Git authorship locally to `.git/config`.

```bash
# Pull application secrets into .env and configure local Git authorship
pull-repo-env [-r <repo>] [-o <org>] [-d .env] [--optional]
```

#### `pull-repo-env` Options

| Option | Default | Description |
| :--- | :--- | :--- |
| `-r, --repo` | Git origin repository | Vault repository scope. |
| `-o, --org` | Detected owner / `GH_ORG_NAME` | Organization hosting `config`. |
| `-t, --token` | GitHub credential resolution | Explicit GitHub access token. |
| `-k, --key` | Age key resolution | Explicit Age decryption key. |
| `-d, --dest` | `.env` | Root environment destination; other mapped files use manifest destinations. |
| `--optional`, `--ignore-missing` | `False` | Exit successfully when secrets are unavailable. |

### `ghclone`
Clones a target repository and automatically pulls decrypted secrets and Git authorship into the cloned directory via `pull-repo-env`.

```bash
ghclone my-service
```

---

## Factory State Migration & Backup (`modal-sandbox state`)

Manages the host-local SQLite state database (`factory.db`, defaulting to `/opt/sandbox-dashboard/.data/factory.db` on the Factory Host when that directory exists, otherwise `resolve_state_paths()`):

```bash
# One-time migration from legacy Modal Volume factory-state-v1 (or an exported JSON directory):
modal-sandbox state migrate --volume factory-state-v1 --db-path /opt/sandbox-dashboard/.data/factory.db
modal-sandbox state migrate --from-dir ./exported-state --db-path ./factory.db

# Integrity-checked online SQLite hot backup via sqlite3.Connection.backup():
modal-sandbox state backup --output ./factory-backup.db

# Restore after verifying PRAGMA integrity_check:
modal-sandbox state restore --input ./factory-backup.db --yes
```

## Resource Plane & VPS Infrastructure Deployment

Running bare `modal-sandbox infra` prints help for its explicit subcommands (`deploy`, `dashboard`, `deployer`, `deployment-backend`, and `caddy`). All `infra` subcommands read `RESOURCE_PLANE_SSH_HOST`, `RESOURCE_PLANE_SSH_USER`, `RESOURCE_PLANE_SSH_PORT`, and `RESOURCE_PLANE_SSH_KEY` from the root `.env` or environment and target canonical `/opt/*` VPS directories. By default, image-based deploys pull prebuilt `:sha-<commit>` GHCR images (building on demand via `.github/workflows/images.yml` when absent); pass `--local-build` to upload local sources and build Docker images directly on the VPS instead.

### `modal-sandbox infra deploy`
Automates turnkey deployment of the persistent **Resource Plane** (PostgreSQL 16, SeaweedFS S3 object storage, and the **Resources Dashboard**) to `/opt/resource-plane` on a remote Linux VPS over SSH.

The deployment command runs over native SSH and streaming `tar` via `subprocess`, verifying SSH reachability and remote Docker daemon requirements, optionally building/verifying GHCR images (or syncing `resource-plane/` when `--local-build` is set), passing `WEB_UI_USERNAME` and `WEB_UI_PASSWORD` securely for `./deploy.sh`, executing `./deploy.sh`, and syncing `RESOURCE_PLANE_DOMAIN` (defaulting to `resources.<APPS_BASE_DOMAIN>` when `APPS_BASE_DOMAIN` is set) and `RESOURCE_PLANE_ADMIN_TOKEN` into `.env`.

```bash
# Verify SSH and remote Docker connectivity without deploying:
modal-sandbox infra deploy --check-only

# Deploy to /opt/resource-plane using prebuilt GHCR images for HEAD (or --commit):
modal-sandbox infra deploy

# Upload local resource-plane/ and build images directly on the VPS:
modal-sandbox infra deploy --local-build
```

#### `infra deploy` Options

| Flag | Type | Default | Description |
| :--- | :--- | :--- | :--- |
| `--check-only` | flag | `False` | Probe SSH connection and remote Docker status without deploying files or starting containers. |
| `--local-build` | flag | `False` | Build the Resource Plane Docker image directly on the VPS instead of pulling prebuilt GHCR images. |
| `--commit` | string | local `HEAD` | Deploy Resource Plane image for a specific Git commit SHA. |

### `modal-sandbox infra dashboard`
Deploys **Factory Backend** (`factory-backend:8000` with SQLite `.data/factory.db`), **Factory Dashboard** (`sandbox-dashboard-web:3000`), and `quota-cron` to `/opt/sandbox-dashboard` on the VPS using `RESOURCE_PLANE_SSH_*`, `APPS_BASE_DOMAIN`, `SANDBOX_DASHBOARD_UPSTREAM` (default `factory-backend:8000`), and Cloudflare DNS-01 configuration from `.env`. Each deploy records `NEXT_PUBLIC_DASHBOARD_COMMIT`, pulls `:sha-<commit>` GHCR images (or uploads sources and builds on the VPS with `--local-build`, preserving `.data/`), configures Caddy apex routing on `https://<APPS_BASE_DOMAIN>` (routing `/launch`, `/snapshot`, `/health`, `/api/version`, `/api/codex/profiles`, `/api/claude/profiles`, `/api/codex-admin/sandbox/{reserve,bind,release}`, `/api/claude-admin/sandbox/{reserve,bind,release}`, and `/api/internal/maintenance/*` to `factory-backend:8000` alongside `https://resources.<APPS_BASE_DOMAIN>`), and cleans up any legacy `/opt/sandbox-dashboard-staging` stack or Caddy route.

```bash
# Pull prebuilt GHCR images and deploy /opt/sandbox-dashboard (https://<APPS_BASE_DOMAIN>)
modal-sandbox infra dashboard

# Upload local sandboxes/, dashboard/, app-template/ and build on the VPS
modal-sandbox infra dashboard --local-build
```

#### `infra dashboard` Options

| Flag | Type | Default | Description |
| :--- | :--- | :--- | :--- |
| `--local-build` | flag | `False` | Upload sources and build Docker images directly on the VPS instead of pulling prebuilt GHCR images. |
| `--commit` | string | local `HEAD` | Deploy images for a specific Git commit SHA. |

### `modal-sandbox infra deployer`

Requires `DEPLOYMENT_BACKEND_URL` pointing to the independently bootstrapped Factory Host Deployment Backend (`http://deployment-backend-api:8000` inside the shared Docker network). See [deployment setup and recovery](deployment-backend.md). The web button deploys Factory Backend before Factory Dashboard; the CLI subcommand here updates only the deployment console itself.
Deploys the standalone Next.js **Deployment Dashboard** (`dashboard-deployer/`) to `/opt/dashboard-deployer` (`dashboard-deployer-web:3000`) on the VPS, pulling its GHCR image (or building on the VPS with `--local-build`), wiring `https://deploy.<APPS_BASE_DOMAIN>` through `/opt/caddy/conf/apps/dashboard-deployer.caddy`, and cleaning up any legacy `/opt/sandbox-dashboard-staging` stack or Caddy route.

```bash
# Pull prebuilt GHCR image and deploy standalone Deployment Dashboard to /opt/dashboard-deployer
modal-sandbox infra deployer

# Build standalone Deployment Dashboard directly on the VPS
modal-sandbox infra deployer --local-build
```

#### `infra deployer` Options

| Flag | Type | Default | Description |
| :--- | :--- | :--- | :--- |
| `--local-build` | flag | `False` | Upload sources and build Docker images directly on the VPS instead of pulling prebuilt GHCR images. |
| `--commit` | string | local `HEAD` | Deploy images for a specific Git commit SHA. |

---

### `modal-sandbox infra deployment-backend`

Installs or upgrades the independent private Deployment Backend stack at `/opt/deployment-backend`. Uses the existing `RESOURCE_PLANE_SSH_*` connection settings and shared `WEB_UI_*` authentication from root `.env`. API and worker images are pinned to one full source revision; application image builds continue in GitHub Actions. Bootstrap leaves execution disabled until configuration and any imported state have been verified.

```bash
modal-sandbox infra deployment-backend bootstrap --commit <40-character-commit>
modal-sandbox infra deployment-backend upgrade --commit <40-character-commit>
```

Options: `--host`, `--user`, `--port`, and `--key` override SSH settings; `--commit` selects the image/source revision. Actions are `bootstrap`, `deploy`, and `upgrade`. Upgrade refuses active deployment execution or maintenance.

### `modal-sandbox deployment`

Operates the independent Deployment Backend over SSH. Global `--host`, `--user`, `--port`, and `--key` override Factory Host connection settings; `--local-dir` selects an already installed local stack. Place global options before the operation.

| Operation | Purpose |
| :--- | :--- |
| `status` | Show controller settings and durable job outcomes. |
| `pause` / `resume` | Explicitly pause or enable job submissions and execution. |
| `refresh-config --env-file <file>` | Create and activate a protected immutable snapshot for newly queued jobs. |
| `backup <archive> --recipient <age-recipient>` | Save encrypted state and configuration outside the Factory Host. |
| `restore <archive> --identity <identity-file>` | Validate and restore a backup, leaving execution disabled. |
| `import <archive> --env-file <file>` | Import verified migration state and activate the new host configuration; execution remains disabled. |
| `recover <kind> <deploy-id> --outcome <verified-outcome>` | Explicitly reconcile an interrupted dashboard, resources, or docs job after inspecting target state. |
| `export-modal --output <archive> --recipient <recipient> --identity <file>` | Export drained legacy Modal deployment history and actual configuration snapshot contents, encrypted for migration. |

See [deployment operations](deployment-backend.md) for fencing the old controller, backup/restore rehearsal, supported recovery outcomes, and verified cutover. This runtime has no public hostname; local development uses an SSH tunnel to `127.0.0.1:18001`.

## Database & Storage Provisioning CLI Utilities

### `create-db`
Provisions an isolated PostgreSQL database connection on the hosted **Resource Plane** deployment, automatically resolves or creates the associated Resource Plane Project, downloads and caches the TLS root CA certificate, and outputs or injects the connection URI into the local application workspace's `.env`.

```bash
# Provision or resolve a database in the Resource Plane Project derived from the Git repo name
create-db <database_name>

# Explicitly target a Resource Plane Project
create-db my-service-db -p custom-project

# Inject connection URI into local .env as DATABASE_URL
create-db my-service-db --write-env

# Inject into custom variable name in custom env file
create-db my-service-db --write-env --env-file .env.local --env-var ANALYTICS_DB_URL

# Inject and immediately encrypt into the Central Config Store (config/env/)
create-db my-service-db --write-env --push-vault

# Output raw JSON for automation and agent scripts
create-db my-service-db --json

# Strict mode: fail if database already exists
create-db my-service-db --fail-if-exists
```

#### `create-db` Options

| Flag | Type | Default | Description |
| :--- | :--- | :--- | :--- |
| `name` | string | (required) | Target PostgreSQL database name to provision or resolve. |
| `-p, --project` | string | Git repo name / `default` | Resource Plane Project scope. |
| `--domain` | string | `RESOURCE_PLANE_DOMAIN` | Domain or URL of the Resource Plane (falls back to `DB_HOST_DOMAIN`). |
| `--token` | string | `RESOURCE_PLANE_ADMIN_TOKEN` | Admin bearer token for MCP server authentication (falls back to `DB_HOST_ADMIN_TOKEN`). |
| `--write-env` | flag | `False` | Inject or update connection URI in local `.env` file. |
| `--env-file` | path | `.env` | Path to target environment file for `--write-env`. |
| `--env-var` | string | `DATABASE_URL` | Variable name to write in environment file. |
| `--push-vault` | flag | `False` | Automatically push updated `.env` to Central Config Store (`config/env/`) via `push-repo-env`. |
| `--ca-path` | path | `~/.config/resource-plane/ca.crt` | Destination path for cached root CA certificate (falls back to `~/.config/db-host/ca.crt`). |
| `--json` | flag | `False` | Emit raw credentials and connection details as JSON. |
| `-q, --quiet` | flag | `False` | Output only the PostgreSQL connection URI string. |
| `--fail-if-exists` | flag | `False` | Exit with error if database already exists instead of reusing existing connection. |

---

### `create-s3`
Provisions an isolated SeaweedFS S3 object storage bucket on the hosted **Resource Plane** deployment, validates bucket naming rules, retrieves dedicated IAM credentials, and optionally injects standard AWS SDK environment variables into the local application workspace's `.env`.

```bash
# Provision or resolve an S3 bucket in the Resource Plane Project derived from the Git repo name
create-s3 <bucket_name>

# Explicitly target a Resource Plane Project
create-s3 my-bucket -p custom-project

# Inject standard AWS SDK variables into local .env
create-s3 my-bucket --write-env

# Inject with custom variable prefix (e.g. UPLOADS_AWS_ACCESS_KEY_ID)
create-s3 my-bucket --write-env --prefix UPLOADS_

# Inject and immediately encrypt into the Central Config Store (config/env/)
create-s3 my-bucket --write-env --push-vault

# Output raw JSON with credentials and code snippets (boto3, Node SDK, AWS CLI)
create-s3 my-bucket --json

# Quiet mode: output only canonical S3 URI (s3://<bucket_name>)
create-s3 my-bucket -q

# Strict mode: fail if bucket already exists
create-s3 my-bucket --fail-if-exists
```

#### `create-s3` Options

| Flag | Type | Default | Description |
| :--- | :--- | :--- | :--- |
| `name` | string | (required) | Target S3 bucket name (3-63 lowercase alphanumeric and hyphens). |
| `-p, --project` | string | Git repo name / `default` | Resource Plane Project scope. |
| `--domain` | string | `RESOURCE_PLANE_DOMAIN` | Domain or URL of the Resource Plane (falls back to `DB_HOST_DOMAIN`). |
| `--token` | string | `RESOURCE_PLANE_ADMIN_TOKEN` | Admin bearer token for MCP server authentication (falls back to `DB_HOST_ADMIN_TOKEN`). |
| `--write-env` | flag | `False` | Inject or update standard AWS SDK variables in local `.env` file. |
| `--env-file` | path | `.env` | Path to target environment file for `--write-env`. |
| `--prefix` | string | `""` | Prefix prepended to environment variable names. |
| `--push-vault` | flag | `False` | Automatically push updated `.env` to Central Config Store (`config/env/`) via `push-repo-env`. |
| `--json` | flag | `False` | Emit raw credentials, connection details, and code snippets as JSON. |
| `-q, --quiet` | flag | `False` | Output only the canonical S3 URI (`s3://<bucket-name>`). |
| `--fail-if-exists` | flag | `False` | Exit with error if bucket already exists instead of reusing existing credentials. |

---

## Application Scaffolding (`create-app`)

### `create-app` / `modal-sandbox create-app`
Scaffolds a new full-stack Next.js 16 (and optional Expo React Native) monorepo from the factory's **App Template** (`app-template/`), working identically on host workstations and inside Modal sandboxes (`/opt/app-template`).

```bash
# Interactive wizard (prompts for template options on TTY)
create-app my-app

# Scaffold inside an existing Standalone Sandbox workspace
create-app . -y

# Full-stack web + mobile app with local defaults
create-app my-app --mobile-app -y

# One-shot cloud creation: GitHub repo + Resource Plane DB + config/env/ + T3 sandbox launch
create-app my-app --cloud

# Full cloud flow including an S3 bucket and mobile client
create-app my-app --mobile-app --cloud --provision-s3

# Equivalent subcommand alias via modal-sandbox
modal-sandbox create-app my-app --cloud
```

#### `create-app` Options

| Flag | Type | Default | Description |
| :--- | :--- | :--- | :--- |
| `dir` | string | `my-base-app` | Target directory or application name (supports `.` inside empty/standalone sandbox workspaces). |
| `--mobile-app / --no-mobile-app` | flag | `False` | Include React Native / Expo mobile client (`apps/mobile`) with parameterized identifiers. |
| `--db / --no-db` | flag | `True` | Include Drizzle ORM + PostgreSQL setup with portable Resource Plane TLS support. |
| `--auth / --no-auth` | flag | `True` | Include Better Auth setup with a freshly generated `BETTER_AUTH_SECRET`. |
| `--skills / --no-skills` | flag | `True` | Include allowlisted agent skills from `app-template/skills.json` and `docs/agents/`. |
| `--install / --no-install` | flag | `True` | Run `pnpm install` after scaffolding. |
| `--git / --no-git` | flag | `True` | Initialize Git repository (or reuse existing `.git` in standalone sandboxes) and create initial commit. |
| `--force` | flag | `False` | Allow scaffolding into a non-empty existing directory. |
| `-y, --default` | flag | `False` | Skip interactive prompts and apply default template options. |
| `--cloud` | flag | `False` | Enable `--github`, `--provision-db` (when `--db` is active), `--push-vault`, and `--launch` (`--provision-s3` stays opt-in). |
| `--github` | flag | `False` | Create repository in `GH_ORG_NAME` (private by default) and push initial commit. |
| `--public` | flag | `False` | Create public GitHub repository when `--github` is enabled. |
| `--repo-name` | string | Application name | Override GitHub/`config/env/` target repository (`<repo>` or `<owner>/<repo>`). |
| `--provision-db` | flag | `False` | Provision a Resource Plane PostgreSQL database via `create-db` and write `DATABASE_URL` to `.env`. |
| `--db-name` | string | Derived | Explicit Resource Plane database name. |
| `--provision-s3` | flag | `False` | Provision a Resource Plane S3 bucket via `create-s3` and write AWS SDK vars to `.env`. |
| `--bucket-name` | string | Derived | Explicit Resource Plane S3 bucket name. |
| `--push-vault` | flag | `False` | Encrypt and push `.env` to Central Config Store (`config/env/<repo>/`). |
| `--launch` | flag | `False` | Launch a Modal Sandbox with `--t3` (plus `--react-native` if `--mobile-app`) after scaffolding. |
| `--vm` | flag | `False` | Launch the sandbox as a full Linux VM (used with `--launch`). |
| `--no-t3` | flag | `False` | Disable T3 Code when launching with `--launch`. |
| `--profile` | string | `None` | Modal Profile for `--launch`. |
| `--deploy` | flag | `False` | Deploy the scaffolded Hosted App to `/root/<repo-name>` on the VPS with wildcard HTTPS. |
| `--subdomain` | string | Repo slug | Override subdomain label under `APPS_BASE_DOMAIN` when used with `--deploy`. |
| `--base-domain` | string | `APPS_BASE_DOMAIN` | Override `APPS_BASE_DOMAIN` when used with `--deploy`. |
| `--skip-migrate` | flag | `False` | Skip automatic Drizzle database migration when used with `--deploy`. |

---

## Deploying Hosted Apps (`deploy-app`)

### `deploy-app` / `modal-sandbox deploy-app`
Deploys a scaffolded app from the host workstation over SSH (`RESOURCE_PLANE_SSH_KEY`) to `/root/<repo-name>` on the Resource Plane VPS, runs its container on `dbhost-network`, and exposes `https://<repo-name>.<APPS_BASE_DOMAIN>` through Caddy's wildcard TLS block without per-app Let's Encrypt calls.

```bash
# Deploy current local app directory to /root/<repo-name>
deploy-app

# Deploy an explicit local directory with a custom subdomain
deploy-app ./my-app --subdomain preview

# Deploy an app pushed from a Modal Sandbox (clones/pulls GitHub + config/env/)
deploy-app --repo my-app

# Stop containers and remove Caddy route (--purge also removes /root/<repo-name>)
deploy-app down my-app
deploy-app down my-app --purge
```



#### `deploy-app` Options

| Option | Default | Description |
| :--- | :--- | :--- |
| `target` | Current directory | Local app directory, repository name, or `down` subcommand. |
| `--repo` | Inferred from local Git when possible | Repository identity; without a local target, use GitHub + `config/env/` source mode. |
| `-b, --branch` | `main` | Git branch in GitHub source mode. |
| `--subdomain` | Repository slug | Hosted App label under the base domain. |
| `--base-domain` | `APPS_BASE_DOMAIN` | Override wildcard base domain. |
| `--cf-dns-token` | Factory DNS token variables | Token used if wildcard setup is needed. |
| `--skip-migrate` | `False` | Skip automatic Drizzle migration. |
| `--down` | `False` | Stop the app and remove its Caddy route; alias for `down <target>`. |
| `--purge` | `False` | With teardown, also remove the remote app directory and ownership record. |
| `--sync` | `False` | Back up Caddy configuration to Central Config Store (`config/caddy/<profile>/`) after route updates. |
| `--profile` | `CADDY_STORE_PROFILE` / `default` | Host Ingress Proxy configuration profile folder under `caddy/`, rather than a Modal Profile. |
| `--host`, `--user`, `--port`, `--key` | `RESOURCE_PLANE_SSH_*` | VPS connection overrides; explicit private key required. |

Run from the deployment host. A sandbox developer can push code and environment files, then use `deploy-app --repo owner/name` on that host. See [application deployment](applications.md) for prerequisites, ownership checks, and failure recovery.

## Host Ingress Management (`modal-sandbox infra caddy`)

Reads `RESOURCE_PLANE_SSH_*`, `APPS_BASE_DOMAIN`, and `CLOUDFLARE_DNS_API_TOKEN` from `.env` and manages `/opt/caddy`. Passing `--domain` writes `/opt/caddy/conf/sites/resource-plane.caddy` explicitly (scheme/path stripped; never inferred from `RESOURCE_PLANE_DOMAIN`).

```bash
modal-sandbox infra caddy --bootstrap --domain resources.example.com
modal-sandbox infra caddy --wildcard
modal-sandbox infra caddy --check-only
modal-sandbox infra caddy backup --profile staging
modal-sandbox infra caddy restore --profile staging --prune --bootstrap
```

| Option | Default | Description |
| :--- | :--- | :--- |
| `--domain` | `resources.<APPS_BASE_DOMAIN>` with `--wildcard` | Resources Dashboard & MCP hostname (`resources-web:3000` upstream). |
| `--s3-domain` | Unset | Optional HTTPS hostname for S3 (`resources-seaweedfs:8333` upstream). |
| `--bootstrap` | `False` | Provision the canonical `/opt/caddy` Compose stack. |
| `--email` | Unset | Optional ACME email for bootstrap. |
| `--wildcard` | `False` | Configure Cloudflare DNS-01 wildcard certificate, `resources.<APPS_BASE_DOMAIN>`, and apex Factory Backend CLI routes (`404` on browser paths until `infra dashboard` deploys the UI). |
| `--check-only` | `False` | Inspect Caddy without changing configuration. |

`backup` and `restore` operate directly between the VPS and `config/caddy/<profile>/` over SSH. See [deployment and restore](resource-plane-deployment.md) for required files, DNS, and network behavior.

### Central Config Store (`caddy/`) backup and restore options

| Option | Purpose |
| :--- | :--- |
| `--profile` | Host Ingress Proxy configuration profile folder under `caddy/` (defaults to `CADDY_STORE_PROFILE` / `default`). |
| `--bootstrap` | With `restore`, provision `/opt/caddy` before restoring. |
| `--prune` | With `restore`, remove extra configuration files while retaining the main Caddyfile. |
