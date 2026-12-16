# Factory Host Credentials

This page names each credential the factory reads, the surface that owns it, and who may hold it. Read it before naming a credential or moving one. Check the set or unset state of each name with `modal-sandbox doctor credentials`, which never prints a value.

The Factory Host's SSH settings use the `FACTORY_HOST_SSH_*` names. The old `RESOURCE_PLANE_SSH_*` names and `DEPLOYMENT_HOST_SSH_*` overrides remain accepted as compatibility aliases during migration. Read the map below before guessing a name, then run `modal-sandbox doctor credentials` to see each name and its `set`/`unset` state (never a value). Credentials whose location says Host Configuration live in the Factory Host's `factory.db`; on an operator machine the process environment and factory-root `.env` are the fallback.

## Credential map

<!-- generated:factory-host-credentials - edit the registry, then run python -m sandbox.docgen -->
### Factory Host SSH

| Credential | Purpose | Lives in | Who may hold it |
| :--- | :--- | :--- | :--- |
| `FACTORY_HOST_SSH_HOST` (fallback `DEPLOYMENT_HOST_SSH_HOST`, `RESOURCE_PLANE_SSH_HOST`) | Hostname or IP that `modal-sandbox infra`, `deploy-app` and `projects verify` SSH to. | Factory-root `.env` for bootstrap; after activation, the Factory Host connection in Factory Settings. Copied into the Deployment Backend's protected configuration snapshot. | Operator machine, Factory Host and factory-repository sandboxes. Never a project sandbox. |
| `FACTORY_HOST_SSH_USER` (fallback `DEPLOYMENT_HOST_SSH_USER`, `RESOURCE_PLANE_SSH_USER`) | SSH user for Factory Host commands. | Factory-root `.env` for bootstrap; after activation, the Factory Host connection in Factory Settings. Defaults to `root`. | Operator machine, Factory Host and factory-repository sandboxes. Never a project sandbox. |
| `FACTORY_HOST_SSH_PORT` (fallback `DEPLOYMENT_HOST_SSH_PORT`, `RESOURCE_PLANE_SSH_PORT`) | SSH port for Factory Host commands. | Factory-root `.env` for bootstrap; after activation, the Factory Host connection in Factory Settings. Defaults to `22`. | Operator machine, Factory Host and factory-repository sandboxes. Never a project sandbox. |
| `FACTORY_HOST_SSH_KEY` (fallback `FACTORY_HOST_SSH_PRIVATE_KEY`, `DEPLOYMENT_HOST_SSH_KEY`, `RESOURCE_PLANE_SSH_KEY`, `RESOURCE_PLANE_SSH_PRIVATE_KEY`) | Path to the Factory Host SSH private key; `FACTORY_HOST_SSH_PRIVATE_KEY` is the resolved key material a Deployment Backend worker reads. | Factory-root `.env` for the bootstrap path, normally `.secrets/resource_plane_ssh`; after activation, the write-only Factory Host connection in Factory Settings. Key material is also in the Deployment Backend's protected configuration snapshot. | Operator machine, the Factory Backend, Factory Host deployment workers and factory-repository sandboxes. Never a project sandbox. |
| Factory Host SSH host key | Public host key checked strictly on every SSH command; pin it once on the CLI or confirm it when activating the Factory Host connection. | Factory Config Store at `factory-host/known_hosts` on the Factory Host, or the Factory Host connection in Factory Settings; copied to `~/.config/software-factory/known_hosts` and delivered to factory-repository sandboxes. | Public key only; every machine and factory-repository sandbox that runs SSH commands to the Factory Host. |

### Dashboard and deployment

