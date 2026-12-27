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

## Project Store CLI Utilities (`env/`)

### `modal-sandbox projects`

For the operator workflow that adopts an existing repository, see [Adopting an Existing Project](connecting-projects.md).

Registers repositories explicitly in the Factory Host's Project Store at `projects/<repo>/features.yml`, retries pending inventory writes, reports what a repository's code uses, syncs factory payload files into a project checkout, verifies a merged project and records its features, stores a project's private Comparison Report and the operator's decisions on its proposals, and translates legacy manifest entries. A connected project can have an empty `features` mapping until a factory capability has been verified. Every entry is keyed by a feature id from `app-template/features.json` and carries a `version` and a `verified_commit`.

```bash
# Explicitly connect one existing repository in GH_ORG_NAME
modal-sandbox projects connect my-app

# Retry only an inventory write after scaffolding or registration reported a receipt
modal-sandbox projects retry a1b2c3d4e5f6

# Read-only: which services the default branch's code uses, which features are recorded, and which entries are stale or behind
modal-sandbox projects detect my-app
modal-sandbox projects detect my-app --json

# Read-only: instructions, recorded features, GitHub head, local checkout, installed packages, payload, deployment
modal-sandbox projects status my-app --dir ./my-app
modal-sandbox projects status my-app --json
# Without a repository: report the installed instruction contract only
modal-sandbox projects status

# One-time: rewrite legacy `app-template` entries into feature entries (all connected projects, or the named ones)
modal-sandbox projects migrate-manifests --dry-run
modal-sandbox projects migrate-manifests

# Create Resource Plane resources for a connected project and record its Staging Credentials
# Run from the Factory Host or a software-factory sandbox.
modal-sandbox projects provision my-app database object-storage --confirm <sha256>
modal-sandbox projects provision my-app database auth --signup-email owner@example.com --confirm <sha256>

# In the project checkout, after installing its dependencies: copy the factory packages' payload files (explicit; never run on install)
modal-sandbox projects sync my-app --dir ./my-app
modal-sandbox projects sync my-app --dir ./my-app --check
# A project's own file at a payload path stops the run; replace it only by naming it (repeat the flag per file)
modal-sandbox projects sync my-app --dir ./my-app --overwrite docker-compose.yml

# From a machine with deploy credentials, after the project's pull request is merged: verify, deploy to staging, then record
modal-sandbox projects verify my-app
modal-sandbox projects verify my-app database object-storage
# The Implementation Comparison step of Project Adoption: the checklist, then the private Comparison Report the agent wrote
modal-sandbox projects compare areas
modal-sandbox projects compare areas --json
modal-sandbox projects compare save my-app comparison-report.yml
modal-sandbox projects compare show my-app
modal-sandbox projects compare show my-app --json

# The operator's decision on a proposal (never inside a sandbox)
modal-sandbox projects compare decide my-app auth-revoke-sessions-on-password-change declined

# Check a proposal's public text for leaks, then file it as a public issue (file never runs in a sandbox)
modal-sandbox projects compare check my-app auth-revoke-sessions-on-password-change
modal-sandbox projects compare file my-app auth-revoke-sessions-on-password-change
modal-sandbox projects compare file my-app auth-revoke-sessions-on-password-change --confirm <sha256>

# Show the exact adoption text and sha256, then provision with the reviewed sha256
modal-sandbox projects preview my-app --feature database --signup-email owner@example.com
modal-sandbox projects provision my-app database auth --confirm <sha256>

# One-time: copy the old projects/ and env/ files into the host stores
modal-sandbox projects import
```

`detect` downloads the default branch's current commit through the GitHub API, reads every `package.json` and the non-test source, and writes nothing to GitHub or the Project Store. A service (`database`, `auth` or `object-storage`) counts as evidenced only when a client library listed for it in `app-template/features.json` is declared in a `package.json` and imported by non-test source (test files and directories such as `*.test.ts`, `__tests__/` and `tests/` are skipped). Placeholder variables, compose services and dependencies that nothing imports are not evidence. An adopted feature's `@repo/<service>` package counts the same way. The report lists the evidenced services, the adopted features, entries that are **stale** (recorded, but no evidence in code) or **behind** (older than the registry), and libraries that look like a database, authentication or storage client but are not in the registry, for the operator to classify. `styling`, `mobile` and `agent-skills` cannot be detected from code and are never reported as stale. `--json` prints the same report with the keys `repository`, `connected`, `default_branch`, `commit`, `services`, `adopted`, `stale`, `behind`, `unrecognized_libraries`, `legacy_entries` and `unknown_entries`.

`migrate-manifests` replaces each `app-template` entry with one entry for every feature that template release contained (`web`, `styling`, `auth`, `database`, `mobile` and `agent-skills` for `1.0.0`), derived from the release's immutable `app-template/v<version>` tag tree in the factory repository, so the tag must be present locally (`git fetch --tags`). Each new entry keeps the old entry's `verified_commit` and takes the release version. It writes one conditional update per project, leaves every other entry and every project without an `app-template` entry untouched, never overwrites an existing entry of the same id, and is a no-op when repeated. `--dry-run` shows what would change.

