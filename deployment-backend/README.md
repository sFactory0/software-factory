# Deployment Backend on the Factory Host

This Compose project runs at `/opt/deployment-backend`, independently of the
Factory Backend, hosted dashboards, and Resource Plane. It is part of the **Core
Deployment Stack**; the Factory Backend, Vercel-hosted Factory Dashboard, both
Development Sandbox Environment Image variants, and the apex and `api.` Host
Ingress Proxy routes form the **Core Factory Stack**. The Deployment Dashboard
is hosted on Vercel at `deploy.<APPS_BASE_DOMAIN>`; there is no Factory Host
dashboard web fallback. The API listens on the private
Docker network at `deployment-backend-api:8000` and on host loopback at
`127.0.0.1:18001`. Do not publish that port on a public interface.

## Bootstrap and upgrade

Use the existing `FACTORY_HOST_SSH_HOST`, `FACTORY_HOST_SSH_USER`,
`FACTORY_HOST_SSH_PORT`, and `FACTORY_HOST_SSH_KEY` settings in the root
Bootstrap Configuration. Then run `modal-sandbox infra
deployment-backend bootstrap` in Source Deployment Mode, or use
`modal-sandbox onboard` for Consumer Deployment Mode
(`FACTORY_DEPLOYMENT_CHANNEL=official-release`), which verifies an Official
Release manifest, source archive, and anonymous digest-pinned GHCR images
without GitHub or GHCR credentials. Bootstrap installs Compose files and writes a
mode 0600 `.env` using the root shared Basic Auth credentials and verified,
pinned images. Keep job execution disabled until configuration snapshots and
state have been imported and validated. Routine upgrades run from **Factory
Settings → Deployment → Deploy Core Deployment Stack** in the Factory Dashboard
([ADR 0215](../docs/adr/0215-one-click-deploys-the-whole-factory-stack.md)),
available only with a saved Factory Host connection and no active deployment
job. The Factory Backend uses the saved connection to stage pinned files and
start the fixed detached host-side upgrade script (`deployment-backend/deployment-stack.sh`), which replaces and verifies
Deployment Backend only; the Factory Backend releases and verifies the Vercel
Deployment Dashboard through the existing host Vercel routes and persists its
`deployer` input marker with the saved release. The stack keeps admission closed
through replacement and verification, restores the previous Deployment Backend
files and images on failure, and reports a Vercel failure as partial with retry
only when the host stack is healthy and compatibility is proven.
`modal-sandbox infra deployment-backend upgrade` remains for first installation
and recovery, `modal-sandbox infra dashboards` releases or verifies the Vercel
dashboards manually, and `modal-sandbox infra deployer` is retired and refused
with guidance; upgrade checks refuse active jobs. Fresh-host commissioning is
CLI-bootstrapped before either button is available.

The API receives shared HTTP authentication, optional non-secret `GH_ORG_NAME`
(rendered into `.env` by bootstrap and upgrade in Source Deployment Mode, where
it is required; Consumer Deployment Mode needs no organization or GitHub
credential), `FACTORY_DEPLOYMENT_CHANNEL` with optional
`FACTORY_RELEASE_MANIFEST_URL`, the SQLite state volume, and the protected
snapshot directory. It holds no GitHub credential: `GET /api/commits` serves the
saved Commit Comparison from `.data/state/commit-comparison.json`, and only
`POST /api/commits/refresh` calls GitHub's unauthenticated REST API for
`${GH_ORG_NAME}/software-factory`, once for `main` and once per Deploy Kind.
In Consumer Deployment Mode with `GH_ORG_NAME` unset, Commit Comparison refresh
reports that it is not configured while deployments continue normally. That file is disposable (a lost file costs one
refresh), so it stays outside the deployment SQLite database and backups.
Workers receive the configuration snapshots they execute. The API mounts the same
snapshot directory so `POST /api/config/connection` can merge a Factory Host
connection activated in Factory Settings into the active snapshot; it receives the
SSH material only in that authenticated request and holds no Docker socket or other
host-management credentials. The `docs-worker` alone also mounts
`/opt/sandbox-dashboard/.data` (moving to `/opt/factory-production/.data` at the #765 Production cutover) at `/factory-state` and sets `FACTORY_STATE_DB_PATH`
to its `factory.db`, so Factory Docs can read and refresh the shared Vercel
connection while the Factory Backend is stopped. No Vercel token is copied into a
snapshot.

## Operations

`modal-sandbox deployment status|pause|resume|refresh-config|backup|restore|import|recover`
operates the installed host stack over SSH. Use `--local-dir` for an isolated
local installation. Configuration changes take effect only after explicit
`refresh-config`; each job remains bound to its immutable snapshot. Back up
with `deployment backup /secure/path/backup.age --recipient age1...`; restore
with `deployment restore /secure/path/backup.age --identity /secure/path/key.txt`.
Keep the age identity separately available. `import` takes a validated archive
and activates a fresh host configuration from `--env-file`. Restore and import
keep job execution disabled pending deliberate validation and enablement.
Recovery requires `deployment recover KIND JOB_ID --outcome VERIFIED_OUTCOME`;
for Factory Docs, inspect the Vercel deployment and the public
`https://docs.<APPS_BASE_DOMAIN>/deploy-info.json` (or the temporary Cloudflare
Pages host during rollback) before selecting `published` or `not_published`. For
the Preview Factory, select `finalized` only when its public health reports the
pinned commit, and `failed` only when it reports another healthy commit.

If the Factory Host is unavailable, use SSH or the VPS provider console to
inspect `/opt/deployment-backend`, `.data/state`, and `.data/snapshots`. Start
only this Compose project with `docker compose --env-file .env -p
deployment-backend -f compose.yml up -d`; do not delete state or snapshots to
clear an interrupted job. Use the recovery command reported by status to
inspect the target and reconcile its recorded checkpoints before resuming work.

## Images

The image workflow publishes separate API and worker images. Selective factory
builds tag each image by a fingerprint of its declared inputs and again on the
next change build only missing components; one-click Core Factory Stack and
Core Deployment Stack deployments pin the resolved digest and record the
original source commit as provenance (ADR 0215).
The worker image includes Python, Node.js 24, the Vercel CLI, Wrangler
(temporary Cloudflare Pages rollback), Git, SSH, age, and Zensical for Factory
Docs jobs. It uses the project's locked tool versions where available; update
this image only through the repository image workflow.
