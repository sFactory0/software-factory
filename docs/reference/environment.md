# Environment Variables Reference

Factory Host deployment in **Source Deployment Mode** starts with the Bootstrap Configuration in the root [`.env.example`](https://github.com/YoungMahesh/software-factory/blob/main/.env.example); **Consumer Deployment Mode** (`FACTORY_DEPLOYMENT_CHANNEL=official-release`, normally run through `modal-sandbox onboard`) uses the public Official Release Channel and requires no GitHub or GHCR credential. A contributor Local Factory starts without `.env`; the installed distribution writes only its generated Compose environment file. Runtime Connections and settings are managed in the dashboard either way. Resource Plane server credentials belong to its own runtime environment, described below.

## Bootstrap Configuration

The root `.env.example` is for deploying a Factory Host. Dashboard login, App Base Domain, explicit SSH host/key, DNS certificate token, and temporary Factory Docs Cloudflare Pages rollback credentials apply in both deployment modes. **Consumer Deployment Mode** selects the public Official Release Channel with `FACTORY_DEPLOYMENT_CHANNEL=official-release` (or `official`/`consumer`), normally through `modal-sandbox onboard`, and needs no `GH_TOKEN`, `GH_ORG_NAME`, `GHCR_TOKEN`, registry login, or GitHub App for deployment; optional `FACTORY_RELEASE_MANIFEST_URL` and `FACTORY_RELEASE_CACHE_DIR` override the manifest source or cache directory. **Source Deployment Mode** is the default contributor/fork path; its deployment GitHub and optional private GHCR credentials stay in root `.env` for deployment workers only. Factory Docs itself publishes to Vercel using the host-held Vercel connection and `FACTORY_DOCS_VERCEL_PROJECT_ID`; add that project ID to the root `.env` and refresh the Deployment Backend snapshot. The template also lists the runtime Connection variable names for a one-time import; those values normally live in Host Configuration. The optional `STAGING_WEB_UI_USERNAME` and `STAGING_WEB_UI_PASSWORD` Staging Factory Basic-auth pair falls back to `WEB_UI_USERNAME` and `WEB_UI_PASSWORD`, and optional `FACTORY_PUBLIC_URL` is the origin another device uses to reach the Factory Backend for Trusted Device access (default `https://<APPS_BASE_DOMAIN>`). The [Factory Host credentials map](https://github.com/YoungMahesh/software-factory/blob/main/AGENTS.md#factory-host-credentials) records each credential's purpose, location, and who may hold it. Runtime Connections and Provider Sign-ins are managed in the Factory Dashboard. A Local Factory needs no root `.env`; the installed distribution writes only its generated Compose file (see [Installed Local Factory](#installed-local-factory)).

Deployment workers receive an allowlisted snapshot of deployment configuration, never Modal Profiles, provider Sign-ins, tunnel tokens, the configuration-store decryption key, or runtime settings. Their Source Deployment Mode GitHub deployment copy remains separate from the runtime GitHub Organization Connection; Consumer Deployment Mode needs no GitHub deployment credential. The Factory Backend receives only the deployment service URL, login, and derived host metadata plus deployment channel settings; its persisted `factory.db` is authoritative for runtime values.

Defaulted deployment overrides still work outside the template: `FACTORY_HOST_SSH_USER=root`, `FACTORY_HOST_SSH_PORT=22`, `CADDY_STORE_PROFILE=default`, `CLOUDFLARE_PAGES_PROJECT=modal-sandboxes-docs`, `CLOUDFLARE_PAGES_BRANCH=main`, `CLOUDFLARE_LANDING_PAGES_PROJECT=software-factory-landing`, and `CLOUDFLARE_LANDING_PAGES_BRANCH=main`. The Factory Host derives its public endpoint from `APPS_BASE_DOMAIN`; the private Deployment Backend defaults to `http://deployment-backend-api:8000`.

## Installed Local Factory

The one-command installer and the `software-factory` launcher read these variables. Each is resolved from the environment, then the installed `.env`, then its default, so a re-run keeps an upgraded tag, a moved port, or an image override. The installed stack writes its Compose environment file at `$FACTORY_APP_DIR/.env` (mode `0600`), and the generated dashboard login is at `$FACTORY_DATA_DIR/login.env`. This is separate from the Factory Host's Bootstrap Configuration; its root `.env` remains a deployment-only file.

| Variable | Purpose and default |
| :--- | :--- |
| `FACTORY_VERSION` | Published image tag for the installed stack; default `latest`. `software-factory upgrade --version <tag>` changes the installed tag. |
| `FACTORY_DATA_DIR` | State root, default `~/.software-factory` (mode `0700`). Holds `data/factory.db`, the data beside it, and `login.env`. |
| `FACTORY_APP_DIR` | Directory for the Compose assets and the installed `.env`; default `${XDG_DATA_HOME:-~/.local/share}/software-factory`. |
| `FACTORY_DASHBOARD_PORT`, `FACTORY_BACKEND_PORT` | Loopback ports for the dashboard and backend; defaults `3000` and `8000`. |
| `FACTORY_PUBLIC_URL` | Public HTTPS origin of the optional tunnel, written by `software-factory tunnel set`. The launcher recreates the backend and dashboard so the backend reads the new value. |
| `CLOUDFLARE_TUNNEL_TOKEN` | Token for the optional named Cloudflare Tunnel, written by `software-factory tunnel set --token <token>`; the launcher starts the tunnel only when a token is set. |
| `FACTORY_BACKEND_IMAGE`, `DASHBOARD_WEB_IMAGE` | Image URI overrides for the two services; with neither set, the launcher uses the published Factory Host images at `FACTORY_VERSION`. |

The contributor `pnpm run dev` runner also reads `FACTORY_DATA_DIR`, `FACTORY_BACKEND_PORT`, and `FACTORY_DASHBOARD_PORT`; its login file is `login.json`, not `login.env`. See [Local Factory](../guides/local-factory.md) for install, lifecycle, backup, upgrade, and tunnel steps.

## Host Configuration

On a Factory Host (and a Local Factory, `FACTORY_BACKEND_LOCAL=1`) the Factory Backend keeps runtime values in two records of `factory.db`: `host_settings` (non-secret) and `host_credentials` (secret, write-only). The first read of a key with no stored value imports its environment variable once, without a network call; after that the store wins, a stale `.env` never overrides it, and removing a value is not undone by a restart. The Basic-authenticated routes `GET /api/host-config`, `PUT /api/host-config/{key}`, and `DELETE /api/host-config/{key}` read, save, and remove values; credentials return only a masked hint. The registered settings and credentials are listed in the table below.

<!-- generated:host-config-keys - edit the registry, then run python -m sandbox.docgen -->
| Key | Label | Kind | Seeded from | Launched as | Exportable | Dashboard section |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `git_name` | Git name | setting | `DEFAULT_GIT_NAME` | `DEFAULT_GIT_NAME` | yes | Host Defaults |
| `git_email` | Git email | setting | `DEFAULT_GIT_EMAIL` | `DEFAULT_GIT_EMAIL` | yes | Host Defaults |
| `timezone` | Timezone | setting | `DEFAULT_TIMEZONE` | `DEFAULT_TIMEZONE` | yes | Host Defaults |
| `tunnel_domain` | Tunnel domain | setting | `MODAL_SANDBOX_TUNNEL_DOMAIN`, `CLOUDFLARE_TUNNEL_DOMAIN` | `MODAL_SANDBOX_TUNNEL_DOMAIN` | yes | Host Defaults |
| `codex_pool_prefix` | Codex Modal working-Volume prefix | setting | `CODEX_PROFILE_VOLUME_PREFIX` | none | no | Providers (Advanced) |
| `claude_pool_prefix` | Claude Modal working-Volume prefix | setting | `CLAUDE_PROFILE_VOLUME_PREFIX` | none | no | Providers (Advanced) |
| `t3_usage_secret` | T3 usage sync secret | credential | `T3_USAGE_SECRET` | none | no | Host Defaults |
| `ssh_public_key` | Sandbox SSH public key | setting | none | `SSH_AUTHORIZED_KEY` | yes | Host Defaults |
| `modal_gvisor_cpu_limit` | Modal gVisor CPU limit | setting | none | none | yes | Host Defaults |
| `modal_gvisor_memory_limit_gib` | Modal gVisor memory limit | setting | none | none | yes | Host Defaults |
| `modal_vm_cpu_limit` | Modal VM CPU limit | setting | none | none | yes | Host Defaults |
| `modal_vm_memory_limit_gib` | Modal VM memory limit | setting | none | none | yes | Host Defaults |
| `openshell_cpu_limit` | OpenShell CPU limit | setting | none | none | yes | Host Defaults |
| `openshell_memory_limit_gib` | OpenShell memory limit | setting | none | none | yes | Host Defaults |
| `docker_cloud_size` | Docker Cloud size | setting | none | none | yes | Host Defaults |
| `github_app_id` | GitHub App ID | setting | none | none | yes | Connections |
| `github_app_installation_id` | GitHub App installation ID | setting | none | none | yes | Connections |
| `github_app_private_key` | GitHub App private key | credential | none | none | no | Connections |
| `exa_api_key` | Exa API key | credential | `EXA_API_KEY` | `EXA_API_KEY` | no | Connections |
| `context7_api_key` | Context7 API key | credential | `CONTEXT7_API_KEY` | `CONTEXT7_API_KEY` | no | Connections |
| `docker_connection` | Docker Connection | credential | none | none | no | Connections |
| `tunnel_token` | Cloudflare tunnel token | credential | `CLOUDFLARE_TUNNEL_TOKEN` | `CLOUDFLARE_TUNNEL_TOKEN` | no | Host Defaults |
| `age_private_key` | Configuration-store decryption key | credential | `AGE_PRIVATE_KEY`, `SOPS_AGE_KEY` | `AGE_PRIVATE_KEY` | no | Host Defaults |
| `staging_age_private_key` | Staging decryption key | credential | none | `STAGING_AGE_PRIVATE_KEY` | no | Host Defaults |
| `resource_plane_admin_token` | Resource Plane admin token | credential | `RESOURCE_PLANE_ADMIN_TOKEN` | `RESOURCE_PLANE_ADMIN_TOKEN` | no | Host Defaults |
| `resource_plane_domain` | Resource Plane domain | setting | `RESOURCE_PLANE_DOMAIN` | `RESOURCE_PLANE_DOMAIN` | yes | Host Defaults |
| `factory_host_connection` | Factory Host connection | credential | none | none | no | Connections |
<!-- /generated:host-config-keys -->

`resource_plane_domain` is an optional override: without one the Resource Plane is `resources.<APPS_BASE_DOMAIN>`, and an imported `RESOURCE_PLANE_DOMAIN` that equals it is not stored. The GitHub Organization Connection is one per Factory: `github_app_id` and `github_app_installation_id` are settings, `github_app_private_key` is a write-only credential, and organization metadata, errors, permissions, repository selection, and one-time Manifest/install flows live in `factory.db`. Runtime GitHub operations use short-lived App installation tokens (Metadata read; Contents, Actions, Workflows, Issues, and Pull requests read/write), and every Development Sandbox Backend receives only a one-repository Launch Capability; Actions write is used for manual workflow dispatch only, while repository workflows run only by manual dispatch (ADR 0179). The retired runtime `gh_token` and `gh_org_name` keys are not in the registry and are purged when a connection is verified; no PAT fallback remains. The Modal Profiles below are credentials too. The tunnel token, age key (a well-formed `AGE-SECRET-KEY-1…` line with a valid checksum), and Resource Plane admin token are checked for shape only: none has a cheap read-only check, so no network call is made on save or import. On a Factory Host or Local Factory these values replace the environment for the Central Config Store and Resource Plane calls (`SOPS_AGE_KEY`, `DB_HOST_ADMIN_TOKEN`, `DB_HOST_DOMAIN`, and the other aliases are ignored there). At launch, the Resource Plane admin token is delivered only when the target repository's bare name is exactly `software-factory`; launches without a known target repository omit it. Other scoped and unscoped launch values retain their existing behavior, and local CLI runs keep reading the environment. Importing existing App credentials or completing the Manifest/install flow verifies the App identity, installation, organization, permissions, and repository selection with GitHub before storing them; nothing is stored on a rejection, and responses or logs never return the private key or installation tokens. The prefixes default to `factory-codex` and `factory-claude` (Modal working Volumes such as `factory-codex-a` and the same for Claude), are imported once from `CODEX_PROFILE_VOLUME_PREFIX` and `CLAUDE_PROFILE_VOLUME_PREFIX` so an existing host keeps its Volumes, and are never part of a Settings Export. A prefix is refused as a change with a fixed message while a working copy sits on one of its Volumes, because the change would orphan that copy. `codex_status_secret` and `claude_status_secret` are retired: no Host Configuration key exists for them, legacy environment values are excluded from sandboxes, and the old status routes are not served. Modal Profiles live in the same credentials record and are managed through `/api/host-config/modal-profiles`: **Connect Modal** and **Reconnect** create a Modal Token Flow, have the operator authorize it at modal.com, and store the returned pair; pasting a token under **Advanced** follows the same verified path. Adding one, or replacing its token, is verified against Modal with a read-only `ClientHello` call before anything is stored, names never change, exactly one profile is the default, and removal is refused while a running sandbox, Builder Workspace, or Sign-in lease uses the profile. Local `modal-sandbox` launches without `--remote` keep reading the environment.

`docker_connection` is another exception: it is a Host-held OAuth session written only by **Settings → Connections → Docker → Sign in with Docker**, never imported from `.env`, refreshed on the Host, and never delivered to a sandbox. A local launch may fall back to `DOCKER_ID` and `DOCKER_PAT`, which are exchanged but not stored.

`factory_host_connection` is the exception to the import-once table: it is never imported from an environment value because a complete connection includes key material and confirmed host keys that `.env` only names by path. It is managed under **Settings → Connections → Factory Host**: the operator fetches the host fingerprints, confirms one, and verifies SSH before the single write-only record replaces the active one. On a Factory Host the saved record outranks `.env` for host-side SSH, `software-factory` sandbox launches, and the Deployment Backend's active snapshot; project sandboxes receive none of its variables. `.env` remains the first-install and explicit-recovery source. The record's launch and snapshot fields use `FACTORY_HOST_SSH_*`; the old names remain accepted while existing environments and snapshots migrate.

## Local development and migration seeds

| Variable | Purpose and default |
| :--- | :--- |
| `WEB_UI_USERNAME`, `WEB_UI_PASSWORD` | Both required for Factory Dashboard, Resources Dashboard, Deployment Dashboard, and Factory Backend API Basic authentication; no implicit username default or legacy fallback |
| `MODAL_TOKENS` | JSON array of Modal Profile objects, each with `name`, `token_id`, `token_secret`, and optional `active`; required for `--modal` on the local CLI. A sandbox receives it only from a launch that requests `--modal` (ADR 0208). On the Factory Host it is a one-time seed of the Host Configuration store (see [Host Configuration](#host-configuration)) |
| `MODAL_CONFIG_PATH` | Optional path to host Modal configuration instead of `~/.modal.toml` |
| `GH_TOKEN`, `GH_ORG_NAME` | Contributor/fork Source Deployment Mode deployment workers' GitHub access and related repository names, plus direct local CLI access outside a Factory Host; writes to GitHub or `config` (`caddy/`) need appropriate write access. The deployment copies stay in `.env` for Deployment Backend workers. Runtime Repository Catalog, Issues, clones, automation access, and launches on a Factory Host use the **GitHub Organization Connection** keys (`github_app_id`, `github_app_installation_id`, `github_app_private_key`) instead; legacy runtime `gh_token`/`gh_org_name` Host Configuration keys are retired and purged. Consumer Deployment Mode needs neither variable |
| `FACTORY_DEPLOYMENT_CHANNEL` | Deployment mode: unset or `source` selects Source Deployment Mode; `official-release` (aliases `official`, `consumer`) selects Consumer Deployment Mode, which resolves verified Official Release manifests, anonymously pulls digest-pinned GHCR and Docker Hub images, and extracts the checksummed source archive with no GitHub or GHCR deployment credentials |
| `FACTORY_RELEASE_MANIFEST_URL`, `FACTORY_RELEASE_CACHE_DIR` | Optional Consumer Deployment Mode manifest mirror URL (`official-release.json`) and local cache directory for the verified manifest, checksummed source archive, and applied-release marker (default `<FACTORY_DATA_DIR>/release-cache`); `modal-sandbox onboard` uses them and never writes a credential to the cache |
| `CLOUDFLARE_TUNNEL_TOKEN` | Credential for an already configured sandbox application tunnel; absent token means startup skips the tunnel. A sandbox receives it only from a launch that enables the tunnel, not `--no-cloudflare` (ADR 0208). On the Factory Host it is a one-time seed of the **Cloudflare tunnel** Connection |
| `MODAL_SANDBOX_TUNNEL_DOMAIN` | Display hostname for the application tunnel; does not create DNS or configure the tunnel. On the Factory Host it is a one-time seed of the Host Configuration store (see [Host Configuration](#host-configuration)) |
| `SSH_AUTHORIZED_KEY` | Bootstrap input populated by the launcher; the environment variable itself has no effect. Local CLI launches use `sandboxes/shared/ssh-key.pub`; on the Factory Host the `ssh_public_key` Host Configuration setting overrides it and the tracked file is the fallback |
| `OPENCODE_GO_API_KEY` | OpenCode provider key used by T3 Code. On the Factory Host it is a one-time seed of the OpenCode Sign-in store; afterwards fresh hosted T3 launches use that store, including an empty store after removal. Ordinary local CLI launches still use this variable. Also offers the OpenCode entries in the Writing Model list and supplies the OpenCode Go entry's Scratchpad credential. See [OpenCode credentials](../guides/ai-tooling.md#opencode-credentials) |
| `FACTORY_WRITING_MODEL`, `FACTORY_WRITING_MODEL_DIR` | Optional sandbox startup overrides: the Writing Model entry `startup.sh`/`setup.sh` select in T3 Code (default `antigravity-hydrogen`) and where `writing_model.py` is imported from (default `/usr/local/lib/factory`). The launcher applies the saved Factory Settings model after T3 is ready, replacing the startup default |
| `ANTIGRAVITY_TOKENS` | The pinned Antigravity CLI's published OAuth client is a repository constant in `sandboxes/shared/antigravity_client.py`, stored as fragments joined at runtime to keep secret scanners quiet; `ANTIGRAVITY_CLIENT_ID`, `ANTIGRAVITY_CLIENT_SECRET`, and `GOOGLE_CLIENT_*` are no longer read. On the Factory Host, `ANTIGRAVITY_TOKENS` seeds the persistent Sign-in store once; subsequent fresh hosted T3 launches and host operations use that store, including an empty collection after removal. Ordinary local CLI launches retain environment-based Sign-ins. See [Antigravity Sign-ins](../guides/ai-tooling.md#antigravity-sign-ins) |
| `AGE_PRIVATE_KEY` | Age private key for repository vault decryption; on the Factory Host a one-time seed of the **Configuration store** Connection. Delivered only to factory-repository sandboxes (ADR 0208). `SOPS_AGE_KEY` is a host resolver fallback, as is `~/.config/sops/age/keys.txt` in vault helpers |
| `STAGING_AGE_PRIVATE_KEY` | Staging Key for `staging.env`; delivered only to factory-repository sandboxes. On the Factory Host its value is read from Host Configuration setting `staging_age_private_key`. |
| `AGE_RECIPIENT`, `SOPS_AGE_RECIPIENT` | Optional Age public recipient key (`age1...`) for `push-repo-env` when `--recipient` is not passed; if unset, derived automatically from `AGE_PRIVATE_KEY` / the saved Configuration store key. Every Development Sandbox also receives the derived recipient as `AGE_RECIPIENT` at launch (ADR 0208). These overrides do not apply to `staging.env`, whose recipient is derived only from the Staging Key. |
| `APP_TEMPLATE_REPOSITORY` | Optional `owner/repository` override for `distribution.repository` in `app-template/features.json` (used when testing unreleased package tarballs from a fork instead of the distribution repository) |
| `DEFAULT_GIT_NAME`, `DEFAULT_GIT_EMAIL` | Fallback sandbox Git authorship; repository-specific authorship comes from `env/<repo>/git.env` in the Project Store. One-time seed of the Host Configuration store on the Factory Host |
| `DEFAULT_TIMEZONE`, `TZ` | Timezone; local CLI resolution prefers file values, then host values, then `Asia/Kolkata`; repository vault `TZ` can override the sandbox's selected timezone. On the Factory Host `DEFAULT_TIMEZONE` is a one-time seed of the Host Configuration store, and with nothing saved sandboxes use `UTC` |
| `MODAL_SANDBOX_ENDPOINT_URL` | Contributor CLI override for the Factory Backend endpoint (default `https://api.<APPS_BASE_DOMAIN>` on a Factory Host) used by `--remote` and by local CLI launches that lease Codex or Claude Sign-ins (e.g. `https://api.apps.example.com`); `--endpoint-url` takes precedence |
| `SANDBOX_DASHBOARD_UPSTREAM` | Optional Caddy upstream `host:port` for Factory Backend HTTP/CLI routes (`factory-backend:8000` default on `dbhost-network`) |
| `SANDBOX_CONTROL_PLANE_URL` | Factory Backend origin URL (`http://factory-backend:8000` inside `/opt/sandbox-dashboard`, or `https://<APPS_BASE_DOMAIN>` for remote/local callers) |
| `DEPLOYMENT_BACKEND_URL` | Private Deployment Backend origin (`http://deployment-backend-api:8000` on the Factory Host, or a loopback SSH tunnel for development); used by Deployment Dashboard and Factory Backend forwarding routes |
| `FACTORY_DEPLOYMENT_DIR`, `FACTORY_DEPLOYMENT_SNAPSHOT_DIR` | Deployment Backend SQLite/ownership directory and protected immutable snapshot directory; only workers and recovery/backup tooling mount the snapshot directory |
| `MODAL_TOKEN_ID`, `MODAL_TOKEN_SECRET`, `MODAL_ENVIRONMENT`, `MODAL_PROFILE` | Modal identity/environment for Development Sandbox operations and one-time legacy deployment migration; host deployment control has no Modal identity requirement. On the Factory Host the stored default Modal Profile replaces them in the backend process |
| `FACTORY_CONFIG_SECRET`, `FACTORY_CONFIG_ID`, `DEPLOYMENT_FACTORY_CONFIG`, `FACTORY_MAINTENANCE_TRACKING` | Internal deployment snapshot references, complete serialized configuration, and maintenance tracking; generated by deployment tooling, not browser settings |
| `NEXT_PUBLIC_DASHBOARD_COMMIT` | Commit SHA (or short dirty label) synced into Factory Dashboard and Deployment Dashboard builds and `/api/health` output |
| `NEXT_PUBLIC_RESOURCES_COMMIT` | Commit SHA baked into `resource-plane` image builds and `/api/health` (`resources_commit`) |
| `CODEX_PROFILE_VOLUME_PREFIX` | Prefix of the Modal working Volumes that hold Codex Sign-in copies for leased sandboxes and runs; the variable keeps its name. On the Factory Host it is seeded once from this variable (default `factory-codex`), and a local CLI launch uses those Volumes only when it is set. Codex Sign-ins themselves are held in `factory.db` ([ADR 0214](../adr/0214-sign-ins-are-held-on-the-factory-host-and-leased.md)) |
| `CODEX_STATUS_SECRET` | Signing secret for the retired Codex Sign-in status routes. No served route uses it after the Sign-in store change. |
| `CLAUDE_PROFILE_VOLUME_PREFIX` | Prefix of the Modal working Volumes that hold Claude Sign-in copies for leased sandboxes and runs; the variable keeps its name. On the Factory Host it is seeded once from this variable (default `factory-claude`), and a local CLI launch uses those Volumes only when it is set. Claude Sign-ins themselves are held in `factory.db` ([ADR 0214](../adr/0214-sign-ins-are-held-on-the-factory-host-and-leased.md)) |
| `CLAUDE_STATUS_SECRET` | Signing secret for the retired Claude Sign-in status routes. No served route uses it after the Sign-in store change. |
| `FACTORY_BACKEND_LOCAL` | Set to `1` inside the `factory-backend` host container to dispatch Launch, Quota Refresher, and Sign-in operations in-process |
| `FACTORY_DATA_DIR`, `FACTORY_BACKEND_PORT`, `FACTORY_DASHBOARD_PORT` | Read by `pnpm run dev` (the contributor Local Factory): data directory for `factory.db`, the generated login, and downloaded tools (default `~/.software-factory/`, mode `0700`, must be outside the repository), and the backend and dashboard ports (defaults `8000` and `3000`, or the next free port). The runner passes `FACTORY_STATE_DB_PATH` to the backend and sets `FACTORY_LOCAL_FACTORY=1`, which makes deploy routes answer "No Factory Host configured" unless `DEPLOYMENT_BACKEND_URL` is set; `WEB_UI_USERNAME` and `WEB_UI_PASSWORD` in the environment override the generated login |
| `FACTORY_STATE_DIR`, `FACTORY_STATE_DB_PATH` | Internal state-path overrides for tests and managed containers. The Deployment Backend docs worker sets `FACTORY_STATE_DB_PATH=/factory-state/factory.db` to read and refresh the shared Vercel connection while the Factory Backend is stopped. Use `FACTORY_DATA_DIR` for Local Factory state (default `~/.software-factory/`) |
| `GHCR_TOKEN`, `GHCR_USERNAME`, `GHCR_OWNER`, `GHCR_REPO` | Optional Source Deployment Mode GitHub Container Registry credentials/coordinates (`GH_TOKEN` fallback) for pulling prebuilt `:sha-<commit>` images on the VPS (and triggering `.github/workflows/images.yml` when `GH_TOKEN` has Actions write access). Consumer Deployment Mode pulls Official Release images by anonymous digest and needs no registry login or registry token |
| `DOCKERHUB_OWNER` | Optional Docker Hub namespace holding the Development Sandbox Environment Image (`docker.io/<namespace>/software-factory-environment`); defaults to the public official namespace `youngmahesh`. Consumer Deployment Mode pulls the digest-pinned image anonymously |
| `FACTORY_DASHBOARD_VERCEL_PROJECT_ID`, `FACTORY_DEPLOYER_VERCEL_PROJECT_ID` | Vercel project IDs for the apex and `deploy.` dashboards used by the combined Factory Dashboard deployment job and `modal-sandbox infra dashboards`; included in deployment snapshots and written into `/opt/sandbox-dashboard/.env` |
| `FACTORY_DOCS_VERCEL_PROJECT_ID` | Vercel project ID of the dedicated Factory Docs project used by the Deployment Backend docs worker; included in deployment snapshots |
| `FACTORY_BACKEND_IMAGE`, `DASHBOARD_WEB_IMAGE`, `DEPLOYER_WEB_IMAGE`, `RESOURCES_WEB_IMAGE` | Pinned GHCR image URIs written into `/opt/*/.env` during pull-mode deployments |

The `codexprofile status` and `claudeprofile status` utilities report the attached Sign-in and local authentication only; the Factory Backend serves no status endpoint for them. See [Codex Sign-ins](../guides/ai-tooling.md#codex-sign-ins) and [Claude Sign-ins](../guides/ai-tooling.md#claude-sign-ins).

Runtime entries in this table are for contributor direct launches and import-once migration of an existing Factory. They are not required in the Bootstrap Configuration. New Factory Hosts configure them in the dashboard.

## Development Sandbox Project Record access

A Development Sandbox never receives `WEB_UI_USERNAME` or `WEB_UI_PASSWORD`. At launch the launcher issues one revocable credential for the sandbox. It always carries the `agent-feedback` action for the Agent Feedback API that files GitHub issues, and a repository launch also carries `project-records` for its target repository:

| Variable | Purpose |
| :--- | :--- |
| `FACTORY_API_URL` | Factory Backend origin used for Project Record reads and writes and the Agent Feedback API |
| `FACTORY_API_TOKEN` | `<id>.<secret>` credential. It always carries `agent-feedback` (Agent Feedback API issue filing); a repository launch also carries `project-records`, which authorizes only `projects/<repository>/` and `env/<repository>/` under `/api/project-records` |

The operator issues or revokes these credentials with `POST /api/sandbox-credentials` and `DELETE /api/sandbox-credentials/{credential_id}` using the Dashboard login. A missing or revoked credential leaves the Project Record CLI unavailable; it never falls back to the Dashboard password.

## Automation registration environment

The Factory Dashboard issues a repository-scoped credential for authoring Automation Tasks from a Development Sandbox. It is not part of the root deployment `.env`; set the values in the authoring sandbox and do not commit the secret:

| Variable | Purpose |
| :--- | :--- |
| `FACTORY_AUTOMATIONS_URL` | Factory Backend automation API base, ending in `/api/automations` (for example `https://apps.example.com/api/automations`) |
| `FACTORY_AUTOMATION_CREDENTIAL_ID` | Public identifier for the issued repository-scoped registration credential |
| `FACTORY_AUTOMATION_CREDENTIAL` | Secret value shown once when issued; permits task registration and checks only for its allowed catalog repositories; revoke it from the Dashboard when no longer needed |

These values authorize `modal-sandbox automations register <task.json>` and `modal-sandbox automations check <task-id>`. They do not authorize task activation, run control, or Provider Sign-in access. Scheduled execution and task/runtime state belong to the Factory Host.

## Migration from the old environment

If a previous contributor run stored state in `~/.modal/factory-state/factory.db`, back it up with an explicit `state backup --db-path` and restore into `~/.software-factory/factory.db` (or your `FACTORY_DATA_DIR`) before switching to the new default. Nothing moves or deletes that old database automatically.

Before upgrading an existing host, open Factory Settings → Providers on the version that supports import-once, confirm its Connections and Sign-ins were imported, and make a protected state backup or Credentials Transfer. This matters before regenerating the host environment: removed runtime passthrough variables will no longer be available to seed an empty database. Preserve `factory.db` across deployments. A fresh host starts empty and is configured in the dashboard.

After verifying the stored configuration, the old runtime variables can be removed from the operator environment: `MODAL_TOKENS`, `MODAL_TOKEN_ID`, `MODAL_TOKEN_SECRET`, `MODAL_PROFILE`, `MODAL_ENVIRONMENT`, `CLOUDFLARE_TUNNEL_TOKEN`, `MODAL_SANDBOX_TUNNEL_DOMAIN`, `AGE_PRIVATE_KEY`, `SOPS_AGE_KEY`, `OPENCODE_GO_API_KEY`, `ANTIGRAVITY_TOKENS`, `DEFAULT_GIT_NAME`, `DEFAULT_GIT_EMAIL`, `DEFAULT_TIMEZONE`, `CODEX_PROFILE_VOLUME_PREFIX`, `CLAUDE_PROFILE_VOLUME_PREFIX`, `CODEX_STATUS_SECRET`, `CLAUDE_STATUS_SECRET`, `RESOURCE_PLANE_DOMAIN`, and `RESOURCE_PLANE_ADMIN_TOKEN`. Keep `GH_TOKEN` and `GH_ORG_NAME` only for Source Deployment Mode deployment workers and direct local CLI access; a Factory Host's runtime uses the GitHub Organization Connection, legacy `gh_token`/`gh_org_name` Host Configuration keys are purged, and Consumer Deployment Mode needs no deployment GitHub or GHCR credential. Old Antigravity client variables are unused; the pinned CLI client is in the repository. If the root `.env` still names the Factory Host SSH fields with the legacy `RESOURCE_PLANE_SSH_*` names, rename them to `FACTORY_HOST_SSH_*`; the old names remain compatibility aliases during migration. No migration edits the operator's `.env` automatically.

`DB_HOST_DOMAIN` and `DB_HOST_ADMIN_TOKEN` are retired with no fallback: use `RESOURCE_PLANE_DOMAIN` and `RESOURCE_PLANE_ADMIN_TOKEN` for direct CLI runs, or the Resource Plane Connection in the dashboard. The old operator `SSH_AUTHORIZED_KEY` input is ignored; use the General setting or the tracked public-key file for contributor launches. Its name remains an internal launcher-to-sandbox bootstrap input. Derived endpoint/upstream values and state paths no longer need template entries.

## Resource Plane clients and deployment

| Variable | Purpose and default |
| :--- | :--- |
| `RESOURCE_PLANE_DOMAIN` | Resource Plane API hostname or URL for `create-db`/`create-s3`/sandboxes (defaults to `resources.<APPS_BASE_DOMAIN>` when `APPS_BASE_DOMAIN` is set);  On the Factory Host a one-time seed of the optional domain override, skipped when it equals the derived default |
| `RESOURCE_PLANE_ADMIN_TOKEN` | Client bearer token matching the Resource Plane server's `ADMIN_TOKEN`. On the Factory Host a one-time seed of the **Resource Plane** Connection |
| `FACTORY_HOST_SSH_HOST` | Required Factory Host hostname/IP for deployment |
| `FACTORY_HOST_SSH_USER` | Deployment SSH user, default `root` |
| `FACTORY_HOST_SSH_PORT` | SSH port, default `22` |
| *(pinned SSH host key)* | Not an environment variable: the Factory Host's public SSH host key is pinned once with `modal-sandbox host pin` and stored in the Factory Config Store on the Factory Host (`factory-host/known_hosts`), or confirmed under **Settings → Connections → Factory Host**. SSH commands use a copy at `$XDG_CONFIG_HOME/software-factory/known_hosts` (else `~/.config/software-factory/known_hosts`); a saved connection's pin is authoritative on the Factory Host and in factory-repository sandboxes |
| `FACTORY_HOST_SSH_KEY` | Required explicit private key path, normally `.secrets/resource_plane_ssh`; no ambient SSH key fallback. Deployment Backend configuration refresh reads the key relative to the selected `--env-file` and stores its contents in the protected worker snapshot |
| `FACTORY_HOST_SSH_PRIVATE_KEY` | Internal resolved SSH key material used by deployment workers; configuration refresh transfers file contents as `FACTORY_HOST_SSH_PRIVATE_KEY_B64` and decodes them into the protected snapshot. Keep the operator configuration as an explicit key-file path. A saved Factory Host connection delivers the same variable only to `software-factory` sandbox launches |
| `FACTORY_HOST_KNOWN_HOSTS` | Internal public-key pin delivered to factory-repository sandbox launches and written into each deployment snapshot. The launch environment and the saved Factory Host connection outrank the local `known_hosts` and Central Config Store on a Factory Host; it is never set by an operator |
| `DEPLOYMENT_HOST_SSH_HOST`, `DEPLOYMENT_HOST_SSH_USER`, `DEPLOYMENT_HOST_SSH_PORT`, `DEPLOYMENT_HOST_SSH_KEY` | Compatibility aliases for older Deployment Backend bootstrap and operator commands; canonical `FACTORY_HOST_SSH_*` takes precedence, and explicit CLI flags take precedence over both |
| `RESOURCE_PLANE_SSH_HOST`, `RESOURCE_PLANE_SSH_USER`, `RESOURCE_PLANE_SSH_PORT`, `RESOURCE_PLANE_SSH_KEY`, `RESOURCE_PLANE_SSH_PRIVATE_KEY` | Legacy compatibility aliases for the Factory Host SSH fields during migration. The `RESOURCE_PLANE_SSH_PRIVATE_KEY_B64` transfer name is also accepted by `deployment refresh-config`; new snapshots use the canonical names |
| `CADDY_STORE_PROFILE` | Host Ingress Proxy configuration profile folder under `caddy/` in the private `config` repository, default `default`; `infra caddy backup`/`restore` and `deploy-app --profile` override it |
| `APPS_BASE_DOMAIN` | Root DNS domain for the bare Factory Dashboard (`https://<APPS_BASE_DOMAIN>`), Resources Dashboard (`https://resources.<APPS_BASE_DOMAIN>`), Deployment Dashboard (`https://deploy.<APPS_BASE_DOMAIN>`), Factory Docs (`https://docs.<APPS_BASE_DOMAIN>`), and Hosted App subdomains, such as `apps.example.com` |
| `CLOUDFLARE_DNS_API_TOKEN` | DNS-01 token for Caddy wildcard certificates, falling back to `CLOUDFLARE_API_TOKEN`; remotely stored in `/opt/caddy/.env` |

`deploy-app` deploys GitHub repositories only. Supply `--repo <name>` (owner defaults to `GH_ORG_NAME`) and optionally `--branch`; a local directory is not a deployment source. `create-app --deploy` requires `--github` so it deploys a pushed repository.

The four legacy Resource Plane aliases are listed once in `.env.example` for one-time import from an existing `.env`: `RESOURCE_PLANE_TOKEN` and `DB_HOST_TOKEN` stand in for `RESOURCE_PLANE_ADMIN_TOKEN`, and `RESOURCE_PLANE_URL` and `DB_HOST_URL` for `RESOURCE_PLANE_DOMAIN`. Direct CLI runs still fall back to them; a Factory Host reads the stored Resource Plane Connection and ignores them.

`create-db` caches the public root CA at `~/.config/resource-plane/ca.crt`, reusing the legacy `~/.config/db-host` directory when it exists. `--ca-path` selects an explicit path. The generated app supports `RESOURCE_PLANE_CA_CERT` for a portable CA path; `deploy-app` stages the certificate at `/app/.certs/ca.crt` inside its container.

## Resource Plane server variables

These configure the Resources Dashboard, Resources API, and persistent services:

| Variable | Purpose |
| :--- | :--- |
| `WEB_UI_USERNAME`, `WEB_UI_PASSWORD` | Resources Dashboard Credentials for Basic authentication (synced from factory `.env` by `modal-sandbox infra deploy`; no legacy fallback) |
| `ADMIN_TOKEN` | Admin Token for the Resources API; `NEON_ADMIN_TOKEN` is a server fallback |
| `POSTGRES_USER`, `POSTGRES_PASSWORD` | Master Database Credentials for PostgreSQL |
| `SEAWEEDFS_ADMIN_ACCESS_KEY`, `SEAWEEDFS_ADMIN_SECRET_KEY` | Storage Admin Credentials for SeaweedFS |
| `PUBLIC_POSTGRES_HOST` | Hostname/IP used in issued database credentials and certificate SANs |
| `POSTGRES_PORT`, `WEB_PORT`, `S3_PORT` | Production published ports; freshly generated production `.env` uses `5432`, `3000`, `8333` |
| `HOST_BIND_IP` | Published listener address; production default `0.0.0.0`, development Compose default `127.0.0.1` |
| `CADDY_DIR`, `CADDY_CONTAINER_NAME` | Host Ingress Proxy directory mounted into `resources-web` (production default `/opt/caddy`) and container name (`caddy`); local development skips Caddy auto-bootstrapping and surfaces an explicit not-detected state when absent |

Production `resource-plane/deploy.sh` generates `.env` on first use and preserves it thereafter. Local Next.js development resolves its environment in `resource-plane/apps/web/`, with generated credentials written to `.env.local` there. The existing `resource-plane/.env.example` is not a complete production credential template; use the deployment script for first production setup.

## Testing Worker variables

The Testing Worker reads these variables; the full table with defaults is in the [dashboard README](https://github.com/YoungMahesh/software-factory/blob/main/dashboard/README.md#testing-worker). Only the live suite receives the credentials, through an allowlist.

| Variable | Required | Purpose |
| --- | --- | --- |
| `FACTORY_TESTING_BACKEND_URL` | Yes | Factory Backend URL. |
| `WEB_UI_USERNAME`, `WEB_UI_PASSWORD` | Yes | Factory Backend Basic-Auth login. |
| `FACTORY_TESTING_RUNNER_IMAGE` | Yes | Runner image identity reported on claim. |
| `FACTORY_TESTING_STATE_DIR` | Yes | Temporary Test Run state. |
| `FACTORY_TESTING_REPORTS_DIR` | Yes | Durable reports; the backend's `testing-reports` directory. |
| `GH_TOKEN` or `GITHUB_TOKEN`, `GH_ORG_NAME` | For a live run | Live suite credentials for the fixture repository, passed only to the suite and separate from the Factory's GitHub Organization Connection. The OpenCode Go key is the factory's saved sign-in, supplied per claim. |
| `FACTORY_AUTOMATION_BASE_IMAGE`, `CHROME_PATH`, `FFMPEG_PATH` | No | Runtime image and tool paths. |
| `FACTORY_TESTING_POLL_SECONDS`, `FACTORY_TESTING_TIMEOUT_MINUTES`, `FACTORY_TESTING_WORKER_ID`, `FACTORY_TESTING_REPO_ROOT` | No | Polling, timeout, identity and checkout location. |

## Documentation publishing variables

**Deployment Dashboard** (`POST /api/docs/deploy`) publishes Factory Docs to Vercel through the connected Vercel account in Factory Settings. The deployment snapshot needs `FACTORY_DOCS_VERCEL_PROJECT_ID` and `APPS_BASE_DOMAIN` (`https://docs.<APPS_BASE_DOMAIN>`); the docs worker mounts the Factory Host state directory at `/factory-state`, sets `FACTORY_STATE_DB_PATH=/factory-state/factory.db`, and uses the shared Vercel credential module to read or refresh the connection in `factory.db`. No Vercel token is set in `.env` or copied into the snapshot. See [documentation deployment](../guides/deploying-documentation.md).

The separate manual Cloudflare Pages rollback script `sandboxes/scripts/deploy-docs.sh` still uses `CLOUDFLARE_ACCOUNT_ID`, `CLOUDFLARE_API_TOKEN`, and optional `CLOUDFLARE_PAGES_PROJECT` (default `modal-sandboxes-docs`) and `CLOUDFLARE_PAGES_BRANCH` (default `main`). Cloudflare Pages is retained temporarily for rollback, not for normal publishing.

The landing page uses separate keys: `CLOUDFLARE_LANDING_PAGES_PROJECT` (default `software-factory-landing`) and `CLOUDFLARE_LANDING_PAGES_BRANCH` (default `main`). `scripts/deploy-landing.sh` ignores `CLOUDFLARE_PAGES_PROJECT`/`CLOUDFLARE_PAGES_BRANCH`, so a documentation rollback project value cannot redirect the landing deploy. See [landing page](../guides/landing-page.md).

## Provenance

The launcher records `SOFTWARE_FACTORY_COMMIT`, `SOFTWARE_FACTORY_COMMIT_SHORT`, `SOFTWARE_FACTORY_REF`, and `SOFTWARE_FACTORY_DIRTY`. In a host checkout Git supplies provenance; a deployed Factory Backend can propagate its captured provenance. These values identify the factory version that launched the sandbox, independently of the application's own Git history.

## Resolution and propagation

Lookup rules differ between loading factory credentials and sending values to a child sandbox:

| Stage | Resolution |
| :--- | :--- |
| Factory configuration | Root `.env`, then missing keys from legacy `.secrets/.env` and `secrets/.env`; parsed values generally precede host fallbacks |
| Hosted dashboard authentication | Nonempty host `WEB_UI_USERNAME` / `WEB_UI_PASSWORD` precede values from candidate files; both must resolve |
| Factory Backend deployment | Syncs runtime secrets and `.data/` mount into `/opt/sandbox-dashboard/.env` on the Factory Host (`infra dashboard` or Deployment Backend SSH swap); strips host-only secrets from child sandboxes |
| Deployment Backend bootstrap | `modal-sandbox infra deployment-backend bootstrap` installs an independent host Compose project; `modal-sandbox deployment refresh-config --env-file .env` explicitly creates and activates an immutable configuration snapshot |
| Child sandbox with root `.env` | Inject that file's values; an explicit exclusion filter omits host/state keys such as `CODEX_STATUS_SECRET`, `CLAUDE_STATUS_SECRET`, `FACTORY_BACKEND_LOCAL`, `FACTORY_STATE_*`, and `SANDBOX_CONTROL_PLANE_URL` |
| Child sandbox without root `.env` | Forward selected GitHub, Cloudflare, SSH, provider, Age, Modal, dashboard, and Resource Plane environment keys listed in `sandboxes/sandbox/launcher.py` (and `_launcher_secrets.py`) |
| Repository vault | Fetch and decrypt `env/<repo>/env.map` and mapped files from the Project Store, then add the repository bundle and Git identity |

The Factory Backend's host fallback list also includes Codex/Claude Sign-in and status settings and the remote endpoint URL. The child launcher has a separate fallback list, so these lists must not be treated as interchangeable. An explicit allowlist restricts ambient host fallbacks; it does not restrict all keys in a factory `.env`.

`CLAUDE_CODE_SUBAGENT_MODEL` is not resolved from the child sandbox environment. The Factory Backend sets no factory-wide value: `/etc/claude-code/managed-settings.json` compiles to an empty `env` for ordinary launches, and only an Automation Run that selects a Claude Subagent Model writes that model there. Claude Code managed `env` settings take precedence over the container process environment. See [AI tooling](../guides/ai-tooling.md#orchestration-spec).

Off a Factory Host, GitHub helpers may additionally resolve `GITHUB_TOKEN` or authenticated `gh` access; on a Factory Host, runtime GitHub access comes from the GitHub Organization Connection and no broad token is delivered to sandboxes. Modal Profile management may read `~/.modal.toml`. See [credential lifecycle](../architecture/secrets.md) for files created after injection and snapshot implications.

## Backup passphrase

`FACTORY_BACKUP_PASSPHRASE` supplies the passphrase for `state backup --encrypt` and encrypted `state restore` when `--passphrase-file` is absent. Without either, the CLI prompts privately. It is not needed for normal Factory operation.
