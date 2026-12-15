# Building and Deploying Documentation

The Markdown site lives in `docs/`, with navigation and extensions configured by `mkdocs.yml`. Local verification uses Zensical. **Factory Docs** is hosted on a dedicated Vercel project at `https://docs.<APPS_BASE_DOMAIN>`, independently of the Factory Backend. Cloudflare Pages is retained temporarily as the rollback host.

## Install and verify locally

From the factory checkout and its active Python environment:

```bash
python -m pip install -r requirements.txt
zensical build --strict
pytest sandboxes/tests/test_docs.py sandboxes/tests/test_documentation_contracts.py
```

The requirements select `.[dev,docs]`, including pytest, Zensical, MkDocs Material, and Markdown extensions. Fresh Software Factory repository sandboxes with Modal tooling enabled install these requirements automatically. Snapshot resumption skips dependency installation, so update requirements manually in an existing or resumed sandbox when needed.

```bash
zensical serve
```

This serves a local development preview. The static build output goes to `site/`. The documentation test builds in strict mode when Zensical is on `PATH`; the manually dispatched CI workflow installs the docs extras so this check is exercised. Contract checks cover local links, CLI option references, registered MCP tool names, ADR indexing, and Factory Backend API routes.

## One-time Vercel project & DNS setup

Sign in to Vercel under **Factory Settings → Connections → Vercel** and select the team that owns the documentation project. Then:

1. Create one dedicated Vercel project (for example `software-factory-docs`) and leave it disconnected from GitHub. Releases are explicit prebuilt uploads; pushes create no Vercel deployment.
2. Put the project ID in the root `.env` as `FACTORY_DOCS_VERCEL_PROJECT_ID`. Upgrade **Deployment Backend** to a release whose docs worker mounts the Factory Host state directory and whose worker image includes the Vercel CLI, then refresh the snapshot:

   ```bash
   modal-sandbox infra deployment-backend upgrade --commit <40-character-commit>
   modal-sandbox deployment refresh-config --env-file .env
   ```
3. Add `docs.<APPS_BASE_DOMAIN>` as a domain on the Vercel project. In Cloudflare DNS, keep the existing Cloudflare Pages project and record available for rollback, but point the explicit `docs` CNAME at the target Vercel recommends for that domain (add any verification record Vercel asks for). Because `*.<APPS_BASE_DOMAIN>` routes to the VPS Host Ingress Proxy, the explicit `docs` record must remain so Cloudflare does not fall through to the VPS wildcard record.
4. Trigger **Deploy Factory Docs**, then check the published pages, search, assets, and `/deploy-info.json` at `https://docs.<APPS_BASE_DOMAIN>`. The job verifies that `deploy-info.json` reports the pinned commit before it reports `ready`.

To roll back during the transition, restore the previous `docs` CNAME to the Cloudflare Pages target and republish with the legacy script below. Remove the Cloudflare Pages project and custom domain only after Vercel has been verified.

## Deploy via Deployment Dashboard

Open **Deployment Dashboard** (`https://deploy.<APPS_BASE_DOMAIN>`) and click **Deploy Factory Docs**.

The **Deployment Backend** (`POST /api/docs/deploy`) queues a durable SQLite job consumed by its Factory Host Docs worker. The worker pins the GitHub `main` revision, runs `zensical build --strict`, writes `/deploy-info.json` (`commit`, `commit_short`, `deployed_at`) into `site/`, and stages the complete site as a Vercel Build Output API v3 prebuilt directory (`.vercel/output/config.json` plus `.vercel/output/static/`). It publishes with:

```bash
vercel deploy --prebuilt --prod --yes --no-wait --json --project <project-id> --meta factoryCommit=<commit>
```

The worker waits for the Vercel deployment to become `READY` and then verifies that `https://docs.<APPS_BASE_DOMAIN>/deploy-info.json` reports the job's pinned commit. Vercel's token comes from the host-held **Vercel** connection in `factory.db`: the docs worker mounts the same host state directory and uses the shared credential module, which coordinates token refresh with the Factory Backend through a short SQLite lease. Publishing therefore works while the Factory Backend is stopped and never calls its HTTP API. No Vercel token is copied into deployment configuration snapshots. **Deployment Dashboard** polls deployment logs independently of **Factory Dashboard** deploys and displays the live deployed commit from `https://docs.<APPS_BASE_DOMAIN>/deploy-info.json`.

The docs job needs `FACTORY_DOCS_VERCEL_PROJECT_ID` in its configuration snapshot and a connected Vercel account in Factory Settings; it no longer requires `CLOUDFLARE_ACCOUNT_ID`, `CLOUDFLARE_API_TOKEN`, `CLOUDFLARE_PAGES_PROJECT`, or `CLOUDFLARE_PAGES_BRANCH`.

## Temporary Cloudflare Pages rollback

`sandboxes/scripts/deploy-docs.sh` remains as a manual rollback path to the old Cloudflare Pages project. It uses `CLOUDFLARE_ACCOUNT_ID`, `CLOUDFLARE_API_TOKEN`, and the optional `CLOUDFLARE_PAGES_PROJECT` (default `modal-sandboxes-docs`) and `CLOUDFLARE_PAGES_BRANCH` (default `main`) from root `.env`.

```bash
./sandboxes/scripts/deploy-docs.sh
```

The script builds with `--strict`, writes `site/deploy-info.json`, and uploads `site/` with Wrangler. Node.js is needed for the `npx wrangler` fallback when Wrangler is not installed. This path is not the default hosting path; it exists only while the Cloudflare Pages rollback surface is kept.

Publishing is separate from local verification. The manually dispatched (`workflow_dispatch`) [CI workflow](https://github.com/YoungMahesh/software-factory/blob/main/.github/workflows/docs.yml) builds and checks documentation without publishing it.

Related decisions: [ADR 0068](../adr/0068-migrate-documentation-generator-to-zensical.md), [ADR 0100](../adr/0100-cloudflare-documentation-deployer-and-modal-docs-retirement.md) (amended 2026-12-15 for Vercel hosting), and [ADR 0200](../adr/0200-dashboards-use-an-authenticated-host-api-and-saved-provider-snapshots.md) (shared host-side Vercel connection).
