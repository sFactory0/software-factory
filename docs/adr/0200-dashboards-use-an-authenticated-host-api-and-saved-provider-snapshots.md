# The Dashboards Use an Authenticated Host API and Saved Provider Snapshots

**Status**: Accepted and implemented 2026-12-13; live cutover verified 2026-12-13; decision 7 amended by [ADR 0203](0203-vercel-dashboards-deploy-through-the-vercel-cli.md); amended 2026-12-16 so each Vercel dashboard is released by its own stack. The release submission used Vercel CLI source upload because the connected Vercel account had no GitHub Login Connection; see Live verification. Amends [ADR 0199](0199-manual-external-data-refresh-and-direct-bulk-transfers.md)'s implementation gaps and [ADR 0111](0111-factory-host-backend-and-sqlite-state.md)'s dashboard serving assumption.

## Context

[Issue #531](https://github.com/sFactory0/software-factory/issues/531) moves the two Next.js dashboards to Vercel while keeping state, workers, SQLite, object storage, files, backups, and long-lived streams on the Factory Host. [ADR 0199](0199-manual-external-data-refresh-and-direct-bulk-transfers.md) requires page and cache reads to make no GitHub or Vercel request, and bulk bytes to bypass Vercel.

The existing dashboards call a private Docker origin (`http://factory-backend:8000`) through a same-origin BFF. Their loop guard rejected every subdomain of `APPS_BASE_DOMAIN`, so a Vercel-hosted BFF could not reach `api.<APPS_BASE_DOMAIN>`. Browser links to backup downloads, test artifacts, and OpenShell streams were served through that BFF, which would put the bytes through a Vercel function.

## Decisions

1. **One authenticated host API origin.** The Factory Host serves `https://api.<APPS_BASE_DOMAIN>` through the existing wildcard Caddy site. `/api/*`, `/launch*`, `/snapshot*`, and `/health` go to `factory-backend:8000`; `/deployment-api/*` is stripped and goes to `deployment-backend-api:8000`. The Deployment Dashboard reaches its backend through the same origin without the Factory Backend, so maintenance of the Factory Backend does not remove release control.
2. **Exact-origin loop guards.** Both dashboard BFFs allow the configured host API origin (`FACTORY_HOST_API_ORIGIN`, default `https://api.<APPS_BASE_DOMAIN>`) while continuing to reject the dashboard's own origin and every other base-domain subdomain.
3. **Bulk transfers use scoped grants.** `POST /api/host-grants` is Basic-authenticated through the BFF and mints a stateless HMAC grant bound to one method and one direct-transfer path for at most five minutes. The backend accepts the grant as `Authorization: Bearer` or `?grant=` only on the allowlisted bulk paths: Drive backup download/restore upload, test artifacts, OpenShell launch streams, and sandbox launch streams. The dashboard password never reaches browser JavaScript.
4. **Browser calls to the host API are CORS-limited.** `FACTORY_DASHBOARD_ORIGINS` names exact origins; the apex, `deploy.`, and `staging.` origins are derived by default. No wildcard and no Vercel preview origin is admitted implicitly.
5. **Provider data is saved, not live.** A new SQLite table stores one payload per `dataset` and exact scope. A read returns the last successful payload and timestamp; a cache miss shows a not-yet-refreshed state. `refresh` calls the provider once, retains the previous payload on failure, and records the error and attempt time separately. The GitHub open-issue pages and Vercel account/team usage use this contract. The Vercel project panel no longer lists projects on mount, loads commits on focus, or polls active deployments.
6. **Vercel usage is authoritative and bounded.** The backend reads the FOCUS `/v1/billing/charges` JSONL for the current month, aggregates billed and effective cost by charge category and service, and exposes only fields the provider returned. A missing metric is `null`, never zero. Daily billing records are not presented as a live quota counter.
7. **Vercel dashboard releases are explicit and verified separately.** Two project IDs (`FACTORY_DASHBOARD_VERCEL_PROJECT_ID`, `FACTORY_DEPLOYER_VERCEL_PROJECT_ID`) name the projects linked to this repository. `infra dashboards --deploy --commit <sha>` creates both production deployments at that full commit with `NEXT_PUBLIC_DASHBOARD_COMMIT`; the saved record is awaiting verification. `--refresh` checks both provider states and both live `/api/health` commits before marking the release complete. `--status` reads only the saved record. No push, timer, or page read creates or refreshes a deployment.

## Live verification

On 2026-12-13 the apex and Deployment Dashboard subdomains were cut over to Vercel at source commit `9c030d12`:

- `https://sf.mahesh0.dev` serves the Vercel Factory Dashboard; `/api/health` reports `dashboard_commit=9c030d12`.
- `https://deploy.sf.mahesh0.dev` serves the Vercel Deployment Dashboard; `/api/status` reports `deployer_commit=9c030d12` and no Deployment Backend error.
- `https://api.sf.mahesh0.dev` and `https://staging.sf.mahesh0.dev` remain on the Factory Host. The host API reports the deployed host backend revision and accepted a direct-transfer grant from the apex origin.
- The host Factory Backend, host dashboard fallback, and host Deployment Dashboard fallback remain deployed at `ecd9e2c`.
- The two Vercel projects are not Git-linked: the connected Vercel account had no GitHub Login Connection, so the explicit source upload used `vercel deploy` from `/opt/vercel-source`. `infra dashboards` remains the Git-linked path and was not the live release path. A future release must either add the Login Connection or use the same pinned source-upload procedure.

## Consequences

- The host API origin is public but still requires Dashboard Basic authentication; grants are narrower than the login and cannot reach control routes.
- Vercel-hosted dashboards need the host API origin, Basic credentials, and the dashboard origin allowlist as project environment variables. Those are configuration, not source changes.
- A deployment that uses the Vercel dashboards still deploys the Factory Backend first and preserves the host dashboard as the fallback during the cutover. The live apex origin is changed deliberately, not by merging code.
- The remaining release-orchestration work is to make the Deployment Backend create these Vercel submissions as durable jobs with waiting checkpoints. Until then, `infra dashboards` is the explicit submission and refresh path.
- The authenticated host API is installed by `infra dashboard` and `infra deployer`, so a factory that never cuts over keeps its existing routing and state.


## Amendment (2026-12-13): dashboard releases use the Vercel CLI, not a GitHub connection

[ADR 0203](0203-vercel-dashboards-deploy-through-the-vercel-cli.md) replaces decision 7's assumption that the two Vercel projects are linked to this repository. The project IDs remain the release inputs, but the projects stay unlinked from GitHub. A release is a clean `git archive` source upload with `vercel deploy --prod --project <id>` at the pinned commit; `infra dashboards` must use that path and does not require a Git connection. The live-verification note's choice is settled: do not add a Login Connection.

The command's source-upload path is implemented in ADR 0203: `--deploy` records a clean `git archive` release, `--record` saves a manual CLI release, and `--refresh` verifies both production domains.

## Amendment (2026-12-15): the combined dashboard job releases the Vercel dashboards

`Deploy Factory Dashboard` in the Deployment Dashboard now releases both Vercel-hosted dashboards at the same pinned commit after it verifies the host Factory Backend and host dashboard fallback. The deployment job carries `FACTORY_DASHBOARD_VERCEL_PROJECT_ID` and `FACTORY_DEPLOYER_VERCEL_PROJECT_ID` in its immutable configuration snapshot and calls the verified Factory Backend's authenticated `/api/vercel/dashboards/deploy` and `/api/vercel/dashboards/refresh` routes. Those routes use the Vercel connection already stored in `factory.db`; the deployment workers receive no Vercel token. The job waits until both Vercel deployments are `READY` and both production domains report the pinned commit, then re-runs the public usage canary. A release already recorded at the pinned commit is not submitted again, so Retry Dashboard and finalized recovery reuse the same deployments. The host Factory Backend's source exporter falls back from a local `git archive` to the pinned GitHub commit tarball because the runtime container has no repository history; the Vercel CLI is installed in the Factory Backend image. `modal-sandbox infra dashboards` stays the explicit manual release, record, and refresh path.

*Amended 2026-12-16: the two dashboards are now released by their respective stacks; see the amendment below.*

## Amendment (2026-12-15): Factory Docs shares the host-side Vercel connection

Factory Docs publishing also uses the host-held Vercel connection in `factory.db`, but through a shared host-side credential module rather than the Factory Backend HTTP API ([ADR 0100](0100-cloudflare-documentation-deployer-and-modal-docs-retirement.md), 2026-12-15 amendment). The Factory Backend and the Deployment Backend's docs worker open the same SQLite database. The connection read and access-token refresh live in one module (`sandboxes/sandbox/vercel/_credentials.py`), and a short SQLite lease in `factory.db` ensures only one process refreshes an expiring token while the other waits for the refreshed row. The docs worker mounts `/opt/sandbox-dashboard/.data` read-write at `/factory-state`; this is the only worker that receives that mount, and no Vercel token or refresh token is copied into a configuration snapshot. The docs worker therefore publishes while the Factory Backend is stopped and preserves the independence rule of [ADR 0112](0112-factory-host-deployment-backend.md). The project selection is `FACTORY_DOCS_VERCEL_PROJECT_ID`, and the docs job waits for `READY` and verifies `/deploy-info.json` at `https://docs.<APPS_BASE_DOMAIN>` reports its pinned commit. Cloudflare Pages remains temporarily for rollback.

## Amendment (2026-12-16): each Vercel dashboard is released by its own stack

The two Vercel projects are now released by their respective stacks: the **Core Factory Stack** job releases the Factory Dashboard Vercel project (`kinds: ["dashboard"]`), and the **Core Deployment Stack** action releases the Deployment Dashboard Vercel project (`kinds: ["deployer"]`). The Deployment Dashboard's **Deploy Core Factory Stack** button no longer updates the Deployment Dashboard fallback or releases the Vercel Deployment Dashboard. The Core Deployment Stack action runs from **Factory Settings → Deployment** in the Factory Dashboard (or the CLI for bootstrap and recovery); its host-side script updates the Deployment Backend and host Deployment Dashboard fallback, and the Factory Backend releases and verifies the Vercel Deployment Dashboard through the existing `/api/vercel/dashboards/*` routes. A release already recorded at the pinned commit is not submitted again, and each Vercel release failure reports a partial outcome with retry only when the host stack is verified healthy and compatibility is proven. The manual `modal-sandbox infra dashboards` path remains.
