# Deploying the Factory

`modal-sandbox infra` is the only deployment CLI. It deploys the **Core Factory Stack** (Factory Backend and Vercel Factory Dashboard), the Resource Plane, Factory Docs, Preview Factory, Host Ingress Proxy and Factory Host T3 directly from a pinned commit. The former **Core Deployment Stack** — Deployment Backend at `/opt/deployment-backend`, Deployment Dashboard at `deploy.<APPS_BASE_DOMAIN>`, deployment job queues, waiting checkpoints and `modal-sandbox deployment` — was removed (ADR 0247).

Run deployment commands from the Factory Host or from a factory-repository Development Sandbox through the Factory Host over strict host-key-checked SSH. No host credential is copied into a sandbox.

## Commands

| Command | Purpose |
| :--- | :--- |
| `modal-sandbox infra deploy --commit <sha>` | Deploy Resource Plane and the Resources Dashboard to `/opt/resource-plane`. |
| `modal-sandbox infra dashboard --commit <sha>` | Deploy the Factory Backend and host API routes to `/opt/sandbox-dashboard`. |
| `modal-sandbox infra dashboard --staging --commit <sha>` | Deploy the isolated Preview Factory backend and own its Vercel Preview release, alias, verification and web retirement. |
| `modal-sandbox infra dashboards --deploy --commit <sha>` | Submit the single Vercel Factory Dashboard project at a pinned commit. |
| `modal-sandbox infra dashboards --record --commit <sha>` | Record an existing production Vercel deployment found by `factoryCommit`. |
| `modal-sandbox infra dashboards --refresh` | Check the submitted deployment and production health. |
| `modal-sandbox infra dashboards --status` | Read the saved release record without contacting Vercel. |
| `modal-sandbox infra docs [--commit <sha>]` | Build Factory Docs strictly and publish and verify them on Vercel. |
| `modal-sandbox infra caddy` | Configure the Host Ingress Proxy at `/opt/caddy` and its backed-up store. |
| `modal-sandbox infra t3-host` | Deploy the Factory Host's persistent T3 Code Server at `t3.<APPS_BASE_DOMAIN>`. |

The removed command groups are `modal-sandbox deployment`, `modal-sandbox infra deployment-backend`, and the retired `modal-sandbox infra deployer`.

`modal-sandbox infra dashboards` and `modal-sandbox infra docs` execute through the running Factory Backend using the host-side Vercel connection stored in `factory.db`; from a factory-repository sandbox they reach the installed Factory Backend host-service release directly over strict SSH (`sandbox.host_service._runtime`), or from the Factory Host they run directly against that database and a connected Vercel account in Factory Settings. The Vercel connection stays on the host and is never copied into a sandbox (ADR 0248).

## Factory Backend host service (transition, ADR 0248)

