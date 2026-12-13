# Application Creation and Deployment

`create-app` materializes the canonical `app-template/` blueprint into an independent application repository. It supports a Next.js 16 web app, optional Expo mobile client, Drizzle database setup, Better Auth, the factory's released packages (`@repo/web`, `@repo/styling`, `@repo/db`, `@repo/auth`), and allowlisted agent skills.

## Local scaffolding

Install the factory CLI, Git, Node.js, and pnpm. The generated package manifest permits Node.js 20.9+ and pins pnpm 12.25.1; ensure your Node version also meets the generated Next.js package's requirements. Sandbox base images and the App Template's web payload Dockerfiles use Node.js 24, with the Dockerfile major derived from `sandboxes/shared/image/manifest.yaml`.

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

The `Dockerfile`, `.dockerignore`, `docker-compose.yml`, `pnpm-workspace.yaml`, `.github/workflows/factory-image.yml`, `docker-compose.db.yml` and `apps/web/drizzle.config.ts` are the packages' payload files. They are written from the App Template's own packages first, so the project is complete before any download, and after a successful install `create-app` runs the payload sync against the installed packages, which wins if a file differs. Run `modal-sandbox projects sync <app> --check` at any time to confirm the files still match. Do not edit them: per-project differences come from environment variables only. `docker-compose.yml` is portable ([ADR 0144](../adr/0144-a-factory-project-carries-a-portable-core-and-runs-without-the-factory.md)): it runs on any Docker host, with no external network, no certificate mount and no container name, and what only the Factory Host needs is added by `deploy-app` (see [Deploy or redeploy](#deploy-or-redeploy)). The web app is named `<app>-web`, because `@repo/web` is the factory's package.

When github.com cannot be reached, or `pnpm install` fails, `create-app` still writes a complete local scaffold and says so: it prints that github.com cannot be reached (the packages are GitHub Release tarballs, with no registry and no token), that the dependencies are not installed, and the commands to finish: `pnpm install`, then `modal-sandbox projects sync <app>`. The scaffold has no lockfile until that install succeeds.

Local services: `docker compose -f docker-compose.db.yml up -d --wait` starts PostgreSQL 16 on `127.0.0.1:5432`, which the default `DATABASE_URL` in `.env` names. To run the app itself in Docker against that database, run both files as one Compose project with `docker compose -f docker-compose.yml -f docker-compose.db.yml up -d --build --wait` and use `DATABASE_URL=postgres://postgres:postgres@database:5432/app` (the service name `database`: `localhost` inside a container is the container); `docker compose -f docker-compose.yml -f docker-compose.db.yml --profile migrate run --rm migrate` applies the migrations first. `.env.example` and the header of `docker-compose.yml` say the same. The app is then at `http://127.0.0.1:3000`: the file publishes `web` on the loopback address only, so it is not exposed to your network, and `WEB_PORT` changes the host port. `pnpm db:generate` writes the project's own migrations to `apps/web/drizzle`, and `pnpm --filter ./apps/web db:migrate` applies the factory's migrations first and then the project's. With `--auth`, `.env` and `.env.example` set `SIGNUP_OPEN=true` and leave `SIGNUP_ALLOWLIST` empty, so local development accepts any email. New staging configuration is open by default too; choose `SIGNUP_OPEN=false` and list the emails that may register in `SIGNUP_ALLOWLIST` when closed access is wanted ([ADR 0178](../adr/0178-staging-sign-up-is-open-by-default.md)).

Configure `DATABASE_URL` before using database-backed features. The generated app loads app-local and repository-root `.env` values. `--no-install` skips dependency installation. `--force` permits an existing nonempty destination; inspect that directory before using it. See the [CLI option reference](cli.md#application-scaffolding-create-app).

The template directory is a blueprint excluded from the factory pnpm workspace. Build and run the generated application in its destination, rather than running pnpm against `app-template/` itself. Sandboxes receive a copy of the blueprint at `/opt/app-template`.

The App Template has its own `app-template/VERSION` (`2.0.0`: the starter now depends on the released packages instead of copying them); publish each immutable release with a matching `app-template/v<VERSION>` Git tag. The tree attestation covers the starter content only: `packages/`, `integration/`, `scripts/` and `features.json` are not part of it, so changing a package does not make a published template release look modified. When `create-app --github` creates a new GitHub repository, it registers that repository as a Factory Project. Existing repositories remain outside the factory until adopted individually with `modal-sandbox projects connect <repo>`. For a connected repository, create-app records the locally verified features (`web`, `styling` and, as selected, `mobile`, `agent-skills`) with its Feature Version and the pushed commit, in one write, only when the starter matches its tag and dependency installation, the payload-file check, `pnpm typecheck`, `pnpm build`, installed package versions and URLs, and the pushed default-branch revision are verified. A later `projects verify` re-checks `mobile` and `agent-skills` from their registry presence markers, so a recorded package-less feature has a supported completion path too. Database and authentication stay unrecorded until their staging connection verifies: after provisioning staging resources, run the printed `modal-sandbox projects verify my-app auth database` command with deploy credentials from your operator machine, Factory Host, or a sandbox launched for the factory repository; project sandboxes are refused (omit `auth` when it was not selected). Verification does not run project tests, the Clean-Room Run is frozen by [ADR 0144](../adr/0144-a-factory-project-carries-a-portable-core-and-runs-without-the-factory.md), and Docker is no longer required. Even `--deploy` alone does not record them. A legacy `app-template` entry in an existing manifest is left unchanged; run `modal-sandbox projects migrate-manifests` for it. Failed Project Store writes leave a retry receipt; run the printed `modal-sandbox projects retry <receipt>` command to retry the inventory update alone. Project records live in the Factory Host's `factory.db`; run `modal-sandbox projects import` once on an existing host to copy the old `projects/`, `env/`, and `decisions/` files from the Central Config Store. `create-app` returns status 2 when project work succeeds while inventory is pending.

## Optional cloud wiring

| Action | Prerequisites |
| :--- | :--- |
| Create/push GitHub repository | `GH_TOKEN` with repository creation/push access, `GH_ORG_NAME` or explicit owner in `--repo-name`, and Git authorship |
| Provision PostgreSQL or S3 | Deployed Resource Plane and `RESOURCE_PLANE_DOMAIN`; `RESOURCE_PLANE_ADMIN_TOKEN` is available on the Factory Host and in sandboxes launched for the `software-factory` repository |
| Deploy a Hosted App | Deployment host SSH key, VPS Docker, Caddy wildcard ingress, and the configuration described below |

```bash
# Create/push the repository and provision its staging database.
create-app my-app --github --provision-db -y

# Add an S3 bucket and the Expo mobile client.
create-app my-mobile-app --github --provision-db --provision-s3 --mobile-app -y
```

`--github` creates and pushes the repository and enrolls it as a Factory Project. `--provision-db` and `--provision-s3` require it and store Resource Plane credentials only in `staging.env`; the generated `.env` keeps its localhost Postgres and SeaweedFS values. `create-app` provisions only database and object storage. If auth was selected, run `modal-sandbox projects provision <repo> auth` through the Project API; staging sign-up is open by default under ADR 0178, and `--no-signup-open` with `--signup-email` restricts it. `create-app` never launches a sandbox. The [`create-project` skill](https://github.com/YoungMahesh/software-factory/blob/main/sandboxes/shared/skills/create-project/SKILL.md) creates a registered private repository and starts a local preview by default; scaffold-only mode is for an explicit files-only request. It checks GitHub, Git authorship, and Docker when the selected features need a database before writing files, and the generated project `README.md` contains feature-aware local startup, migration, modification and deployment guidance. A database-backed preview requires Docker, so use a VM Sandbox or a machine with Docker. The skill uses `deploy-project` for guided hosting because `create-app --deploy` is a direct lower-level deploy that skips `projects verify`.

Cloud operations execute in sequence and are not one transaction. If a later step fails, inspect resources already created before retrying. When the scaffold was committed but the GitHub repository creation, push, or registration failed, run `create-app <name> --github --resume -y`: it verifies and reuses that committed checkout and repeats only the push and registration, without regenerating or committing project files. Commit or discard any uncommitted changes first.

The `create-project` shared skill guides an agent through the description-to-resources confirmation and these commands. The Dashboard Builder owns the separate sandbox/chat/preview workflow; CLI scaffolding and cloud wiring do not create a Builder Workspace record.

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
# Pull committed source and environment configuration from GitHub on the deployment host.
deploy-app --repo my-org/my-app --branch main

# Choose another hostname and back up the resulting proxy configuration.
deploy-app --repo my-org/my-app --branch main --subdomain preview --sync
```

Deploys use GitHub only. The repo owner defaults to `GH_ORG_NAME`; `--repo` accepts `<name>` or `<owner>/<name>`, and `--branch` selects the branch. A positional directory is refused; push the source and deploy it with `--repo`. By default the deploy resolves that branch's full commit SHA, waits up to 15 minutes for its `ghcr.io/<owner>/<repo>:<sha>` image, then pulls and starts it without building on the Factory Host. The factory-owned `.github/workflows/factory-image.yml` payload builds the Dockerfile's `runner` target on default-branch pushes. Next's bundled `@vercel/nft` traces the migration script's runtime files; the factory migration SQL and project SQL folder are included explicitly. On a measured real app, the runner is 334 MB uncompressed (80.9 MB from `docker save | gzip -1`), compared with 1.15 GB (236.4 MB from the same command) when all workspace dependencies were copied. Run `modal-sandbox projects sync` to install the workflow; `--build-on-host` keeps the host-build path available when CI or GHCR cannot be used. Deployments go to `/root/<repo-name>` by default and run `<app-slug>-web` on `dbhost-network`. The Host Overlay adds the same `APP_IMAGE` to `web` and `migrate`, joins the external network, mounts `./.certs`, names the container and removes the loopback port. GHCR credentials are transferred in a protected temporary file, used for `docker login --password-stdin`, then removed. The command sets public URLs at runtime, runs migrations from the same runner image, starts the container, checks readiness, and activates a Caddy snippet at `/opt/caddy/conf/apps/<app-slug>.caddy`. After readiness succeeds, it removes unused tags for this app's GHCR repository and `<app-slug>-web:local`; the running image, the image that was running before the deploy, and images used by any container are kept. Cleanup failures print a warning without failing the deploy.

GitHub mode overlays resolved vault values onto the existing remote environment. Review credentials before deployment: example placeholders are not production configuration. Every skipped migration step prints one line saying why. `--skip-migrate` skips the migration step; it does not make source or database changes reversible.

Use the same command to redeploy. To roll back the app image, deploy an earlier GitHub ref whose image is still retained; `deploy-app --commit <40-character-sha>` pins the deployment to that exact commit. The compose source is checked out from that ref too. Database schema/data rollback must be handled separately. CI cleanup keeps the newest 10 image versions, and the host keeps the running image plus the image from immediately before the last successful deploy. An older image may need to be rebuilt before rollback.

## Vercel hosting

A Factory Project can deploy its web app to Vercel instead of the Factory Host ([ADR 0196](../adr/0196-vercel-hosting-deploys-only-when-requested.md)). Commits, pull requests, and merges start no Vercel build; the operator deploys one selected commit from the Factory Dashboard.

1. In **Factory Settings → Integrations → Connections → Vercel**, click **Sign in to Vercel** and approve the code on Vercel's page. The Factory Host keeps the tokens; the browser never receives them. Choose the personal account or team whose projects you use.
2. Import the repository on Vercel first, so a Vercel project linked to that GitHub repository exists. The Factory does not create Vercel projects.
3. On the project's page under **Projects**, choose the Vercel project in **Vercel hosting** and click **Link project**. The link is stored at `projects/<repo>/vercel.yml` in the Project Store.
4. Click **Disable automatic deployments**. The Factory commits `vercel.json` with `"git": {"deploymentEnabled": false}` to the production branch and removes the unused `.github/workflows/factory-image.yml`. A push after this point creates no Vercel build. `modal-sandbox projects sync` can restore the workflow; run the action again if that happens. `projects verify` treats that one file as optional for a Vercel-hosted project, so its payload check still passes.
5. Choose a commit and click **Deploy to Vercel**. This creates one production deployment pinned to that commit. The panel shows its URL, state, and commit, with **Refresh** and **Cancel**.

`modal-sandbox projects verify` still runs the gate and records features for a Vercel-hosted project, but reports `deploy` and `health` as skipped and does not require the Factory Host SSH key. Read the result back with `modal-sandbox projects status <repo>` on the Factory Host or in the Dashboard: it reports the deployed commit, Vercel state (`pending` while queued or building, `degraded` on a failed build or health check), the deployment URL, and, once ready, `/api/health` with the recorded features' required checks. Migrations are not run by Vercel: when the project records `database` or `auth`, apply the project's migrations against the staging database before expecting the database check to be `ok`. Rollback is deploying an earlier commit. The link and deployment history live on the Factory Host; disconnecting Vercel keeps them but blocks new deployments until you reconnect. Vercel Hobby is for personal, non-commercial use and its Git deployment path excludes private organization repositories; confirm the plan fits before relying on it.

## Ownership and recovery

Hosted App ownership is tracked independently of Builder Workspace records and sandbox lifetime. Deploy and teardown serialize mutations with a VPS deployment lock and ownership records under `/opt/caddy/.factory-apps/`. The command checks repository identity, existing container labels, and route ownership before mutation. It refuses conflicting ownership, unverifiable legacy directories, and hostnames already assigned to another app. `--subdomain` can resolve a hostname conflict, but cannot bypass an app-name ownership conflict; use a distinct repository name when separate apps would produce the same slug.

The commit and CI image checks finish before the host ownership claim is made. Once host mutation begins, a failed deploy keeps its claim for a safe retry. Retry the same branch/ref after fixing the failure, or use `--build-on-host` if CI or GHCR is unavailable.

When a GitHub deployment finds a non-empty host directory without `.git`, it adopts that directory only when its Hosted App ownership record verifies the same owner, repository and app slug. The deployment clones the requested branch, carries over `.env` and `.certs/`, and moves the original directory to `<directory>.before-git-adoption` (or a unique suffixed name if needed). Keep that copy until the app is confirmed healthy; the operator may then delete it.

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