`connect` requires the organization and GitHub repository-write access: on a Factory Host these come from the **GitHub Organization Connection** (a short-lived installation token), while direct contributor CLI use accepts `GH_ORG_NAME` and a token via `GH_TOKEN`/`--token`. Existing project names are bare repository names in that organization. Retry receipts live under `$XDG_STATE_HOME/software-factory/project-retries/` (default `~/.local/state/software-factory/project-retries/`) and contain no GitHub token. App Template retry verifies that the default branch still points to the checked commit; rerun verification if it changed.

| Option | Command | Description |
| :--- | :--- | :--- |
| `--org` | `connect`, `detect`, `status`, `migrate-manifests`, `provision`, `verify`, `compare save`, `compare show`, `compare decide`, `compare check`, `compare file`, `preview`, `import` | Organization containing the selected repository (defaults to `GH_ORG_NAME`). |
| `--token` | `connect`, `retry`, `detect`, `status`, `migrate-manifests`, `provision`, `verify`, `compare save`, `compare show`, `compare decide`, `compare check`, `compare file`, `preview`, `import` | GitHub token (defaults to `GH_TOKEN`). |
| `--json` | `detect`, `status`, `compare areas`, `compare show`, `preview` | Print the report as JSON. |
| `--dry-run` | `migrate-manifests` | Show the translation without writing. |
| `--feature <id>` | `preview` | A Factory Feature to include; repeatable. Required dependencies are added automatically. |
| `--signup-email` | `provision`, `preview` | Email allowed to sign up when sign-up is closed; repeatable and written to `SIGNUP_ALLOWLIST`. |
| `--signup-open / --no-signup-open` | `provision`, `preview` | Open sign-up to any email in staging (default for new auth: open; an existing setting is preserved). `--no-signup-open` uses `SIGNUP_ALLOWLIST`. |
| `--overwrite` | `provision` | Replace existing `staging.env` values for the keys this run provisions (never `BETTER_AUTH_SECRET`). |
| `--rotate-auth-secret` | `provision` | Generate a new `BETTER_AUTH_SECRET`, replacing the existing one and ending every session. |
| `--dir` | `sync`, `status` | The project checkout (default: `./<repo>` if that directory exists, otherwise the current directory). |
| `--offline` | `status` | Skip the GitHub and Hosted App reads; report both as `unknown`. |
| `--check` | `sync` | Change nothing; list every payload file that differs from its package version or is missing, and exit non-zero if there is any. |
| `[feature...]` | `verify` | Features to verify and record. Default: every factory package the project has installed. |
| `<report-file>` | `compare save` | The Comparison Report, as YAML or JSON. |
| `<proposal-id> declined\|deferred` | `compare decide` | The proposal's id (printed by `compare save` and `compare show`) and the operator's decision. |
| `<proposal-id>` | `compare check`, `compare file` | The proposal in the latest saved report whose public text is checked or filed. |
| `--confirm <sha256>` | `provision`, `compare file` | The sha256 digest printed for the exact confirmation text; required by both, and a changed digest is refused. |
| `--record-filed <issue-url>` | `compare file` | Only record an issue that was already created, when a run filed it but could not record it. Checks nothing and calls no GitHub API. |

#### `projects status`

`status [repo] [--dir <path>] [--json] [--offline]` prints one read-only report for a new agent or operator. Each section names its source: the installed instruction contract (`contract.json` in the shared skill bundle), the Project Store records, the GitHub default branch, the local checkout's branch/head/working tree, the factory packages installed in `node_modules`, the payload check, and the deployed app. A Factory Host deployment reports the Hosted App's `/api/health`; a Vercel-hosted project reports its linked project, the latest deployment's commit, state and URL, and, once the deployment is ready, `/api/health` with the recorded features' required checks. Deployment history is read on the Factory Host; a Development Sandbox reports the link but says where to read the latest deployment. A fact that cannot be read is printed as `unknown` with a value-free reason; the report never guesses and never prints a secret. It writes nothing.

With no repository, it reports only the instruction contract. An instruction bundle that declares no contract is `undeclared` and remains usable; one that declares a contract this CLI does not support is incompatible and prints the refresh action. `--offline` skips GitHub and the health request. `--json` returns the same sections and `next_action`.

#### `projects provision`

`provision <repo> <feature>... --confirm <sha256>` supports `database`, `object-storage` and `auth` ([ADR 0138](../adr/0138-connecting-an-existing-repository-to-the-factory.md) step 3). The `--confirm` digest must equal the sha256 of the exact adoption text printed by `projects preview` for the same features and sign-up options; the Factory Backend recomputes the text and refuses a changed sha256 before provisioning. The repository must already be connected. It ensures a Resource Plane Project named after the repository, then creates, or returns if they already exist, the database (repository name with hyphens changed to underscores) and the bucket (repository name) through the same internals as `create-db` and `create-s3`. A repository name that cannot be a database or bucket name is refused rather than changed. It creates empty resources and moves no data. It needs the Resource Plane domain and admin token that `create-db` uses.

The guided skill may run this command from any Development Sandbox: the CLI sends it to the Factory Backend, which performs the work with the Resource Plane admin token. The token never enters the sandbox.