`modal-sandbox host-service` is the offline host-service path for running the Factory Backend as a pinned systemd service instead of a Docker image. **The container-backed stack remains the default** until Preview and Production cutover acceptance (#723/#901) and explicit operator authorization; `factory-backend` remains in the Core Factory Stack and the 5-image Official Release manifest until then. The host-service slices do not restore the removed Core Deployment Stack, deployment jobs, accepted-deployment record or automatic rollback (ADR 0247).

- **Package and lock:** `requirements-host.lock` is the committed hash-verified lock derived from `pyproject.toml` runtime and docs dependencies. `sandboxes/Dockerfile` and the host-service installer install only from it with `--require-hashes -r requirements-host.lock`; a release archive without the lock, or a lock that does not agree with `pyproject.toml`, is refused before any host change.
- **Pinned host CLIs:** each release installs the Image Manifest pins — Node 24.24.0 (with npm under `tools/node`), SOPS v3.13.3, OpenCode 2.6.7, Codex 0.171.0, Claude Code 2.1.332, Vercel 69.1.0, Antigravity 1.5.29 and T3 0.1.15 — into `<release>/tools`. Every download is checksum-verified (SHA-256/SHA-512) and size-checked where pinned (Node archive, Antigravity executable) before use; npm CLIs install from verified registry tarballs with the verified release Node/npm, executables and pinned package versions are verified, and `tools/install.json` records the installed metadata. The unit PATH and direct `_runtime` strict-SSH commands put `tools/bin` and `tools/node/bin` ahead of the standard PATH; on host-service paths the Vercel CLI resolves the release-local pinned binary and refuses the `npx --yes` fallback. Each release keeps its own tools beside its `.venv` and `.env`, so update and rollback stay atomic and no host `/usr` installation or NodeSource is used.
- **Units and addresses:** the template `sandboxes/sandbox/host_service/deploy/factory-backend.service.template` renders `/etc/systemd/system/factory-backend-live.service` and `factory-backend-staging.service`. The live role binds the `dbhost-network` bridge address `172.24.0.1:8780`, the Preview (`staging`) role `172.24.0.1:8781`; `FACTORY_HOST_SERVICE_BIND_ADDRESS`, `FACTORY_HOST_SERVICE_LIVE_PORT`, and `FACTORY_HOST_SERVICE_STAGING_PORT` override them, and loopback, unspecified addresses and equal ports are refused. The unit runs one `uvicorn sandbox.server:app --workers 1` worker, reads `<root>/<role>/current/.env` (mode `0600`), sets the release-local tools PATH, has `Restart=on-failure`, `UMask=0077`, `After=network-online.target docker.service`, and hardening directives. It has **no Docker socket** and no systemd `LoadCredential`/mounted host key; it runs as the service-manager default user (root) and its process owns its data directory's `factory.db`, which holds the Host Configuration records (`host_settings` and `host_credentials`, including the saved Factory Host connection private key) and separately the Provider Sign-ins tables (`provider_accounts`, `sign_ins`, and `sign_in_leases`). Its runtime environment values come from the 0600 environment file. The ADR 0112/0185 boundary is unchanged: deployment and host operations use the pinned strict SSH connection, and any future operation needing a scoped socket or host privilege requires a specific operator decision.
- **Install/update/rollback:** The Factory Host needs Python 3.11 or newer with the `venv` and `pip` modules available to the SSH user (`python3 -m venv`), curl and GNU tar for the pinned CLI downloads. `modal-sandbox host-service install|update|rollback|status --role live|staging` resolves verified Official Releases through `sandbox.release_channel` (anonymous manifest and image verification, checksummed source archive extraction/cache, downgrade protection), installs versioned releases, their venv and pinned CLIs under `/opt/factory-backend/<role>/releases/`, renders `.env` and the unit, enables/restarts the service over strict SSH, and verifies `/health` and the authenticated `/api/version` commit. Update retains the previous release and restores and verifies it on install, health or version failure; a failed fresh install is cleaned up. An update resolving the same active version and commit returns `unchanged: true` without rewriting `.env`; edit `<root>/<role>/current/.env` directly for configuration-only changes to the installed release, or install a release with a different version or commit from root `.env`. Rollback restores the retained previous release; the data directories (`/opt/sandbox-dashboard/.data` live, `/opt/factory-preview/.data` staging) are never copied, restored, deleted or overwritten. `<root>/<role>/state.json` records only active/previous release metadata and is not an accepted-deployment record, job or checkpoint.
- **Seams:** `SANDBOX_DASHBOARD_UPSTREAM` and `FACTORY_STAGING_BACKEND_UPSTREAM` accept the host-service bridge `addr:port` through `sandboxes/sandbox/backend_addresses.py` for Caddy routes and host-service `.env` builders, while the unconfigured defaults remain the existing container DNS names. Retained host operations (`infra dashboards`, `infra docs`, and `agent-session`) invoke the installed host-service release directly over strict SSH rather than `docker exec`/`docker compose exec`; `--local` mode and session/workflow semantics are preserved. A host without the installed host service refuses these remote invocations with the host-service install message.
- **Deferred:** the Local Factory backend systemd/Python/CLI migration (S3), and removing `factory-backend` from the Official Release manifest/cutover remain deferred. Pinned host CLI installation (S2.5) is implemented for the host-service release environment on 2026-12-28 (Refs #880) with a reusable helper for S3.

## Official Release Channel and Consumer Deployment Mode

Software Factory has two deployment modes. **Source Deployment Mode** is the default (`FACTORY_DEPLOYMENT_CHANNEL=source` or unset): it checks out source from GitHub, builds or pulls commit-tagged images, and is intended for contributors and forks. **Consumer Deployment Mode** (`FACTORY_DEPLOYMENT_CHANNEL=official-release`, with `official` and `consumer` accepted aliases) installs and updates from the public **Official Release Channel** without any GitHub token, organization name, private GHCR credential, registry login, or GitHub App for deployment (ADR 0218).

The maintainer publishes an immutable Official Release with the manually dispatched `.github/workflows/official-release.yml` workflow, supplying a full 40-character commit already merged to `main`, a new version tag such as `v1.0.0` or `v1.0.0-rc.1`, and a pre-release flag. The workflow:

1. validates the commit and version, rejects an existing release tag, and creates `software-factory-<version>.tar.gz` with `git archive`;
2. resolves all 5 required public images and writes `official-release.json` using `sandbox.release_channel._publish`;
3. creates the GitHub Release with both assets; and
4. verifies that the published manifest is anonymously downloadable and contains every required image.

The manifest schema (`schema_version: 1`, `channel: "official"`) records `version`, `release_tag`, the full `commit`, `published_at`, a checksummed `source {url, sha256, filename}`, and `images` entries keyed by the required components: `factory-backend`, `t3-host`, `resources-web`, `environment-default`, and `environment-modal`. Each stack image entry has a public `ghcr.io/...` `repository`; `environment-default` and `environment-modal` use `docker.io/<namespace>/software-factory-environment`; every entry has a `tag` and `sha256:` `digest`. The 5-image manifest omits `dashboard-web`, which CI still publishes for the Installed Local Factory only, and omits the retired deployment images (ADR 0200, ADR 0215, ADR 0218, ADR 0221, ADR 0225, ADR 0247).

In Consumer Deployment Mode, deployment commands resolve the latest release or a requested version/commit from the public manifest, verify every image digest through an anonymous GHCR or Docker Hub token, pin every image reference by digest, and fetch and verify the checksummed source archive. Verification fails closed before any host change; extraction rejects unsafe archive paths, links, missing checksums, and oversized inputs. A consumer update refuses to move to an older semantic version than the recorded applied release unless explicit rollback recovery is used. The verified manifest, archive, and applied-release marker are cached under `FACTORY_RELEASE_CACHE_DIR` (default `<FACTORY_DATA_DIR>/release-cache`); the cache holds no credential. Set `FACTORY_RELEASE_MANIFEST_URL` only to use a mirror or staged Official Release manifest.

In Source Deployment Mode, the GHCR stack-image check (`ensure_stack_images` in `sandbox/deployments/_ghcr.py`, including the `infra t3-host` path) fails closed before the host's stack is pulled or started. A GHCR refusal (HTTP 401 or 403) raises `GhcrAuthorizationError`. Any other pull-token or manifest failure (an error status, a transport error, or a token response without a token) raises `GhcrRegistryError`. Each names the repository and the status or exception class, and never the token.

For a fresh consumer Factory Host, run the pre-dashboard onboarding wizard on the operator computer:

```bash
modal-sandbox onboard
```

It serves a loopback-only page at `http://127.0.0.1:8777/` (`--host` accepts only `127.0.0.1`, `localhost`, or `::1`; `--port 0` picks a free port; `--no-open` suppresses the browser). The wizard lists published Official Releases (defaulting to the latest), collects the Factory Host SSH target and key path, App Base Domain, dashboard login, and optional Cloudflare DNS token, and rejects GitHub token, organization, or App fields. Secrets stay in process memory and are redacted from status and errors. It verifies and extracts the Official Release source, then runs `infra deploy`, `infra caddy --bootstrap --wildcard`, and `infra dashboard` from the extracted source with `FACTORY_DEPLOYMENT_CHANNEL=official-release` and GitHub/GHCR credential variables scrubbed from the child environment. The full step order is in the [CLI Fresh Factory Host order](cli.md#fresh-factory-host-order).

## Bootstrap

In **Source Deployment Mode**, use a clean, committed source revision pushed to the configured repository. Configure the root Bootstrap Configuration (`.env`), including `WEB_UI_USERNAME`, `WEB_UI_PASSWORD`, `GH_TOKEN`, `GH_ORG_NAME`, Factory Host `FACTORY_HOST_SSH_*`, `APPS_BASE_DOMAIN`, and the Cloudflare settings required by the target stacks. **Consumer Deployment Mode** instead requires only the dashboard login, App Base Domain, Factory Host SSH settings, and Cloudflare DNS settings; it requires no `GH_TOKEN`, `GH_ORG_NAME`, `GHCR_TOKEN`/`GHCR_USERNAME`, or GitHub App for deployment, and `modal-sandbox onboard` sets `FACTORY_DEPLOYMENT_CHANNEL=official-release` and prepares those values for its child commands. The SSH key must exist on the operator machine; the CLI resolves its contents for each SSH command. The Factory Host additionally needs Python 3.10 or newer (`python3`) usable by the SSH user for the standalone Factory Reservation ledger; a missing or older interpreter fails the first guarded command with install guidance. Keep the existing shared dashboard credentials for the operator and Factory Host.

In **Source Deployment Mode**, the `infra` commands pull the images built by `.github/workflows/images.yml` for the pinned commit, or build locally with `--local-build`. In **Consumer Deployment Mode**, the retained stack images come from the verified Official Release manifest.

For private GHCR images in Source Deployment Mode, set `GHCR_TOKEN` to a classic personal access token with `read:packages`; the GitHub API credential in `GH_TOKEN` may instead be a fine-grained token with repository and Actions permissions. An existing Factory Host registry credential can be reused. [GitHub's registry authentication documentation](https://docs.github.com/en/packages/working-with-a-github-packages-registry/working-with-the-container-registry) describes the supported token types. The Development Sandbox Environment Image is published directly to public Docker Hub by CI with `DOCKERHUB_USERNAME` and `DOCKERHUB_TOKEN`; set `DOCKERHUB_OWNER` when that namespace is not the public default. Consumer Deployment Mode never logs in to GHCR and requires no registry credential.

On a fresh Factory Host the first guarded command creates the shared `dbhost-network` where needed and the standalone Factory Reservation ledger at `/opt/factory-reservations/factory-reservations.sqlite3` using the host's Python 3.10+ interpreter. The full order is in [Fresh Factory Host order](cli.md#fresh-factory-host-order).

```bash
modal-sandbox infra caddy --bootstrap --wildcard
modal-sandbox infra dashboard --commit <40-character-commit>
modal-sandbox infra dashboards --deploy --commit <40-character-commit>
modal-sandbox infra docs --commit <40-character-commit>
```

<a id="deployment-behavior"></a>

## Upgrading from the Core Deployment Stack

The first host CLI deployment or upgrade after the Core Deployment Stack removal idempotently removes the old installation on the Factory Host: it stops and removes the `deployment-backend` Compose project containers and its API/worker images, removes the retired `deploy.` and `/dashboard-deployer` Caddy routes, rewrites `/opt/caddy/conf/apps/factory-host-api.caddy` without `/deployment-api` through the validated Host Ingress Proxy apply, and deletes `/opt/deployment-backend` including its SQLite state, configuration snapshots and logs. Running it on a host without the old stack changes nothing. `/opt/factory-reservations` is never touched.

**Operator guidance:** no automatic backup is taken. Before the first upgrade, archive anything you need from `/opt/deployment-backend` (its `.data/state` database, configuration snapshots, and logs) because the upgrade deletes that directory. The old `FACTORY_DEPLOYER_VERCEL_PROJECT_ID` and `FACTORY_DEPLOYER_VERCEL_FINGERPRINT` settings are no longer read or removed automatically; retire the external `factory-deployer` Vercel project and its DNS records manually when ready.

<a id="factory-host-state-and-backups"></a>

## Factory Host state and backups

`factory.db` in the Production Factory's `.data/` directory holds the Factory Host's durable state. T3 usage records live beside it in `.data/t3-usage/` ([ADR 0169](../adr/0169-t3-usage-records-stored-on-factory-host.md)). Factory Settings → Backup & Transfer can keep the newest 30 age-encrypted T3 usage snapshots in Google Drive every day at 03:00 UTC, using one shared `drive.file` connection and a dedicated **Software Factory Backups** folder; **Restore T3 usage** validates a Drive or uploaded archive, previews it, pauses usage writes, and replaces the store only after confirmation ([ADR 0172](../adr/0172-off-host-t3-usage-backups-in-google-drive.md)). Keep the recovery passphrase in a password manager, outside the Factory Host. This protects usage records only; full host recovery still needs `factory.db`.

The normal `modal-sandbox state backup` command backs up SQLite and, when `t3-usage/` exists beside `factory.db`, writes a companion `.t3-usage.tar.gz` archive (`.age` when encrypted). Use `--encrypt` for an age-encrypted backup and `modal-sandbox state restore --input <file> --yes` to restore it; `--passphrase-file` or a hidden prompt supplies the passphrase, never a command-line value. A plain backup contains all credentials and warns before writing. Keep encrypted backups outside the Factory Host and keep the decryption identity separately available. See the [Factory State Migration & Backup reference](cli.md).

The retired Automations and Testing features are removed from the Core Factory Stack ([ADR 0225](../adr/0225-retire-automations-and-testing-from-the-core-factory-stack.md)). On the first start of the upgraded backend against an existing `factory.db`, the retirement drops their SQLite tables and deletes `.data/automations/`, `.data/testing-reports/`, `.data/testing-state/`, `automation-worker.heartbeat` and `automation-worker.lock`. The Factory Host deploy script and Local Factory installer remove retired worker containers, run containers labeled `software-factory.automation-run*`, retired images, the `automations.enabled` marker, and the configured Testing Worker host state directory. No automatic backup is taken; run `modal-sandbox state backup` before upgrading if the retired data is still needed.

A Factory Host outage is recovered over SSH or through the VPS provider's console: restore Docker/ingress and start the stack, preserving the data directories. There is no stored accepted-deployment record, deployment controller, or automatic rollback to restore; reintroduce a failed change by deploying a known-good commit with `modal-sandbox infra`. The retired Core Deployment Stack's `/opt/deployment-backend` store is deleted by the upgrade cleanup with no backup (see the operator guidance above).

## Factory Reservations

A reserved operation holds one scope while it changes the Factory Host: `live`, `staging`, or `host`. Production and Preview reservations coexist; a Factory Host reservation conflicts with both. A stale reservation still blocks other work until its previous work is confirmed stopped and it is taken over. The ledger is the standalone host file `/opt/factory-reservations/factory-reservations.sqlite3` (`0700` directory, `0600` files), independent of both factories and the removed Deployment Backend. A fresh host's first guarded command creates it automatically; a command that cannot reach the ledger fails closed.

```bash
modal-sandbox reservation status
modal-sandbox reservation acquire --scope host --purpose "upgrade the factory host"
modal-sandbox reservation renew --ttl-minutes 45
modal-sandbox reservation takeover <reservation-id> --purpose "recover" --confirm-previous-work-stopped
modal-sandbox reservation release
```

A conflicting holder is reported with its id, owner, purpose and heartbeat age; guarded CLI commands exit with status `3`. An unreachable ledger exits with status `1`. Reserve `live` or `staging` for the matching factory and `host` for host-wide work.

## Factory Docs on Vercel

`modal-sandbox infra docs --commit <40-character-commit>` checks out that pinned commit on the Factory Host, runs a strict Zensical build, writes `/deploy-info.json` into `site/`, uploads the prebuilt static deployment to the dedicated Vercel project named by `FACTORY_DOCS_VERCEL_PROJECT_ID`, waits for the deployment to become `READY`, and verifies that `https://docs.<APPS_BASE_DOMAIN>/deploy-info.json` reports the pinned commit. The command uses the shared host-side Vercel connection in the host-service data directory's `factory.db` and runs directly, with no job, reservation or checkpoint. The docs toolchain is in the installed host-service release venv (from `requirements-host.lock`; a host-local invocation uses the active checkout environment). Remote `modal-sandbox infra docs` executes only the installed host-service release and reads `<root>/<role>/current/.env` (set `FACTORY_DOCS_VERCEL_PROJECT_ID` in root `.env` before a `host-service install/update` that installs a release, or edit `<root>/<role>/current/.env` directly for the installed release; a same-version/commit update is unchanged and does not rewrite `.env`); a container-only host refuses with the host-service install message, and a host-local invocation reads the current checkout/root `.env` and local data directory. The project must be disconnected from GitHub; Vercel runs no build. Cloudflare Pages and `sandboxes/scripts/deploy-docs.sh` remain a temporary rollback path; see [deploying documentation](deploying-documentation.md).

## Vercel Factory Dashboard

The single Vercel Factory Dashboard project (`FACTORY_DASHBOARD_VERCEL_PROJECT_ID`) releases from one pinned commit with `modal-sandbox infra dashboards --deploy --commit <sha>`, records an externally made release with `--record`, and verifies production with `--refresh`. The release exports tracked files from the commit and runs `vercel deploy --prod`; the project stays disconnected from GitHub (ADR 0203). The `--status`, `--deploy`, `--record`, `--refresh` and `--recover` options work from the Factory Host or from a factory-repository Development Sandbox through the Factory Host. The Deployment Dashboard and its `deployer` release kind are retired; there is no `--kind` option or deployer input marker. See [Vercel dashboard releases](vercel-dashboards.md).

## Docker Hub environment image publication

The Development Sandbox Environment Image is built once from the Image Manifest and published directly to one public Docker Hub repository, `docker.io/<namespace>/software-factory-environment`, under the tag `env-<fingerprint>` (ADR 0221). Both environment variants share that repository: the default layers and the layers with `modal_tooling` each have their own fingerprint tag. The namespace is `DOCKERHUB_USERNAME` in CI and `DOCKERHUB_OWNER` at runtime, with `youngmahesh` as the public official default, and the Docker Hub repository must remain public. `.github/workflows/openshell-image.yml` (the manually dispatched **Development Sandbox Environment Image** workflow with a `commit` input) and the **environment** job of `.github/workflows/images.yml` both run the shared [environment-image action](https://github.com/YoungMahesh/software-factory/blob/main/.github/actions/environment-image/action.yml).

The current CI authentication contract is:

- CI logs in to `docker.io` with `docker/login-action` using the repository Actions secrets `DOCKERHUB_USERNAME` and `DOCKERHUB_TOKEN`, resolves the reference with `modal-sandbox openshell reference --owner <namespace>` (adding `--layer modal_tooling` for the modal variant), and pushes directly with `docker/build-push-action` to `docker.io/<namespace>/software-factory-environment:env-<fingerprint>` for `linux/amd64`.
- Before building, the action runs `docker manifest inspect` on the resolved reference. When the tag already exists, it stops without pushing and never overwrites the tag or reruns the smoke checks.
- After a new push, the action smoke-checks the pushed Docker Hub image: T3, both startup scripts, the sandbox package, the App Template package, and that the image's default user is uid `1000`.
- There is no GHCR environment image, no mirror, and no Factory Host image publication path; publishing uses only the CI login above.
- The Playwright companion image (ADR 0231) is a second public repository, `docker.io/<namespace>/software-factory-playwright`, under the tag `playwright-<fingerprint>`. The same workflow publishes it through its `playwright` variant, and the action smoke-checks it by launching Chromium. `modal-sandbox openshell reference --owner <namespace> --image playwright` prints its reference. No sandbox pulls it at creation.
- Every launch resolves the fingerprint tag through one anonymous Docker Hub digest lookup in [`sandboxes/shared/image/_registry.py`](https://github.com/YoungMahesh/software-factory/blob/main/sandboxes/shared/image/_registry.py) (`shared.image._registry.published_digest`), then pulls `docker.io/<namespace>/software-factory-environment@sha256:<digest>` on Modal, OpenShell, or Docker Cloud. A launch never builds and fails closed when the tag is missing or the registry cannot answer.
- The **Docker Connection** in **Factory Settings → Connections** is only for Docker Cloud API access: it holds the refreshable Docker OAuth session for sandbox lifecycle, exec, and usage calls, has no publishing PAT field, and is never delivered to a sandbox.

### Operator-run live probe

This procedure is operator-run for future Docker Hub backend changes; recording it here is not a claim that a live probe has passed. Run it on the Factory Host, or from a factory-repository Development Sandbox through the Factory Host (ADR 0220); project and standalone sandboxes are not authorized. The owning repository needs `DOCKERHUB_USERNAME` and `DOCKERHUB_TOKEN` Actions secrets with push access to `docker.io/<namespace>/software-factory-environment`, the repository must be public, and the operator or factory-repository sandbox needs manual workflow dispatch access (`workflow_dispatch` only, ADR 0179). Never place a Docker Hub token in a sandbox, a Connection, a command line, or recorded evidence.

1. **Choose an unpublished fingerprint tag and commit.** Use a full 40-character commit whose `env-<fingerprint>` tag is not yet on Docker Hub. From a clean checkout at that commit, print the expected references with `modal-sandbox openshell reference --owner <namespace>` and `--layer modal_tooling`, and confirm the tag is absent with an anonymous digest lookup or `docker manifest inspect`.
2. **Dispatch the workflow and let CI push and smoke-check.**
   ```bash
   gh workflow run openshell-image.yml -f commit=<40-character-commit>
   ```
   Wait for the run to succeed. The action resolves the Docker Hub reference, logs in with `docker/login-action`, pushes the unpublished fingerprint tag directly to Docker Hub, and smoke-checks the pushed image. A run whose step summary says the tag is already published only exercised the no-overwrite skip, not push or smoke-check; use an unpublished tag.
3. **Resolve the digest anonymously.** Resolve the pushed tag with no Docker Hub login using the same lookup a launch calls (`shared.image._registry.published_digest`) or an unauthenticated `auth.docker.io` pull token and `HEAD` on `registry-1.docker.io/v2/<namespace>/software-factory-environment/manifests/env-<fingerprint>`. Record the returned `sha256:` digest and compare it with the workflow's pushed digest; they must match.
4. **Launch one sandbox from that digest and verify T3 and Workstation Context.** Launch one Development Sandbox through the Factory Host with the launcher at the same commit so its fingerprint tag is the pushed tag, using the same namespace (for example the Dashboard Fresh Launch or `modal-sandbox --remote --backend docker --repo <owner>/<repo>`). A launch from another revision resolves another fingerprint and does not test this image. Confirm the launch resolves the digest anonymously without building and reaches ready, open T3 or confirm its Pairing URL was issued, and inside the sandbox run `modal-sandbox workstation --json` and `check-sf --context` to verify the expected workstation kind/backend, repository, launch commit, and Image Manifest revision ([Workstation Context](../architecture/runtimes.md)). A Docker Cloud launch uses the saved Docker Connection only for Docker Cloud API calls.
5. **Terminate and clean up.** Terminate the sandbox after verification (Dashboard terminate or `POST /api/sandboxes/{sandbox_id}/terminate`; cancel an in-flight Docker Cloud launch with `POST /api/docker-launches/{launch_id}/cancel`) and confirm it is gone from `/api/sandboxes` and Docker Cloud's listing. Record the confirmed operator termination evidence. Keep the published image tag; the workflow never overwrites it.

Required evidence (never token values):

- the full dispatched commit and the workflow run URL or ID, with successful login, push, and smoke-check steps;
- the pushed reference and its `sha256:` digest from the workflow summary;
- the anonymous digest resolution that matches the pushed digest, and confirmation that the tag is anonymously pullable;
- the launch record (launch ID or sandbox ID and ready status) and the Workstation Context / `check-sf --context` fields showing the expected backend, revision, and Image Manifest, with the digest the launch resolved;
- the confirmed termination.

Pass conditions: the pushed reference, workflow digest, anonymous digest lookup, and launch digest all match; the image is anonymously pullable from Docker Hub; the launch succeeds from that digest with T3 and the expected Workstation Context; and the whole flow succeeds with no GHCR environment image or mirror and no Factory Host Docker Connection publishing PAT field or publishing PAT exchange.

## Related decisions

See [ADR 0099](../adr/0099-standalone-dashboard-deployer-and-staging-removal.md), [ADR 0100](../adr/0100-cloudflare-documentation-deployer-and-modal-docs-retirement.md), [ADR 0112](../adr/0112-factory-host-deployment-backend.md), [ADR 0184](../adr/0184-a-staging-factory-runs-beside-the-live-factory.md), [ADR 0185](../adr/0185-factory-host-connection-in-the-factory-dashboard.md), [ADR 0188](../adr/0188-factory-reservations-serialize-live-staging-and-host-work.md), [ADR 0200](../adr/0200-dashboards-use-an-authenticated-host-api-and-saved-provider-snapshots.md), [ADR 0203](../adr/0203-vercel-dashboards-deploy-through-the-vercel-cli.md), [ADR 0212](../adr/0212-staging-factory-deploys-from-the-deployment-dashboard.md), [ADR 0215](../adr/0215-one-click-deploys-the-whole-factory-stack.md), [ADR 0218](../adr/0218-official-release-channel-and-consumer-deployments.md), [ADR 0242](../adr/0242-complete-live-verification-deploys-and-verifies.md), [ADR 0244](../adr/0244-operator-actions-are-approved-once-and-blocked-means-nothing-can-start.md) and [ADR 0247](../adr/0247-remove-the-core-deployment-stack.md).