| Credential | Purpose | Lives in | Who may hold it |
| :--- | :--- | :--- | :--- |
| `WEB_UI_USERNAME` | Shared Basic-auth user for the Factory Dashboard, Deployment Dashboard, Factory Backend and Resources Dashboard. | Factory-root `.env`; `/opt/*/.env` on the Factory Host. | Operator machine and Factory Host. Never a Development Sandbox or a project's deployed runtime; a sandbox receives a repository-scoped Factory API credential instead. |
| `WEB_UI_PASSWORD` | Shared Basic-auth password for the Factory Dashboard, Deployment Dashboard, Factory Backend and Resources Dashboard. | Factory-root `.env`; `/opt/*/.env` on the Factory Host. | Operator machine and Factory Host. Never a Development Sandbox or a project's deployed runtime; a sandbox receives a repository-scoped Factory API credential instead. |
| `STAGING_WEB_UI_USERNAME` | Optional Basic-auth user for the Staging Factory; falls back to `WEB_UI_USERNAME`. | Factory-root `.env`; copied into `/opt/factory-staging/.env` on the Factory Host and into the Deployment Backend's protected configuration snapshot. | Operator machine and Factory Host. Never a project's deployed runtime. |
| `STAGING_WEB_UI_PASSWORD` | Optional Basic-auth password for the Staging Factory; falls back to `WEB_UI_PASSWORD`. | Factory-root `.env`; copied into `/opt/factory-staging/.env` on the Factory Host and into the Deployment Backend's protected configuration snapshot. | Operator machine and Factory Host. Never a project's deployed runtime. |
| `APPS_BASE_DOMAIN` | Root DNS domain for `https://<domain>` and the `deploy.`, `docs.`, `resources.` and hosted-app subdomains. | Factory-root `.env`. | Operator machine and Factory Host. Not a secret. |
| `FACTORY_PUBLIC_URL` | Optional public origin another device uses to reach the Factory Backend for Trusted Device access; defaults to `https://APPS_BASE_DOMAIN`. | Factory-root `.env`; the Staging Factory Compose file sets `https://staging.<APPS_BASE_DOMAIN>`. | Operator machine and Factory Host. Not a secret. |
| `GH_TOKEN` (fallback `GITHUB_TOKEN`) | GitHub access for clones, pushes, issues and deployment workers, and the Caddy backup in the Central Config Store. | Factory-root `.env` for the deployment copy; Host Configuration key `gh_token` for the runtime copy. | Operator machine, Factory Host and Development Sandboxes that work on repositories. Never a project's deployed runtime. |
| `GH_ORG_NAME` (fallback `GH_ORG`) | GitHub organization that owns the repositories and the Central Config Store. | Factory-root `.env` for the deployment copy; Host Configuration key `gh_org_name` for the runtime copy. | Operator machine, Factory Host and Development Sandboxes. Not a secret. |
| `GHCR_TOKEN` (fallback `GH_TOKEN`) | Optional GitHub Container Registry token for private images; `GH_TOKEN` is the fallback. `GHCR_USERNAME` names the registry user. | Factory-root `.env`; used by Deployment Backend workers for image pulls. | Operator machine and Factory Host deployment workers. Never a sandbox. |
| `GHCR_USERNAME` | Optional GitHub Container Registry user for private image pulls. | Factory-root `.env`; used with `GHCR_TOKEN` or `GH_TOKEN` by Deployment Backend workers. | Operator machine and Factory Host deployment workers. Never a sandbox. |
| `CLOUDFLARE_DNS_API_TOKEN` (fallback `CLOUDFLARE_API_TOKEN`) | DNS-01 token for the wildcard TLS certificate; `CLOUDFLARE_API_TOKEN` is the fallback. | Factory-root `.env`; written to `/opt/caddy/.env` on the Factory Host. | Operator machine and Factory Host. Never a sandbox. |
| `CLOUDFLARE_ACCOUNT_ID` | Cloudflare account ID for the landing page and the temporary Factory Docs Cloudflare Pages rollback. | Factory-root `.env`. | Operator machine and Factory Host. Never a sandbox. |
| `CLOUDFLARE_API_TOKEN` | Cloudflare API token for the landing page, DNS fallback, and temporary Factory Docs Cloudflare Pages rollback. | Factory-root `.env`. | Operator machine and Factory Host. Never a sandbox. |

### Resource Plane

| Credential | Purpose | Lives in | Who may hold it |
| :--- | :--- | :--- | :--- |
| `RESOURCE_PLANE_DOMAIN` (fallback `RESOURCE_PLANE_URL`, `DB_HOST_URL`) | Resource Plane API hostname; derived from `APPS_BASE_DOMAIN` when unset. | Factory-root `.env`; Host Configuration key `resource_plane_domain` on a Factory Host. | Operator machine, Factory Host and Development Sandboxes. Not a secret. |
| `RESOURCE_PLANE_ADMIN_TOKEN` (fallback `RESOURCE_PLANE_TOKEN`, `DB_HOST_TOKEN`) | Bearer token for Resource Plane administration (`create-db`, `create-s3`, `projects provision`). | Host Configuration key `resource_plane_admin_token`; an existing `.env` value seeds it once. The other names are retired aliases the doctor still recognises. | Factory Host and factory-repository Development Sandboxes only. Never a project sandbox. |

### Host-held runtime credentials

