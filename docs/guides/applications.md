# Application Creation and Deployment

`create-app` materializes the canonical `app-template/` blueprint into an independent application repository. It supports a Next.js 16 web app, optional Expo mobile client, Drizzle database setup, Better Auth, the factory's released packages (`@repo/web`, `@repo/styling`, `@repo/db`, `@repo/auth`), and allowlisted agent skills.

## Local scaffolding

Install the factory CLI, Git, Node.js, and pnpm. The generated package manifest declares Node.js 20+ and pnpm 12.25.1; ensure your Node version also meets the generated Next.js package's requirements. Sandbox base images include Node.js 24 and pnpm.

```bash
# A web demo without database or authentication setup.
create-app my-demo --no-db --no-auth -y
cd my-demo
pnpm dev
```

For a full-stack application, `create-app my-app` prompts on an interactive terminal when no option flags are supplied. Defaults enable the database, authentication, skills, installation, and Git; mobile is opt-in. `-y` selects defaults without prompts. Git commit creation requires configured authorship.

```bash
create-app my-app --mobile-app -y
# Inside an empty standalone sandbox workspace:
create-app . -y
```

### Factory packages

A scaffolded app owns only its starter pages, its own tables and a few glue files (the database setup, the auth setup, the route files that re-export factory handlers and the migrate script), which `create-app` writes once. Everything the factory owns arrives as packages: `create-app` writes each adopted package as a dependency of `apps/web` under an `@repo/*` alias, and `pnpm install` downloads it from the factory repository's GitHub Releases ([ADR 0141](../adr/0141-factory-packages-are-distributed-as-release-tarballs.md)). There is no registry, no `.npmrc` and no token; the URLs and versions are computed from `app-template/features.json`, and `pnpm-lock.yaml` records the URL and a `sha512` of each tarball.

| Option | Adopts | Package |
| :--- | :--- | :--- |
| always | `web`, `styling` | `@repo/web`, `@repo/styling` |
| `--db` (default) | `database` | `@repo/db` |
| `--auth` (default with `--db`) | `auth` | `@repo/auth` (requires `--db`: authentication persists to the database) |
| `--mobile-app` | `mobile` | `@repo/web` and `@repo/styling` in `apps/mobile` |
| `--skills` (default) | `agent-skills` | none |