Credentials go only to `env/<repo>/staging.env` in the Project Store, SOPS-encrypted to the Staging Key and written conditionally (create-only, or replacing the exact version it read), and never to a local `.env`. Host Configuration supplies `staging_age_private_key` on the Factory Host; factory-repository sandboxes receive it as `STAGING_AGE_PRIVATE_KEY`. The recipient is derived from that key; `AGE_RECIPIENT` and `SOPS_AGE_RECIPIENT` do not apply. A missing Staging Key fails closed. The variable names are those of [ADR 0139](../adr/0139-service-contracts-health-database-and-object-storage.md): `DATABASE_URL` for `database` (its certificate path is the Resource Plane's relative `ca.crt`; `deploy-app` supplies the container path and `RESOURCE_PLANE_CA_CERT`); `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`, `AWS_ENDPOINT_URL_S3`, `AWS_REGION` and `S3_BUCKET_NAME` for `object-storage`; and `SIGNUP_OPEN`, `SIGNUP_ALLOWLIST` plus a generated `BETTER_AUTH_SECRET` for `auth`. Under [ADR 0178](../adr/0178-staging-sign-up-is-open-by-default.md), new auth provisioning writes `SIGNUP_OPEN=true` and ignores the allowlist; an existing setting is preserved until `--signup-open` or `--no-signup-open` changes it, and `--no-signup-open` restricts sign-up to `SIGNUP_ALLOWLIST`. `--signup-email` is optional, and `auth` still needs `database` provisioned in the same run or already present in `staging.env`.

It is idempotent. A second run reports the existing resources and writes nothing. Existing `staging.env` values, including entries an operator added, are never changed unless `--overwrite` names them, and an existing `BETTER_AUTH_SECRET` is replaced only by `--rotate-auth-secret`. Output lists resource names and variable names only; no value, token or connection string is printed, and errors from the services it calls are scrubbed. If the write fails after resources were created, run it again.

`staging.env` is not delivered to sandboxes: `ghclone`, `pull-repo-env` without `--name`, environment-map delivery and sandbox launches skip it, and `push-repo-env` refuses to write it. `deploy-app --repo` reads it on top of the project's default environment. To read it yourself, use `pull-repo-env --name staging.env --dest <file>`.

#### `projects sync`

`sync <repo> [--dir <path>] [--check] [--overwrite <path>]...` copies the payload files of the factory packages a project has installed into its checkout ([ADR 0137](../adr/0137-factory-services-are-delivered-as-prebuilt-packages.md) decision 3, [ADR 0138](../adr/0138-connecting-an-existing-repository-to-the-factory.md) step 4). It is a local command: it reads no credentials, calls neither GitHub nor the Central Config Store, and never runs on install. Install the project's dependencies first.

A package's `payload/<path>` file is copied to `<path>` in the project. The packages and their files are the `payload` lists of `app-template/features.json`; `payloadIntroducedIn` names a file that an older installed version does not ship, so the check uses the installed version's contract (`web`'s `.github/workflows/factory-image.yml` starts at `1.3.0`):

| Feature | Files |
| :--- | :--- |
| `web` | `Dockerfile`, `.dockerignore`, `docker-compose.yml` (portable web and migrate services), `pnpm-workspace.yaml`, `.github/workflows/factory-image.yml` (builds the commit image in CI) |
| `database` | `apps/web/drizzle.config.ts`, `docker-compose.db.yml` (local PostgreSQL 16, the Resource Plane's major version) |
| `object-storage` | `docker-compose.storage.yml` (local SeaweedFS) |

The packages are found by reading every `package.json` in the checkout (skipping `node_modules`): a dependency named `@repo/<service>` that is not a `workspace:` link and resolves, from the declaring `package.json` upward, to an installed package with the registry's name (`@software-factory/<service>`). The payload comes from that installed package, so a project is synced to the version it has installed, and the output shows when it is older or newer than the registry's. Only the files that installed version's contract lists are required and copied; other files in a package's `payload/` are reported and left alone, and a file added in a later registry version is not demanded from an older package. Files are written atomically and only below the checkout, a symlink in `node_modules` or the project is never followed outside it, and every file is read before the first write, so an error such as a declared package that is not installed, a package that lacks a listed file, or two versions of one package in a workspace leaves the project unchanged.

```text
$ modal-sandbox projects sync my-app --dir ./my-app
Factory packages: web 1.0.0, database 1.0.0
  added    Dockerfile (web)
  updated  pnpm-workspace.yaml (web)
  added    apps/web/drizzle.config.ts (database)
Synced 3 of 6 payload files.
```

It is idempotent: a second run reports that nothing changed and does not rewrite a file. `--check` changes nothing, prints each file that `differs`, is `missing` or is `not-factory`, and exits 1 when there is any (exit 0 and "All N payload files match their package versions." otherwise), which is how a project is shown to be up to date. A project with no factory packages installed prints that and exits 0.

**A project's own files are never replaced silently** ([ADR 0144](../adr/0144-a-factory-project-carries-a-portable-core-and-runs-without-the-factory.md) decision 4). Each payload file that already exists in the project is sorted first:

| Existing file | Result |
| :--- | :--- |
| identical to the factory's | nothing to do (`same`) |
| differs and starts with the `Factory-owned` header (a leading `#` or `//` comment block that contains that word) | the factory's older copy: updated, as in any upgrade (`updated`) |
| differs, and is exactly a version the factory released without a header (`.dockerignore` and `pnpm-workspace.yaml` of `web` 1.0.0, recognized by their SHA-256 digests) | the factory's older copy, so a project that was already synced is not blocked: updated |
| differs and has no header (or is a symlink) | the project's own file: **refused** |

No marker file is added to the project; the header and the digests are the only signals. The whole run is decided before anything is written, so one refused file means that no file is written, not even the ones that would have been fine. The refusal goes to stderr, exits 1, names each file and shows what to do:

```text
$ modal-sandbox projects sync my-app --dir ./my-app
Error: sync stopped before writing anything. These existing files differ from the factory's version and do not start with the "Factory-owned" header, so they are the project's own:
  docker-compose.yml
Move the project's own content into its own file, then run sync again:
  modal-sandbox projects sync my-app
To replace them with the factory's version anyway (the project's content in them is lost unless it is committed):
  modal-sandbox projects sync my-app --overwrite docker-compose.yml
```

Move the project's own content (for example an extra compose service) into a file of its own, commit it, and run sync again. To replace the file with the factory's version without keeping the content, pass `--overwrite <path>` once for each file (the payload path, such as `docker-compose.yml`); the output then shows `overwritten`. The flag is per file rather than one switch so that the operator accepts each loss by name, and so that a file that a later package version starts to ship cannot be replaced without being named. `--overwrite` with a path that is not a payload file is an error, and `--overwrite` does nothing with `--check`. `projects verify` fails on a `not-factory` file with the same advice.

#### `projects verify`

`verify <repo> [feature...]` checks a merged project and then records its features ([ADR 0138](../adr/0138-connecting-an-existing-repository-to-the-factory.md) step 5, [ADR 0135](../adr/0135-app-template-as-separately-versioned-factory-features.md) decisions 2 and 4). Its preflight reads and decrypts an existing `staging.env` before checkout and the gate; no file yet is allowed through preflight and is reported if needed at deploy. The gate installs from the lockfile, type-checks and makes a production build; it does not run project tests. The Clean-Room Run is frozen by [ADR 0144](../adr/0144-a-factory-project-carries-a-portable-core-and-runs-without-the-factory.md); the report shows `clean-room SKIPPED frozen (ADR 0144 amendment)`. Docker is not required. For a project linked to [Vercel hosting](../adr/0196-vercel-hosting-deploys-only-when-requested.md), `verify` needs GitHub access but not the Factory Host's deploy credentials, and steps 7 and 8 are reported as skipped because deployment is requested from the Factory Dashboard. Otherwise it needs the Factory Host's deploy credentials and may run on the Factory Host or in a factory-repository Development Sandbox through the Factory Host. Project sandboxes are refused. Preflight fails at once for missing deploy credentials; when an existing `staging.env` needs decryption, a missing Staging Key (`staging_age_private_key` / `STAGING_AGE_PRIVATE_KEY`) or unreadable file is reported before checkout. The repository must already be connected, and its `staging.env` should already hold the credentials of the resource-backed features (`projects provision`).

It always works on the head of the repository's default branch, takes no branch or commit argument, and records that commit. The stages run in this order, and the first failure stops the run:

1. **Checkout.** The head commit's tree is downloaded through the GitHub API into a scratch directory.
2. **Install.** The project's own package manager and lockfile decide: `pnpm-lock.yaml` installs with `pnpm install --frozen-lockfile` and needs pnpm 12 or newer; `package-lock.json` installs with `npm ci` and needs npm 11 or newer ([ADR 0141](../adr/0141-factory-packages-are-distributed-as-release-tarballs.md)). No lockfile, several lockfiles, Yarn or Bun are refused. A failed pnpm install says plainly that a lockfile written by pnpm 10 or older cannot reinstall the factory's URL tarballs and has to be regenerated with pnpm 12.
3. **Payload files.** The equivalent of `sync --check`: any payload file that differs from, or is missing against, its installed package version refuses to record.
4. **Features.** With no `feature` argument, every factory package the project has installed is verified, plus every recorded package-less feature (`mobile`, `agent-skills`) whose presence markers exist; otherwise exactly the features named. A package feature must be installed. `mobile` and `agent-skills` have no package: their registry `markers` prove the adopted content is present, and they record the version already in the manifest or the registry version on a first verification. Each package feature's version is the version installed in the project, which is what `sync` reads from `node_modules`, so a project that is behind records the older version it has actually applied, never the registry's newer one. That version must be one the registry knows: a plain `major.minor.patch` that is not newer than the registry's, whose dependency line in `package.json` is exactly the release tarball URL the registry computes for it.
5. **Typecheck and build.** The root `package.json` must define `typecheck` and `build` scripts, and they run as `<manager> run typecheck` and `<manager> run build`. The gate does not run the project's own tests; run them during development. The project's commands run with a minimal environment (tool paths and proxy settings, a throwaway `HOME`, `CI=1`, `COREPACK_ENABLE_DOWNLOAD_PROMPT=0`) and never see the operator's GitHub token, SSH key, age key or Staging Credentials. The gate points `COREPACK_HOME` at `$XDG_CACHE_HOME/software-factory/corepack` (default `~/.cache/software-factory/corepack`, created with mode 0700 and holding no credentials), where corepack keeps any package manager it downloads; a `COREPACK_HOME` you set yourself is used instead. The image's pnpm is installed globally, so corepack does not fetch it. When a project's `packageManager` names another pnpm version, pnpm itself fetches that version from the npm registry into its own store under the run's throwaway `HOME`, so it can be fetched again on the next run; the factory does not check that fetch. The package manager's version is read from the last line of `<manager> --version`, so a first-run download notice before it is ignored. They are still the project's own code running on this machine, so verify only projects you trust.
6. **Clean-Room Run.** Frozen by [ADR 0144](../adr/0144-a-factory-project-carries-a-portable-core-and-runs-without-the-factory.md). `verify` reports `clean-room` as `SKIPPED` with `frozen (ADR 0144 amendment)` and does not run it. Docker is no longer required by `verify`.
7. **Deploy.** The default branch's head is checked again, then `deploy-app --repo <org>/<repo> --branch <default branch> --commit <checked commit>` deploys the exact commit the gate checked to the Staging Environment; a branch that moves during the deploy cannot change what is deployed. A project that records no `auth` feature is told its Staging Environment is publicly reachable. A Vercel-hosted project reports this step as `SKIPPED  Vercel hosting; deploy on request from the Factory Dashboard`.
8. **Health.** `GET /api/health` over HTTPS (redirects are not followed) must answer a JSON body ([ADR 0139](../adr/0139-service-contracts-health-database-and-object-storage.md)). Each resource-backed feature's check must be `ok`: `database` needs `checks.database`, `object-storage` needs `checks.storage`. `checks.database` is also `unavailable` while the database's factory migrations are not applied (`db` 1.1.0 and later), and the failure then says to run the app's compose `migrate` service. A `degraded` status caused by an unrelated check does not block. A just-started app gets about a minute of retries. Only check names and statuses are printed. A Vercel-hosted project reports this step as `SKIPPED  not probed because this project uses Vercel hosting`.
9. **Record.** The default branch is checked a final time. If it moved (or was renamed) the run stops and records nothing. Otherwise `version` and `verified_commit` of exactly the verified features are written in one conditional write through the manifest writer, merging with other features' entries and refusing to overwrite a feature that changed since the run began.

Every failure before the write leaves the manifest as it was. If the write fails for a reason such as an outage or repeated write contention, nothing is written, one retry receipt per feature is saved ([ADR 0180](../adr/0180-factory-project-records-live-in-the-host-project-store.md)), the exit code is 2, and the output prints `modal-sandbox projects retry <receipt>` for each; a retry checks that the default branch still points at the verified commit. The output always ends with a per-feature result, for example:

```text
$ modal-sandbox projects verify my-app
Verification of example-org/my-app @ 3f9c1e0a7b2d (main)
  install    PASSED   pnpm install --frozen-lockfile
  payload    PASSED   6 payload files match their package versions
  typecheck  PASSED   pnpm run typecheck
  build      PASSED   pnpm run build
  clean-room SKIPPED  frozen (ADR 0144 amendment)
  deploy     PASSED   https://my-app.apps.example.com (3f9c1e0a7b2d)
  health     PASSED   checks.database
Staging Environment: https://my-app.apps.example.com
Per-feature result:
  web              RECORDED         1.0.0
  database         RECORDED         1.0.0
```

Exit codes: 0 when every selected feature is recorded (or already was), 1 when a stage failed and nothing was recorded, 2 when verification passed but the manifest write is pending a retry. `deploy-app` deploys the commit verification checked, and the deploy step confirms that exact commit was reported; a push that lands during a run is caught by the head checks before the deploy and before the write rather than recorded.

#### `projects compare`

The Implementation Comparison step of Project Adoption ([ADR 0142](../adr/0142-the-factory-absorbs-better-practices-from-the-projects-it-connects.md)): before the operator confirms which features to adopt, the agent compares the project's own implementation of what the factory owns with the factory's and writes a **Comparison Report**. These commands list the checklist, validate and store the report, read it back and record the operator's decisions. The agent does the comparing; the commands own the format and the record. The report is private factory knowledge about a project: it is stored only in the Factory Host Project Store at `projects/<repo>/comparison.yml`, next to the project's manifest, and never in the project's repository or the public one. A project must be connected before its first report is saved.

`areas [--json]` prints the checklist: ten fixed area ids, what each covers, and for a package area the registry's package and version. The package areas are `web`, `db`, `auth`, `storage` and `styling` (the packages in `app-template/features.json`); the others are `template` (the starter template), `payload` (Dockerfile, compose files, workspace file), `skills`, `docs` and `tooling` (package manager, scripts, linting, typechecking, testing, CI). It reads only the local registry, so it needs no credentials.

`save <repo> <report-file>` validates the report, then writes it conditionally on the version it read. The report file is YAML or JSON:

```yaml
compared_commit: "<full SHA of the default-branch commit that was compared>"
areas:                       # one finding per area that has a counterpart in the project
  - area: auth               # one of the area ids; each at most once
    verdict: project-better  # same | factory-better | project-better | differs-equal
    reason: "Sessions are revoked on password change."   # required, at most 300 characters
    evidence: "Optional: a scenario or test, at most 1000 characters."
proposals:                   # at most 5
  - area: auth               # needs a finding with verdict project-better or differs-equal
    title: "Revoke sessions on password change"          # at most 80 characters
    criterion: safer-default # removes-dependency | safer-default | tests | contracts
    evidence: "What shows it: a scenario or test, at most 2000 characters."
    generality: "Why it helps every project that adopts the feature, not only this one (at most 600 characters)."
```

Every field is strict: an unknown field, a value outside its list, a missing required field or an over-long text is refused, and all problems are listed at once. A proposal's id is derived from its area and title (`auth-revoke-sessions-on-password-change`), so it stays the same in every later Implementation Comparison of the project; leave `id` out (if given, it must equal the derived id). A report never carries a proposal's status: it is `draft` until the tool records a decision (`status` may be left out or be `draft`, and `issue_url` is not accepted). More than five proposals are refused; keep the rest as notes in the area findings. A report with the same content as the stored one is a no-op.

The stored file keeps exactly two things: the `latest` Comparison Report, and a `decisions` mapping of every decision ever recorded, keyed by proposal id (`declined`, `deferred` or `filed`, the last with the public issue URL). A later `save` replaces `latest` and never changes `decisions`, so a decision survives every later Implementation Comparison. A proposal whose id was **declined** is refused with the reason and nothing is written; a **deferred** one may be proposed again; one already **filed** is refused too, because it is public. A proposal's status in `show` always comes from `decisions`.

`show <repo> [--json]` prints the latest report with each proposal's recorded status, and the decisions on proposals that the latest report no longer contains (`--json` keys: `repository`, `latest`, `decisions`). It exits 1 when no Implementation Comparison is saved.

`decide <repo> <proposal-id> declined|deferred` records the operator's decision on a proposal in the latest report or in the decisions. It never runs inside a sandbox (it refuses when `SANDBOX_NAME` is set), because the decision is the operator's and not the agent's say-so. An operator may change a recorded `declined` or `deferred` decision with `decide`; a `filed` proposal's record never changes. `save`, `show` and `areas` do run in a sandbox.

Writes follow the manifest store's rules ([ADR 0180](../adr/0180-factory-project-records-live-in-the-host-project-store.md)): they are conditional on the version read. A concurrent change to decisions is merged (and, for `save`, checked again against the report); a concurrent save of another Implementation Comparison, or a concurrent decision on the same proposal, is a conflict and nothing is written (run `show`, then repeat). Every refusal, whether an invalid report, a proposal over the cap, a declined proposal proposed again or a conflict, leaves the stored file unchanged.

##### Checking and filing a proposal

`check <repo> <proposal-id>` and `file <repo> <proposal-id> [--confirm <sha256>]` turn a proposal in the latest report into a public Project Absorption Proposal on the factory repository ([ADR 0142](../adr/0142-the-factory-absorbs-better-practices-from-the-projects-it-connects.md) decisions 4 and 5): the project is private and the method is public, so a proposal is filed only through these commands, which check it for leaks first.

The public text is composed from the stored proposal and nothing else: its `title`, `area`, `criterion`, `evidence` and `generality`, filled into a fixed template (the headings of `.github/ISSUE_TEMPLATE/absorption-proposal.md`: Area, Practice, Criterion, Evidence, Why it applies to every project). There is no separate draft file: the text the guard checks, the operator approves and GitHub receives is this one text. An agent whose proposal is refused edits the proposal in its report and runs `save` again.

**Hard refusals** (nothing is filed and no text is printed):

| Rule | What it refuses |
| :--- | :--- |
| `project-name` | The repository name in any spelling: hyphen, underscore, space, dot, camel, Pascal and run-together, in any case, also inside a longer word and across a line break. Hidden characters (zero-width, soft hyphen), markdown escapes, HTML comments and tags (`<wbr>` included) and common cross-script look-alike letters are removed or folded before matching; a name written inside tag-like angle brackets is also refused. |
| `organization-name` | The organization's name, the same way, when it is project-specific: it is checked unless it is the owner of the repository named in `distribution.repository` of `app-template/features.json`. |
| `copied-line` | A line of 40 characters or more (whitespace collapsed, spacing around punctuation ignored) that appears in any text file of the project's default branch: code, comments, docs, config, tests, SQL and string literals. Also when the draft line holds a whole project line or sits inside a longer one. |
| `copied-run` | A run of 8 consecutive words (case and punctuation ignored, across line breaks) that appears in any text file of the default branch. |
| `secret-value` | Any value of 6 characters or more from the project's decrypted environment files in the Project Store (`env/<repo>/`, `staging.env` included, in env, JSON, YAML and other formats; `env.map` holds no secrets), and the GitHub token in use. Hidden characters, markdown escapes and HTML comments and tags (`<wbr>` included) are removed, matching ignores case, and a value split by a line break and its indentation is joined. |
| `env-unreadable` | An environment file that exists but cannot be decrypted or read (no age key, a folder, a name that cannot be read). The guard fails closed: it refuses rather than skip the file. Inside a sandbox `staging.env` is never decrypted ([ADR 0136](../adr/0136-staging-credentials-are-delivered-only-to-the-staging-environment.md)), so a project that has one is refused there; run `check` from your machine or a Factory Host. |

Text that also appears in the factory's own public repository (the default branch of `distribution.repository`) is not copied project text, so a line or run found there is allowed; the rest of a draft is still checked. The thresholds are the constants `MIN_LINE_CHARS`, `MIN_TOKEN_RUN` and `MIN_SECRET_CHARS` in `sandboxes/sandbox/projects/_leak_text.py` and `_leak_secrets.py`, and `MAX_PROPOSALS` in `_comparison.py`. They were reviewed after the pilot and kept at 40 characters, 8 tokens and 5 proposals: the pilot's single proposal passed at those values, and lowering them without a larger sample would add harmless refusals rather than catch a known leak. A refusal names the rule, the draft line and the field it came from, and for a copied match the project's file and line; it shows at most 8 characters of a matched line (none when the line holds a secret value) and never a secret value. The guard cannot catch a paraphrase that reveals a project's unique business logic: the operator reading the exact text is the real control.

A **warning** never blocks: `project-vocabulary` lists words in the draft that the project's files use and the factory's public repository does not (table, route and component names, for example), so the operator can judge them.

`check` runs the guard, prints the exact text and its sha256 and files nothing. It runs in a sandbox. `file` re-runs every check, prints the exact text and its sha256, and creates the issue only when `--confirm` equals that sha256 and every check passed. The sha256 covers the printed text as it is: the repository, the labels, the title and the body, so changing one character changes it (`sha256sum` of the text between the two lines of dashes gives the same value). The usual run is therefore two steps: `file <repo> <proposal-id>` prints the text and the sha256 and files nothing; the operator reads the text and runs it again with `--confirm <sha256>`. The issue is created on the repository named in `distribution.repository` of `app-template/features.json` with the labels `enhancement` and `absorption-proposal`, and the proposal is recorded as `filed` with the issue's URL in the private report. `file` only ever creates a new issue: it never edits or comments on an existing one. Like `decide`, it never runs inside a project's sandbox (it refuses when `SANDBOX_NAME` is set, before it reads any credential): the agent drafts and checks, the operator files. A `declined` proposal is not filed (reopen it with `decide <proposal-id> deferred` first), and a `filed` one is not filed again.

If the issue is created but recording it fails, `file` says so, prints the issue URL, exits with 2 and tells you to finish with `file <repo> <proposal-id> --record-filed <issue-url>`. Do not run `file` again for that proposal: nothing records that the issue exists until the record is written. If the request to GitHub itself fails in a way that leaves it unknown whether the issue was created, look for it under the `absorption-proposal` label before filing again. `check` and `file` exit 0 when the checks pass (and the issue is filed or `file` is only showing the text), 1 when a rule refuses or the confirmation does not match, and 2 when the filing happened but could not be recorded.

### `push-repo-env`
Encrypts and writes repository secrets or Git authorship into the Project Store under `env/<repo>/` without leaving sensitive unencrypted keys in the workspace. Checks `env/<repo>/env.map` in the Project Store before pushing so monorepo `.env` files at paths other than `.env` are discovered and synchronized cleanly.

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
| `-o, --org` | string | `GH_ORG_NAME` | Retained for compatibility; the Project Store addresses the repository by name. |
| `-t, --token` | string | `GH_TOKEN` | Retained for compatibility; environment writes use the Project Store. |
| `-e, --env` | path | — | Push a single local source environment file (if omitted, checks `env/<repo>/env.map`). |
| `-d, --dest` | string | Mapped or `default.env` | Destination filename in the Project Store for single-file push. **Required for new unmapped files other than repo-root `.env`**. Automatically creates or updates `env/<repo>/env.map` in the Project Store. |
| `--all` | flag | `False` | Push all existing local files mapped in `env/<repo>/env.map` (plus unmapped root `.env`) without prompting. Mutually exclusive with `-e` and `-d`. |
| `--allow-binary` | flag | `False` | Allow encrypting new destination files with unknown/binary extensions (existing `env.map` entries are allowed implicitly). |
| `--recipient` | string | `AGE_RECIPIENT` / `AGE_PRIVATE_KEY` | Age public recipient key for SOPS encryption. |

#### `push-repo-env git` Options

| Flag | Type | Default | Description |
| :--- | :--- | :--- | :--- |
| `--name` | string | `GIT_AUTHOR_NAME` | Git author and committer name (or configured `git config user.name`). |
| `--email` | string | `GIT_AUTHOR_EMAIL` | Git author and committer email (or configured `git config user.email`). |
| `-r, --repo` | string | Origin remote | Target repository name. |
| `-o, --org` | string | `GH_ORG_NAME` | Retained for compatibility; the Project Store addresses the repository by name. |
| `-t, --token` | string | `GH_TOKEN` | Retained for compatibility; environment writes use the Project Store. |
| `--recipient` | string | `AGE_RECIPIENT` / `AGE_PRIVATE_KEY` | Age public recipient key for SOPS encryption. |

### `pull-repo-env`
Pulls and decrypts environment secrets from the Project Store (`env/<repo>/`) into the local directory (mode `0600`) and applies repository Git authorship locally to `.git/config`.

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
| `-o, --org` | Detected owner / `GH_ORG_NAME` | Retained for compatibility; environment records are addressed by repository name on the Project Store. |
| `-t, --token` | GitHub credential resolution | Retained for compatibility; environment reads use the Project Store. |
| `-k, --key` | Age key resolution | Explicit Project Store Age decryption key; ignored when `--name staging.env` because that file always uses the Staging Key. |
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

Every SSH command to the Factory Host (`deploy-app`, `projects verify`, `infra deploy` and the other `infra` subcommands, the admin-token sync, Host Ingress) checks the host's key strictly against a **Pinned Host Key** ([ADR 0143](../adr/0143-the-factory-hosts-ssh-key-is-pinned-once-in-the-central-config-store.md)). Pin it once; every machine then gets the pin from the Factory Config Store on the Factory Host (ADR 0211).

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

Reads the Project Store and reports declared Resource Plane credential keys in any repository file outside `staging.env`, plus Builder apps that still have a database name. It decrypts files only in memory, compares values using the same Resource Plane host and `sslrootcert=ca.crt` rule as `push-repo-env`, and never prints values, connection strings or hostnames. The report writes and deletes nothing. Exit status is `1` when it finds a credential location or Builder database, `0` when it finds none, and `1` when the store or a file cannot be inspected safely.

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

# GitHub repo + Resource Plane DB in staging.env
create-app my-app --github --provision-db

# Add an S3 bucket and mobile client
create-app my-app --mobile-app --github --provision-db --provision-s3

# Equivalent subcommand alias via modal-sandbox
modal-sandbox create-app my-app --github --provision-db
```

#### `create-app` Options

| Flag | Type | Default | Description |
| :--- | :--- | :--- | :--- |
| `dir` | string | `my-base-app` | Target directory or application name (supports `.` inside empty/standalone sandbox workspaces). |
| `--mobile-app / --no-mobile-app` | flag | `False` | Include React Native / Expo mobile client (`apps/mobile`) with parameterized identifiers. |
| `--db / --no-db` | flag | `True` | Adopt the `database` feature: `@repo/db`, the Drizzle config, the migrate script and the local PostgreSQL 16 compose file. |
| `--auth / --no-auth` | flag | `True` with `--db` | Adopt the `auth` feature: `@repo/auth` on Better Auth, a freshly generated `BETTER_AUTH_SECRET`, `SIGNUP_OPEN=true` and an empty `SIGNUP_ALLOWLIST`. Requires `--db`; `--auth --no-db` is an error. |
| `--skills / --no-skills` | flag | `True` | Include allowlisted agent skills from `app-template/skills.json` and `docs/agents/`. |
| `--install / --no-install` | flag | `True` | Run `pnpm install` after scaffolding, which downloads the factory packages from GitHub Releases, then sync their payload files. Without it, or when github.com cannot be reached, the scaffold is still complete and a message says how to finish. |
| `--git / --no-git` | flag | `True` | Initialize Git repository (or reuse existing `.git` in standalone sandboxes) and create initial commit. |
| `--force` | flag | `False` | Allow scaffolding into a non-empty existing directory. |
| `--resume` | flag | `False` | Continue an existing committed scaffold: verify it, push it, and register the Factory Project without regenerating or committing project files. Requires `--github`; the feature options are read from the checkout. |
| `-y, --default` | flag | `False` | Skip interactive prompts and apply default template options. |
| `--github` | flag | `False` | Create repository in `GH_ORG_NAME` (private by default) and push initial commit. |
| `--public` | flag | `False` | Create public GitHub repository when `--github` is enabled. |
| `--repo-name` | string | Application name | Override GitHub target repository (`<repo>` or `<owner>/<repo>`). |
| `--provision-db` | flag | `False` | Provision a Resource Plane PostgreSQL database through `projects provision` into the connected project's `staging.env`. Requires `--github`. |
| `--provision-s3` | flag | `False` | Provision a Resource Plane S3 bucket through `projects provision` into the connected project's `staging.env`. Requires `--github`. |
| `--deploy` | flag | `False` | Deploy the pushed GitHub repository to `/root/<repo-name>` on the VPS with wildcard HTTPS; requires `--github`. |
| `--subdomain` | string | Repo slug | Override subdomain label under `APPS_BASE_DOMAIN` when used with `--deploy`. |
| `--base-domain` | string | `APPS_BASE_DOMAIN` | Override `APPS_BASE_DOMAIN` when used with `--deploy`. |
| `--skip-migrate` | flag | `False` | Skip the compose `migrate` service when used with `--deploy`; the deploy prints that it skipped. |

`create-app` adopts Factory Features as release-tarball dependencies under `@repo/*` aliases (`web` and `styling` always, `database`, `auth`, `mobile` and `agent-skills` per the options above) and, with `--github`, records locally verified `web`, `styling`, `mobile` and `agent-skills` entries with their Feature Version and the pushed commit after install, package version/URL, payload, typecheck and build checks. Database and authentication remain pending until the printed `projects verify` command passes deployment and Preview Factory health on the Factory Host or from a factory-repository Development Sandbox through the Factory Host; project sandboxes are refused. Verification does not run project tests, the Clean-Room Run is frozen by [ADR 0144](../adr/0144-a-factory-project-carries-a-portable-core-and-runs-without-the-factory.md), and Docker is no longer required. `--deploy` alone does not record them. See [Application creation](applications.md#factory-packages).

---

## Deploying Hosted Apps (`deploy-app`)

### `deploy-app` / `modal-sandbox deploy-app`
Deploys a GitHub repository from the host workstation over SSH (`FACTORY_HOST_SSH_KEY`) to `/root/<repo-name>` on the Resource Plane VPS, runs its container on `dbhost-network` through the Host Overlay, and exposes `https://<repo-name>.<APPS_BASE_DOMAIN>` through Caddy. By default it pulls the GHCR image for the selected branch's head commit; `--build-on-host` selects the explicit host-build fallback. Run `modal-sandbox projects sync` to install the factory-owned image workflow. The owner defaults to `GH_ORG_NAME`; deployments require `--repo`.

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
| `--commit` | Branch head | Deploy exactly this full 40-character commit SHA instead of resolving the branch head again. `projects verify` passes the commit it checked. |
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