| Credential | Purpose | Lives in | Who may hold it |
| :--- | :--- | :--- | :--- |
| `AGE_PRIVATE_KEY` (fallback `SOPS_AGE_KEY`) | Configuration-store decryption key for repository environment files. | Host Configuration key `age_private_key`; an existing `.env` value seeds it once. | Operator machine, Factory Host and factory-repository Development Sandboxes only. Never a project sandbox. |
| `AGE_RECIPIENT` | Public recipient of the configuration-store key; `push-repo-env` encrypts to it. Not a secret. | Derived at launch from Host Configuration key `age_private_key`; a value under this name in `.env` or the environment is never delivered. | Every Development Sandbox and the operator machine. The public half only. |
| `STAGING_AGE_PRIVATE_KEY` | Staging Key that decrypts `staging.env`. | Host Configuration key `staging_age_private_key`; delivered only to factory-repository sandboxes. | Factory Host and factory-repository Development Sandboxes only. Never a project sandbox. |
| `MODAL_TOKENS` | JSON list of Modal Profiles for Development Sandbox launches and `--modal`. | Host Configuration Modal Profiles on a Factory Host; `~/.modal.toml` or this variable locally. | Operator machine, Factory Host and Development Sandboxes launched with `--modal`. No other launch receives it. |
| `EXA_API_KEY` | Native Exa web search in OpenCode. | Host Configuration key `exa_api_key`; an existing `.env` value seeds it once. | Operator machine, Factory Host and Development Sandboxes. Never a project's deployed runtime. |
| `CONTEXT7_API_KEY` | Context7 MCP documentation lookups in OpenCode. | Host Configuration key `context7_api_key`; an existing `.env` value seeds it once. | Operator machine, Factory Host and Development Sandboxes. Never a project's deployed runtime. |
| `DOCKER_ID` (fallback `DOCKER_PAT`) | Optional local fallback for Docker Cloud Sandboxes. The Factory Host uses Sign in with Docker instead. | Local `.env` only. On a Factory Host the Docker Connection is a write-only OAuth session in Factory Settings > Connections; the PAT is exchanged and never stored. | Operator machine or a local sandbox only. The Factory Host holds the OAuth session; no Development Sandbox receives either value. |
| `CLOUDFLARE_TUNNEL_TOKEN` | Token for the preconfigured sandbox application tunnel. | Host Configuration key `tunnel_token`; an existing `.env` value seeds it once. | Operator machine, Factory Host and Development Sandboxes whose launch enables the tunnel (not `--no-cloudflare`). |
<!-- /generated:factory-host-credentials -->

### LLM Sign-in credentials

These are the saved logins and keys of the four LLM Providers. Each Sign-in is held on the Factory Host and leased to a sandbox or run for one bounded use ([ADR 0214](../adr/0214-sign-ins-are-held-on-the-factory-host-and-leased.md)). The map above does not list them, so this table is maintained by hand.

| Credential | Purpose | Lives in | Who may hold it |
| :--- | :--- | :--- | :--- |
| Codex Sign-in credential (`auth.json`) | ChatGPT login for the Codex Provider. | The Factory Host's `factory.db`. While an exclusive Sign-in Lease is active, a working copy sits in the leased Modal working Volume or in the OpenShell or Docker Cloud sandbox; it is saved back and wiped when the lease ends. | The Factory Host. A Development Sandbox or Automation Run only while it holds the lease. Never an image, a repository, or a project's deployed runtime. |
| Claude Sign-in credentials (`.credentials.json`, `.claude.json`) | Anthropic login for the Claude Provider. | The Factory Host's `factory.db`, with the same working-copy rule as the Codex Sign-in. | The Factory Host. A Development Sandbox or Automation Run only while it holds the lease. Never an image, a repository, or a project's deployed runtime. |
| Antigravity Sign-in credential | Google OAuth tokens and client metadata for the Antigravity Provider. | The Factory Host's `factory.db`. A shared lease passes it to the sandbox as one entry of the `ANTIGRAVITY_TOKENS` launch environment, a copy that is never saved back. A launch that selects several accounts passes one entry per account. | The Factory Host. A sandbox or run holding a shared lease, for the launch environment only. Never an image or a repository. |
| OpenCode Go API key | The key for the OpenCode Provider, the one Shared Sign-in of that Provider. | The Factory Host's `factory.db`, seeded once from `OPENCODE_GO_API_KEY`. A shared lease passes it as the `OPENCODE_GO_API_KEY` launch environment, a copy that is never saved back. A launch that selects several accounts passes each further account's key as `FACTORY_OPENCODE_ACCOUNTS`, and the sandbox keeps each one in a `0600` key file under its home for that account's wrapper. Only a masked hint is shown. | The Factory Host. A sandbox or run holding a shared lease, for the launch environment only. Never an image or a repository. |

LLM Sign-in credentials are never baked into an image or a snapshot, and no repository holds one. Outside `factory.db`, a Sign-in credential exists only as a leased working copy, wiped when its lease ends, or as the launch-time environment copy that [ADR 0214](../adr/0214-sign-ins-are-held-on-the-factory-host-and-leased.md) describes for a shared Sign-in. Removing a Sign-in does not revoke the provider's authorization.

## Where a credential may be used

Never copy a Factory Host credential into a project's sandbox, repository or deployed runtime. `modal-sandbox projects verify` may run on the operator machine, the Factory Host, or a sandbox launched for the factory repository; project sandboxes remain refused. Staged deploys run only from the operator machine or the Factory Host. This rule covers Live deploys too. Exception (2026-12-11): the Live Factory dashboard was deployed for commit `aa07511a` from a factory-repository sandbox at the operator's direction; future Live deploys run from the operator machine or the Factory Host.
