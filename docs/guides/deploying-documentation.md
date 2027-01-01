# Building and Deploying Documentation

The Markdown site lives in `docs/`, with navigation and extensions configured by `mkdocs.yml`. Local verification uses Zensical. **Factory Docs** is hosted on a dedicated Vercel project at `https://docs.<APPS_BASE_DOMAIN>`, independently of the Factory Backend. Cloudflare Pages is retained temporarily as the rollback host.

## Install and verify locally

From the factory checkout and its active Python environment:

```bash
python -m pip install -r requirements.txt
zensical build --strict
pytest sandboxes/tests/test_docs.py sandboxes/tests/test_documentation_contracts.py sandboxes/tests/test_documentation_links.py
```

The requirements select `.[dev,docs]`, including pytest, Zensical, MkDocs Material, and Markdown extensions. Fresh Modal launches targeting the Software Factory repository with Modal tooling enabled (the fresh Admin Sandbox default) install these requirements automatically. Snapshot resumption skips dependency installation, so update requirements manually in an existing or resumed sandbox when needed.

```bash
zensical serve
```

This serves a local development preview. The static build output goes to `site/`. The documentation test builds in strict mode when Zensical is on `PATH`; the manually dispatched CI workflow installs the docs extras so this check is exercised. Contract checks cover local links, Markdown links that must stay inside `docs/` for the strict Zensical build, CLI option references, registered MCP tool names, ADR indexing, and Factory Backend API routes.

## One-time Vercel project & DNS setup

Sign in to Vercel under **Factory Settings → Connections → Vercel** and select the team that owns the documentation project. Then:

1. Create one dedicated Vercel project (for example `software-factory-docs`) and leave it disconnected from GitHub. Releases are explicit prebuilt uploads; pushes create no Vercel deployment.
2. Put the project ID in the Factory Host's root `.env` as `FACTORY_DOCS_VERCEL_PROJECT_ID` before a `modal-sandbox host-service install/update` that installs a release; the installer renders it into `<root>/<role>/current/.env`. On an existing host, edit `<root>/<role>/current/.env` directly for the installed release: a `host-service update` resolving the already-active version and commit returns `unchanged` without rewriting `.env`, while installing a release with a different version or commit renders root `.env` again. Remote `modal-sandbox infra docs` executes in that installed host-service release over strict SSH and reads the project ID and `factory.db` from the host-service release/data paths (`<root>/<role>/current/.env` and `<FACTORY_DATA_DIR>/factory.db`); it refuses on a container-only host and never reads `/opt/sandbox-dashboard/.env` or a container mount. A host-local invocation reads the current checkout/root `.env` and its local data directory.
3. Add `docs.<APPS_BASE_DOMAIN>` as a domain on the Vercel project. In Cloudflare DNS, keep the existing Cloudflare Pages project and record available for rollback, but point the explicit `docs` CNAME at the target Vercel recommends for that domain (add any verification record Vercel asks for). Because `*.<APPS_BASE_DOMAIN>` routes to the VPS Host Ingress Proxy, the explicit `docs` record must remain so Cloudflare does not fall through to the VPS wildcard record.
4. Run `modal-sandbox infra docs --commit <40-character-commit>` from the Factory Host or from an Admin Sandbox, then check the published pages, search, assets, and `/deploy-info.json` at `https://docs.<APPS_BASE_DOMAIN>`. The command verifies that `deploy-info.json` reports the pinned commit before it exits successfully.

## Publish Factory Docs

Run the direct CLI command at one pinned commit:

```bash
modal-sandbox infra docs --commit <40-character-commit>
```

The command checks out that commit on the Factory Host (the verified Official Release source archive in Consumer Deployment Mode), runs `zensical build --strict` using the docs toolchain in the installed host-service release venv (from `requirements-host.lock`; a host-local invocation uses the active checkout environment), writes `/deploy-info.json` (`commit`, `commit_short`, `deployed_at`) into `site/`, and stages the complete site as a Vercel Build Output API v3 prebuilt directory (`.vercel/output/config.json` plus `.vercel/output/static/`). It publishes with:

```bash
vercel deploy --prebuilt --prod --yes --no-wait --json --project <project-id> --meta factoryCommit=<commit>
```

It waits for the Vercel deployment to become `READY`, then verifies that `https://docs.<APPS_BASE_DOMAIN>/deploy-info.json` reports the pinned commit. There is no job queue, waiting checkpoint, or Factory Reservation for docs publishing.

From an Admin Sandbox the command reaches the shared host-side **Vercel** connection in `factory.db` by executing the same module in the installed host-service release (`<root>/<role>/current/.venv` with `<root>/<role>/current/.env`) directly over the strict pinned SSH path (`sandbox.host_service._runtime`); a host without the installed host service refuses with the host-service install message (ADR 0248). No Vercel token is copied into the sandbox. The connection module coordinates token refresh with the Factory Backend through a short SQLite lease. Publishing needs `FACTORY_DOCS_VERCEL_PROJECT_ID` in the installed host-service release environment `<root>/<role>/current/.env` (rendered from root `.env` when `host-service install/update` installs a release, or edited directly in the installed release; a same-version/commit update returns `unchanged` and does not rewrite it) and a connected Vercel account in Factory Settings; a host-local invocation reads root `.env`. It no longer requires `CLOUDFLARE_ACCOUNT_ID`, `CLOUDFLARE_API_TOKEN`, `CLOUDFLARE_PAGES_PROJECT`, or `CLOUDFLARE_PAGES_BRANCH`.

## Temporary Cloudflare Pages rollback

`sandboxes/scripts/deploy-docs.sh` remains as a manual rollback path to the old Cloudflare Pages project. It uses `CLOUDFLARE_ACCOUNT_ID`, `CLOUDFLARE_API_TOKEN`, and the optional `CLOUDFLARE_PAGES_PROJECT` (default `modal-sandboxes-docs`) and `CLOUDFLARE_PAGES_BRANCH` (default `main`) from root `.env`.

```bash
./sandboxes/scripts/deploy-docs.sh
```

The script builds with `--strict`, writes `site/deploy-info.json`, and uploads `site/` with Wrangler. Node.js is needed for the `npx wrangler` fallback when Wrangler is not installed. This path is not the default hosting path; it exists only while the Cloudflare Pages rollback surface is kept.

Publishing is separate from local verification. The manually dispatched (`workflow_dispatch`) [CI workflow](https://github.com/YoungMahesh/software-factory/blob/main/.github/workflows/docs.yml) builds and checks documentation without publishing it.

Related decisions: [ADR 0068](../adr/0068-migrate-documentation-generator-to-zensical.md), [ADR 0100](../adr/0100-cloudflare-documentation-deployer-and-modal-docs-retirement.md) (amended 2026-12-15 for Vercel hosting), [ADR 0200](../adr/0200-dashboards-use-an-authenticated-host-api-and-saved-provider-snapshots.md) (shared host-side Vercel connection), and [ADR 0247](../adr/0247-remove-the-core-deployment-stack.md) (direct `infra docs` command).
