# Secrets and Credential Lifecycle

Software Factory passes configuration through Modal Secrets and then configures tools inside the sandbox. Some of those tools require credentials on disk. Treat a running sandbox, its filesystem snapshots, and its credential volumes as sensitive environments.

## Launch-time injection

The implementation is in `sandboxes/sandbox/config.py`, `sandboxes/sandbox/launcher.py`, and `sandboxes/shared/startup.sh`.

- Factory Backend CLI bootstrap collects root `.env`, dashboard credentials, provenance, and selected host fallbacks into the deployment templates written on the Factory Host by `modal-sandbox infra`; host deployment commands read the saved host environment directly. See [deployment operations](../guides/deployment-backend.md).
- A child launch with a factory `.env` passes filtered entries through `modal.Secret.from_dict()`, excluding host-only backend keys (`CODEX_STATUS_SECRET`, `CLAUDE_STATUS_SECRET`, `FACTORY_BACKEND_LOCAL`, `FACTORY_STATE_DB_PATH`, `FACTORY_STATE_DIR`, `FACTORY_MAINTENANCE_TRACKING`, `SANDBOX_CONTROL_PLANE_URL`, `DASHBOARD_CONTAINER_NAME`, `DASHBOARD_COMPOSE_PROJECT`) via `sandboxes/sandbox/_launcher_secrets.py`.
- Without a factory `.env`, the launcher forwards a selected set of host environment keys. This includes Modal, ingress, provider and scoped Resource Plane credentials; admin-scoped Host Configuration launch secrets such as the Age key, Resource Plane admin token and Staging Key are delivered only to Admin Sandbox launches, and non-admin launches receive none of them regardless of repository name or standalone launch. Broad GitHub tokens are never forwarded: a repository launch receives only a one-repository Launch Capability. See [environment resolution](../reference/environment.md#resolution-and-propagation).
- Repository secrets are fetched and decrypted from the repository environment records (`env/`) on the launch host, then sent to the sandbox as environment values and encoded file bundles.

A standalone launch requires no GitHub credentials, but it can still receive configured factory secrets through the same injection path. Standalone mode does not guarantee an empty credential environment; it has no target repository, so whether it receives admin-scoped credentials depends on the `admin` Launch Option.

Modal documents [Secrets as environment injection](https://modal.com/docs/guide/secrets). Application behavior after injection determines whether values also reach disk; this project does not promise RAM-only handling or immediate erasure from platform storage after termination.

## Where credentials persist

| Credential or data | Sandbox storage and behavior |
| :--- | :--- |
| Repository environment files | Mapped destinations such as `.env` and `apps/web/.env`, written with mode `0600` |
| Repository Environment Cache | Repository common Git directory under `env-vault/`; directory mode `0700`, files `0600` |
| GitHub access | No broad GitHub token is stored in a Development Sandbox. Every backend receives only `FACTORY_GITHUB_TOKEN_URL` and a one-repository Launch Capability (`FACTORY_GITHUB_CAPABILITY`); `git-credential-factory` and `gh` (`/usr/local/bin/gh`) exchange it through `POST /api/device-access/github-token` for a short-lived installation token that writes code, workflow files, issues and pull requests and dispatches workflows manually in that one repository; repository workflows run only by manual dispatch (`workflow_dispatch`) with no automatic or scheduled trigger (ADR 0179). Neither writes the token to disk; `gh` passes it only to its own child process (ADR 0202, ADR 0219) |
| Antigravity and OpenCode provider credentials | Provider configuration and authentication files; Antigravity credentials may be preserved in filesystem snapshots |
| Modal Profiles with `--modal` | `/root/.modal.toml`, populated from `MODAL_TOKENS` |
| Age key | Enters only Admin Sandboxes, through factory injection; non-admin sandboxes receive `AGE_RECIPIENT`, the public half, instead (ADR 0208). Normal startup removes temporary SOPS state and unsets `AGE_PRIVATE_KEY`; `--sops` deliberately retains it in configuration and shell files where it was delivered |
| Codex saved login | Held in the Factory Host's `factory.db` and its backups. A sandbox that leases a Codex Sign-in receives a working copy mounted at `/root/.codex-profile`: a per-lease Modal working Volume, or a file staged into an OpenShell or Docker Cloud sandbox. The copy is saved back and wiped when the lease ends ([ADR 0214](../adr/0214-sign-ins-are-held-on-the-factory-host-and-leased.md)). Without a lease, the login is local to the sandbox |
| Claude saved login | Held in the Factory Host's `factory.db` and its backups. A sandbox that leases a Claude Sign-in receives a working copy mounted at `/root/.claude-profile` (`CLAUDE_CONFIG_DIR`), handled as the Codex working copy is. Without a lease, the login is local to the sandbox |
| Antigravity saved login | Authoritative account identity and reusable OAuth credentials in the Factory Host's private `factory.db` and its backups. A shared Sign-in has no Modal Volume: a launch receives a launch-time environment copy (`ANTIGRAVITY_TOKENS`) that is not saved back. Dashboard responses contain metadata and login-attempt status, not reusable tokens |
| OpenCode saved key | The host-wide OpenCode Go API key, the one shared Sign-in of OpenCode, in the Factory Host's private `factory.db` and its backups, seeded once from `OPENCODE_GO_API_KEY`. Launches receive it as the `OPENCODE_GO_API_KEY` environment copy, which is not saved back. Dashboard responses contain only a masked hint and status, never the key |
| T3 usage records | Stored on the Factory Host under `<state_root>/t3-usage/` and synced over HTTPS (`T3_USAGE_TOKEN`) into `/root/.t3-storage`; keeps usage records only, not conversation history, and `--testing` launches sync like any other launch ([persistent volumes](snapshots.md#persistent-volumes)) |
| Vercel Connection | Factory Host's `factory.db` and its backups; the Factory Backend and the host-side `infra dashboards` and `infra docs` operations share the row and coordinate token refresh under a SQLite lease, without copying the token into sandboxes. Admin Sandbox invocations execute the same module in the installed host-service release (`<root>/<role>/current/.venv`, `<root>/<role>/current/.env`) directly over strict SSH; a container-only host refuses with the host-service install message (ADR 0100, ADR 0200, ADR 0247, ADR 0248) |
| T3 Connect account OAuth credentials | Factory Host's `factory.db` and its backups; not copied into sandboxes or returned to the browser |
| T3 Connect sandbox credential | Only that sandbox's scoped environment credential and managed connector configuration, stored by its T3 Code Server |
| Device Sign-in provider credentials | The selected non-Modal host's T3-managed ChatGPT secret store; Factory never imports reusable provider credentials or copies a sandbox Sign-in to the device |
| Device Sign-in management access | A separate proof key and scoped T3 session per enrolled host, retained in Factory Host `factory.db` and its protected backups; omitted from public views and erased by Remove from Factory. This is separate from the target's Codex login and from cross-device agent delegation |
| Trusted Device access | A format 2 encrypted bundle from the Factory Host to the installed device contains the Factory Host connection, confirmed host key, organization, and bound client token — never a GitHub token or App private key. The agent keeps the bound client token under `~/.config/software-factory/` and fetches short-lived GitHub installation tokens into process memory through `POST /api/device-access/device-token`; shell login fetches a transient `GH_TOKEN` via the agent. Legacy saved GitHub token and git credential-store files are removed on install, refresh, and removal (ADR 0219) |

The Host Configuration Staging Key is injected as `STAGING_AGE_PRIVATE_KEY` only into new Admin Sandboxes. With SOPS enabled, startup appends it to the existing age identity file alongside `AGE_PRIVATE_KEY`; it is not persisted to shell startup files or `/etc/environment`. Non-admin sandboxes receive no age private key; they receive only `AGE_RECIPIENT`, the public half. Fresh dashboard Admin Sandbox launches enable SOPS retention by default where supported; non-admin launches keep the ephemeral default ([ADR 0161](../adr/0161-sandbox-tooling-follows-the-target-repository.md)).

Removing an environment variable from a shell does not erase copies already written to files, child processes, logs, snapshots, or volumes. `0600` restricts file access; it does not exclude a file from a filesystem snapshot.

## Filesystem snapshots

[Modal filesystem snapshots](https://modal.com/docs/guide/sandbox-snapshots) preserve filesystem state. They do not resume running processes. Files written by startup or an agent can include `.env`, the Repository Environment Cache, shell exports, provider credentials, and retained SOPS or Modal configuration.

**A filesystem snapshot is not automatically safe to share.** The factory does not sanitize credential files before capture. Limit access as you would for the original sandbox, and use an independently prepared, inspected image when a credential-free environment is required. Mounted provider volumes and the Factory Host `t3-usage/` store have separate lifecycles; terminating a sandbox does not remove saved Codex logins or T3 usage records.

Resumption injects launch configuration again and reuses existing files. Fresh injection does not remove credentials already present in the image. See [snapshot behavior](snapshots.md) for restore and persistence details.

T3 Connect is a specific exception during resumption: before any snapshot startup script runs, Factory removes the copied T3 Connect identity and `cloud-*` secret records. A resumed sandbox must be linked separately with a fresh identity. This does not sanitize other credentials from the snapshot or revoke the original sandbox's registration. Account OAuth credentials are held only on the Factory Host; protect host-local `factory.db` backups as account credentials.

## Repository environment records (`env/`)

The Factory Host's `factory.db` holds repository environment records under `env/<repo>/` (table `factory_project_records`), using Age recipients or the Secrets Store (ADR 0241). The repository-scoped repository environment record API serves only `env/<repo>/` ciphertext to the sandbox that holds that repository credential, or to the Dashboard login; only the key holder can decrypt it. Removed feature, comparison, adoption and per-app Vercel rows are never read or written. `env/<repo>/env.map` maps vault filenames to workspace destinations, for example `web.env=apps/web/.env`. Legacy manifests inside application repositories and the older standalone `env-store` repo are retired; see [ADR 0057](../adr/0057-central-env-store-and-host-side-secret-injection.md), [ADR 0065](../adr/0065-retire-in-repo-env-map-and-standardize-ghclone-on-env-store.md), and [ADR 0093](../adr/0093-central-config-store-and-dashboard-scratchpad.md).

`push-repo-env` encrypts and writes mapped files to the repository environment records. `pull-repo-env` reads and decrypts them into local destinations, and `ghclone` invokes the pull workflow after cloning. Default and other environment files use the default Age key. Host-side decryption does not imply that `AGE_PRIVATE_KEY` is excluded from Admin Sandbox injection. Broad GitHub tokens are excluded from every child sandbox launch and helper (ADR 0219).

### Staging Credentials (`staging.env`)

A project's Resource Plane credentials live in `env/<repo>/staging.env` ([ADR 0136](../adr/0136-staging-credentials-are-delivered-only-to-the-staging-environment.md)). Operators create Resource Plane resources with `create-db` and `create-s3` and write the credential file through the repository environment records or Secrets Store; `push-repo-env` refuses `staging.env`. Sandbox launches, environment-map delivery (`env.map`), `ghclone` and `pull-repo-env` skip the file by name, and the unpackers inside a sandbox refuse a bundle that lists it. `staging.env` is encrypted only to the Staging Key, held in Host Configuration as `staging_age_private_key` and delivered to Admin Sandboxes as `STAGING_AGE_PRIVATE_KEY`; its recipient is derived from that key. It never uses `AGE_RECIPIENT`, `SOPS_AGE_RECIPIENT`, or the default Configuration Store key. `deploy-app --repo` and an explicit `pull-repo-env --name staging.env --dest <file>` use the Staging Key. If the key is missing, they fail closed. Existing files need the Factory Host staging key migration before they can be read with the new key.

## Repository Environment Cache and worktree propagation

The Repository Environment Cache holds decrypted environment files and destination mappings shared across a Target Repository's worktrees. Startup populates it in the repository's common Git directory under `env-vault/`. The global `/root/.git-hooks/post-checkout` hook copies mapped files into newly created worktrees with restricted permissions, without overwriting existing destination files. This lets worktrees reuse the initial secret bundle after normal startup has scrubbed the Age key; see [ADR 0067](../adr/0067-git-worktree-environment-propagation-and-central-env-map.md).

The Repository Environment Cache is outside tracked Git content, but remains plaintext on the sandbox filesystem and can be captured by a filesystem snapshot. Changes to a worktree's `.env` do not automatically update the vault or other worktrees.

## VPS deployment boundary

Infrastructure and Hosted App deployment use an explicit SSH private key on the deployment host. Keep the key in an ignored file such as `.secrets/resource_plane_ssh`, rather than embedding it in `.env`. Normal runtime database and storage clients use the Resources API, database Resource Roles, and bucket-scoped Storage Credentials.

A file mapped into a target repository through `env/` will be materialized there. Do not map deployment SSH keys into ordinary application sandboxes if you want to maintain the host deployment boundary.
