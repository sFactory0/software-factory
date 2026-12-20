# Factory Backend & Dashboard

The **Factory Backend** is a FastAPI backend and Launch Coordinator hosted on the **Factory Host** inside `/opt/sandbox-dashboard` (`factory-backend:8000` via `sandboxes/sandbox/web.py` and `sandboxes/sandbox/server.py`, single-worker uvicorn with a host-local WAL SQLite database `.data/factory.db`). The **Factory Dashboard** is its Next.js 16 + React 19 browser interface and same-origin BFF proxy (`dashboard/apps/web`), hosted on Vercel at the apex and calling the authenticated host API origin; the Factory Host keeps only the backend and host API/CLI routes, with no host dashboard web fallback. The backend launches Development Sandboxes through the same launcher used by the local CLI. The **Resources Dashboard** (`https://resources.<APPS_BASE_DOMAIN>`) and **Resources API** manage persistent application resources separately. See [ADR 0096](../adr/0096-nextjs-sandbox-dashboard-and-bff.md), [ADR 0103](../adr/0103-factory-ui-consolidation-and-resources-dashboard-auth.md), [ADR 0111](../adr/0111-factory-host-backend-and-sqlite-state.md), and [ADR 0200](../adr/0200-dashboards-use-an-authenticated-host-api-and-saved-provider-snapshots.md).

## Configuration and deployment

Install the factory requirements, authenticate the host with Modal, and set both required dashboard credentials in the factory root `.env` or process environment:

```env
WEB_UI_USERNAME=admin
WEB_UI_PASSWORD=replace-with-a-strong-password
```

There is no implicit dashboard username. Missing credentials stop deployment/startup. Repository operations, Repository Catalog, Issues, and Development Sandbox clones use the Factory's **GitHub Organization Connection** under **Factory Settings → Connections** (one GitHub App and organization), never a runtime `GH_TOKEN` or `GH_ORG_NAME` Host Configuration key. A configured Connection mints short-lived installation tokens and one-repository Launch Capabilities; missing, suspended, or under-permissioned installations report a clear reconnect error. Standalone launches do not require GitHub access. Contributor/fork Source Deployment Mode keeps `GH_TOKEN` and `GH_ORG_NAME` in root `.env` only for deployment workers (ADR 0218), while Consumer Deployment Mode requires no GitHub or GHCR credential.

Configure provider tokens, `MODAL_TOKENS`, vault decryption, and ingress credentials for the capabilities you intend to expose. `--modal` inside child sandboxes requires valid `MODAL_TOKENS`. The launcher's SSH public key comes from the staged `shared/ssh-key.pub`; operators must provide users with its matching private key separately. See [setup](../getting-started/prerequisites.md) and [environment variables](../reference/environment.md).

Builder Workspace, Launch Request, Sandbox Features, Snapshot registry cache, Repository Catalog, Factory Project records, Factory Config records (Raw Notes and the pinned host key), Issue Draft, Quota, Codex Sign-in and Claude Sign-in reservation, and maintenance-gate state is coordinated by `FactoryStateStore` against a host-local WAL SQLite database (`/opt/sandbox-dashboard/.data/factory.db` on the Factory Host) using `BEGIN IMMEDIATE` write transactions and an in-process lock inside a single-worker uvicorn container (`uvicorn sandbox.server:app --workers 1`). The Factory Project records use the same database through the Project Store, so `state backup` and `restore` cover them. Never place SQLite on a distributed Modal Volume. See [ADR 0111](../adr/0111-factory-host-backend-and-sqlite-state.md) and [ADR 0180](../adr/0180-factory-project-records-live-in-the-host-project-store.md).

If upgrading from the retired `factory-state-v1` Modal Volume, export/import records idempotently into SQLite before starting the host container, or use online SQLite hot backups:

```bash
modal-sandbox state migrate --volume factory-state-v1 --db-path /tmp/factory.db
modal-sandbox state backup --output ./factory-backup.db
modal-sandbox state restore --input ./factory-backup.db --yes
```