The `Dockerfile`, `.dockerignore`, `docker-compose.yml`, `pnpm-workspace.yaml`, `docker-compose.db.yml` and `apps/web/drizzle.config.ts` are the packages' payload files. They are written from the App Template's own packages first, so the project is complete before any download, and after a successful install `create-app` runs the payload sync against the installed packages, which wins if a file differs. Run `modal-sandbox projects sync <app> --check` at any time to confirm the files still match. Do not edit them: per-project differences come from environment variables only. `docker-compose.yml` is portable ([ADR 0144](../adr/0144-a-factory-project-carries-a-portable-core-and-runs-without-the-factory.md)): it runs on any Docker host, with no external network, no certificate mount and no container name, and what only the Factory Host needs is added by `deploy-app` (see [Deploy or redeploy](#deploy-or-redeploy)). The web app is named `<app>-web`, because `@repo/web` is the factory's package.

When github.com cannot be reached, or `pnpm install` fails, `create-app` still writes a complete local scaffold and says so: it prints that github.com cannot be reached (the packages are GitHub Release tarballs, with no registry and no token), that the dependencies are not installed, and the commands to finish: `pnpm install`, then `modal-sandbox projects sync <app>`. The scaffold has no lockfile until that install succeeds.

Local services: `docker compose -f docker-compose.db.yml up -d --wait` starts PostgreSQL 16 on `127.0.0.1:5432`, which the default `DATABASE_URL` in `.env` names. To run the app itself in Docker against that database, run both files as one Compose project with `docker compose -f docker-compose.yml -f docker-compose.db.yml up -d --build --wait` and use `DATABASE_URL=postgres://postgres:postgres@database:5432/app` (the service name `database`: `localhost` inside a container is the container); `docker compose -f docker-compose.yml -f docker-compose.db.yml --profile migrate run --rm migrate` applies the migrations first. `.env.example` and the header of `docker-compose.yml` say the same. The app is then at `http://127.0.0.1:3000`: the file publishes `web` on the loopback address only, so it is not exposed to your network, and `WEB_PORT` changes the host port. `pnpm db:generate` writes the project's own migrations to `apps/web/drizzle`, and `pnpm --filter ./apps/web db:migrate` applies the factory's migrations first and then the project's. With `--auth`, `.env` has an empty `SIGNUP_ALLOWLIST`, which refuses every sign-up until you list the emails that may register.

Configure `DATABASE_URL` before using database-backed features. The generated app loads app-local and repository-root `.env` values. `--no-install` skips dependency installation. `--force` permits an existing nonempty destination; inspect that directory before using it. See the [CLI option reference](cli.md#application-scaffolding-create-app).

The template directory is a blueprint excluded from the factory pnpm workspace. Build and run the generated application in its destination, rather than running pnpm against `app-template/` itself. Sandboxes receive a copy of the blueprint at `/opt/app-template`.

The App Template has its own `app-template/VERSION` (`2.0.0`: the starter now depends on the released packages instead of copying them); publish each immutable release with a matching `app-template/v<VERSION>` Git tag. The tree attestation covers the starter content only: `packages/`, `integration/`, `scripts/` and `features.json` are not part of it, so changing a package does not make a published template release look modified. When `create-app --github` creates a new GitHub repository, it registers that repository as a Factory Project. Existing repositories remain unregistered until connected individually with `modal-sandbox projects connect <repo>`. For a connected repository, create-app records the locally verified features (`web`, `styling` and, as selected, `mobile`, `agent-skills`) with its Feature Version and the pushed commit, in one write, only when the starter matches its tag and dependency installation, the payload-file check, `pnpm typecheck`, `pnpm build`, `pnpm test`, installed package versions and URLs, and the pushed default-branch revision are verified. Database and authentication stay unrecorded until their staging connection verifies: after provisioning staging resources, run the printed `modal-sandbox projects verify my-app auth database` command from an operator machine or Factory Host with deploy credentials, never from the project sandbox (omit `auth` when it was not selected). Even `--deploy` alone does not record them. A legacy `app-template` entry in an existing manifest is left unchanged; run `modal-sandbox projects migrate-manifests` for it. Failed Central Config Store writes leave a retry receipt; run the printed `modal-sandbox projects retry <receipt>` command to retry the inventory update alone. `create-app` returns status 2 when project work succeeds while inventory is pending.

## Optional cloud wiring

| Action | Prerequisites |
| :--- | :--- |
| Create/push GitHub repository | `GH_TOKEN` with repository creation/push access, `GH_ORG_NAME` or explicit owner in `--repo-name`, and Git authorship |
| Provision PostgreSQL or S3 | Deployed Resource Plane and `RESOURCE_PLANE_DOMAIN`; `RESOURCE_PLANE_ADMIN_TOKEN` is available on the Factory Host and in sandboxes launched for the `software-factory` repository |
| Launch development sandbox | Authenticated Modal client using the selected Modal Profile, launch-host SSH public-key file, and GitHub access to the pushed repository |
| Deploy a Hosted App | Deployment host SSH key, VPS Docker, Caddy wildcard ingress, and the configuration described below |

```bash
create-app my-app --cloud -y
create-app my-mobile-app --cloud --mobile-app --provision-s3 -y
```

`--cloud` enables GitHub repository creation, database provisioning when the database overlay is enabled, and launching a T3 sandbox. S3 and production deployment remain opt-in. Provisioning happens after the repository is pushed and connected, and stores Resource Plane credentials only in `staging.env`; the generated `.env` keeps its localhost Postgres and SeaweedFS values. `create-app` provisions only database and object storage. If auth was selected, the agent hands the operator the exact `modal-sandbox projects provision <repo> auth --signup-email <email>` command to run on the Factory Host or in a `software-factory` sandbox. Each operation can also be selected independently with `--github`, `--provision-db`, `--provision-s3`, `--launch`, or `--deploy`.

Cloud operations execute in sequence and are not one transaction. If a later step fails, inspect resources already created before retrying. `--launch` can target an existing repository with `--repo-name owner/name`; push the scaffolded files there before relying on that repository as the launch source.

The launched sandbox and any Hosted App have separate lifetimes. CLI scaffolding and cloud wiring do not create a Builder Workspace record; that identity belongs to the dashboard Builder workflow.

## Prepare VPS deployment

Run `deploy-app` from the deployment host with the explicit VPS SSH key. A developer working in a sandbox can push code and vault updates, then deploy that repository from the host. The factory checkout's `.env` supplies deployment settings:

```env
RESOURCE_PLANE_SSH_HOST=203.0.113.10
RESOURCE_PLANE_SSH_USER=root
RESOURCE_PLANE_SSH_KEY=.secrets/resource_plane_ssh
APPS_BASE_DOMAIN=apps.example.com
CLOUDFLARE_DNS_API_TOKEN=your-dns-token
```

Use a VPS user with access to `/root/<repo-name>`, Docker, and `/opt/caddy`. Configure the apex and wildcard DNS records for the base domain to point at the VPS, and allow Caddy's public HTTPS ingress. Bootstrap infrastructure and wildcard ingress using the [Resource Plane deployment guide](resource-plane-deployment.md):

```bash
modal-sandbox infra deploy
modal-sandbox infra caddy --bootstrap --wildcard
```

The token must permit DNS changes for the relevant Cloudflare zone. Caddy stores it at `/opt/caddy/.env`, excluded from Central Config Store (`config/caddy/`) backups. The wildcard certificate covers the configured base domain and its immediate subdomains: `modal-sandbox infra dashboard` serves the production Next.js Factory Dashboard from `https://<APPS_BASE_DOMAIN>` while routing `/launch`, `/snapshot`, `/health`, `/api/version`, `/api/codex/profiles`, `/api/claude/profiles`, `/api/codex-admin/sandbox/{reserve,bind,release}`, `/api/claude-admin/sandbox/{reserve,bind,release}`, and `/api/internal/maintenance/*` to `factory-backend:8000` on the Factory Host, `modal-sandbox infra caddy --wildcard` routes Resources Dashboard on `https://resources.<APPS_BASE_DOMAIN>`, `modal-sandbox infra deployer` serves the standalone Deployment Dashboard on `https://deploy.<APPS_BASE_DOMAIN>`, and `<repo-name>.<APPS_BASE_DOMAIN>` routes Hosted Apps reusing that certificate (`deploy`, `docs`, and `resources` are reserved subdomains under `APPS_BASE_DOMAIN`, with `docs.<APPS_BASE_DOMAIN>` serving Factory Docs on Cloudflare Pages).

## Deploy or redeploy

```bash
# Transfer a local generated app.
deploy-app ./my-app

# Pull committed source and vault configuration from GitHub on the deployment host.
deploy-app --repo my-org/my-app --branch main

# Choose another hostname and back up the resulting proxy configuration.
deploy-app ./my-app --subdomain preview --sync
```

Both modes deploy to `/root/<repo-name>` by default, build the app's `docker-compose.yml`, and run `<app-slug>-web` on `dbhost-network`. The project's compose file is portable and names none of that: the command writes the **Host Overlay**, `docker-compose.factory-host.yml`, beside the project's files on the host on every deploy and passes `-f docker-compose.yml -f docker-compose.factory-host.yml` to every compose command it runs (build, the `migrate` run, start, the readiness and log commands, and `down`). The overlay is the factory's own template (`sandboxes/sandbox/app_deploy/_compose.py`), is never committed to the project, holds no secret, and joins the external `dbhost-network`, mounts `./.certs` and sets `RESOURCE_PLANE_CA_CERT`, names the container `APP_CONTAINER_NAME`, and removes the loopback port the portable file publishes (`ports: !reset []`: Hosted Apps share the machine, and the ingress proxy reaches the container by name). A project still on the `web` 1.0.0 compose file, which declares the same names itself, deploys unchanged because Compose merges them. The command stages the Resource Plane CA when available, rewrites container CA paths, sets the public web/mobile URLs, runs the compose `migrate` service when `docker-compose.yml` defines it (otherwise only when `apps/web/drizzle` holds top-level `.sql` files), starts the container, checks readiness, and activates a Caddy snippet at `/opt/caddy/conf/apps/<app-slug>.caddy`.

Local mode starts with the remote `.env` and overlays the local `.env`; a local `.env.example` is only a fallback when no other environment is available. GitHub mode overlays resolved vault values onto the existing remote environment. Review credentials before deployment: example placeholders are not production configuration. Every skipped migration step prints one line saying why. `--skip-migrate` skips the migration step; it does not make source or database changes reversible.

Use the same command to redeploy. To roll source back, check out the desired source locally and redeploy that directory, or point GitHub mode at a branch containing the desired version. Database schema/data rollback must be handled separately.

## Ownership and recovery

Hosted App ownership is tracked independently of Builder Workspace records and sandbox lifetime. Deploy and teardown serialize mutations with a VPS deployment lock and ownership records under `/opt/caddy/.factory-apps/`. The command checks repository identity, existing container labels, and route ownership before mutation. It refuses conflicting ownership, unverifiable legacy directories, and hostnames already assigned to another app. `--subdomain` can resolve a hostname conflict, but cannot bypass an app-name ownership conflict; use a distinct repository name when separate apps would produce the same slug.

Caddy changes use validation, a lock, and a recovery journal at `/opt/caddy/.factory-ingress-pending`. A failed activation attempts to restore the previous configuration. After an interrupted update, the next mutating ingress operation retries recovery before applying changes. Preserve pending files if recovery reports a failure. A successful route rollback does not roll back source transfers, builds, or database migrations from earlier deployment steps.

For troubleshooting, inspect the app stack and proxy on the VPS:

```bash
cd /root/my-app
docker compose -p my-app ps
docker compose -p my-app logs --tail=100
cd /opt/caddy
docker compose logs --tail=100
```

## Stop or remove an app

```bash
# Stop containers and remove the public Caddy route; retain source and .env.
deploy-app down my-app

# Also remove the remote app directory and release its ownership record.
deploy-app down my-app --purge
```

`down` passes the same `-f docker-compose.yml -f docker-compose.factory-host.yml` as the deploy, and writes the Host Overlay first when an app deployed before the overlay existed has none on the host. These commands do not delete Resource Plane databases, S3 buckets, GitHub repositories, or vault files. Caddy Store backups preserve ingress declarations rather than app source or database contents. See the [CLI reference](cli.md#deploying-hosted-apps-deploy-app) for connection overrides and flags.
