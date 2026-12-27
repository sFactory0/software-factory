# CLI Reference (`modal-sandbox`)

The `modal-sandbox` CLI is the primary developer interface for provisioning, managing, and snapshotting Development Sandboxes.

## Command Syntax

```bash
modal-sandbox [OPTIONS]
```

---

## Command Options

These flags choose the target, the run mode and snapshots. The launch options that follow them are generated from the Launch Option registry.

| Flag | Type | Default | Description |
| :--- | :--- | :--- | :--- |
| `-n, --name` | string | `None` | Modal App name for standalone runs; the instance gets a generated suffix. Mutually exclusive with `--repo`. |
| `-r, --repo` | string | `None` | Target GitHub repository (`<owner>/<repo>` or shorthand `<repo>`). |
| `-b, --github-branch` | string | `main` | Git branch to clone and checkout. |
| `--testing` | flag | `False` | Use testing mode. The `${GH_ORG_NAME}/software-factory` baseline keeps its repository name. Other targets receive a `test-` prefix if needed. |
| `--no-ssh-config` | flag | `False` | Do not automatically append SSH connection details to `~/.ssh/config`. |
| `--remote` | flag | `False` | Send launch or snapshot requests to the Factory Backend HTTP API. |
| `--snapshot <id>` | string | `None` | Capture a filesystem snapshot of a running sandbox ID. |
| `--from-snapshot <img-id>` | string | `None` | Launch a fresh sandbox from an existing filesystem snapshot image ID. |
| `--snapshot-ttl <days>` | integer | `30` | Snapshot retention period in days (used with `--snapshot`). |
| `--terminate` | flag | `False` | Terminate the sandbox immediately after taking a snapshot. |
| `--endpoint-url` | URL | `https://api.<APPS_BASE_DOMAIN>` (host API) | Factory Backend endpoint for `--remote`; `MODAL_SANDBOX_ENDPOINT_URL` overrides the default for contributor CLI callers, and `--endpoint-url` takes precedence. |
| `--snapshot-timeout` | integer | `180` | Capture timeout in seconds; only valid with `--snapshot`, must be positive. |

### Launch options

<!-- generated:launch-options - edit the registry, then run python -m sandbox.docgen -->
| Flag | Type | Default | Description |
| :--- | :--- | :--- | :--- |
| `--backend` | string | `modal` | Choose the Sandbox Backend: `modal`, `openshell`, or `docker`. Docker Cloud uses the shared environment image with a 24-hour lifetime. |
| `--backend-device` | string | `None` | Target Trusted Device for an `openshell` launch. |
| `--docker-size` | string | Host Default | Docker Cloud size for a `docker` launch: one named CPU and memory pair. Omitted, the saved Host Default applies. |
| `--full-clone` | flag | `False` | Perform a full Git clone (default is shallow clone with depth 50). |
| `--react-native` | flag | `False` | Install Android SDK/NDK, OpenJDK 17, Watchman, and Metro bundler tunnel. |
| `--modal` | flag | `False` | Create the sandbox virtualenv, install Modal and requirements.txt, and configure Modal Profiles from required `MODAL_TOKENS`. |
| `--profile` | string | `None` | Modal Profile for launch and in-sandbox tooling. |
| `--metro-port` | integer | `8081` | Metro port, used with `--react-native`. |
| `--vm` | flag | `False` | Provision a Linux VM Sandbox with Docker daemon instead of standard container. |
| `--memory` | integer | `None` | With `--vm`, sizes the swapfile to 2 x this value in GB (2 GB by default); VM RAM is burstable up to the VM memory limit in Host Defaults (16 GB by default). |
| `--no-cloudflare` | flag | `False` | Disable Cloudflare application ingress; without a tunnel token startup also skips initialization. |
| `--sops` | flag | `False` | Retain Age private key in `~/.config/sops` for interactive debugging. |
| `--xfce` | flag | `False` | Provision an interactive XFCE 4 desktop and Google Chrome (automatically enforces `--vm`). |
| `--xfce-port` | integer | `3000` | Port for the noVNC websockify desktop bridge. |
| `--xfce-password` | string | `None` | Optional password for VNC session authentication (defaults to passwordless). |
<!-- /generated:launch-options -->

`--modal` is the gate for repository Python dependency installation in a Development Sandbox. Startup always installs Node pnpm/npm dependencies through the shared `repo-bootstrap` declaration, but installs the `.venv` from `requirements.txt` only when `ENABLE_MODAL=1`, and a gated install failure aborts startup. Host verification runs the same declaration and explicitly requests Python with `repo-bootstrap --directory /workspace --include python`.