To run the Factory Backend and Factory Dashboard on your own machine, install the [Local Factory](local-factory.md) on Linux x64, or use `pnpm run dev` from a repository checkout (see [contributor Local development](https://github.com/YoungMahesh/software-factory#local-development)). Both run the backend with `FACTORY_BACKEND_LOCAL=1`, keep it reachable only on `127.0.0.1`, store state in `~/.software-factory/` (`FACTORY_DATA_DIR`), and use a generated login. To run only the backend by hand from a checkout:

```bash
FACTORY_BACKEND_LOCAL=1 uvicorn sandbox.server:app --host 127.0.0.1 --port 8000 --workers 1
```

After [bootstrapping Deployment Backend](deployment-backend.md#bootstrap) on the Factory Host and publishing (or locally building) container images, deploy the production stack as follows.

Deploy the production VPS stack (`/opt/sandbox-dashboard`: `factory-backend` and its workers, with no host web fallback) using prebuilt `:sha-<commit>` GHCR images from `.github/workflows/images.yml` (default) or local source builds (`--local-build`):

Deployment Backend must be bootstrapped before automated **Deployment Dashboard** upgrades run. Deployment Backend and Deployment Dashboard form the **Core Deployment Stack**; Factory Backend and Factory Dashboard form the **Core Factory Stack** ([ADR 0215](../adr/0215-one-click-deploys-the-whole-factory-stack.md)). Deployment Backend's private HTTP interface, worker containers, and dedicated SQLite database are independent of Factory Backend's database and upgrade lifecycle. See [Deployment Backend setup](deployment-backend.md). Deployment Dashboard connects directly to Deployment Backend over the private Docker network, so polling, Resources Dashboard deployments, and Factory Docs deployments remain available during Factory Backend maintenance.

## Next.js Dashboard & Custom Base Domain via Caddy

After bootstrapping the independent `deployment-backend/` host stack and configuring `FACTORY_HOST_SSH_*`, `APPS_BASE_DOMAIN`, and `CLOUDFLARE_DNS_API_TOKEN` (or `CLOUDFLARE_API_TOKEN`) in root `.env`, deploy the Core Factory Stack host services (`dashboard/` + `factory-backend`) to the VPS:

```bash
# Deploy Factory Backend and host API/CLI routes to /opt/sandbox-dashboard
modal-sandbox infra dashboard

# Build directly on the VPS instead of pulling prebuilt GHCR images:
modal-sandbox infra dashboard --local-build
```

- **Production Stack (`modal-sandbox infra dashboard`)**: Syncs Compose/env files (excluding `.data/`) to `/opt/sandbox-dashboard`, writes `.env` (`SANDBOX_CONTROL_PLANE_URL=http://factory-backend:8000`, `FACTORY_BACKEND_LOCAL=1`, `FACTORY_STATE_DB_PATH=/opt/sandbox-dashboard/.data/factory.db`, `WEB_UI_USERNAME`, `WEB_UI_PASSWORD`, `APPS_BASE_DOMAIN`, and pinned GHCR image URIs), ensures/pulls prebuilt `:sha-<commit>` images from GHCR (or builds locally on the VPS when `--local-build` is passed), starts `factory-backend:8000` and its workers on `dbhost-network`, configures `/opt/caddy/conf/sites/apps-wildcard.caddy` so `/launch`, `/snapshot`, `/health`, `/api/version`, `/api/sign-ins/sandbox/*`, `/api/t3-usage/*`, `/api/device-access/*`, and `/api/internal/maintenance/*` route directly to `factory-backend:8000`, returns `404` for apex browser paths with no host web upstream or apex fallback, installs the authenticated `api.` and `https://resources.<APPS_BASE_DOMAIN>` routes, and cleans up any legacy `/opt/sandbox-dashboard-staging` stack or route. `--staging` still deploys the isolated Staging Factory with its own web container, route, and `/opt/sandbox-dashboard`-independent state. When `APPS_BASE_DOMAIN` is configured, the Factory Dashboard header links directly to **Resources Dashboard**, **Deployment Dashboard**, and **Factory Docs**.
- **Deployment Dashboard (Vercel)**: The Deployment Dashboard is hosted on Vercel at `https://deploy.<APPS_BASE_DOMAIN>`; there is no `/opt/dashboard-deployer` host web fallback and `modal-sandbox infra deployer` is retired and refused with guidance. **Deploy Core Factory Stack** pins one remote `main` commit, builds or verifies images via `.github/workflows/images.yml` before opening maintenance, refuses in preflight when Deployment Backend or Deployment Dashboard inputs changed (reading the Deployment Dashboard marker from the verified Factory Backend's saved deployer Vercel release `input_fingerprints.deployer`, naming the Factory Dashboard's **Deploy Core Deployment Stack** button and the CLI upgrade fallback), runs a compatibility preflight between the target backend and the previously published Vercel dashboard, closes HTTPS admission (`/api/internal/maintenance/close`), drains in-process requests/workers, replaces only changed Factory Backend over SSH, verifies health at that commit, runs the public usage canary, and reopens admission. Admission stays closed through replacement and verification; any failure before reopening restores the previous Factory Backend and fails the job, and a Vercel release failure reports partial with retry only when the host stack is verified healthy and compatibility is proven. The **Deploy Core Deployment Stack** button in the Factory Dashboard's **Factory Settings → Deployment** section updates Deployment Backend through the saved Factory Host connection and a fixed host-side script, and the Factory Backend releases and verifies the Vercel Deployment Dashboard; the CLI remains bootstrap and recovery. **Deploy Resources Dashboard** deploys `resource-plane/` from `main` without interrupting Factory Backend (requiring prior `modal-sandbox infra deploy` bootstrap; mutually exclusive with Core Factory Stack updates). **Deploy Factory Docs** runs independently in Deployment Backend's dedicated documentation worker. Fresh-host commissioning remains CLI-bootstrapped before either button is available. See [bootstrap, maintenance, configuration snapshots, and recovery](deployment-backend.md).


Running `modal-sandbox infra caddy --wildcard` directly configures wildcard DNS-01 TLS and the Factory Backend CLI/API apex routes (`404` for browser paths); `modal-sandbox infra dashboard` converges the same host API/CLI routing and installs the `api.` and Resources Dashboard routes without any apex browser fallback.

## Launch through the dashboard or CLI

The Next.js dashboard provides these App Router views:

- **Builder (`/`)**: Prompt-first Builder Workspace launcher with a sandbox picker: the operator selects a running Development Sandbox whose recorded **Sandbox Features** cover the selected features (VM, React Native, browser, XFCE, Modal, SOPS, T3 usage persistence; the Modal Profile and testing mode must match exactly), or **Launch new sandbox** (`vm=True`, `memory=1`, `t3=True`, `modal=True`, `sops=True` by default, with settings such as memory, ports, and volume under `Advanced` only for a new sandbox). A sandbox that is still booting is offered at once and later prompts wait for it. The sandbox last used is preselected while it still matches, manually refreshed **Repository Catalog** picker (`GET /api/github/repos`, `POST /api/github/repos/refresh`), builder model/thought-level selection (`gemini-4-hydrogen` with `Thinking: Extra` default), T3-managed Git worktrees per repo conversation (running `pnpm install` only when `web_app` is enabled; **Web App** starts unchecked), a **Create App** button, a **Grill with Docs** checkbox (checked by default; with a prompt, the thread starts with `$grill-with-docs`), automatic card removal on sandbox termination, live launch progress, and an **Open** button on each ready workspace that opens T3 Code in a new tab. Nothing opens automatically.
- **Sandboxes (`/sandboxes`)**: Active sandbox discovery across Modal Apps and Modal Profiles, with each sandbox's Sandbox Features and workspace count, live lifespan progress bars based on each sandbox's recorded timeout (24 hours for new Factory launches), per-sandbox accrued Modal cost estimates (`GET /api/sandboxes/costs`), **Modal Workspace usage** and saved **Docker Cloud usage** cards (Docker usage: `GET /api/docker-usage`, `POST /api/docker-usage/refresh`), **T3Code Pairing Links** modal (`GET/POST /api/sandboxes/{sandbox_id}/t3-links`), the **View context** viewer (`GET /api/sandboxes/{sandbox_id}/context`, running Modal and Docker Cloud sandboxes), the **Factory Host** card below the list (`GET/POST /api/host/t3-links`), SSE streaming launch modal derived from the shared launch-options projection (`vm=True`, `memory=1` default, without Integrated Tooling switches) whose Modal launch attempt is recovered after connection loss without creating another sandbox, launch-record warnings if persistence fails, terminate actions, and Filesystem Snapshot capture (enabled when the sandbox has a recorded launch configuration).
- **Snapshots (`/snapshots`)**: Persistent snapshot registry listing with capture-time apparent **Rootfs Size** (`df`), shared-registry snapshot launch modal (editable name and Modal Profile with retained launch settings shown read-only, without Integrated Tooling switches), **Frozen** badge/disabled launch for legacy snapshots lacking a complete launch configuration, and registry record deletion.
- **Scratchpad (`/scratchpad`)**: **Issues** (the default view) for shared, auto-saved Issue Drafts with AI refinement guided by the editable Issue Improvement Prompt (ADR 0128) and explicit publication to a selected repository, plus **Raw** notes (verbatim capture) stored in the Factory Config Store on the Factory Host (`raw/`), read and written directly with no GitHub round trip (ADR 0211). Issues uses the single Writing Model (no fallback). Its **Open on GitHub** view lists a repository's open issues five at a time; **Open in Builder** fills the Builder with the Work on Issues Template for the selected issues, to review and launch there (ADR 0123). Legacy Idea Note files remain in the GitHub config repository's archive but are no longer shown. See the [Issues workflow](https://github.com/YoungMahesh/software-factory/blob/main/dashboard/README.md#scratchpad-issues).
- **Providers (`/settings?section=providers&provider=codex|claude|antigravity|opencode`)**: The **Providers** section of Factory Settings, with a tab per Provider selected by the `provider` query (default `codex`). Each tab lists the Provider's Provider Accounts as cards with their Sign-ins. Sign-ins are host-wide, so the tabs show no Modal Profile selector. The `/providers` route redirects to the matching Settings tab. The OpenCode tab links to **Settings → Connections → OpenCode**, which manages the host-wide OpenCode Go, Exa, and Context7 credentials and Context7 Connect; no key is ever returned. See [provider Sign-in setup](ai-tooling.md#provider-sign-ins), [ADR 0214](../adr/0214-sign-ins-are-held-on-the-factory-host-and-leased.md), and [ADR 0125](../adr/0125-merge-provider-sign-ins-into-providers.md).
- **Quotas (`/quotas`)**: Provider quota observations (five-hour and weekly windows, plus a monthly window for the OpenCode Sign-in), manual checks and runs, and a read-only view of the Quota Refresher settings with the next scheduled run.
- **Usage (`/usage`)**: Combined T3 Code usage stored on the Factory Host across Development Sandboxes and Modal Profiles, with total tokens, T3-reported USD cost, usage records, a daily token/cost trend, and provider/model token breakdowns. The default period is Today in the browser time zone; provider, model, and date filters run in the browser. Opening the page or pressing Refresh recalculates the cached report; there is no timed refresh, and a failed refresh keeps the previous report visible with an error. See [ADR 0171](../adr/0171-factory-dashboard-reports-t3-usage-through-t3-code.md).
- **Factory Settings (`/settings`)**: Single-section sidebar workspace (`?section=general|prompts|host-defaults|connections|providers|model-fallback|quota-refresher|deployment|backup-transfer`, with legacy `#settings-*` anchor mapping, client-side **Search settings**, compact mobile section picker, and preserved unsaved drafts across switches; see [ADR 0145](../adr/0145-single-section-settings-sidebar-layout.md)). **Workspace** holds **General** (Writing Model, Default Repository, and explicit application of the Writing Model to running sandboxes), **Prompts** (Work on Issues Template and the Issue Improvement Prompt, saved independently), and **Host Defaults** (git identity, timezone, sandbox SSH public key, and **Sandbox resources**: a sandbox-type dropdown with each type's CPU and memory limit, Docker Cloud as one size pair whose built-in default is `medium` (4 CPU / 8 GiB, the supported size for complete `pnpm check` and Next.js builds; `small`, 2 CPU / 4 GiB, can OOM-kill builds with exit 137, and all named sizes remain selectable), and OpenShell limits left unset for the device or gateway default; a saved limit applies to that type's next launch, including a snapshot restore, and never changes a running sandbox). **Integrations** holds **Connections** (stored Modal Profiles: **Connect Modal** and **Reconnect** through modal.com, a pasted token under **Advanced**, set default, and remove with the blocker explanation; **GitHub Organization Connection**: one GitHub App and organization per Factory, created with **Create GitHub App and continue** through GitHub's App Manifest flow or imported under **Advanced: import existing GitHub App credentials** (App ID, installation ID, and write-only private key verified with GitHub before storing; never returned); it requests Metadata read and Contents, Actions, Workflows, Issues, and Pull requests read/write, shows the installation, organization, selected-repository count and permissions, supports **Verify connection**, **Remove connection**, and lists pending launch cleanup; every Development Sandbox Backend receives only a one-repository Launch Capability for clones, fetches, and pushes subject to branch protection, including `.github/workflows/` writes and manual workflow dispatch; repository workflows run only by manual dispatch (`workflow_dispatch`) with no automatic or scheduled trigger or automatic dispatch path (ADR 0179), and the sandbox never receives a broad `GH_TOKEN`; **OpenCode, Exa, and Context7**: the host-wide OpenCode Go key, the Exa web-search key, and the Context7 key, with Context7 Connect; **Docker**: **Sign in with Docker** through the device flow, the account and session expiry, **Reconnect**, and **Disconnect**, with the refreshable session held only on the Factory Host and never delivered to a sandbox ([ADR 0210](../adr/0210-docker-cloud-sandboxes-are-a-third-sandbox-backend.md)); **Factory Host**: address, SSH user, port, write-only private key, fetched fingerprints, **Fetch host fingerprint**, fingerprint confirmation, **Verify and activate**, and **Test connection**; **Cloudflare tunnel**, **Configuration store**, and **Resource Plane**: write-only values checked for shape only, with the tunnel domain and optional Resource Plane domain beside them), **Providers** (Provider Sign-ins with one tab per Provider), **Model Fallback** (ordered fallback sequences per starting Provider/model; see [the Model Fallback guide](model-fallback.md) and [ADR 0146](../adr/0146-explicit-conversation-model-fallback.md)), and **Quota Refresher** (a Ping Setting per Provider, Ping Interval, and No-ping Period, saved separately). **Data** holds **Backup & Transfer** (a Settings Export download and two-step import that never contain a Connection or Sign-in, plus encrypted Credentials Transfer). The **Deployment** section shows the running Deployment Backend and Deployment Dashboard commits against target `main` and the **Deploy Core Deployment Stack** button, available only with a saved Factory Host connection and no active deployment job; the CLI remains bootstrap and recovery. A **Setup Checklist** on the Builder surfaces missing Host Defaults, **Add a Modal Profile**, **Connect GitHub**, optional Connections (the tunnel domain only once a tunnel token is saved), and missing provider CLIs in a Local Factory.

For each fresh sandbox launch, **Launch Fresh Sandbox** offers **Automatic** or **Select accounts** for each Provider, with the reason each account is not eligible, from `GET /api/sign-ins/eligibility` (its rows carry `account_name` and `account_reason`). A Sign-in is leased when the launch starts, so opening the form leases nothing. The launch request's optional `sign_ins` field names one selection per Provider: `automatic` (the default), a Sign-in ID, or a JSON list of Provider Account IDs. Listed accounts are leased in account order, and the first is the primary. A launch whose listed account cannot be leased is refused with HTTP 409 and code `sign_in_unavailable`, and no sandbox is created. The launch response and launch log report one row per leased account, or the reason none was used. The form sends no `modal` or `sops` field: when either is omitted, the backend enables both for a target repository whose bare name is `software-factory` and leaves both off for other repositories and standalone launches. An explicit field is never overridden.

Builder Workspace, Launch Request, Repository Catalog, the Factory Config Store (Raw Notes and the pinned host key), Issue Draft, and issue publication receipt state is stored in Factory Backend's SQLite database (`factory.db`). Draft edits and publication reservations use atomic SQLite transactions; uncertain GitHub creation outcomes remain reserved until verified.

Each instance has a generated suffix, such as `dev-box-a1b2c3d4`, even when its Modal App is named `dev-box`. Use the displayed SSH host, port, and generated alias. Dashboard launch does not write to the browser user's local `~/.ssh/config`. The remote CLI can register those details locally:

```bash
modal-sandbox --remote --endpoint-url https://<factory-backend-url> \
  --name dev-box --no-cloudflare
```

Deployment Dashboard and **Factory Settings → Deployment** show a durable `waiting` status and checkpoint for provider waits (GitHub image build, Vercel dashboard, or Factory Docs). Waiting jobs release claims, target locks, and reservations, are excluded from restart-interruption recovery, block only same-kind submissions until explicit Refresh, Retry, or supersede, and make zero automatic provider calls. Each Refresh routes only its requested kind/scope once: GitHub build Refresh uses the deployment worker's GitHub access, Vercel dashboard Refresh routes through the verified Factory Backend host API, and Factory Docs Refresh uses the docs worker's shared Vercel connection. Maintenance closes only after required images are available and verified. See [Deployment Backend](deployment-backend.md#waiting-checkpoints-and-explicit-refresh).

With `APPS_BASE_DOMAIN` configured, `--remote` uses the Factory Backend endpoint `https://api.<APPS_BASE_DOMAIN>` (the host API). Contributor CLI callers can override it with `MODAL_SANDBOX_ENDPOINT_URL`; `--endpoint-url` takes precedence. The remote CLI run by the operator authenticates with the same `WEB_UI_USERNAME` / `WEB_UI_PASSWORD` as the dashboard. A Development Sandbox never receives that login; Project Record commands and Agent Feedback submissions use the launch-minted `FACTORY_API_TOKEN` instead. A repository launch's token carries `project-records` for that repository, and every launch's token carries `agent-feedback` for the Agent Feedback API that files GitHub issues.

Cloudflare application ingress requires a configured tunnel token. The enabled flag or displayed hostname alone does not mean that a tunnel was initialized. T3 has its own Modal HTTPS endpoint; see [ingress](../architecture/ingress.md).

## Modal Workspace usage

At the top of **Sandboxes**, **Modal Workspace usage** shows recorded usage and applied credits for the selected Modal Profile's entire Modal Workspace, including activity outside Software Factory. **All Profiles** shows one card per distinct workspace with its associated Modal Profiles; figures are never summed across workspaces.

Recorded usage is the billing summary's pre-adjustment metered cost. Applied credits is the summary's `Credits` adjustment normalized to a positive amount; separate storage and network allowances are excluded. Both figures come directly from Modal's billing API and may be delayed. Modal's API does not expose a remaining credit balance or payment-verification status, so the card says that remaining credits are unavailable and links to Modal billing for verification. There is no assumed allowance. Missing or non-finite values show **Unavailable**.

The card displays the UTC calendar-month dates, **Usage recorded so far**, and last-updated time. It loads once on page entry or Modal Profile change; use **Refresh usage** for subsequent updates. Sandbox auto-refresh does not refresh billing. Failed reads keep last-good values for the same workspace and month marked **Stale**; other workspaces remain usable. These failure fallbacks are in memory and do not survive backend/browser restarts.

`GET /api/billing/summary?profile=<name>` uses that profile's backend-held Modal credentials. `profile=all` resolves workspace identities, groups profiles, and queries each workspace once, trying another associated profile if billing access fails. The default is the active profile. Unknown explicit profiles return `400`; individual Modal failures appear in the corresponding entry's `error` field rather than suppressing other workspaces. Each request queries Modal again. The authenticated endpoint bypasses maintenance admission as a read-only operation and does not persist billing data.

## Docker Cloud usage

At the top of **Sandboxes**, **Docker Cloud usage** appears only while a Docker Connection is saved. It shows the connected account's whole-account usage and credits reported by Docker's Sandboxes billing API (`platform.v1.BillingService.GetBillingSummary`), which is experimental and is not part of the public Sandboxes REST API. The card names the saved Docker Connection account; Docker Cloud has no workspace grouping.

`GET /api/docker-usage` reads the saved `docker-usage` snapshot in `provider_snapshots`, scoped to the current Docker account, and never contacts Docker. Only **Refresh usage** (`POST /api/docker-usage/refresh`) calls Docker with the host-held Docker Connection, which refreshes the access token when needed and never exposes it to the browser. A failed refresh keeps the previous successful snapshot and timestamp with the error visible; reconnect to another Docker account never shows the previous account's figures, and a disconnected account omits the card. Missing or non-finite figures show **Unavailable**, never zero.

Recorded usage is `nextBill.usageTotal`, credits applied is `nextBill.creditsApplied`, and available compute balance is each reported `credits[].remaining` balance shown separately and never summed across currencies (compute credits are separate from inference credits). The card shows Docker's billing-cycle dates, last-updated time, stale marker, and **Verify in Docker billing** link. Live verification of the saved Docker Connection token against the billing API is pending; a refused token shows a safe error asking the operator to reconnect Docker and confirm billing access. See [ADR 0223](../adr/0223-docker-cloud-usage-is-a-saved-billing-snapshot.md).

## T3 Connect

The Sandboxes page manages one shared **T3 Connect Account** per Factory Host. Factory Dashboard access still uses its existing Basic Auth. Choose **Sign in**, open the verification page, and confirm the displayed code. The backend retains the login attempt across navigation and restarts; **Cancel sign-in** stops it without replacing an existing account. Re-login replaces credentials only after successful authentication to the same account. Disconnect the old account before switching accounts.

Use the **T3 Connect** toggle on a sandbox row or in its T3Code modal to link or unlink the entire sandbox. This also applies to a sandbox hosting several Builder Workspaces: its workspaces have no separate Connect state. Sign in to the same account in the T3 Code Android app to discover linked sandboxes. Signing in to Factory does not link already-running sandboxes automatically.

New T3 sandboxes launched from Sandboxes request linking by default when the account is signed in; clear the launch option to opt out. Builder, Snapshots, and CLI launch paths do not automatically link. A snapshot-restored sandbox can be linked later through its normal toggle. Before the snapshot's startup script runs, Factory removes copied T3 Connect credentials and identity so it cannot reuse the source sandbox's registration; conversation and provider data remain intact.

### Capacity and failed linking

The [upstream remote-access guide](https://github.com/pingdotgg/t3code/blob/main/docs/user/remote-access.md) documents three host machines for a free account, with higher limits after linking a paid T3 Chat account. Phones and browsers do not consume host slots. The account-wide limit includes hosts outside Factory; filtered Factory sandbox counts are not account usage. Beneath the account controls on **Sandboxes**, **T3 Connect devices** lists every host registered to the signed-in account across all Modal Profiles and external hosts (showing name, environment ID, linked date, and **Factory sandbox** or **External host**), distinguishes registration counts from unknown active tunnel allocations (`occupied_slots: null`), reports the T3 Chat plan or override limit when available, and offers confirmed **Remove from T3 Connect** on any row (revoking Connect access while keeping compute and files intact, and turning a Factory sandbox's toggle off).

At capacity, the sandbox remains running and its normal Pairing URL remains available. Explicitly unlink an unused Factory sandbox or remove any registered host from **T3 Connect devices**, then choose **Retry**. Factory does not evict another host automatically or queue capacity failures. Temporary network failures receive bounded retries and then an explicit Retry action. Neither failure rolls back successful sandbox creation.

### Cleanup and account recovery

Factory automatically deregisters only its own managed links when sandboxes terminate or are confirmed stopped. Network errors are not treated as proof of termination. Failed cleanup remains in `factory.db` and reconciliation resumes after backend restart. Explicit operator-confirmed removal via `DELETE /api/t3-connect/devices/{environment_id}` can revoke any listed host (see [ADR 0167](../adr/0167-t3-connect-account-devices-and-explicit-removal.md)), while automatic cleanup never touches external hosts.

**Disconnect account** disables new linking and revokes all Factory-managed registrations across Modal Profiles and testing sandboxes before removing the saved sign-in. If cleanup fails, **Disconnect pending** retains the credentials needed to finish it and blocks account switching. If authentication expires, **Re-login** to the same account allows cleanup to continue. Re-login to the same account otherwise preserves existing links.

Factory Backend uses the pinned T3 runtime's device-code OAuth and challenge-bound link proof, sending only a scoped environment credential and managed tunnel configuration into a sandbox. Account OAuth credentials stay in the host-local SQLite database, including its backups. No additional environment variables are needed. The existing backend network must reach Clerk and the T3 relay; the sandbox's managed connector must reach Cloudflare. See [credential custody](../architecture/secrets.md) and [ADR 0114](../adr/0114-factory-dashboard-t3-connect.md).

These Basic-Auth management endpoints use the existing dashboard proxy:

| Method | Path | Purpose |
| --- | --- | --- |
| GET | `/api/t3-connect` | Read account, login-attempt, and managed-link status without exposing credentials |
| GET | `/api/t3-connect/devices` | List account-wide T3 Connect hosts, registration counts, and plan limit (`occupied_slots` is `null` / unknown) |
| DELETE | `/api/t3-connect/devices/{environment_id}` | Revoke a selected Factory sandbox or external host from T3 Connect and refresh inventory |
| POST | `/api/t3-connect/login` | Begin or resume device-code sign-in |
| DELETE | `/api/t3-connect/login` | Cancel the pending sign-in |
| POST | `/api/t3-connect/disconnect` | Disconnect all Factory-managed links and then remove the account |
| POST | `/api/sandboxes/{sandbox_id}/t3-connect` | Request linking/unlinking with `enabled` and the sandbox's owning `profile` |

The fresh Sandboxes launch payload accepts `t3_connect` (default `true`), effective when an account is signed in. Launch responses may include a separate `t3_connect` status; provisioning success and Connect success are independent. Snapshot and CLI launch payloads do not add this option.

## Builder Workspace identity and lifecycle

Each Builder launch creates a Builder Workspace with its own coding conversation. Selecting the same Target Repository twice creates separate Git worktrees and conversations that can share a base checkout, T3 Project, and Development Sandbox. A Resource Plane Project is a separate grouping of databases and object storage; it is not a T3 Project or a Builder Workspace.

A Scratch Workspace starts without a database; a VM Sandbox runs a local Postgres through Docker (Local Environment), while a Standard Sandbox cannot run Docker, so the starter boots and `/api/health` reports `degraded`.

Creating or relaunching a Builder Workspace creates a tracked Launch Request. Opening a running Builder Workspace reconnects to its existing conversation with a fresh pairing token, minted only when the operator presses **Open**, never at launch. A relaunch preserves the Builder Workspace identity while replacing its current attachment and re-attaches to its existing conversation; once its sandbox is confirmed terminated, the dashboard prunes the workspace record and associated Launch Request history.

Builder Workspaces in one Development Sandbox share compute resources and sandbox lifetime. Deleting a Builder Workspace through the API cleans up that workspace and never terminates its sandbox; sibling workspaces keep running. A relaunch repeats the workspace's original sandbox choice and never re-picks: it resumes on the same sandbox while it runs, or boots a new sandbox with the same features if it chose "Launch new sandbox" and never got one. The Factory Backend records each launch's Sandbox Features in SQLite (`sandbox_features`); a sandbox without a record, such as one launched by a local CLI without `--remote`, is not offered in the Builder. See [ADR 0121](../adr/0121-explicit-sandbox-selection-replaces-prime-sandbox.md). A Hosted App has its own deployment ownership and lifetime on the VPS; its deployment is independent of Builder Workspace tracking.

A Filesystem Snapshot covers the whole sandbox's root filesystem, including all workspaces sharing it. Resumption starts a new sandbox from the captured files; it does not restore separately stored Builder Workspace tracking records or mounted volume data. See [snapshots](../architecture/snapshots.md) and the [glossary](../reference/glossary.md).

## Issue verification workspace

Every Issue Dependency Graph node opens the internal Issue Workspace at `/automations/issues/<number>?repo=<owner/name>`. It reads one Issue independently of the retained Issues snapshot, records a durable Issue Verification Session against the latest remote `main`, accepts yes/custom answer rounds and operator questions, applies reviewed Close/Update payloads behind freshness guards, and dispatches an explicitly authorized implementation Automation Run with run-scoped Orchestrator and Subagent Models. The operator workflow is documented in the [Issue verification workspace guide](issue-workspace.md); the architectural decisions are [ADR 0170](../adr/0170-issue-verification-sessions-precede-reviewed-actions.md) and the accepted execution-location and committed-artifact-bundle contract in [ADR 0224](../adr/0224-automation-execution-location-and-committed-artifact-bundles.md). Implementation runs publish only committed changes: the prompt instructs the agent to commit, untracked files and explicit credential paths are excluded or refused, and host publication consumes only the validated committed-only bundle and metadata under `.data/automations/runs/<id>/artifacts/`.

## API routes

Sign-in administration and the sandbox launch transport (`/api/sign-in-accounts` and `/api/sign-ins`) use the existing operator Basic authentication; no separate sandbox status credentials are minted. See [Provider Sign-ins](ai-tooling.md#provider-sign-ins) for the card model, leases, and removal.

When the dashboards are served from Vercel, the BFF calls the Factory Host's authenticated `https://api.<APPS_BASE_DOMAIN>` origin (`FACTORY_HOST_API_ORIGIN`) instead of the private Docker origin. `/deployment-api/*` on that origin reaches the independent Deployment Backend. Browser bulk transfers mint a short-lived path/method grant from `POST /api/host-grants` and call the host directly; the Basic-auth password stays in the BFF ([ADR 0200](../adr/0200-dashboards-use-an-authenticated-host-api-and-saved-provider-snapshots.md)). The Core Factory Stack job releases the Vercel Factory Dashboard (`dashboard` kind), and the Core Deployment Stack action releases the Vercel Deployment Dashboard (`deployer` kind).

The API retains its existing `/api/apps` routes and `app_id` fields for Builder Workspaces. The implementation model is still named `FactoryAppRecord`; its `project_id` identifies the T3 Project. The Resources API's `projectId` identifies a Resource Plane Project. These literal identifiers are useful when reading payloads or code.

| Method | Route | Authentication | Purpose |
| :--- | :--- | :--- | :--- |
| `POST` | `/api/host-grants` | Basic (BFF) | Mint one short-lived method- and path-scoped grant for a direct-transfer route on the authenticated host API origin; control routes are refused |
| `GET` | `/` | Basic | Minimal authenticated HTML API status page on the Factory Backend origin (`factory-backend:8000`; Next.js UI lives in `dashboard/`) |
| `GET` | `/api/scratchpad/notes` | Basic | List the Raw Notes (`raw/`) straight from the Factory Config Store in `factory.db`; no cache and no GitHub request |
| `GET` | `/api/scratchpad/notes/{filename}` | Basic | Read a Raw Note (`?section=raw`) from the Factory Config Store |
| `POST` | `/api/scratchpad/notes` | Basic | Commit a verbatim Raw Note (`raw/<slug>.md`) to the Factory Config Store |
| `DELETE` | `/api/scratchpad/notes/{filename}` | Basic | Delete a Raw Note (`?section=raw`) from the Factory Config Store |
| `GET` | `/api/settings` | Basic | Return Factory Settings: the Writing Model, its provider-gated options with readiness, the Default Repository, the Work on Issues Template, and the Issue Improvement Prompt, each with its built-in default |
| `PUT` | `/api/settings` | Basic | Save the Writing Model, a clearable Default Repository (chosen from the Repository Catalog), and optionally a non-empty Work on Issues Template and a non-empty Issue Improvement Prompt of at most 8,000 characters (each omitted keeps the saved one); last write wins |
| `POST` | `/api/settings/apply` | Basic | Patch every running sandbox's T3 settings with the saved Writing Model, best-effort, with per-sandbox results |
| `POST` | `/api/agent-config/apply` | Basic | Apply compiled Orchestration Spec files and the selected Writing Model to each running Development Sandbox, with per-sandbox effect lists |
| `GET` | `/api/agent-config` | Basic | Return the effective Orchestration Spec as YAML plus its parsed document, Built-in Default YAML/document, per-section YAML, and following/customized/default-changed state; `yaml` and `sections` remain available for existing callers |
| `GET` | `/api/agent-config/schema` | Basic | Return section fields, types and descriptions from the Orchestration Spec registry |
| `POST` | `/api/agent-config/validate` | Basic | Validate submitted YAML and return section/path errors without saving it |
| `PUT` | `/api/agent-config` | Basic | Atomically replace a full YAML document or save named sections; return the same additive editor fields as `GET` |
| `POST` | `/api/agent-config/sections/{name}/reset` | Basic | Remove a customized section so it follows the Built-in Default; return the same additive editor fields as `GET` |
| `POST` | `/api/agent-config/sections/{name}/keep` | Basic | Keep a customized section and acknowledge the current Built-in Default hash so `default_changed` clears; return the same additive editor fields as `GET` |
| `GET` | `/api/settings-transfer/export` | Basic | Download the Settings Export: a versioned JSON file (`schema_version`) of the non-secret Host Configuration values, the Factory Settings record, and the Quota Refresher policy; never a credential |
| `POST` | `/api/settings-transfer/preview` | Basic | Body `{document}`. Return each section of an export as `new`, `changed`, or `unchanged` against this host, with the fields it would change, the fields it would skip (each with a reason), and warnings; a newer `schema_version` is refused with 422 |
| `POST` | `/api/settings-transfer/apply` | Basic | Body `{document, sections}`. Replace each selected section atomically and return its outcome (`applied`, `unchanged`, or `failed`); the Quota Refresher section adds one "Imported settings" change-log entry |
| `POST` | `/api/credentials-transfer/export` | Basic + re-entered dashboard password | Body `{login_password, passphrase}`. Download a passphrase-encrypted age Credentials Transfer; no plaintext option, no-store, wrong-password throttling |
| `POST` | `/api/credentials-transfer/import` | Basic + re-entered dashboard password | Body `{login_password, passphrase, file}` (armored age text). Verify and import each Connection or host-held Sign-in independently; return outcomes and the Antigravity move warning, never credentials |
| `GET` | `/api/scratchpad/issues` | Basic | List cached active Issue Drafts without contacting GitHub |
| `POST` | `/api/scratchpad/issues` | Basic | Create a shared draft for a Repository Catalog destination |
| `GET` | `/api/scratchpad/issues/open` | Basic | Given `repo=<owner/name>` and an optional `cursor`, list five open issues (no pull requests) of a Repository Catalog repository, most recently updated first, live from GitHub; `next_cursor` continues the list and nothing is stored |
| `GET` | `/api/scratchpad/issues/open/cached` | Basic | Read the last saved page for the exact repository and cursor; a cache miss makes no GitHub request (ADR 0199) |
| `POST` | `/api/scratchpad/issues/open/refresh` | Basic | Explicit Refresh for one page; a failure keeps the previous page and reports the error |
| `GET` | `/api/scratchpad/issues/{draft_id}` | Basic | Read a saved draft or publication receipt without contacting GitHub |
| `POST` | `/api/scratchpad/issues/{draft_id}/save` | Basic | Auto-save editable fields with an expected version; reject stale edits |
| `POST` | `/api/scratchpad/issues/{draft_id}/improve` | Basic | Refine the saved revision using the selected repository's template and the Writing Model (no fallback) |
| `POST` | `/api/scratchpad/issues/{draft_id}/publish` | Basic | Reserve the reviewed revision and create a GitHub issue; repeated submissions reuse the receipt or pending attempt |
| `POST` | `/api/scratchpad/issues/{draft_id}/reconcile` | Basic | Check issue bodies for the hidden draft identifier and recover an uncertain creation result |
| `POST` | `/api/scratchpad/issues/{draft_id}/discard` | Basic | Remove an unpublished draft from the active list; reject reserved or uncertain publications |
| `GET` | `/api/drive-backup/status` | Basic | Google Drive connection state, account, folder link, last success/failure, next attempt, retention, and whether a backup is running; never returns a token, secret, or passphrase |
| `PUT` | `/api/drive-backup/client` | Basic | Save the Google Cloud OAuth client ID and (optional replacement) client secret used for the one shared Drive connection |
| `POST` | `/api/drive-backup/connect` | Basic | Return the Google consent URL for the stored OAuth app; the request asks only for `drive.file` with offline access |
| `GET` | `/api/drive-backup/callback` | OAuth state | Google's browser redirect; exchange the one-time code and PKCE verifier, store the encrypted refresh token, and create or find **Software Factory Backups** |
| `POST` | `/api/drive-backup/disconnect` | Basic | Stop future backups and clear the stored Drive connection while keeping existing archives in Drive |
| `POST` | `/api/drive-backup/backup` | Basic | Start one manual backup of the complete `records-1` usage store; a failure preserves older archives |
| `GET` | `/api/drive-backup/archives` | Basic | List the usage backup archives in the dedicated Drive folder, newest first |
| `POST` | `/api/drive-backup/recovery-passphrase` | Basic | Reveal the recovery passphrase so the operator can save it outside the Factory Host |
| `GET` | `/api/drive-backup/archives/{file_id}/download` | Basic | Download one validated archive from the dedicated Drive folder so it can be uploaded to a replacement host |
| `POST` | `/api/drive-backup/restore/preview` | Basic | Download one Drive archive, validate it into an isolated staging directory, and return a summary plus a one-time restore token |
| `POST` | `/api/drive-backup/restore/upload` | Basic | Upload an archive (raw `application/octet-stream` with `X-Backup-Passphrase` and `X-Backup-Filename`), validate it, and return a summary plus a one-time restore token |
| `POST` | `/api/drive-backup/restore/confirm` | Basic | Replace the live usage store with the staged archive; usage uploads have been paused since the preview opened |
| `POST` | `/api/drive-backup/restore/cancel` | Basic | Discard the staged archive, release the write hold, and leave current usage untouched |
| `GET` | `/health` | None | Factory Backend liveness |
| `GET` | `/api/version` | Basic | Deployed factory provenance |
| `GET` | `/api/profiles` | Basic | Modal Profiles |
| `GET` | `/api/projects` | Basic | Read-only Factory Project inventory from the host Project Store: each connected `repo` and its recorded `features` (`id`, `version`, `verified_commit`) |
| `POST` | `/api/projects/connect` | Basic | Register an existing organization repository as a Factory Project in the host Project Store after verifying its default branch on GitHub |
| `GET` | `/api/projects/{repo}` | Basic | One connected Factory Project by bare repository name |
| `GET` | `/api/projects/{repo}/detail` | Basic | Interactive project detail: recorded features, feature catalog, project-scoped Decisions, the latest Implementation Comparison, Step-6 integration apps, Factory Host provisioning readiness, and environment variable names with masked values |
| `GET` | `/api/projects/{repo}/status` | Basic | Read-only host-visible status: instruction contract, recorded features, GitHub default branch, and Hosted App health; each section names its source or says `unknown` |
| `POST` | `/api/projects/{repo}/detect` | Basic | Read-only default-branch scan returning evidenced client libraries, importing file paths, unrecognized libraries, and feature catalog |
| `POST` | `/api/projects/{repo}/decisions/preview` | Basic | Compute transitive feature dependencies, planned Resource Plane names/keys, exact confirmation text, and its SHA-256 digest without writing |
| `POST` | `/api/projects/{repo}/decisions` | Basic | Persist a pending `project-feature-adoption` Decision record in the Factory State Store (`factory.db`, table `decisions`) |
| `POST` | `/api/projects/{repo}/provision` | Basic | Require an approved `project-feature-adoption` Decision matching `expected_sha256`, provision PostgreSQL/S3/auth resources, and write `staging.env` on the Factory Host (never returns secret values) |
| `POST` | `/api/projects/{repo}/provision-direct` | Basic | The scriptable CLI path: provision named features without a Pending Decision; the Factory Backend uses the Resource Plane admin token |
| `POST` | `/api/projects/{repo}/comparison/{proposal_id}/decision` | Basic | Record the operator's Decline or Defer decision on an Implementation Comparison proposal |
| `POST` | `/api/projects/{repo}/comparison/{proposal_id}/file` | Basic | Compose the public text, run the leak guard, require the reviewed sha256 or an approved decision, file at most once, and record `filed` |
| `GET` | `/api/projects/workflow` | Basic | The declared seven-step Project Adoption Workflow and its Mermaid diagram |
| `GET` | `/api/projects/skill` | Basic | The packaged `adopt-project` skill Markdown, its sha256, and its public source URL |
| `GET` | `/api/project-records/{path}` | Basic or scoped | Read an allowlisted Project Store record under `projects/`; a sandbox credential sees only its own repository |
| `PUT` | `/api/project-records/{path}` | Basic or scoped | Write a Project Store record with compare-and-swap `expected_sha`; a sandbox credential sees only its own repository |
| `DELETE` | `/api/project-records/{path}` | Basic or scoped | Delete a Project Store record with its expected sha; a sandbox credential sees only its own repository |
| `GET` | `/api/project-records` | Basic or scoped | List a Project Store directory; a sandbox credential sees only its own repository |
| `GET` | `/api/project-records/tree` | Basic or scoped | List the Project Store record tree; a sandbox credential sees only its own repository |
| `GET` | `/api/project-records/bundle` | Scoped only | The sandbox's own repository bundle, decrypted on the Factory Host (ADR 0208); a `repository` naming another repository gets 403; `staging.env` is never included |
| `POST` | `/api/project-records/import` | Basic | One-time, idempotent import of the old `projects/`, `env/`, and `decisions/` files, and of the Raw Notes (`raw/`) and the pinned host key (`factory-host/known_hosts`), from the GitHub config repository; conflicts are reported, never overwritten |
| `GET` | `/api/config-records` | Basic only | List a Factory Config Store directory (`raw/` or `factory-host/`) on the Factory Host; sandbox credentials are refused (ADR 0211) |
| `GET` | `/api/config-records/{path}` | Basic only | Read a Factory Config Store record, such as `factory-host/known_hosts` |
| `PUT` | `/api/config-records/{path}` | Basic only | Write a Factory Config Store record with compare-and-swap `expected_sha` |
| `DELETE` | `/api/config-records/{path}` | Basic only | Delete a Factory Config Store record with its expected sha |
| `POST` | `/api/sandbox-credentials` | Basic | Issue one revocable `<id>.<secret>` credential. `project-records` needs a repository; `agent-feedback` alone may omit it (a feedback-only credential with a `null` repository) |
| `GET` | `/api/sandbox-credentials` | Basic | List issued sandbox credentials without their digests or secrets |
| `DELETE` | `/api/sandbox-credentials/{credential_id}` | Basic | Revoke one sandbox credential immediately |
| `POST` | `/api/agent-feedback/submissions` | Basic or scoped | Validate and secret-screen a batch of 0 to 20 reports; a sandbox credential needs the `agent-feedback` action. Creates one GitHub issue per report on the factory repository named by `distribution.repository` and returns each issue URL in request order. A GitHub failure can leave earlier reports in the batch created and reports their URLs |
| `GET` | `/api/github-app` | Basic | Read the GitHub Organization Connection state, saved App IDs, masked private key state, pending flow, and launches whose revocation is still pending; never returns a key or token |
| `PUT` | `/api/github-app` | Basic | Import/replace existing GitHub App credentials only after verifying the App ID, installation ID, and private key with GitHub; then purge legacy runtime PAT keys |
| `DELETE` | `/api/github-app` | Basic | Remove the GitHub Organization Connection (App keys, metadata, and pending flows) and stop issuing sandbox repository access |
| `POST` | `/api/github-app/verify` | Basic | Verify the saved GitHub Organization Connection and its installation permissions again without changing the App key |
| `POST` | `/api/github-app/launch-credentials` | Basic | Issue a launch-scoped repository capability for a CLI launch |
| `GET` | `/api/github-app/launches` | Basic | List launch capabilities without their secrets or installation tokens |
| `POST` | `/api/github-app/launches/{sandbox_id}/revoke` | Basic | Disable a launch capability and revoke every token it minted |
| `POST` | `/api/github-app/connection/manifest` | Basic | Start the GitHub App Manifest flow for one Factory GitHub Organization Connection and return the one-time manifest and GitHub URL |
| `GET` | `/api/github-app/connection/callback` | One-time flow state | GitHub redirect target for both the App Manifest code exchange and the installation callback; validates and consumes one-time state, verifies the App/organization/permissions, saves write-only credentials, and redirects to Connections (exempt from Dashboard Basic auth because the one-time state is the credential) |
| `POST` | `/api/github-app/connection/verify` | Basic | Recheck the saved GitHub Organization Connection installation, permissions, and Repository Catalog without changing the App key |
| `DELETE` | `/api/github-app/connection` | Basic | Remove the GitHub Organization Connection and stop issuing sandbox repository access |
| `POST` | `/api/device-access/device-token` | Bound device client token | Exchange an installed Trusted Device's bound client token for a short-lived GitHub App installation token cached only in device memory; the App key stays on the Factory Host |
| `POST` | `/api/projects/{repo}/launch-integration` | Basic | Require an approved `project-feature-adoption` Decision and launch the Step-6 `$adopt-project` sandbox via the Launch Coordinator |
| `GET` | `/api/vercel/connection` | Basic | Return the Vercel Hosting connection: account, selected team, teams, and a pending sign-in attempt; never a token |
| `POST` | `/api/vercel/refresh` | Basic | Re-read the connected Vercel account and teams with the stored session |
| `POST` | `/api/vercel/sign-in` | Basic | Start Vercel's official CLI device authorization and return the user code and verification URL |
| `GET` | `/api/vercel/sign-in` | Basic | Poll the pending Vercel sign-in at the advertised interval and store the connection when approved |
| `DELETE` | `/api/vercel/sign-in` | Basic | Cancel the pending Vercel sign-in without touching an existing connection |
| `POST` | `/api/vercel/disconnect` | Basic | Revoke the stored token when possible and remove the Vercel connection; project links remain |
| `POST` | `/api/vercel/team` | Basic | Select the personal account or one of the connected account's teams as the active Vercel scope |
| `GET` | `/api/vercel/projects` | Basic | List the Vercel projects visible in the active scope with their linked GitHub repository |
| `GET` | `/api/vercel/usage` | Basic | Read the saved Vercel FOCUS billing summary for the selected account/team; never contacts Vercel |
| `POST` | `/api/vercel/usage/refresh` | Basic | Explicit Refresh of the Vercel usage summary; a failure keeps the previous successful data and timestamp |
| `GET` | `/api/vercel/dashboards` | Basic | Read the saved Vercel releases for the Factory Dashboard and Deployment Dashboard; never contacts Vercel |
| `POST` | `/api/vercel/dashboards/deploy` | Basic | Submit the Factory Dashboard (`dashboard`) or Deployment Dashboard (`deployer`) Vercel project or projects at one full pinned commit through the CLI source upload; persists each project's submission attempt, deployment checkpoint, and `input_fingerprints` marker, reuses a recorded deployment, and requires explicit `recover: true` for an uncertain attempt; no Git link is required |
| `POST` | `/api/vercel/dashboards/refresh` | Basic | Explicitly check the requested deployment states and the public production domains' commits; optional JSON `kinds` scopes the check and leaves other saved records untouched; only ready deployments serving the recorded commit mark the release complete |
| `GET` | `/api/projects/{repo}/vercel` | Basic | Read the Project Store Vercel link and the latest deployment facts; never contacts Vercel |
| `PUT` | `/api/projects/{repo}/vercel` | Basic | Link the project to a Vercel project connected to the same GitHub repository |
| `DELETE` | `/api/projects/{repo}/vercel` | Basic | Remove the Vercel link and its latest deployment facts; the Vercel project is untouched |
| `POST` | `/api/projects/{repo}/vercel/prepare` | Basic | Commit `git.deploymentEnabled: false` to `vercel.json` and remove the unused Factory Host image workflow |
| `GET` | `/api/projects/{repo}/vercel/commits` | Basic | List recent commits on the Vercel project's production branch |
| `POST` | `/api/projects/{repo}/vercel/deploy` | Basic | Create one production Vercel deployment pinned to the selected commit, refusing while automatic deployments are on |
| `POST` | `/api/projects/{repo}/vercel/refresh` | Basic | Refresh the latest Vercel deployment state |
| `POST` | `/api/projects/{repo}/vercel/cancel` | Basic | Cancel the latest queued or building Vercel deployment |
| `GET` | `/api/decisions` | Basic | List durable Decision records (`pending` first, filterable by `state`, `repo`, and `kind`) from the `decisions` table in `factory.db` |
| `POST` | `/api/decisions` | Basic | Create a pending Decision record (`project-feature-adoption`, `absorption-proposal` with leak check, or other decision kinds) |
| `GET` | `/api/decisions/{decision_id}` | Basic | Read one Decision record by ID including `sha256_valid` integrity check status |
| `POST` | `/api/decisions/{decision_id}/answer` | Basic | Record an append-only `approved` or `declined` decision answer when `state == pending`, `expected_sha256` matches, and leak checks pass |
| `GET` | `/api/providers` | Basic | The Provider Registry manifest in dashboard order: each Provider's `id` and `title`, its `pool` block (`labels`, `sandbox_labels`, `refresher_label`, `prefix_setting_key`) or `null`, and whether it has a `quota`, `automation`, and `device_signin` |
| `GET` | `/api/launch-options` | Basic | The Launch Options manifest in command-line order: each option's `name`, `flag`, `aliases`, `kind`, `default`, `help`, `value_type`, whether it is a matched Sandbox Feature (`feature`, `feature_rank`), and its `requires`, `implies` and `conflicts` |
| `GET` | `/api/models` | Basic | Available builder provider/model choices |
| `GET` | `/api/github/repos` | Basic | Return persisted Repository Catalog from SQLite `factory.db` |
| `POST` | `/api/github/repos/refresh` | Basic | Manually refresh Repository Catalog from GitHub |
| `GET` | `/api/testing/components` | Basic | Declared testing components and suites with prerequisite readiness |
| `GET` | `/api/testing/runs` | Basic | List durable Test Runs, active first and newest first |
| `POST` | `/api/testing/runs` | Basic | Queue a Test Run after prerequisite checks; idempotent by `client_request_id` |
| `GET` | `/api/testing/runs/{run_id}` | Basic | Read a Test Run, including stages, report, and registered artifacts |
| `POST` | `/api/testing/runs/{run_id}/cancel` | Basic | Cancel a queued run immediately or request cancellation of a running run |
| `DELETE` | `/api/testing/runs/{run_id}` | Basic | Delete a terminal Test Run and its own report directory |
| `GET` | `/api/testing/runs/{run_id}/artifacts/{name}` | Basic | Stream one registered Test Run artifact |
| `POST` | `/api/testing/worker/claim` | Basic | Atomically claim the oldest queued Test Run and report worker presence |
| `POST` | `/api/testing/runs/{run_id}/heartbeat` | Basic | Update Test Run stage progress, renew the lease, and report cancellation state |
| `POST` | `/api/testing/runs/{run_id}/finish` | Basic | Record a Test Run outcome, report, artifacts, and error |
| `GET` | `/api/automation-issue-snapshot` | Basic | Read the retained per-repository Issues snapshot (List summaries, dependency nodes, cycles, refresh timestamp) from Factory state without contacting GitHub |
| `POST` | `/api/automation-issue-snapshot/refresh` | Basic | Fetch every open Issue and its direct blockers, then atomically replace the one complete Issues snapshot; an incomplete fetch keeps the previous snapshot |
| `GET` | `/api/automation-issue-graph` | Basic | Transitional alias that reads the same retained Issues snapshot and returns its graph fields |
| `POST` | `/api/automation-issue-graph/refresh` | Basic | Transitional alias that refreshes the same Issues snapshot |
| `GET` | `/api/issue-workspace/issue` | Basic | Read one open or closed Issue by catalog `repo` and `number`, independent of `ready-for-agent` and the retained graph; returns labels, full Markdown body, blocked-by/blocking context, fingerprint, and fetch time, with a useful `404` or `403` detail |
| `POST` | `/api/issue-workspace/sessions` | Basic | Body `{repo, number, model}`. Return the blocking Issue Verification Session, or create a new session when the latest is ready, failed, paused, or cancelled: validate the catalog repository and the selected Provider/model/Sign-in, record the Issue version, and queue latest-main analysis; analysis never edits GitHub or opens a PR |
| `GET` | `/api/issue-workspace/sessions` | Basic | Return the latest verification session for `repo` and `number`, or `null`, from Factory state without contacting GitHub or T3 |
| `POST` | `/api/issue-workspace/sessions/{session_id}/answers` | Basic | Body `{round, answers:[{question_id, mode:"yes"\|"custom", custom_answer?}]}`. Atomically mark one complete awaiting round submitted and queue exactly one same-thread continuation; reject unknown, stale, incomplete, duplicate, or repeated rounds |
| `POST` | `/api/issue-workspace/sessions/{session_id}/questions` | Basic | Body `{text}`. Queue an operator-originated question or challenge against ready findings; the agent replies and may open the next question round |
| `POST` | `/api/issue-workspace/sessions/{session_id}/actions` | Basic | Body `{action:"close"\|"update", expected_version, comment?, title?, body?}`. Apply exactly one explicitly reviewed Close or Update after re-reading the Issue and remote main; a changed fingerprint or main commit returns `409`, marks the session stale, and applies nothing. Reject no-op updates and arbitrary fields; persist an idempotent receipt so retries reconcile instead of duplicating comments, closes, or edits |
| `POST` | `/api/issue-workspace/sessions/{session_id}/implement` | Basic | Body `{orchestrator, subagent, brief?}`. Explicitly authorize one implementation Automation Run after ready findings: validate both model/Sign-in selections, re-read the open Issue, require the reviewed fingerprint and remote main commit, verify blockers and repository runtime readiness, honour the atomic Issue claim and open-PR guard, persist the reviewed brief and verification context, and link the run to the session without requiring `ready-for-agent` |
| `GET` | `/api/issue-workspace/sessions/{session_id}` | Basic | Read one durable session: state, recorded Issue version, main commit and verification time, model, findings/evidence, every question round and answer, operator questions, reviewed action payloads and stale reason, durable action receipts, linked implementation run, runtime identity, errors, and timestamps; never secrets |
| `GET` | `/api/issue-workspace/sessions/{session_id}/progress` | Basic | Read the session plus its linked implementation run: status, timestamps, error, summary, PR link, pending inputs, logs, orchestration projection, and publication receipt from Factory state without contacting GitHub or T3; a status read failure is reported separately from a confirmed run failure |
| `GET` | `/api/automation-repository-settings` | Basic | Read the shared repository execution settings for `repo` without fetching GitHub Issues |
| `PUT` | `/api/automation-repository-settings` | Basic | Save the shared repository settings without creating a runnable task, schedule, or run |
| `POST` | `/api/automation-repository-settings/check` | Basic | Queue a host runtime check for the repository settings revision and return the queued readiness |
| `GET` | `/api/automations` | Basic | List Automation Tasks and recent runs |
| `POST` | `/api/automations` | Basic or repository-scoped Automation credential | Register a task for an allowed catalog repository; a sandbox credential can register only within its repository scope |
| `GET` | `/api/automations/{task_id}` | Basic | Read an Automation Task and its readiness report |
| `PUT` | `/api/automations/{task_id}` | Basic | Save a new task revision using the expected current revision |
| `POST` | `/api/automations/{task_id}/check` | Basic or repository-scoped Automation credential | Queue runtime image build and required-tool checks for the task revision |
| `POST` | `/api/automations/{task_id}/enable` | Basic | Enable or pause the daily schedule; enabling requires a ready task and Provider Sign-ins |
| `POST` | `/api/automations/{task_id}/run` | Basic | Queue a manual Automation Run |
| `GET` | `/api/automation-runs/{run_id}` | Basic | Read one run, including attempts, logs, and publication state |
| `GET` | `/api/automation-runs/{run_id}/canvas` | Basic | Read the run, its task, and the normalized T3 orchestrator and subagent snapshot for the run canvas |
| `POST` | `/api/automation-runs/{run_id}/cancel` | Basic | Cancel an active Automation Run |
| `POST` | `/api/automation-runs/{run_id}/resume` | Basic | Create an explicit continuation for a resumable run state; for an issue-page run whose PR is already published, post only the missing completion comment without rerunning implementation |
| `POST` | `/api/automation-runs/{run_id}/answer` | Basic | Answer the specified pending input request and queue continuation of the same Automation Run with its preserved execution budget |
| `GET` | `/api/automations/credentials` | Basic | List registration credential IDs and repository scopes without secrets |
| `POST` | `/api/automations/credentials` | Basic | Issue a one-time repository-scoped credential for task registration and checks |
| `DELETE` | `/api/automations/credentials/{credential_id}` | Basic | Revoke a repository-scoped task credential |
| `GET` | `/api/sign-in-accounts` | Basic | List the Provider Account cards with their Sign-ins, leases, and eligibility, optionally filtered by `provider`, with the Provider list (`id`, `title`, `sharing`); no credential is returned |
| `POST` | `/api/sign-in-accounts` | Basic | Create a card and its first unsigned Sign-in from `{provider, name}`; returns 201 with the card |
| `PATCH` | `/api/sign-in-accounts/{account_id}` | Basic | Rename a Provider Account card from `{name}` |
| `POST` | `/api/sign-in-accounts/{account_id}/primary` | Basic | Move the card to the front of automatic Sign-in selection |
| `DELETE` | `/api/sign-in-accounts/{account_id}` | Basic | Remove a card: it is deleted at once when it holds no lease, and otherwise marked removal pending |
| `POST` | `/api/sign-in-accounts/{account_id}/sign-ins` | Basic | Add an exclusive Sign-in, named by the next sequence number, to a card that has an identity; 409 for a shared Provider |
| `PATCH` | `/api/sign-in-accounts/sign-ins/{sign_in_id}` | Basic | Rename a Sign-in from `{name}` |
| `DELETE` | `/api/sign-in-accounts/sign-ins/{sign_in_id}` | Basic | Remove a Sign-in; it is marked removal pending while a lease is active or held, and removing the last Sign-in of an exclusive card removes the card |
| `POST` | `/api/sign-in-accounts/sign-ins/{sign_in_id}/login` | Basic | Start or resume the Sign-in's login; returns 202 with the attempt |
| `GET` | `/api/sign-in-accounts/sign-ins/{sign_in_id}/login` | Basic | Poll the Sign-in's login attempt |
| `POST` | `/api/sign-in-accounts/sign-ins/{sign_in_id}/login/code` | Basic | Submit `{code}`: a Claude `code#state`, or an Antigravity authorization code or callback URL |
| `DELETE` | `/api/sign-in-accounts/sign-ins/{sign_in_id}/login` | Basic | Cancel the login attempt and keep the previous credentials |
| `PUT` | `/api/sign-in-accounts/sign-ins/{sign_in_id}/credentials` | Basic | Verify and save an OpenCode Go API key from `{key}`; the response shows only the masked hint |
| `POST` | `/api/sign-in-accounts/sign-ins/{sign_in_id}/check` | Basic | Verify the saved credential again, for Providers that have a check |
| `POST` | `/api/sign-in-accounts/sign-ins/{sign_in_id}/recover` | Basic | Clear the held leases of an unknown Sign-in, after the operator confirms that the sandbox or run is gone |
| `POST` | `/api/sign-in-accounts/import-modal-volumes` | Basic | Import the saved logins of each configured Modal Profile environment once, deduplicated by identity; reports what was imported and never returns credential content |
| `GET` | `/api/sign-ins/eligibility` | Basic | Every Sign-in of one Provider (`provider` query) with `eligible`, `reason` for the Sign-ins that are not eligible, and `state`, for the launch and automation forms |
| `POST` | `/api/sign-ins/sandbox/launch` | Basic | Claim the exclusive Codex and Claude Sign-ins for a CLI launch from `sandbox_name`, `app_name`, optional `modal_profile`, and optional `sign_ins`. It returns one entry per leased account, with the Sign-in, the account, whether it is the primary, its `reason` when none is leased, the `lease_token`, and the working Volume to mount; blobs are staged on the Factory Backend and never returned |
| `POST` | `/api/sign-ins/sandbox/{token}/bind` | Basic | Record the created sandbox's name and ID on the lease `token`; returns `bound: false` for an unknown token |
| `POST` | `/api/sign-ins/sandbox/{token}/release` | Basic | Settle the lease `token` of a CLI launch. An unbound lease whose sandbox never existed is given back at once; for a bound lease, a running sandbox keeps the lease, a confirmed stop saves the working copy back and releases it, and an unconfirmed stop holds it |
| `GET` | `/api/sign-ins/sandbox/status` | Basic | The working copies, each with its provider, environment, slot, sandbox name, and `bound` and `held` flags; names and states only |
| `POST` | `/api/internal/maintenance/close` | Basic | Close Factory Backend write admission gate for a deployment owner and return active in-process tickets |
| `GET` | `/api/internal/maintenance/status` | Basic | Return durable SQLite maintenance gate owner and in-process active ticket counts |
| `POST` | `/api/internal/maintenance/open` | Basic | Release Factory Backend maintenance gate held by the given owner |
| `GET` | `/api/apps` | Basic | List Builder Workspaces enriched with sandbox state and snapshots |
| `POST` | `/api/apps` | Basic | Create a Builder Workspace and spawn a durable Launch Request; optional `sandbox_id` selects the hosting sandbox (absent launches a new one) and a sandbox that is unknown, stopped, or lacks the selected features is rejected with 409 |
| `GET` | `/api/apps/{app_id}` | Basic | Get one Builder Workspace enriched with live sandbox state |
| `POST` | `/api/apps/{app_id}/open` | Basic | Reconnect to a running Builder Workspace with a fresh pairing token and T3 chat handoff URL (the only place a token is minted) |
| `POST` | `/api/apps/{app_id}/relaunch` | Basic | Spawn a Launch Request (`?resume=true` resumes from failed step when sandbox is alive) |
| `DELETE` | `/api/apps/{app_id}` | Basic | Remove a Builder Workspace: stop its processes and settle its T3 thread. The repository, worktree, scratch directory and T3 Projects are never deleted, and its sandbox keeps running |
| `GET` | `/api/launches/{request_id}` | Basic | Poll Launch Request progress and logs |
| `GET` | `/api/sandbox-commits` | Basic | Read the saved per-section Factory commit status for Sandboxes and Snapshots (`sandboxes` and `snapshots`); never contacts GitHub |
| `POST` | `/api/sandbox-commits/refresh` | Basic | Body `{section, revisions}`. Fetch one Latest Main Commit and compare each distinct Factory creation hash once for that section; a failed refresh keeps the previous counts and reports the error |
| `GET` | `/api/sandboxes` | Basic | Active sandbox discovery, each with its recorded Sandbox Features, Factory creation commit, and workspace count, plus sandboxes the Builder is still booting (`booting: true`); stopped sandboxes are not listed, and their termination evidence stays in `factory.db` for three days ([ADR 0217](../adr/0217-recoverable-modal-launches-and-sandbox-termination-evidence.md)) |
| `POST` | `/api/sandboxes` | Basic | Launch with dashboard payload (`mode`, repo/name, options, and the optional `sign_ins` map of `automatic`, a Sign-in ID, or a list of Provider Account IDs per Provider) |
| `GET` | `/api/sandboxes/costs` | Basic | Query per-sandbox accrued Modal spend with TTL caching |
| `GET` | `/api/billing/summary` | Basic | Modal-reported Workspace usage and applied credits for a Modal Profile or distinct workspaces with `profile=all` |
| `POST` | `/api/sandboxes/stream` | Basic | Launch with SSE progress events (`started`, `log`, `done`, `error`, `cancelled`, or `cleanup_pending`), accepting the same `sign_ins` map as `POST /api/sandboxes`. A refused selected account arrives as an `error` event whose `detail` is the HTTP 409 body, because the stream has already started; Modal, OpenShell and Docker Cloud launches are tracked by `launch_id` and resubmitting the same ID reopens that attempt |
| `GET` | `/api/sandbox-launches/active` | Basic | List tracked OpenShell launches that have not reached a terminal state |
| `GET` | `/api/sandbox-launches/{launch_id}` | Basic | Read a tracked OpenShell launch record and its redacted transcript |
| `GET` | `/api/sandbox-launches/{launch_id}/stream` | Basic | Replay a tracked launch transcript and follow it to its terminal state |
| `POST` | `/api/sandbox-launches/{launch_id}/cancel` | Basic | Cancel an active OpenShell launch and clean up its sandbox, forward, and PID file |
| `GET` | `/api/docker-launches/active` | Basic | List tracked Docker Cloud launches that have not reached a terminal state |
| `GET` | `/api/docker-launches/{launch_id}` | Basic | Read a tracked Docker Cloud launch record and its redacted transcript |
| `GET` | `/api/docker-launches/{launch_id}/stream` | Basic | Replay a Docker Cloud launch transcript and follow it to its terminal state |
| `POST` | `/api/docker-launches/{launch_id}/cancel` | Basic | Cancel an active Docker Cloud launch and delete its sandbox after saving Provider credentials |
| `GET` | `/api/modal-launches/active` | Basic | List tracked Modal launches that have not reached a terminal state |
| `GET` | `/api/modal-launches/{launch_id}` | Basic | Read a tracked Modal launch record, its redacted transcript and its result or error |
| `GET` | `/api/modal-launches/{launch_id}/stream` | Basic | Replay a tracked Modal launch transcript and follow it to its terminal state |
| `POST` | `/api/sandboxes/{sandbox_id}/terminate` | Basic | Terminate an instance and record its confirmed operator termination evidence |
| `POST` | `/api/sandboxes/{sandbox_id}/snapshot` | Basic | Capture snapshot when source sandbox has a recorded launch configuration (409 otherwise), with name, TTL, timeout, and optional termination |
| `GET` | `/api/sandboxes/{sandbox_id}/t3-links` | Basic | List recorded T3 Code Server **Pairing URLs** and active/used/expired statuses |
| `GET` | `/api/sandboxes/{sandbox_id}/context` | Basic | Read the Workstation Context a running Modal sandbox holds: the stored context files, each managed agent instruction copy compared with them, and the `check-sf --context --json` report. Read-only; `available: false` for a stopped sandbox |
| `POST` | `/api/sandboxes/{sandbox_id}/t3-links` | Basic | Generate and persist a new 24h one-time T3 Code Server **Pairing URL** |
| `GET` | `/api/host/t3-links` | Basic | List the Factory Host T3 Code Server's **Pairing URLs** and statuses |
| `POST` | `/api/host/t3-links` | Basic | Generate a new single-use 24h **Pairing URL** for the Factory Host T3 Code Server |
| `GET` | `/api/t3-connect` | Basic | Read shared T3 Connect account, login attempt, and managed link status |
| `GET` | `/api/t3-connect/devices` | Basic | List all T3 Connect hosts registered to the account with plan limit and unknown occupied tunnel slots |
| `DELETE` | `/api/t3-connect/devices/{environment_id}` | Basic | Revoke a selected Factory or external host registration from T3 Connect, turning off any matching sandbox toggle |
| `POST` | `/api/t3-connect/login` | Basic | Start or resume T3 Connect device-code sign-in |
| `DELETE` | `/api/t3-connect/login` | Basic | Cancel pending T3 Connect sign-in |
| `POST` | `/api/t3-connect/disconnect` | Basic | Revoke Factory-managed links and remove the saved account |
| `POST` | `/api/sandboxes/{sandbox_id}/t3-connect` | Basic | Set sandbox Connect link intent with `enabled` and owning `profile` |
| `GET` | `/api/snapshots` | Basic | List snapshot registry records with redacted secrets and restorable state |
| `DELETE` | `/api/snapshots/{image_id}` | Basic | Delete registry record; leaves the underlying image intact |
| `POST` | `/api/snapshots/{image_id}/launch` | Basic | Start a new sandbox from a restorable Filesystem Snapshot using its retained launch configuration (409 if frozen, 400 on conflicting overrides) |
| `POST` | `/api/dashboard/deploy` | Basic | Queue the Core Factory Stack (`dashboard` kind) deployment from one pinned `main` commit |
| `GET` | `/api/dashboard/deploy` | Basic | Return latest dashboard self-deployment record and status |
| `GET` | `/api/dashboard/deploy/{deploy_id}` | Basic | Poll status and logs for one dashboard self-deployment job |
| `POST` | `/api/dashboard/deploy/{deploy_id}/retry` | Basic | Retry only the dashboard from a partial deployment’s pinned commit |
| `POST` | `/api/dashboard/deploy/{deploy_id}/refresh` | Basic | Queue one explicit kind-scoped Refresh build or deployment status continuation for a waiting dashboard job (`{action: build|deployment}`) |
| `GET` | `/api/deployment-stack` | Basic | Return the running Deployment Backend and Deployment Dashboard commits and fingerprints, target `main` commit, active and latest runs (including waiting checkpoints), and blocked reasons for **Factory Settings → Deployment** |
| `POST` | `/api/deployment-stack/deploy` | Basic | Stage pinned files and start the fixed detached host-side Core Deployment Stack upgrade script using the saved Factory Host connection; requires no active run, accepts `{supersede: true}` to replace a waiting run |
| `POST` | `/api/deployment-stack/{run_id}/retry` | Basic | Retry only the Vercel Deployment Dashboard release of a partial Core Deployment Stack run |
| `POST` | `/api/deployment-stack/{run_id}/refresh` | Basic | Queue one explicit kind-scoped Refresh build or deployment status continuation for a waiting Core Deployment Stack run (`{action: build|deployment}`) |
| `POST` | `/api/docs/deploy` | Basic | Queue async Zensical build and Vercel prebuilt deploy (`main`) to `docs.<APPS_BASE_DOMAIN>`; accepts `{supersede: true}` for a waiting job |
| `GET` | `/api/docs/deploy` | Basic | Return latest documentation deployment record and status |
| `GET` | `/api/docs/deploy/{deploy_id}` | Basic | Poll status and logs for one documentation deployment job |
| `POST` | `/api/docs/deploy/{deploy_id}/refresh` | Basic | Queue one explicit kind-scoped Refresh deployment status continuation for a waiting Factory Docs job (`{action: build|deployment}`) |
| `POST` | `/launch` | Basic | Launch a sandbox from `core.LaunchRequest` configuration |
| `POST` | `/snapshot` | Basic | Headless snapshot capture |
| `GET` | `/api/model-fallback` | Basic | Read saved Model Fallback defaults; active enrollments retain their own sequence |
| `PUT` | `/api/model-fallback` | Basic | Save ordered fallback defaults per starting Provider/model |
| `GET` | `/api/sandboxes/{sandbox_id}/t3-threads` | Basic | List eligible top-level conversations and actual sandbox Provider/model choices |
| `POST` | `/api/sandboxes/{sandbox_id}/t3-threads/{thread_id}` | Basic | Register an existing conversation as a Factory App with its selected fallback setting, without a Launch Request or task prompt |
| `GET` | `/api/apps/{app_id}/fallback` | Basic | Read live conversation state, saved sequence, recovery status and history |
| `PUT` | `/api/apps/{app_id}/fallback` | Basic | Explicitly apply a fallback setting to this conversation; install the runtime in its existing sandbox |
| `DELETE` | `/api/apps/{app_id}/fallback` | Basic | Pause Factory recovery without interrupting accepted agent work |
| `GET` | `/api/quotas` | Basic | Cached numeric provider quotas, the Quota Refresher `policy`, last and next scheduled run times, active run and history |
| `POST` | `/api/quotas/refresh` | Basic | Dispatch a cron, manual or check-only quota run; a cron tick before the Ping Interval has elapsed returns `skipped: not_due` and creates no run |
| `PUT` | `/api/quotas/policy` | Basic | Replace the Quota Refresher settings (Ping Settings, Ping Interval, No-ping Period) and log the change |
| `GET` | `/api/device-sign-ins` | Basic | Read enrolled Device Sign-ins without exposing private management access. |
| `GET` | `/api/device-sign-ins/hosts` | Basic | Discover T3 hosts in the saved Connect account. |
| `POST` | `/api/device-sign-ins` | Basic | Explicitly enroll a discovered host and inspect managed Codex instances without starting login. |
| `POST` | `/api/device-sign-ins/{device_id}/refresh` | Basic | Refresh host status and reconcile the same authorization attempt. |
| `POST` | `/api/device-sign-ins/{device_id}/login` | Basic | Start a device-local managed ChatGPT sign-in; an existing login requires explicit replacement. |
| `POST` | `/api/device-sign-ins/{device_id}/complete` | Basic | Forward a loopback callback to the bound host, instance, and current flow without retaining it. |
| `POST` | `/api/device-sign-ins/{device_id}/cancel` | Basic | Cancel the selected attempt and reconcile an uncertain result without signing Codex out. |
| `POST` | `/api/device-sign-ins/{device_id}/sign-out` | Basic | Explicitly sign out of the selected managed Codex instance. |
| `DELETE` | `/api/device-sign-ins/{device_id}` | Basic | Erase Factory management access while preserving the device's Codex login; target revocation remains unverified. |
| `GET` | `/api/context7-login` | Basic | Read the pending Context7 Connect device flow: user code, verification links, expiry, and poll interval; the device code is omitted. |
| `POST` | `/api/context7-login` | Basic | Register this Factory's Context7 OAuth client once, start a device flow, and return the redacted pending view. |
| `POST` | `/api/context7-login/poll` | Basic | Poll the pending Context7 device flow; an approved flow exchanges the access token for an API key, saves it as `context7_api_key`, and returns the masked Connection view. |
| `DELETE` | `/api/context7-login` | Basic | Cancel the pending Context7 device flow; the registered client is kept for the next Connect. |
| `GET` | `/api/docker-login` | Basic | Read the Docker Connection status and the pending device-flow user code and verification link; tokens are omitted. |
| `POST` | `/api/docker-login` | Basic | Start Docker's device flow, or return the live pending flow. |
| `POST` | `/api/docker-login/poll` | Basic | Poll the Docker device flow; approval verifies Cloud Sandboxes access and saves the refreshable session as `docker_connection`. |
| `POST` | `/api/docker-login/cancel` | Basic | Cancel the pending Docker device flow. |
| `DELETE` | `/api/docker-login` | Basic | Disconnect the saved Docker Connection; new launches refuse until the operator signs in again. |
| `GET` | `/api/docker-usage` | Basic | Read the saved Docker Cloud usage snapshot for the connected Docker account; never contacts Docker. |
| `POST` | `/api/docker-usage/refresh` | Basic | Explicit Refresh of Docker Cloud usage from Docker's billing API; a failure keeps the previous successful snapshot and timestamp. |
| `GET` | `/api/host-config` | Basic | List the registered Host Configuration settings with their values and credentials with masked hints only. |
| `PUT` | `/api/host-config/{key}` | Basic | Validate, verify (credentials), and save one value; the response carries the setting value or the credential's masked hint, never the credential. The Modal working-Volume prefixes (`codex_pool_prefix`, `claude_pool_prefix`) are refused with a fixed message while a working copy sits on one of their Volumes; the retired status-secret keys (`codex_status_secret`, `claude_status_secret`) answer `404`. |
| `DELETE` | `/api/host-config/{key}` | Basic | Remove one stored value; a restart does not re-import its environment variable. |
| `GET` | `/api/host-config/tools` | Basic | The tool report the Local Factory runner saved at startup (`available` is false on a Factory Host); the Setup Checklist lists the missing provider CLIs from it. |
| `GET` | `/api/factory-host` | Basic | The saved or bootstrap Factory Host address, SSH user, port, key hint, confirmed fingerprint list, and timestamps; never the private key. |
| `GET` | `/api/factory-host/candidate` | Basic | Load an explicit candidate from the Project Store; returns host, SSH user, port, source, a masked key hint, and key availability, never the key. |
| `POST` | `/api/factory-host/probe` | Basic | Fetch the host's public keys and SHA256 fingerprints with `ssh-keyscan` without trusting or storing them. |
| `POST` | `/api/factory-host/activate` | Basic | Rescan and require the confirmed fingerprints, test one strict SSH command with the candidate key or the explicit Project Store candidate key, then store the connection and merge it into the Deployment Backend's active snapshot. A failure keeps the previous connection. |
| `POST` | `/api/factory-host/test` | Basic | Test the saved connection without changing it. |
| `GET` | `/api/host-config/modal-profiles` | Basic | List the stored Modal Profiles and the default one, with masked token hints only; the token secret is never returned. |
| `POST` | `/api/host-config/modal-profiles` | Basic | Add a Modal Profile from a name, token ID, token secret, and optional environment, after Modal confirms the token without spend; nothing is stored when it does not. |
| `POST` | `/api/host-config/modal-profiles/login` | Basic | Start a 15-minute Modal Token Flow for `mode: add` or `replace`, returning its ID, modal.com URL, and status; one attempt may wait at a time and the token pair is never returned. |
| `GET` | `/api/host-config/modal-profiles/login/{attempt_id}` | Basic | Poll a browser sign-in attempt; success means the verified profile is already stored, and failure, cancellation, or expiry leaves the previous credentials unchanged. |
| `POST` | `/api/host-config/modal-profiles/login/{attempt_id}/cancel` | Basic | Cancel a waiting browser sign-in attempt, fencing late Token Flow results. |
| `PUT` | `/api/host-config/modal-profiles/{name}/token` | Basic | Replace a profile's token ID and secret after Modal confirms them; the name and environment never change. |
| `PUT` | `/api/host-config/modal-profiles/{name}/default` | Basic | Make one profile the default; exactly one profile is the default. |
| `DELETE` | `/api/host-config/modal-profiles/{name}` | Basic | Remove a profile unless it is the default of several, or a running sandbox, Builder Workspace, or Sign-in lease uses it; the error says which. |
| `GET` | `/api/trusted-devices` | Basic | List Trusted Devices, their installed Factory Host access, GitHub delivery readiness, and what the saved Connections can deliver; no GitHub token is stored in the device bundle |
| `POST` | `/api/trusted-devices/probe` | Basic | Exchange a single-use T3 Pairing URL, check the pinned T3 Code version and required tools, and create a pending Trusted Device; an optional Tailscale device ID first checks that the URL names that device |
| `GET` | `/api/trusted-devices/tailscale` | Basic | Return the Factory Host's Tailscale node state and the last host-netmap scan time; no stored API client or auth key |
| `POST` | `/api/trusted-devices/tailscale/host/login` | Basic | Start the Factory Host's own `tailscale up` browser sign-in and return its `AuthURL` and state |
| `POST` | `/api/trusted-devices/tailscale/host/check` | Basic | Read the Factory Host's Tailscale node and peers over its saved SSH connection |
| `POST` | `/api/trusted-devices/tailscale/host/install` | Basic | Install Tailscale on the Factory Host with the official install script |
| `POST` | `/api/trusted-devices/tailscale/host/join` | Basic | Advanced fallback: join the Factory Host with a one-off auth key sent over SSH standard input |
| `POST` | `/api/trusted-devices/tailscale/scan` | Basic | List the host's visible netmap peers with direct or relayed reachability and their Trusted Device linkage |
| `POST` | `/api/trusted-devices/tailscale/connect` | Basic | Mint the scanned device's enrollment Pairing URL over Tailscale SSH as the confirmed T3 user, then probe it |
| `POST` | `/api/trusted-devices/{device_id}/t3-links` | Basic | Mint a single-use 24-hour T3Code link for the operator's own client from the device's saved session; the link is not stored |
| `POST` | `/api/trusted-devices/{device_id}/install` | Basic | Mint a one-time install token and run the device installer over Tailscale SSH, falling back to the device's T3 session |
| `POST` | `/api/trusted-devices/{device_id}/test` | Basic | Run the device agent's access check (Factory Host SSH and a short-lived GitHub token fetch) and update the reported status |
| `POST` | `/api/trusted-devices/{device_id}/refresh` | Basic | Re-apply the current Factory Host connection and organization and refresh the installed device agent; legacy saved GitHub token files are removed |
| `DELETE` | `/api/trusted-devices/{device_id}` | Basic | Dismiss a pending device, or remove its installed files and Factory Host authorized key |
| `GET` | `/api/device-access/installer.sh` | Install Bearer token | Serve the device installer script for the `device` query parameter; Caddy routes this public path directly to the Factory Backend |
| `POST` | `/api/device-access/install` | Install Bearer token | Bind the device-generated certificate and SSH key and return the encrypted access bundle |
| `POST` | `/api/device-access/bundle` | Device Bearer token | Return the current saved Connections encrypted to the certificate bound at install |
| `POST` | `/api/device-access/github-token` | Launch capability | Exchange one launch's capability body for a one-repository GitHub installation token with `contents`, `actions`, `workflows`, `issues`, and `pull_requests` write access and `metadata` read access; repository workflows run only by manual dispatch and no automatic dispatch path is added; never returns the App key |
| `GET` | `/api/t3-usage/manifest` | Scoped bearer credential | List authoritative `records-1` usage files (`path`, `size`, `mtime_ns`, `sha256`); allowed read-only during maintenance. |
| `GET` | `/api/t3-usage/bundle` | Scoped bearer credential | Download a gzip tarball snapshot of requested or all `records-1` usage files; allowed read-only during maintenance. |
| `GET` | `/api/t3-usage/files/{rel_path}` | Scoped bearer credential | Download one allowed usage artifact (`X-Sha256`, `X-Mtime-Ns`); allowed read-only during maintenance. |
| `PUT` | `/api/t3-usage/files/{rel_path}` | Scoped bearer credential | Upload one writer-scoped delta (`cache/deltas/<writer>.json`), `opencode/opencode-<writer>.db`, `cache/usage-model-rates.json`, or slim Antigravity DB (`conversations/*.db`); returns `503` during maintenance so sandboxes retry later. |
| `POST` | `/api/t3-usage/tokens` | Basic | Issue a writer-scoped `T3_USAGE_TOKEN` and `T3_USAGE_WRITER_ID` for a sandbox launch. |
| `GET` | `/api/t3-usage/status` | Basic | Inspect Factory Host `t3-usage/` layout, file count, total bytes, deltas, and OpenCode writers. |
| `GET` | `/api/usage/report` | Basic | Return the last successfully calculated dashboard usage report (`generated_at`, `time_zone`, and `(provider, model, day)` token/cost buckets), or `null` before the first successful refresh. |
| `POST` | `/api/usage/report/refresh` | Basic | Body `{time_zone}` (optional, default `UTC`). Stage the host store, run T3 Code's own usage reader, aggregate the buckets, and replace the cached report; return `400` for an unknown time zone and `502` when T3 Code fails, leaving the previous report in place. |
| `POST` | `/api/t3-usage/compact` | Basic | Merge `cache/deltas/*.json` into the base scan cache in `t3-usage/` and remove compacted deltas. |
| `POST` | `/api/t3-usage/prune` | Basic | Remove expired `conversations/`, `opencode/`, and `cache/deltas/` artifacts older than `days` (default 92) while preserving the base scan cache. |

For headless calls, `/launch` accepts `repo` or standalone `name`, plus the launch fields defined in `sandboxes/sandbox/core.py`. That module's `LaunchRequest` is sandbox launch configuration; the tracked Builder provisioning attempt is represented by `LaunchRequestRecord`. The dashboard `/api/sandboxes` payload adds a `mode` (`repo` or `standalone`) and supports its own subset of launch fields. `/snapshot` takes `sandbox_id`, optional `ttl_days` (30), `timeout` (180 seconds), and `terminate` (false).

The source request models and FastAPI `/openapi.json` schema provide field-level details. The Resources API uses its own Admin Token, separate from sandbox dashboard Basic credentials and the scoped Codex/Claude status credentials.

## Quota Refresher

The authenticated `/quotas` dashboard page shows numeric five-hour/weekly remaining quotas (and a monthly one for OpenCode), reset countdowns, last check/ping timestamps, per-Sign-in errors, and a responsive card grid of all runs from the past 72 hours, fetched 20 at a time. A header indicator links to the page, which also shows the saved Quota Refresher settings read-only; they are edited in Factory Settings. The feature monitors every saved **Antigravity Sign-in**, one eligible **Codex** or **Claude** Sign-in per Provider Account (taken as an exclusive Sign-in lease for the run, and skipped when none is eligible), and the host-wide **OpenCode Sign-in** (when one is saved). The OpenCode row has `provider: "opencode"` and `profile: "Sign-in"`, and its `quota` object carries an optional third `monthly` window next to `five_hour` and `weekly`; rows for the other Providers have no `monthly`. Antigravity entries import once from `ANTIGRAVITY_TOKENS`, after which the host store of Sign-ins is authoritative.

The Factory Backend runs the Quota Refresher from an in-process timer: a daemon thread started with the backend wakes every five minutes (wall-clock multiples of five), claims a due run from the durable SQLite state, and starts an in-process background quota refresh thread with native provider CLIs (`codex`, `claude`, `antigravity`). The effect is the same as `POST /api/quotas/refresh` with `{"source":"cron"}`, without any HTTP request or Basic credentials. The timer holds no state and does not know the schedule; the durable claim decides whether the tick is due, so two simultaneous ticks start one run. Provider tokens remain inside the Factory Backend host container. A scheduled run does not launch a Development Sandbox. The timer stops with the backend, so a Local Factory refreshes only while it is running. Manual runs still use `POST /api/quotas/refresh`: it returns 202 after claiming a run, and concurrent requests return 409.

A scheduled tick is due when no scheduled run has been claimed yet, or when at least the **Ping Interval** minus 90 seconds (tolerance for tick jitter) has passed since the last claimed scheduled run. A tick that is not due returns `200 {"skipped":"not_due","next_due_at":"<ISO time>"}`, claims nothing, and creates no run or history entry. Manual and check runs ignore the interval and do not move the last scheduled time. Deploy the Factory Backend first when upgrading from a release that ran the retired `quota-cron` sidecar: a sidecar that is still running is harmless, because the durable claim prevents duplicate runs, and the next dashboard deploy removes it with `--remove-orphans`.

| Method | Path | Purpose |
| --- | --- | --- |
| GET | `/api/quotas?page=1` | Cached observations, the `policy`, `last_scheduled_at`, `next_scheduled_at`, current run, one history page (20 runs), `history_page`, `history_page_size`, `history_total`, and the last 10 `settings_history` changes (`changed_at` and a text `summary`) |
| PUT | `/api/quotas/policy` | Replace the full `policy`; returns the same page object as the GET |
| POST | `/api/quotas/refresh` | Dispatch `source`: `cron`, `manual`, or `check`; answers 202 with the run, 200 `skipped: not_due` for an early cron tick, 409 while a run is active, or 503 when the dispatcher is unavailable |

The `policy` object is `{"ping": {"antigravity": true, "codex": true, "claude": true, "opencode": true}, "interval_minutes": 30, "no_ping": {"enabled": true, "start": "00:00", "end": "06:00", "timezone": "Asia/Kolkata"}}`. `PUT /api/quotas/policy` validates that each `ping` value is a boolean, `interval_minutes` is 5 to 360 minutes in steps of 5, `start` and `end` are `HH:MM` times from 00:00 to 23:59, `timezone` is a real IANA zone, and `start` differs from `end` while the No-ping Period is enabled; invalid input returns 422 with a `detail`. The period may wrap midnight and is evaluated as local wall-clock time in its timezone. The weekly guard is fixed at 3% and is not part of the policy. `POST /api/quotas/settings` and the `enabled` field were removed; an older dashboard calling them receives 404 or 405. Stored state migrates once: a paused refresher starts with all four Ping Settings off, anything else with all four on.

The OpenCode row appears in a run only when an OpenCode Sign-in is saved. Its numbers come from OpenCode's documented usage endpoint (`rolling` as the five-hour window, `weekly`, and `monthly`) with no model request. Its Quota Ping is one tiny non-streaming chat completion to the paid Go model `mimo-v2.6-flash`, sent only when the OpenCode Ping Setting is on, the five-hour window is unused, and at least 3% of both the weekly and monthly windows remain; otherwise the row shows `ping_disabled`, `no_ping_period`, `window_already_started`, `weekly_below_3_percent`, or `monthly_below_3_percent`. There is one shared key, so the allowance is shared with live sandboxes and a ping spends real allowance. Row errors are short credential-safe strings. OpenCode quota and pings have been verified only with synthetic responses (see [ADR 0126](../adr/0126-factory-dashboard-opencode-sign-in.md)).

Pages are numbered from 1; out-of-range pages clamp to the last available page. GET remains read-only and hides history older than 72 hours; scheduled run updates also delete it from storage. Policy responses likewise return at most 20 history records. Each saved change to the policy appends its UTC `changed_at` and a `summary` such as "Codex pings off; interval 60 min" to a separate 10-entry audit, with no invented entries for changes before logging was introduced; earlier enable/pause entries are returned as summaries such as "Automatic Refresher turned off".

All routes require Basic Auth. `check` is quota-read-only. A scheduled run inside the No-ping Period still observes quotas but sends no pings (row action `no_ping_period`); manual refresh bypasses the No-ping Period. Both ping sources honor each Provider's Ping Setting (row action `ping_disabled` and no ping when off), enforce the weekly/unused-window guards (for OpenCode also a monthly guard, row action `monthly_below_3_percent`), Sign-in lease checks, and durable duplicate suppression. A successful ping may have `reset_pending: true` until the provider supplies a reset time. Bounded follow-up reads publish progress without sending another ping or clearing its cooldown. Failures never replace missing numbers with guesses. See [AI tooling](ai-tooling.md#quota-refresher) for the settings and eligibility, and [ADR 0104](../adr/0104-quota-refresher-and-vps-cron.md) / [ADR 0111](../adr/0111-factory-host-backend-and-sqlite-state.md) / [ADR 0127](../adr/0127-configurable-quota-refresher-settings.md) for rollout details.

## Credentials, snapshots, and service lifecycle

The Factory Backend reads the factory root `.env`, resolves authentication and provenance, and fills selected missing values from the host environment. Child sandbox propagation has a separate path; it may include factory secrets even for standalone launches while excluding host-only backend/state secrets. See [resolution rules](../reference/environment.md#resolution-and-propagation).

`uvicorn sandbox.server:app` runs locally for development sessions; `modal-sandbox infra dashboard` deploys the persistent container stack to `/opt/sandbox-dashboard`. Launched Modal sandboxes have their own lifecycle. Filesystem snapshots retain files written by startup or tools, including credential files. Review [secrets](../architecture/secrets.md) and [snapshots](../architecture/snapshots.md) before sharing or retaining them.