`--testing` also accepts `--test`. Every new launch includes T3 Code and headless browser tooling. T3 uses port `3775`, the sandbox instance name as its SSH alias, and Factory Host `t3-usage/` persistence for usage records, including `--testing` launches, which sync usage like any other launch. These settings are fixed rather than launch options. A snapshot without T3 restores as saved, without migration, and the launch log reports T3 as absent. See [snapshots](../architecture/snapshots.md#persistent-volumes) for what the store keeps, [ADR 0152](../adr/0152-t3-code-is-part-of-every-development-sandbox.md), [ADR 0169](../adr/0169-t3-usage-records-stored-on-factory-host.md), [setup](../getting-started/prerequisites.md) for SSH keys, and [ingress](../architecture/ingress.md) for tunnel prerequisites.

`--backend openshell --backend-device <id-or-name>` launches on a qualified Trusted Device instead of Modal. OpenShell pulls the same public Docker Hub environment image as Modal, published by the Development Sandbox Environment Image workflow (manually dispatched, or built by the factory stack of `images.yml`, which **Deploy Core Factory Stack** runs for the commit it pins, using the `DOCKERHUB_USERNAME` and `DOCKERHUB_TOKEN` CI secrets), and starts T3 Code as the non-root sandbox user; snapshots, VM, XFCE, React Native, SOPS, and Modal Profiles remain Modal-only and are refused. Provider access matches Modal: Antigravity accounts and the OpenCode Go, Exa, and Context7 keys arrive from the Factory Host, and the launch leases an eligible Sign-in for Codex and Claude (automatic, or the one named), stages it over stdin, and saves rotated credentials back before deleting the sandbox; without an eligible Sign-in, T3 offers manual sign-in and the Fresh Launch dialog shows the Provider Plan ([ADR 0206](../adr/0206-openshell-sandboxes-attach-provider-credentials-through-a-provider-plan.md)). A private repository uses the Factory's **GitHub Organization Connection** in **Factory Settings → Connections**. Like every Sandbox Backend, the launch receives only `FACTORY_GITHUB_TOKEN_URL` and a one-repository **Launch Capability** (`FACTORY_GITHUB_CAPABILITY`), exchanges it through `POST /api/device-access/github-token` for a short-lived installation token, and never receives a broad `GH_TOKEN`; it can clone, fetch, and push to branches the repository's protection rules allow ([ADR 0202](../adr/0202-development-sandboxes-read-one-repository-through-a-factory-github-app.md), [ADR 0219](../adr/0219-github-organization-connection-replaces-runtime-pats.md)). Settings → Devices shows whether a device is Linux x86_64 with Docker, the OpenShell CLI, Landlock, and Tailscale SSH ready. Launches and cancellation use Tailscale SSH from the Factory Host, with a durable redacted transcript in the Dashboard ([ADR 0205](../adr/0205-trusted-devices-connect-and-run-commands-over-tailscale.md)). The session receives a Workstation Context describing the sandbox, its parent device, the manifest revision, and its actual access; `modal-sandbox workstation` prints the same context on demand. See [ADR 0189](../adr/0189-workstation-context-and-openshell-sandboxes.md).

`--backend docker` launches a Docker Cloud Sandbox managed by Docker's Agentic Platform. It needs no Trusted Device and no `--backend-device`: sign in with Docker once under **Factory Settings → Connections**, and the Factory Host keeps and refreshes that Docker Connection without delivering it to the sandbox. The launch pulls the same public Docker Hub environment image by digest as Modal and OpenShell and starts T3 Code, so repository checkout, T3 access, status, the durable redacted transcript, cancellation, and termination behave as they do on the other backends, and the Provider Plan and repository-scoped Launch Capability are reused; Modal, OpenShell, and Docker Cloud launches all use the one-repository Launch Capability and never receive a broad `GH_TOKEN` ([ADR 0206](../adr/0206-openshell-sandboxes-attach-provider-credentials-through-a-provider-plan.md), [ADR 0202](../adr/0202-development-sandboxes-read-one-repository-through-a-factory-github-app.md), [ADR 0219](../adr/0219-github-organization-connection-replaces-runtime-pats.md)). A Docker sandbox deletes itself 24 hours after launch: the deadline is shown before launch and while the sandbox runs, there is no renewal, and unpushed files are lost. `--docker-size micro|small|medium|large|xl` selects one named CPU and memory pair; omitted, the saved **Docker Cloud size** Host Default applies, and the built-in default is `medium` (4 CPU / 8 GiB). `medium` is the supported size for complete `pnpm check` and Next.js builds; `small` (2 CPU / 4 GiB) can OOM-kill builds (exit 137). All named sizes remain selectable, and a running sandbox keeps the size it started with. Snapshots, pause and resume, local Docker sandboxes, and cross-backend migration are not offered ([ADR 0210](../adr/0210-docker-cloud-sandboxes-are-a-third-sandbox-backend.md)).

On every Sandbox Backend, the one-repository installation token requests `contents`, `actions`, `workflows`, `issues`, and `pull_requests` write access and `metadata` read access, so a sandbox push can change files under `.github/workflows/` and `gh workflow run` can dispatch manual workflows. Repository workflows run only by manual dispatch (`workflow_dispatch`) with no automatic or scheduled trigger or automatic dispatch path ([ADR 0179](../adr/0179-github-workflows-run-only-by-manual-dispatch.md), [ADR 0202](../adr/0202-development-sandboxes-read-one-repository-through-a-factory-github-app.md), [ADR 0219](../adr/0219-github-organization-connection-replaces-runtime-pats.md)).

---

## Common Usage Examples

### 1. Launch a Standalone Development Sandbox
```bash
modal-sandbox --name dev-box
```

### 2. Clone a Target Repository with AI Agent Stack
```bash
modal-sandbox -r my-app -b feature-auth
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

### 5. Launch an OpenShell Sandbox on a Trusted Device
```bash
modal-sandbox openshell reference --owner my-namespace  # the public Docker Hub image a launch pulls
modal-sandbox openshell reference --owner my-namespace --image playwright  # the Playwright companion image (ADR 0231)
modal-sandbox --remote --backend openshell --backend-device operator-laptop --repo my-app
modal-sandbox workstation --json
```

### 6. Launch a Docker Cloud Sandbox
```bash
modal-sandbox --remote --backend docker --repo my-app   # deletes itself 24 hours after launch
modal-sandbox --remote --backend docker --name scratch-box
```

### 7. Capture a Snapshot and Terminate
```bash
modal-sandbox --snapshot sb-abcdef123456 --terminate
```

### 8. Resume from Snapshot
```bash
modal-sandbox --from-snapshot im-9876543210 --name resumed-dev
```

A resumed sandbox keeps the files, tools, and retained runtime/tooling launch configuration recorded when its snapshot was captured ([ADR 0166](../adr/0166-dashboard-launch-dialogs-share-launch-options.md)). Omitting runtime/tooling flags inherits that retained configuration; `--name` and `--profile` remain configurable, while conflicting runtime/tooling overrides or frozen legacy snapshots without a complete launch record are rejected. Before any service starts, the launcher mints a fresh `T3_USAGE_WRITER_ID` and token and reinstalls the agent defaults ([ADR 0155](../adr/0155-the-orchestration-spec-declares-how-agents-and-subagents-work.md)) and the T3 usage sync tools ([ADR 0156](../adr/0156-the-t3-code-persistent-storage-volume-keeps-usage-records-not-conversations.md), [ADR 0169](../adr/0169-t3-usage-records-stored-on-factory-host.md)), so a snapshot pulls newer cross-profile usage cleanly without overwriting other sandboxes.

---

## Official Release Onboarding (`modal-sandbox onboard`)

`modal-sandbox onboard` starts the local **Official Release Onboarding Wizard** on the operator computer before a Factory Dashboard exists. It installs or updates a Consumer Deployment Mode Factory Host from the public **Official Release Channel** and requires no GitHub token, organization name, private GHCR credential, registry login, or GitHub App for deployment ([ADR 0218](../adr/0218-official-release-channel-and-consumer-deployments.md)).

| Flag | Type | Default | Description |
| :--- | :--- | :--- | :--- |
| `--host` | string | `127.0.0.1` | Loopback bind address; only `127.0.0.1`, `localhost`, or `::1` is accepted. |
| `--port` | integer | `8777` | Local port; `0` chooses a free port. |
| `--no-open` | flag | `False` | Do not open a browser window automatically. |

The wizard lists published Official Releases from `GET /api/onboarding/releases` (selecting **Latest Official Release** omits the version), collects the Factory Host SSH target and private-key path, SSH user/port, App Base Domain, dashboard username/password, and an optional Cloudflare DNS API token, and rejects any GitHub credential field. Draft state and installation progress are available at `GET /api/onboarding/state`, `PUT`/`POST /api/onboarding/draft`, `POST /api/onboarding/install`, and `POST /api/onboarding/reset`; responses never include secret values. Installing verifies the chosen release manifest, image digests, checksummed source archive, and safe source extraction, then runs `deployment-backend bootstrap`, `infra deploy`, `infra caddy --bootstrap --wildcard`, and `infra dashboard` from the extracted source with `FACTORY_DEPLOYMENT_CHANNEL=official-release` and GitHub/GHCR credential variables scrubbed. The retired `infra deployer` step is not run. This is the consumer bootstrap for a fresh Factory Host; contributor/fork Source Deployment Mode still uses the manual steps in the [Fresh Factory Host order](#fresh-factory-host-order).

```bash
# Open the loopback Official Release onboarding wizard at http://127.0.0.1:8777/
modal-sandbox onboard

# Choose a port and do not open a browser automatically
modal-sandbox onboard --port 0 --no-open
```

---

## In-Sandbox Claude Sign-in Utility

New sandbox images include `claudeprofile`:

```bash
claudeprofile current
claudeprofile login
claudeprofile status
```

`current` prints the Claude Sign-in leased to this sandbox, or `none`. `login` runs Claude Code sign-in and saves it to the sandbox's leased working copy; without a lease, sign-in stays local to the sandbox. `status` reports local authentication. Sign-ins are leased through the Factory Backend, and the CLI never receives a credential. See [Claude Sign-ins](ai-tooling.md#claude-sign-ins) for dashboard login and [ADR 0214](../adr/0214-sign-ins-are-held-on-the-factory-host-and-leased.md) for the lease rules.

## Repository Environment Records (`env/`)

Repository environment records live in the Factory Host's `factory.db` under `env/<repo>/` (and in the Secrets Store when enabled, ADR 0241). They hold a repository's `default.env`, mapped environment files, `env.map`, `staging.env` and Git authorship. The low-level `/api/project-records` API serves only `env/<repo>/` paths and refuses removed `projects/` feature, comparison and per-app Vercel paths; the removed `modal-sandbox projects` command group is no longer installed. Resource Plane resources are created with `create-db` and `create-s3` below, and repository environments move with `push-repo-env` and `pull-repo-env`.

### `push-repo-env`
Encrypts and writes repository secrets or Git authorship into the repository environment records under `env/<repo>/` without leaving sensitive unencrypted keys in the workspace. Checks `env/<repo>/env.map` in the repository environment records before pushing so monorepo `.env` files at paths other than `.env` are discovered and synchronized cleanly.

When a declared Resource Plane credential points at the configured Resource Plane host or its S3 endpoint, or `DATABASE_URL` contains the `sslrootcert=ca.crt` marker, `push-repo-env` refuses to write it to any destination other than `staging.env` (which `push-repo-env` already refuses outright). The refusal names the credential key and destination file, never its value; external database URLs without the marker continue to pass.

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
| `-o, --org` | string | `GH_ORG_NAME` | Retained for compatibility; repository environment records address the repository by name. |
| `-t, --token` | string | `GH_TOKEN` | Retained for compatibility; environment writes use the repository environment records API. |
| `-e, --env` | path | — | Push a single local source environment file (if omitted, checks `env/<repo>/env.map`). |
| `-d, --dest` | string | Mapped or `default.env` | Destination filename in the repository environment records for single-file push. **Required for new unmapped files other than repo-root `.env`**. Automatically creates or updates `env/<repo>/env.map` in the repository environment records. |
| `--all` | flag | `False` | Push all existing local files mapped in `env/<repo>/env.map` (plus unmapped root `.env`) without prompting. Mutually exclusive with `-e` and `-d`. |
| `--allow-binary` | flag | `False` | Allow encrypting new destination files with unknown/binary extensions (existing `env.map` entries are allowed implicitly). |
| `--recipient` | string | `AGE_RECIPIENT` / `AGE_PRIVATE_KEY` | Age public recipient key for SOPS encryption. |

#### `push-repo-env git` Options

| Flag | Type | Default | Description |
| :--- | :--- | :--- | :--- |
| `--name` | string | `GIT_AUTHOR_NAME` | Git author and committer name (or configured `git config user.name`). |
| `--email` | string | `GIT_AUTHOR_EMAIL` | Git author and committer email (or configured `git config user.email`). |
| `-r, --repo` | string | Origin remote | Target repository name. |
| `-o, --org` | string | `GH_ORG_NAME` | Retained for compatibility; repository environment records address the repository by name. |
| `-t, --token` | string | `GH_TOKEN` | Retained for compatibility; environment writes use the repository environment records API. |
| `--recipient` | string | `AGE_RECIPIENT` / `AGE_PRIVATE_KEY` | Age public recipient key for SOPS encryption. |

### `pull-repo-env`
Pulls and decrypts environment secrets from the repository environment records (`env/<repo>/`) into the local directory (mode `0600`) and applies repository Git authorship locally to `.git/config`.

```bash
# Pull application secrets into .env and configure local Git authorship
pull-repo-env [-r <repo>] [-o <org>] [-d .env] [--optional]

# Explicitly pull the Staging Credentials, to a file you name
pull-repo-env -r <repo> --name staging.env --dest ./staging.env
```

#### `pull-repo-env` Options

| Option | Default | Description |
| :--- | :--- | :--- |
| `-r, --repo` | Git origin repository | Vault repository scope. |
| `-o, --org` | Detected owner / `GH_ORG_NAME` | Retained for compatibility; environment records are addressed by repository name on the repository environment records. |
| `-t, --token` | GitHub credential resolution | Retained for compatibility; environment reads use the repository environment records API. |
| `-k, --key` | Age key resolution | Explicit repository environment records Age decryption key; ignored when `--name staging.env` because that file always uses the Staging Key. |
| `-d, --dest` | `.env` | Root environment destination; other mapped files use manifest destinations. |
| `-n, --name` | None | Pull one named file from `env/<repo>/` (for example `staging.env`) to `--dest` only: no `.env`, no environment cache, no Git authorship. Pulling `staging.env` uses the Staging Key (`staging_age_private_key` / `STAGING_AGE_PRIVATE_KEY`); other files keep the Configuration Store Age key. Requires `--dest`. |
| `--force` | `False` | With `--name`, replace an existing destination file (otherwise it is kept and the command fails). |
| `--optional`, `--ignore-missing` | `False` | Exit successfully when secrets are unavailable. |

### `ghclone`
Clones a target repository and automatically pulls decrypted secrets and Git authorship into the cloned directory via `pull-repo-env`.

```bash
ghclone my-app
```

---

## Local Factory runner (`pnpm run dev`)

Run from the repository root after `pnpm install`. It starts a **Local Factory**: the Factory Backend (`uvicorn sandbox.server:app`, `FACTORY_BACKEND_LOCAL=1`, bound to `127.0.0.1`) and the Factory Dashboard (`next dev`), then prints the dashboard URL and a generated login. It needs Python 3.11+, Node.js 20+, and Git; it creates `.venv` and installs the backend again only when `pyproject.toml` changes.

```bash
pnpm run dev                        # start the Local Factory
pnpm run dev -- --doctor            # print the tool report and exit
pnpm run dev -- --no-reload         # start the backend without auto-reload
pnpm run dev:resources              # start the Resource Plane console instead
pnpm run test:dev                   # run the runner's unit tests
```

| Variable | Effect |
| :--- | :--- |
| `FACTORY_DATA_DIR` | Data directory for `factory.db`, the generated login (`login.json`, `0600`), and downloaded tools. Default `~/.software-factory/` (`0700`); it must be outside the repository |
| `WEB_UI_USERNAME`, `WEB_UI_PASSWORD` | Override the generated Basic Auth login for both the browser and the dashboard-to-backend link |
| `FACTORY_BACKEND_PORT`, `FACTORY_DASHBOARD_PORT` | Pin the ports (defaults `8000` and `3000`; without a pin, the next free port is used) |

The doctor report lists *required* tools (Python 3.11+, Node, `git`), *provisioned* tools (`codex` and `claude-code` from the pinned workspace dev dependencies, and `sops` downloaded into the data directory with a SHA-256 check), and *detected* tools (`antigravity`, Linux x64 only, and `opencode`) whose features stay gated until they are found. Linux x64, macOS, and WSL2 are supported; native Windows is not. The runner saves the report as `tools.json` in the data directory, and the Factory Dashboard's Setup Checklist lists the provider CLIs it could not find and what each blocks; the report is a snapshot taken at startup, so restart `pnpm run dev` after installing a tool. See [Local development](https://github.com/YoungMahesh/software-factory#local-development).

## Factory State Migration & Backup (`modal-sandbox state`)

Manages the host-local SQLite state database (`factory.db`). The database is the `--db-path` given, else `FACTORY_STATE_DB_PATH` or `FACTORY_STATE_DIR`, else `factory.db` in `FACTORY_DATA_DIR`. With none of them set, the command refuses. A directory that exists on disk never selects a factory, so on the Factory Host export `FACTORY_DATA_DIR` (the Production Factory's `.data`, `/opt/sandbox-dashboard/.data`, until its cutover) before running a state command:

```bash
# One-time migration from legacy Modal Volume factory-state-v1 (or an exported JSON directory):
modal-sandbox state migrate --volume factory-state-v1 --db-path /opt/sandbox-dashboard/.data/factory.db
modal-sandbox state migrate --from-dir ./exported-state --db-path ./factory.db

# Integrity-checked online SQLite hot backup via sqlite3.Connection.backup():
modal-sandbox state backup --output ./factory-backup.db

# Encrypted age backup (hidden passphrase prompt, confirmed):
modal-sandbox state backup --output ./factory-backup.age --encrypt

# Restore after verifying PRAGMA integrity_check:
modal-sandbox state restore --input ./factory-backup.db --yes
modal-sandbox state restore --input ./factory-backup.age --yes
```

Backups are written with mode `0600`. When `t3-usage/` exists beside `factory.db`, `state backup` and `state restore` also include a companion mode-`0600` archive (`<output>.t3-usage.tar.gz` or `.t3-usage.tar.gz.age`, skipped with `--no-t3-usage`). A plain backup contains all credentials and prints a warning. `--encrypt` uses passphrase-based age encryption, also readable by `age -d`. Both backup and restore accept `--passphrase-file`; for backup it implies encryption. Otherwise the passphrase comes from `FACTORY_BACKUP_PASSPHRASE` or a hidden prompt. Never share the file together with its passphrase.

### Settle running Factory Apps (`state settle-builder-workspaces`)

Run this on the Factory Host before the upgrade that implements [ADR 0239](../adr/0239-retire-builder-and-model-fallback-from-the-core-factory-stack.md):

```bash
modal-sandbox state settle-builder-workspaces --db-path /opt/sandbox-dashboard/.data/factory.db
```

Enrolled fallback workers run inside their sandboxes, without the Factory Backend, so they keep switching models after the upgrade unless each enrollment is paused first. For every Factory App record with a T3 thread in a running sandbox, the command:

1. Reads that thread's enrollment in the sandbox's fallback worker and pauses it when enabled. An enrollment that is already paused, or none, is left alone. This step does not need T3 to be reachable.
2. Reads the sandbox's T3 snapshot once and settles each thread still active through the removal path ([ADR 0129](../adr/0129-removing-a-builder-workspace-settles-its-thread.md)). The app's own processes stop, and the conversation is kept and can be unsettled in T3. A thread that is already settled is left alone.

The command writes no `factory.db` row and drops no table. Factory App records, worktrees, branches, repository checkouts and T3 projects all stay. It needs the Modal access that reaches each sandbox's profile.

Output is one line per record (`settled`, `already settled`, `skipped` or `failed`) with the fallback state it found and any reason, then a summary. A record is `skipped` when it never got a sandbox or a T3 thread, when its sandbox is not running, or when T3 no longer has its thread. A record is `failed` when a step did not complete (its worker could not be paused, T3 was unreadable, or a stop or settle step was refused); the warning log names the step. The command exits `1` while any record failed. Fix the cause and run it again: a rerun pauses and settles nothing that is already done.

## T3 Usage Store (`modal-sandbox t3-usage`)

Import read-only copies of Modal Profile usage volumes into the Factory Host `t3-usage/` store without modifying source Modal Volumes, verify totals with the T3 harness, compact/prune records, and create standalone usage archives:

```bash
# Import usage volumes from multiple Modal profiles and verify combined totals:
modal-sandbox t3-usage import --volume t3code-usage-v2 --profile default --profile work

# Or specify PROFILE:VOLUME / all configured profiles / local exported directories:
modal-sandbox t3-usage import --all-profiles --volume t3code-usage-v2
modal-sandbox t3-usage import --from-dir /tmp/vol-a --from-dir /tmp/vol-b

# Merge a preserved baseline and recovered directories into a verified archive:
modal-sandbox t3-usage merge --baseline-dir /tmp/host-t3-usage --from-dir /tmp/vol-a --from-dir /tmp/vol-b --output /tmp/recovered-usage.tar.gz

# Inspect, verify, compact deltas, prune, or back up/restore standalone:
modal-sandbox t3-usage status
modal-sandbox t3-usage verify --from-dir /tmp/vol-a --from-dir /tmp/vol-b
modal-sandbox t3-usage compact
modal-sandbox t3-usage prune --days 92
```

`merge` writes no live state: it copies the baseline into temporary staging, imports the recovered directories with strict conflict detection, checks every token category and record count against the combined sources, repeats the import to prove totals do not change, and only then writes the archive. Ambiguous same-transcript histories stop before publication. Upload the resulting archive through **Restore T3 usage** or `modal-sandbox t3-usage restore`.

## Factory Host SSH Key and Credentials Check (`modal-sandbox host`, `modal-sandbox doctor`)

Every SSH command to the Factory Host (`deploy-app`, `infra deploy` and the other `infra` subcommands, the admin-token sync, Host Ingress) checks the host's key strictly against a **Pinned Host Key** ([ADR 0143](../adr/0143-the-factory-hosts-ssh-key-is-pinned-once-in-the-central-config-store.md)). Pin it once; every machine then gets the pin from the Factory Config Store on the Factory Host (ADR 0211).

Deployment Backend jobs and explicit recovery use the Factory Host key carried in their immutable configuration snapshot. `deployment refresh-config` reads the pin from the local copy or the Factory Config Store; jobs use strict verification and fail without changing the pin if the host key differs.

### `modal-sandbox host pin`

```bash
# See the fingerprints. Writes nothing; without a terminal it exits non-zero and prints the next command.
modal-sandbox host pin

# After checking a fingerprint another way, pin that key (no prompt)
modal-sandbox host pin --confirm SHA256:<fingerprint>
```

It reads `FACTORY_HOST_SSH_HOST`, `FACTORY_HOST_SSH_PORT` and `FACTORY_HOST_SSH_USER` (the same settings as `infra deploy`; legacy `RESOURCE_PLANE_SSH_*` names remain aliases during migration), fetches the host's public keys with `ssh-keyscan` **without trusting them**, and prints each key's type and SHA256 fingerprint with the host and port (and the key currently pinned, if any). Compare a fingerprint with one you get another way, for example `ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub` on the host or the provider's console. Nothing is written until you confirm: type `yes` at the prompt (pins every key listed), or pass `--confirm SHA256:<fingerprint>`, which must equal a fingerprint fetched by that same run and pins that key only (repeat the flag for several keys). A fingerprint that was not just fetched writes nothing.

On confirmation it writes the public key lines to `$XDG_CONFIG_HOME/software-factory/known_hosts` (else `~/.config/software-factory/known_hosts`, mode `0600` in a `0700` directory) first, then stores them in the Factory Config Store on the Factory Host at `factory-host/known_hosts` (conditional write; only this host's lines change) when that store is reachable. From a machine that is not the Factory Host, the store is reached with `MODAL_SANDBOX_ENDPOINT_URL` or `APPS_BASE_DOMAIN` and the operator login, `WEB_UI_USERNAME` and `WEB_UI_PASSWORD`. If the store cannot be reached, the pin stays on this machine, the command says so, and running it again stores the pin. Only public keys are stored.

`modal-sandbox deployment refresh-config` also requires this pin. It copies the configured Factory Host's lines into the Deployment Backend snapshot from the local pin or the Factory Config Store, and fails with `modal-sandbox host pin` guidance when neither has a pin. Each deployment job checks SSH strictly against its snapshot and never refreshes a changed key.

- **`--confirm SHA256:<fingerprint>`**: confirm without a prompt. May be repeated.
- **`--timeout SECONDS`**: key scan timeout (default 10).

Exit status: `0` pinned (or already pinned), `1` refused or failed, `2` not interactive and no `--confirm` given.

**First time on a new machine or sandbox**: nothing needs pinning again if the key is already in the Factory Config Store. The first SSH command copies it to the machine (needs the Factory Host address and the operator login, `WEB_UI_USERNAME` and `WEB_UI_PASSWORD`). A factory-repository sandbox receives the pin at launch instead, and a project sandbox has no access to the store. If no one has pinned it yet, the command stops before connecting and names `modal-sandbox host pin`. If the host key changed (the host was rebuilt, or someone is intercepting the connection), the command stops with a message saying so and does **not** refresh the pin; check the new fingerprint another way, then run `modal-sandbox host pin` again.

### `modal-sandbox doctor credentials`

```bash
modal-sandbox doctor credentials
```

Lists each credential in the [Factory Host credentials map](../reference/credentials.md) as `set` or `unset`, grouped by Factory Host SSH, dashboard and deployment, Resource Plane, and host-held runtime credentials. It checks the admin token with one read-only authenticated call (`accepted`, `rejected` with the reason from a 401, or `unreachable`) and the host key (`pinned` from the local file or from the Central Config Store, `unpinned`, or `unknown` when the store cannot be read). Optional credentials are named with a note; missing required ones make the command exit non-zero. It reads the process environment and the factory-root `.env`, never prints a value (not even part of one), and says when a value may still be saved in Host Configuration instead.

- **`--timeout SECONDS`**: timeout of the one Resource Plane call (default 10).

### `modal-sandbox doctor credential-locations`

```bash
modal-sandbox doctor credential-locations
```

Reads the repository environment records and reports declared Resource Plane credential keys in any repository file outside `staging.env`, plus Builder apps that still have a database name. It decrypts files only in memory, compares values using the same Resource Plane host and `sslrootcert=ca.crt` rule as `push-repo-env`, and never prints values, connection strings or hostnames. The report writes and deletes nothing. Exit status is `1` when it finds a credential location or Builder database, `0` when it finds none, and `1` when the store or a file cannot be inspected safely.

Example output on fake data:

```text
Resource Plane credentials outside staging.env (names only):
  checkout  default.env  AWS_ENDPOINT_URL_S3
  checkout  dev.env  DATABASE_URL
  Builder app Old scratch app  database checkout_db
2 credential location(s), 1 Builder database(s) found.
```

### `modal-sandbox host migrate-staging-key`

Run this command only on the Factory Host, where both the existing Age key and the Staging Key are available. It defaults to a read-only dry run; `--apply` conditionally rewrites each old `staging.env` to the Staging Key and rereads it to verify the parsed values. It reports repository names, file names, states and counts. A file that decrypts with neither key is reported as `cannot decrypt`; apply stops on that file or on a concurrent edit, which gets a retryable conflict message. Re-running is safe: files already encrypted to the Staging Key are skipped.

```bash
# Dry run first; inspect repository/file states and counts.
modal-sandbox host migrate-staging-key

# Apply only after reviewing the dry run.
modal-sandbox host migrate-staging-key --apply
```

#### Factory Host rollout runbook

1. Enter the Staging Key in **Host Configuration** as `staging_age_private_key`.
2. Deploy S6 and S7 together, so host readers and writers use the Staging Key when the deployment is active.
3. On the Factory Host, run `modal-sandbox host migrate-staging-key` and review every repository/file state and count.
4. Run `modal-sandbox host migrate-staging-key --apply`; confirm there are no `needs migration` or `cannot decrypt` files in the result.
5. Relaunch running sandboxes so their credentials match the deployed key scope.
6. Run `modal-sandbox doctor credential-locations` and review any reported credential locations outside `staging.env`.

Keep the old Age key in Host Configuration throughout the rollback window. The migration has no rollback command; retiring the old key after that window is the operator's decision.

## Agent Sessions for Dashboard Testing (`modal-sandbox agent-session`)

A factory-repository Development Sandbox can test the Factory Dashboard without receiving or typing `WEB_UI_PASSWORD` ([ADR 0232](../adr/0232-agent-sessions-for-autonomous-factory-dashboard-testing.md)). The CLI runs against the Factory Host through the delivered strict SSH connection and operates on the Factory Backend's own `factory.db`; the dashboard's Basic Auth login is unchanged for people.

```bash
# Start an Agent Workflow (default deadline: 8 hours; at most 8 hours)
modal-sandbox agent-session start

# Open the printed one-time login_url in the T3 Code shared browser, then finish or cancel:
modal-sandbox agent-session end <workflow_id>
```

`start` prints JSON with `workflow_id`, `login_url`, `bootstrap_expires_at`, `session_ttl_seconds`, and `workflow_deadline`. Open `login_url` in the shared T3 Code browser. It contains a one-time code valid for two minutes; the dashboard exchanges it for an HttpOnly session cookie and redirects to `/`. The session lasts 30 minutes and renews automatically while a dashboard page is open, but never beyond the workflow deadline. Existing password re-entry checks (for example Credentials Transfer) and operator confirmations still apply.

`end <workflow_id>` revokes the workflow and all sessions it issued. A workflow whose agent stops without calling `end` still ends at its deadline; expiry is the backstop. `--ttl-seconds` and `--session-ttl-seconds` shorten the bounds, while the host clamps them to eight hours and 30 minutes. `--local` operates the current host's store directly (the default inside the Factory Backend container).

## Factory Reservations (`modal-sandbox reservation`)

A Factory Reservation holds the Production Factory, the Preview Factory, or the whole Factory Host while work changes it. The ledger lives in the Deployment Backend state volume on the Factory Host, so the Factory Host and every factory-repository Development Sandbox with Factory Host SSH access see the same reservations. See [ADR 0188](../adr/0188-factory-reservations-serialize-live-staging-and-host-work.md).

| Command | Purpose |
| :--- | :--- |
| `reservation status [--scope live\|staging\|host]` | List active and stale reservations with owner, purpose, and heartbeat age. Tokens are never shown. |
| `reservation acquire --scope <scope> --purpose <text> [--owner <text>] [--ttl-minutes 30]` | Reserve a scope and print its id and token once. |
| `reservation renew [<id>] [--ttl-minutes 30]` | Extend a session reservation's heartbeat. Reads `FACTORY_RESERVATION_ID` and `FACTORY_RESERVATION_TOKEN` when no id is given. |
| `reservation release [<id>]` | End a session reservation when its work is finished. |
| `reservation takeover <id> --purpose <text> --confirm-previous-work-stopped` | Replace a stale reservation after confirming its previous work has stopped. |

Exit status 3 means another holder owns the scope; nothing ran. Exit status 1 means the Factory Host ledger did not answer, and the command did not run either. Exit status 2 is a usage error. A Factory Host where the Deployment Backend is not installed has no ledger yet. `infra deployment-backend bootstrap`, `deploy`, and `upgrade` create it and run with a warning. Every other guarded command is refused with exit status 1 until the backend is bootstrapped.

The commands below reserve automatically for their own duration. A session reservation passed through `FACTORY_RESERVATION_ID` and `FACTORY_RESERVATION_TOKEN` is checked against the scope the command needs, so a Preview Factory session cannot run a Production Factory deploy.

| Scope | Commands |
| :--- | :--- |
| `live` | `infra dashboard`; `state migrate` and `restore` on the Production Factory database; Deployment Backend `dashboard` (Core Factory Stack) jobs; `deployment recover dashboard`. |
| `staging` | `infra dashboard --staging` and `--staging --down`; `state` writes on the Preview Factory database; Deployment Backend `staging` jobs; `deployment recover staging`. |
| `host` | `infra deploy`, `caddy` (including `caddy restore`), `deployment-backend`, and `t3-host`; `deployment restore` and `import`; Deployment Backend `resources` jobs; `deployment recover resources`. The retired `infra deployer` command refuses before taking a reservation. |

Backups, status, logs, docs deployments, sandbox launches, and a Local Factory database take no reservation.

Not yet guarded: Factory Backend web routes (settings import, Credentials Transfer apply, and host-ingress changes made from the dashboard), `deployment pause`, `resume`, and `refresh-config`. Dashboards do not yet show reservations.

## Fresh Factory Host order

Set up a clean VPS in this order. **Enforced** means the command refuses or fails without the earlier step. **Documented** means the docs require the step and the code does not check it.

### Consumer path: Official Release

For a new consumer Factory Host, run `modal-sandbox onboard` from the operator computer. The loopback wizard verifies and extracts the chosen Official Release, then runs steps 1–4 below in order with `FACTORY_DEPLOYMENT_CHANNEL=official-release` and GitHub/GHCR credential variables scrubbed; the optional `t3-host` step 5 remains separate. No root `.env` GitHub token, organization, GHCR credential, registry login, or GitHub App for deployment is needed.

The host must have Docker Engine and Docker Compose V2 installed and usable by the SSH user; the Factory Host SSH private key path must exist on the operator computer; and the operator supplies the SSH target, App Base Domain, dashboard login, and optional Cloudflare DNS API token in the wizard. After the dashboard is reachable, connect the runtime **GitHub Organization Connection** and Provider Sign-ins under **Factory Settings**.

### Contributor path: Source Deployment Mode

In the default Source Deployment Mode (`FACTORY_DEPLOYMENT_CHANNEL=source` or unset), before step 1 prepare the host and root `.env`. No `infra` command installs these:

- Docker Engine and Docker Compose V2 are installed and usable by `FACTORY_HOST_SSH_USER`. `infra` commands check for Docker and do not install it.
- Root `.env` sets `FACTORY_HOST_SSH_HOST`, `FACTORY_HOST_SSH_USER`, `FACTORY_HOST_SSH_KEY`, `WEB_UI_USERNAME`, `WEB_UI_PASSWORD`, `APPS_BASE_DOMAIN`, and the deployment credentials `GH_ORG_NAME` and `GH_TOKEN` (plus `GHCR_TOKEN`/`GHCR_USERNAME` for private images). These deployment credentials stay in `.env` for deployment workers and are never runtime Connections or sandbox launch variables. Step 3 also needs `CLOUDFLARE_DNS_API_TOKEN`.
- The Factory Host key is pinned with `modal-sandbox host pin`, then confirmed with `modal-sandbox host pin --confirm SHA256:<fingerprint>`.

Then, in order:

1. `modal-sandbox infra deployment-backend bootstrap --commit <40-character-commit>` creates the shared Docker network `dbhost-network` when it is missing, then installs the Deployment Backend, which holds the Factory Reservation ledger. It runs first because every other host stack needs the network, and every later guarded command needs the ledger. Until it finishes, guarded host commands are refused with exit status 1 and told to run this step.
2. `modal-sandbox infra deploy --check-only`, then `modal-sandbox infra deploy`, deploys the Resource Plane (PostgreSQL, SeaweedFS, and the Resources Dashboard). **Enforced:** refused until step 1 has installed the backend. `--check-only` runs without a reservation. Resources Dashboard deploys and `create-db`/`create-s3` need the Resource Plane `.env` that this step writes.
3. `modal-sandbox infra caddy --bootstrap --wildcard` starts the Host Ingress Proxy at `/opt/caddy` on ports 80 and 443 with the wildcard certificate. **Enforced:** refused until step 1 has installed the backend. **Documented:** needs the network from step 1 and `CLOUDFLARE_DNS_API_TOKEN`. Steps 4 to 6 and hosted-app routes need Caddy running.
4. `modal-sandbox infra dashboard` deploys Factory Backend and host API/CLI routes at the apex and `api.` origins without a host dashboard web fallback; the Factory and Deployment Dashboards are served from Vercel at the apex and `deploy.` origins. **Enforced:** refused until step 1 has installed the backend, and refused before it changes the host until step 3 has run ("Caddy is not running"). `modal-sandbox infra dashboard --staging` adds the Preview Factory ([ADR 0184](../adr/0184-a-staging-factory-runs-beside-the-live-factory.md)) and also needs step 3.
5. `modal-sandbox infra t3-host` deploys the Factory Host T3 Code Server at `t3.<APPS_BASE_DOMAIN>`. **Enforced:** refused until step 1 has installed the backend, and refused before it changes the host until step 3 has run.

Steps 3 to 5 configure independent host services. `modal-sandbox infra deployer` is retired and refused with guidance. Hosted apps (`deploy-app`, `create-app --deploy`) come after step 3, and databases and buckets (`create-db`, `create-s3`) come after step 2.

Fresh-host commissioning remains CLI-bootstrapped before either **Deploy Core Factory Stack** or **Deploy Core Deployment Stack** is available: a consumer uses `modal-sandbox onboard` for Official Release Consumer Deployment Mode, while Source Deployment Mode additionally prepares Docker and SSH setup, the host key pin, Deployment Backend bootstrap, Caddy wildcard TLS and DNS, and root `.env` deployment credentials.

Do not run `infra deploy` or `infra caddy` before step 1. On a host without the Deployment Backend they are refused, because the ledger they must reserve does not exist yet.

## Resource Plane & VPS Infrastructure Deployment

Running bare `modal-sandbox infra` prints help for its explicit subcommands (`deploy`, `dashboard`, `dashboards`, `deployer` (retired/refused), `deployment-backend`, `t3-host`, and `caddy`). All `infra` subcommands read `FACTORY_HOST_SSH_HOST`, `FACTORY_HOST_SSH_USER`, `FACTORY_HOST_SSH_PORT`, and `FACTORY_HOST_SSH_KEY` from the root `.env` or environment (legacy `RESOURCE_PLANE_SSH_*` and `DEPLOYMENT_HOST_SSH_*` names remain compatibility aliases) and target canonical `/opt/*` VPS directories. By default, image-based deploys pull prebuilt `:sha-<commit>` GHCR images (building on demand via `.github/workflows/images.yml` when absent); pass `--local-build` to upload local sources and build Docker images directly on the VPS instead.

### `modal-sandbox infra deploy`
Automates turnkey deployment of the persistent **Resource Plane** (PostgreSQL 16, SeaweedFS S3 object storage, and the **Resources Dashboard**) to `/opt/resource-plane` on a remote Linux VPS over SSH.

The deployment command runs over native SSH and streaming `tar` via `subprocess`, verifying SSH reachability and remote Docker daemon requirements, optionally building/verifying GHCR images (or syncing `resource-plane/` when `--local-build` is set), passing `WEB_UI_USERNAME` and `WEB_UI_PASSWORD` securely for `./deploy.sh`, executing `./deploy.sh`, and syncing `RESOURCE_PLANE_DOMAIN` (defaulting to `resources.<APPS_BASE_DOMAIN>` when `APPS_BASE_DOMAIN` is set) and `RESOURCE_PLANE_ADMIN_TOKEN` into `.env`. The token is read from `ADMIN_TOKEN` in `/opt/resource-plane/.env` on the host (quoted, unquoted and CRLF values all work). The sync never overwrites an existing non-empty value. When the token cannot be read, the command says why on stderr (cannot connect, with the ssh exit status and a short stderr tail; the `.env` file or `ADMIN_TOKEN` line is missing; the value is empty) and says how to set it by hand. When the local value differs from the host's, it warns that the existing value was kept. It never prints a token.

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
Deploys **Factory Backend** (`factory-backend:8000` with SQLite `.data/factory.db`) and the host API/CLI routes to `/opt/sandbox-dashboard` on the VPS using `FACTORY_HOST_SSH_*`, `APPS_BASE_DOMAIN`, `SANDBOX_DASHBOARD_UPSTREAM` (default `factory-backend:8000`), and Cloudflare DNS-01 configuration from `.env`. There is no host Factory Dashboard web upstream or apex fallback; `/opt/sandbox-dashboard` keeps `.data/` and the Factory Backend, while the Factory Dashboard and Deployment Dashboard are hosted on Vercel. Each deploy records `NEXT_PUBLIC_DASHBOARD_COMMIT`, pulls `:sha-<commit>` GHCR images (or uploads sources and builds on the VPS with `--local-build`), configures Caddy apex host API/CLI routing on `https://<APPS_BASE_DOMAIN>` (routing `/launch`, `/snapshot`, `/health`, `/api/version`, `/api/sign-ins/sandbox/*`, `/api/t3-usage/*`, `/api/device-access/*`, and `/api/internal/maintenance/*` to `factory-backend:8000` and returning `404` for browser paths), installs `https://resources.<APPS_BASE_DOMAIN>` and the authenticated `https://api.<APPS_BASE_DOMAIN>` host API origin, and cleans up any legacy `/opt/sandbox-dashboard-staging` stack or Caddy route.

```bash
# Pull prebuilt GHCR images and deploy /opt/sandbox-dashboard (https://<APPS_BASE_DOMAIN>)
modal-sandbox infra dashboard

# Upload local sandboxes/, dashboard/, app-template/ and build on the VPS
modal-sandbox infra dashboard --local-build

# Deploy the isolated Preview Factory to https://staging.<APPS_BASE_DOMAIN>
modal-sandbox infra dashboard --staging --local-build

# Stop the Preview Factory, keeping its .data directory
modal-sandbox infra dashboard --staging --down
```

`--staging` deploys a second stack to `/opt/factory-staging` with its own `factory.db`, state directories, Docker labels, and Caddy split route (`/api/t3-usage/*` and the CLI paths go to the Preview backend; browser traffic to the Preview web container, which `--staging` no longer starts; the Deploy Preview Factory job retires it once its Vercel alias is verified, under #765). After retirement the route keeps `/api/*` and the CLI paths on the Preview backend and redirects every other browser path to `https://sf-factory-preview.vercel.app` with the same path (302; #774). It never changes `/opt/sandbox-dashboard`, the Production Factory containers, or apex routing. `STAGING_WEB_UI_USERNAME` / `STAGING_WEB_UI_PASSWORD` override the shared Basic-auth pair for staging. `--down` stops the stack and `--purge-data` also deletes its state. See [ADR 0184](../adr/0184-a-staging-factory-runs-beside-the-live-factory.md). The Deployment Dashboard's **Deploy Preview Factory** card runs the same stack path through the Deployment Backend from the latest `main` commit ([ADR 0212](../adr/0212-staging-factory-deploys-from-the-deployment-dashboard.md)).

#### `infra dashboard` Options

| Flag | Type | Default | Description |
| :--- | :--- | :--- | :--- |
| `--local-build` | flag | `False` | Upload sources and build Docker images directly on the VPS instead of pulling prebuilt GHCR images. |
| `--commit` | string | local `HEAD` | Deploy images for a specific Git commit SHA. |
| `--staging` | flag | `False` | Deploy the isolated Preview Factory to `/opt/factory-staging` instead of the Production Factory. |
| `--down` | flag | `False` | With `--staging`, stop the stack and remove its Caddy route. |
| `--purge-data` | flag | `False` | With `--staging --down`, also remove the Preview Factory state directories. |

### `modal-sandbox infra deployer`

**Retired and refused.** The Deployment Dashboard is hosted on Vercel at `https://deploy.<APPS_BASE_DOMAIN>`, and `/opt/dashboard-deployer` is no longer deployed, updated, health-checked, rolled back, or routed to. The command exits nonzero with guidance to use **Factory Settings → Deployment → Deploy Core Deployment Stack** in the Factory Dashboard, `modal-sandbox infra deployment-backend upgrade --commit <sha>` for Deployment Backend, and `modal-sandbox infra dashboards --deploy --commit <sha>` / `--refresh` for the Vercel dashboards. It takes no SSH action and no Factory Reservation.

---

### `modal-sandbox infra dashboards`

Submits both Vercel-hosted Factory dashboards at one pinned commit, records an existing production release, refreshes the saved release, or reads it. Set `FACTORY_DASHBOARD_VERCEL_PROJECT_ID` and `FACTORY_DEPLOYER_VERCEL_PROJECT_ID` to the two Vercel project IDs first; the Core Factory Stack job releases the Factory Dashboard project (`dashboard` kind) automatically, and the Core Deployment Stack action releases the Deployment Dashboard project (`deployer` kind) automatically, each through the verified Factory Backend after verifying its host stack. The projects are deliberately **not** connected to GitHub, so a release needs no GitHub Login Connection and no Vercel GitHub app ([ADR 0203](../adr/0203-vercel-dashboards-deploy-through-the-vercel-cli.md)).

`--deploy --commit <40-character-commit>` validates the full commit, writes the production-scope Vercel project variables `FACTORY_INSTANCE_ROLE=live` to each released project before any deployment (the Factory Dashboard fails closed without it; a refused write stops the release before a deployment is created), `NEXT_PUBLIC_DASHBOARD_COMMIT=<commit>` to each released project, and, when the Deployment Dashboard (`deployer`) project is released, `FACTORY_DEPLOYER_VERCEL_FINGERPRINT` to that project only, set to the release's `deployer` marker or an empty string when the release has none so a previous release's marker never reports; a refused marker write stops that project's release before its submission attempt is recorded. The Factory Dashboard project writes no marker. The `deployer` marker is the Deployment Dashboard input fingerprint: the release persists it as `input_fingerprints.deployer`, the Core Factory Stack preflight compares that saved deployer Vercel release state through `GET /api/vercel/dashboards` (missing, unreadable, unverified, or mismatched state is stale), and `https://deploy.<APPS_BASE_DOMAIN>/api/health` reports the project value as `deployer_fingerprint` (`null` when empty). It then exports the exact commit with `git archive` into an empty temporary tree and runs `vercel deploy --prod --yes --no-wait --json --project <project-id> --build-env NEXT_PUBLIC_DASHBOARD_COMMIT=<commit> --meta factoryCommit=<commit>` for each project, adding `--scope <team>` when the saved connection names a team. Before each upload it saves a per-project submission attempt and after each success its deployment record, so a retry reuses a recorded deployment instead of deploying it again. An uncertain attempt from a crash or CLI timeout requires explicit recovery with `--deploy --recover` after checking Vercel, or a matching provider deployment recorded with `--record`. The tree contains tracked files only: no `.env`, `.secrets`, untracked file, dependency directory, or local build output. The token is read from the saved connection and passed as `VERCEL_TOKEN` in the child environment, never in argv. The CLI resolves from `vercel` on `PATH`, then `npx --yes vercel`; set `VERCEL_CLI` to an exact command to override both. The command saves one release record with deployment ids, URLs, and the commit; it does not wait for readiness.

Stack releases persist a durable `waiting` checkpoint and advance only through explicit Refresh. `modal-sandbox deployment refresh <kind> <job-id> --action build|deployment` queues one kind-scoped Refresh continuation for a waiting Deployment Backend job (the operator runs it inside the dashboard-worker image with the saved snapshot; the UI's **Refresh build status** / **Refresh deployment status** buttons and BFF routes are the normal path). Explicit synchronous CLI bootstrap/upgrade image waits (such as `modal-sandbox infra deployment-backend upgrade --commit <sha>` or `modal-sandbox infra dashboards --deploy`) remain bounded and allowed under ADR 0199 decision 5; they are never used for in-job provider status polling. Waiting jobs release claims, target locks, and reservations and block only same-kind submissions until explicit Refresh, Retry, or supersede.

`--deploy --commit <40-character-commit> --kind deployer --input-fingerprint <64-character-marker>` submits only the Deployment Dashboard, writes the supplied marker to `FACTORY_DEPLOYER_VERCEL_FINGERPRINT` on that project's production scope, and saves it as `input_fingerprints.deployer`, without reading a checkout. The Factory Backend container runs it for `modal-sandbox infra deployment-backend upgrade`, which resolves the marker from the pinned commit before it replaces anything. `--kind` and `--input-fingerprint` must be given together, and both require `--deploy`.

`--record --commit <40-character-commit>` saves a production release made manually with the Vercel CLI without deploying. It matches each project's production deployment `meta.factoryCommit` to the commit and saves the same record. `--refresh` checks each deployment's provider state and then the public production domains, not the protected deployment URLs: `https://<APPS_BASE_DOMAIN>/api/health` must report `dashboard_commit`, and `https://deploy.<APPS_BASE_DOMAIN>/api/status` must report `deployer_commit`; set `APPS_BASE_DOMAIN` first. It sends `WEB_UI_USERNAME` / `WEB_UI_PASSWORD` as Basic auth when both are set. Only a `READY` deployment whose production domain serves the recorded commit marks the release complete; a failed refresh keeps the saved record and shows the error. `--status` reads the saved record without contacting Vercel. A page read, push, or timer never creates or refreshes a deployment ([ADR 0200](../adr/0200-dashboards-use-an-authenticated-host-api-and-saved-provider-snapshots.md)).

```bash
modal-sandbox infra dashboards --deploy --commit <40-character-commit>
modal-sandbox infra dashboards --deploy --commit <40-character-commit> --recover
modal-sandbox infra dashboards --deploy --commit <40-character-commit> --kind deployer --input-fingerprint <64-character-marker>
modal-sandbox infra dashboards --record --commit <40-character-commit>
modal-sandbox infra dashboards --refresh
modal-sandbox infra dashboards --status
```

Set each Vercel project's **Root Directory** to `dashboard/apps/web` and `dashboard-deployer`, with **Include files outside the root directory in the Build Step** enabled so the pnpm workspace install/build commands in `vercel.json` work. The Vercel projects need `SANDBOX_CONTROL_PLANE_URL=https://api.<APPS_BASE_DOMAIN>`, `DEPLOYMENT_BACKEND_URL=https://api.<APPS_BASE_DOMAIN>` with `DEPLOYMENT_BACKEND_PATH_PREFIX=/deployment-api`, `FACTORY_HOST_API_ORIGIN=https://api.<APPS_BASE_DOMAIN>`, `NEXT_PUBLIC_FACTORY_HOST_API_ORIGIN=https://api.<APPS_BASE_DOMAIN>`, `APPS_BASE_DOMAIN`, and the Dashboard Basic-auth pair. Each app's `vercel.json` disables automatic Git deployments. The quota and limits of this source upload are recorded in [Vercel dashboard releases](vercel-dashboards.md), verified 2026-12-13.

---

### `modal-sandbox infra deployment-backend`

Installs or upgrades the independent private Deployment Backend stack at `/opt/deployment-backend`. Uses the existing `FACTORY_HOST_SSH_*` connection settings and shared `WEB_UI_*` authentication from root `.env`. API and worker images are pinned to one full source revision; application image builds continue in GitHub Actions. Bootstrap leaves execution disabled until configuration and any imported state have been verified. On a fresh Factory Host it also creates the shared `dbhost-network` when it is missing, so it is the first step of the [Fresh Factory Host order](#fresh-factory-host-order).

```bash
modal-sandbox infra deployment-backend bootstrap --commit <40-character-commit>
modal-sandbox infra deployment-backend upgrade --commit <40-character-commit>
```

Options: `--host`, `--user`, `--port`, and `--key` override SSH settings; `--commit` selects the image/source revision. Actions are `bootstrap`, `deploy`, and `upgrade`. Upgrade refuses active deployment execution or maintenance. It resolves the pinned commit's Deployment Dashboard input marker before it replaces anything, then replaces the Deployment Backend, then submits the Vercel Deployment Dashboard (`deployer`) through the `factory-backend` container (`FACTORY_BACKEND_CONTAINER_NAME` overrides the name) with `infra dashboards --deploy --kind deployer`, which saves the marker. It does not verify the Vercel release: run `modal-sandbox infra dashboards --refresh` until the deployer reports verified. A failed release exits nonzero after the backend was replaced, and rerunning the same command retries it. Routine upgrades run through **Factory Settings → Deployment → Deploy Core Deployment Stack** in the Factory Dashboard ([ADR 0215](../adr/0215-one-click-deploys-the-whole-factory-stack.md)); this command and `modal-sandbox infra dashboard` remain for first installation and recovery, while `modal-sandbox infra dashboards` releases or verifies the Vercel dashboards and `modal-sandbox infra deployer` is retired and refused. Fresh-host commissioning is CLI-bootstrapped before either button is available.

### `modal-sandbox infra t3-host`

Deploys or upgrades the Factory Host's persistent T3 Code Server at `/opt/t3-host` and publishes it at `https://t3.<APPS_BASE_DOMAIN>` through the Host Ingress Proxy. The server runs the same pinned T3 Code release as the sandbox and backend images, keeps its state under `/opt/t3-host/state`, and mounts the operator's home, `/opt`, and the Docker socket for host administration (ADR 0168). The Factory Backend mounts the same state directory and lists or mints pairing links; the dashboard's **Factory Host** card exposes **T3Code**, **Generate**, and **Copy**.

```bash
modal-sandbox infra t3-host
modal-sandbox infra t3-host --commit <40-character-commit>
modal-sandbox infra t3-host --image ghcr.io/<owner>/software-factory-t3-host:sha-<commit>
```

Options: `--host`, `--user`, `--port`, `--key`, `--base-domain`, `--commit`, and `--image` override the corresponding `.env` values. Requires a bootstrapped Host Ingress Proxy wildcard and the `software-factory-t3-host` image from `.github/workflows/images.yml`.

### `modal-sandbox deployment`

Operates the independent Deployment Backend over SSH. Global `--host`, `--user`, `--port`, and `--key` override Factory Host connection settings; `--local-dir` selects an already installed local stack. Place global options before the operation.

| Operation | Purpose |
| :--- | :--- |
| `status [--all]` | Show controller settings, the job count, and the most recent jobs with their log counts. `--all` prints every job with its log lines. |
| `pause` / `resume` | Explicitly pause or enable job submissions and execution. |
| `refresh-config --env-file <file>` | Create and activate a protected immutable snapshot for newly queued jobs. |
| `refresh <kind> <job-id> --action build\|deployment` | Queue one explicit kind-scoped Refresh continuation for a waiting Deployment Backend job. |
| `backup <archive> --recipient <age-recipient>` | Save encrypted state and configuration outside the Factory Host. |
| `restore <archive> --identity <identity-file>` | Validate and restore a backup, leaving execution disabled. |
| `import <archive> --env-file <file>` | Import verified migration state and activate the new host configuration; execution remains disabled. |
| `recover <kind> <deploy-id> --outcome <verified-outcome>` | Explicitly reconcile an interrupted dashboard, resources, docs, or Preview Factory (`staging`) job after inspecting target state. The `staging` kind takes `finalized` or `failed`. |
| `accept dashboard <deploy-id> --evidence <file>` | Record a ready Core Factory Stack deployment as the Accepted Core Factory Stack Deployment, but only when the evidence JSON reports every Core Factory Stack Acceptance Checklist item as `passed` ([ADR 0233](../adr/0233-core-factory-stack-acceptance-drives-redeployment-and-rollback.md)). |
| `rollback dashboard <candidate-deploy-id>` | Restore the Accepted Core Factory Stack Deployment after a release-caused checklist regression, keeping bug-fix commits in `main`. Refuses before any host change when no accepted deployment exists or the Factory Backend schema changed after acceptance; a failed restore records recovery required. |
| `export-modal --output <archive> --recipient <recipient> --identity <file>` | Export drained legacy Modal deployment history and actual configuration snapshot contents, encrypted for migration. |

See [deployment operations](deployment-backend.md) for fencing the old controller, backup/restore rehearsal, supported recovery outcomes, and verified cutover. This runtime has no public hostname; local development uses an SSH tunnel to `127.0.0.1:18001`.

## Database & Storage Provisioning CLI Utilities

### `create-db`
Provisions or resolves an isolated PostgreSQL database connection on the hosted **Resource Plane** deployment, automatically resolves or creates the associated Resource Plane Project, downloads and caches the TLS root CA certificate, and prints connection details without writing a file.

```bash
# Provision or resolve a database in the Resource Plane Project derived from the Git repo name
create-db <database_name>

# Explicitly target a Resource Plane Project
create-db my-app-db -p custom-project

# Output raw JSON for scripts and agents
create-db my-app-db --json

# Strict mode: fail if database already exists
create-db my-app-db --fail-if-exists
```

#### `create-db` Options

| Flag | Type | Default | Description |
| :--- | :--- | :--- | :--- |
| `name` | string | (required) | Target PostgreSQL database name to provision or resolve. |
| `-p, --project` | string | Git repo name / `default` | Resource Plane Project scope. |
| `--domain` | string | `RESOURCE_PLANE_DOMAIN` | Domain or URL of the Resource Plane (falls back to `DB_HOST_DOMAIN`). |
| `--token` | string | `RESOURCE_PLANE_ADMIN_TOKEN` | Admin bearer token for MCP server authentication (falls back to `RESOURCE_PLANE_TOKEN`, then `DB_HOST_TOKEN`). A `401` from the Resource Plane stops with a message that names the setting actually used, says whether it came from the process environment, the saved Factory Settings Connection or `--token`, and says how to refresh it from `ADMIN_TOKEN` on the host; the value is never printed. |
| `--ca-path` | path | `~/.config/resource-plane/ca.crt` | Destination path for cached root CA certificate (falls back to `~/.config/db-host/ca.crt`). |
| `--json` | flag | `False` | Emit raw credentials and connection details as JSON. |
| `-q, --quiet` | flag | `False` | Output only the PostgreSQL connection URI string. |
| `--fail-if-exists` | flag | `False` | Exit with error if database already exists instead of reusing existing connection. |

---

### `create-s3`
Provisions an isolated SeaweedFS S3 object storage bucket on the hosted **Resource Plane** deployment, validates bucket naming rules, retrieves dedicated IAM credentials, and prints connection details without writing a file.

```bash
# Provision or resolve an S3 bucket in the Resource Plane Project derived from the Git repo name
create-s3 <bucket_name>

# Explicitly target a Resource Plane Project
create-s3 my-bucket -p custom-project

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
| `--token` | string | `RESOURCE_PLANE_ADMIN_TOKEN` | Admin bearer token for MCP server authentication (falls back to `RESOURCE_PLANE_TOKEN`, then `DB_HOST_TOKEN`). A `401` is explained as for `create-db`. |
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

# Create and push a GitHub repository
create-app my-app --github -y

# Push and directly deploy a mobile app
create-app my-app --mobile-app --github --deploy -y

# Equivalent subcommand alias via modal-sandbox
modal-sandbox create-app my-app --github -y
```

#### `create-app` Options

| Flag | Type | Default | Description |
| :--- | :--- | :--- | :--- |
| `dir` | string | `my-base-app` | Target directory or application name (supports `.` inside empty/standalone sandbox workspaces). |
| `--mobile-app / --no-mobile-app` | flag | `False` | Include React Native / Expo mobile client (`apps/mobile`) with parameterized identifiers. |
| `--db / --no-db` | flag | `True` | Include the database starter: local workspace module `packages/db`, the Drizzle config, the migrate script and the local PostgreSQL 16 compose file. |
| `--auth / --no-auth` | flag | `True` with `--db` | Include the auth starter: local workspace module `packages/auth` on Better Auth, a freshly generated `BETTER_AUTH_SECRET`, `SIGNUP_OPEN=true` and an empty `SIGNUP_ALLOWLIST`. Requires `--db`; `--auth --no-db` is an error. |
| `--skills / --no-skills` | flag | `True` | Include allowlisted agent skills from `app-template/skills.json` and `docs/agents/`. |
| `--install / --no-install` | flag | `True` | Run ordinary `pnpm install` after scaffolding, which installs dependencies and compiles the local workspace modules. Without it, the scaffold is still complete and a message says how to finish. |
| `--git / --no-git` | flag | `True` | Initialize Git repository (or reuse existing `.git` in standalone sandboxes) and create initial commit. |
| `--force` | flag | `False` | Allow scaffolding into a non-empty existing directory. |
| `--resume` | flag | `False` | Push (and optionally deploy) an existing committed scaffold without regenerating or committing project files. Requires `--github`; options are inferred from the checkout. |
| `-y, --default` | flag | `False` | Skip interactive prompts and apply default template options. |
| `--github` | flag | `False` | Create repository in `GH_ORG_NAME` (private by default) and push initial commit. |
| `--public` | flag | `False` | Create public GitHub repository when `--github` is enabled. |
| `--repo-name` | string | Application name | Override GitHub target repository (`<repo>` or `<owner>/<repo>`). |
| `--deploy` | flag | `False` | Deploy the pushed GitHub repository to `/root/<repo-name>` on the VPS with wildcard HTTPS; requires `--github`. |
| `--subdomain` | string | Repo slug | Override subdomain label under `APPS_BASE_DOMAIN` when used with `--deploy`. |
| `--base-domain` | string | `APPS_BASE_DOMAIN` | Override `APPS_BASE_DOMAIN` when used with `--deploy`. |
| `--skip-migrate` | flag | `False` | Skip the compose `migrate` service when used with `--deploy`; the deploy prints that it skipped. |

`create-app` copies the selected starter source, glue, compose, Dockerfile, workspace and skill files into the generated project as ordinary project-owned files. `@repo/web`, `@repo/styling` and selected `@repo/db`/`@repo/auth` are local pnpm workspace modules (`workspace:*`), compiled by the root `postinstall` script; there are no release tarballs, feature manifests or project-record writes. See [Application creation](applications.md#project-owned-files).

---

## Deploying Hosted Apps (`deploy-app`)

### `deploy-app` / `modal-sandbox deploy-app`
Deploys a GitHub repository from the host workstation over SSH (`FACTORY_HOST_SSH_KEY`) to `/root/<repo-name>` on the Resource Plane VPS, runs its container on `dbhost-network` through the Host Overlay, and exposes `https://<repo-name>.<APPS_BASE_DOMAIN>` through Caddy. By default it pulls the GHCR image for the selected branch's head commit; `--build-on-host` selects the explicit host-build fallback. The project ships `.github/workflows/factory-image.yml` as an ordinary project-owned file; add it from the App Template if missing. The owner defaults to `GH_ORG_NAME`; deployments require `--repo`.

```bash
# Deploy a pushed repository and its selected branch
deploy-app --repo my-app --branch main

# Deploy an owner-qualified repository with a custom subdomain
deploy-app --repo my-org/my-app --branch main --subdomain preview

# Deploy exactly the commit verification checked
deploy-app --repo my-org/my-app --commit <40-character-sha>

# Build on the Factory Host when CI/GHCR is unavailable
deploy-app --repo my-org/my-app --branch main --build-on-host

# Stop containers and remove Caddy route (--purge also removes /root/<repo-name>)
deploy-app down my-app
deploy-app down my-app --purge
```



#### `deploy-app` Options

| Option | Default | Description |
| :--- | :--- | :--- |
| `target` | None | Used only for teardown: `down <app-name>` or `--down <app-name>`. |
| `--repo` | Required for deployment | GitHub repository (`<name>` or `<owner>/<name>`); owner defaults to `GH_ORG_NAME`. |
| `-b, --branch` | `main` | Git branch to deploy. |
| `--commit` | Branch head | Deploy exactly this full 40-character commit SHA instead of resolving the branch head again. Pass the exact 40-character commit SHA to deploy. |
| `--subdomain` | Repository slug | Hosted App label under the base domain. |
| `--base-domain` | `APPS_BASE_DOMAIN` | Override wildcard base domain. |
| `--cf-dns-token` | Factory DNS token variables | Token used if wildcard setup is needed. |
| `--skip-migrate` | `False` | Skip the compose `migrate` service; the deploy prints that it skipped. |
| `--build-on-host` | `False` | Build on the Factory Host instead of waiting for and pulling the commit's GHCR image. |
| `--down` | `False` | Stop the app and remove its Caddy route; alias for `down <target>`. |
| `--purge` | `False` | With teardown, also remove the remote app directory and ownership record. |
| `--sync` | `False` | Back up Caddy configuration to Central Config Store (`config/caddy/<profile>/`) after route updates. |
| `--profile` | `CADDY_STORE_PROFILE` / `default` | Host Ingress Proxy configuration profile folder under `caddy/`, rather than a Modal Profile. |
| `--host`, `--user`, `--port`, `--key` | `FACTORY_HOST_SSH_*` | VPS connection overrides; explicit private key required. |

Run from the deployment host. A sandbox developer can push code and environment files, then use `deploy-app --repo owner/name` on that host. See [application deployment](applications.md) for prerequisites, ownership checks, and failure recovery.

## Host Ingress Management (`modal-sandbox infra caddy`)

Reads `FACTORY_HOST_SSH_*`, `APPS_BASE_DOMAIN`, and `CLOUDFLARE_DNS_API_TOKEN` from `.env` and manages `/opt/caddy`. Passing `--domain` writes `/opt/caddy/conf/sites/resource-plane.caddy` explicitly (scheme/path stripped; never inferred from `RESOURCE_PLANE_DOMAIN`).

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

---

## Sandbox listing

```bash
python sandboxes/scripts/manage_sandboxes.py --list [--profile NAME|all] [--all-apps] [--json]
```

With no action, or with `--list`, the script lists the sandboxes of the active Modal Profile, scoped to the `software-factory` App. A default listing prints a `Profiles:` line naming each configured profile it leaves out. `--profile NAME` lists one profile, and `--profile all` lists every configured profile. `--all-apps` lists every live App in the environment: each App is listed with its own App-scoped call, so stopped sandboxes are excluded under both scopes. Sandboxes under an App that Modal reports as stopped are not enumerated. `--json` prints a bare list of rows, and listing failures go to stderr. A profile list that cannot be read is a named listing failure, never an empty listing.

## Sandbox check by ID

```bash
python sandboxes/scripts/manage_sandboxes.py --check <sandbox-id>
```

`--check` looks up one named sandbox in every configured Modal Profile and prints JSON. It is read-only, never lists sandboxes and never terminates a sandbox ([ADR 0238](../adr/0238-agents-never-terminate-sandboxes-they-did-not-create.md)). It ignores `--profile`, `--app` and `--all-apps`, because it asks every profile. Each profile is asked with only its own credentials through `Sandbox.from_id(...).poll()`; a profile without credentials never falls back to the environment client. `Sandbox.from_id` alone is not an existence check; the `poll()` call is.

| `status` | Meaning |
| :--- | :--- |
| `found` | At least one profile returns the sandbox. `owner_profile` names the profile, `creator` is `unresolved`, and each profile entry reports `running` (with `exit_code` `null`) or `exited` (with `exit_code`). |
| `absent` | Every configured profile reports the ID as not found. |
| `inconclusive` | Anything else: a profile without credentials, a failing client or request, a profile list that cannot be loaded, or no configured profile. Only Modal's not-found answer to the per-ID lookup counts as absence; no listing is used. |

The exit status is `0` for `found` or `absent` and `2` for `inconclusive`. `--check` cannot be combined with `--terminate` or `--keep`.

## Terminate listed sandboxes

```bash
python sandboxes/scripts/manage_sandboxes.py --terminate <sandbox-id-or-name> [--keep <sandbox-id-or-name> ...] [--dry-run] [--json]
```

`--terminate` and `--keep` select targets only from the [sandbox listing](#sandbox-listing): sandboxes the listing returns, matched by sandbox ID or instance name, under the scope that `--profile`, `--app` and `--all-apps` select, including the App widening that the scope note reports. Every target is checked against the listing before anything runs. A target the listing does not return refuses the whole command: the command names each unresolved target, terminates nothing, and exits `1`. The listing omits stopped sandboxes, so a target that names a sandbox Modal reports as stopped is refused by the same rule. The one exception is a sandbox that stops after the listing returns its row and before the command checks its status: the row is listed as stopped, so its target is not refused, resolves with nothing to terminate, and does not change the exit status. A termination that reports `error` exits `1`: the command names each failed target on stderr, and the result list keeps every status. The exit status is `0` only when every requested termination succeeds. `--list` cannot be combined with `--terminate` or `--keep`, and `--terminate` cannot be combined with `--keep`: either combination exits `2` with a usage error that names the conflict, and nothing is listed or terminated. This command cannot terminate a sandbox the listing does not return, and [`--check`](#sandbox-check-by-id) never terminates.

Terminate and keep name the profile scope they queried. Their text output prints the same `Profiles:` note as the listing when a default selection leaves profiles out or the profile list cannot be read. Their `--json` results carry one additive `profile_scope` object: `queried` is the profile the selection queried, and `not_queried` lists the configured profiles it leaves out (`null` when the profile list cannot be read).
