# A Staging Factory Deploys from the Deployment Dashboard as a Deploy Kind

**Status**: Accepted; implemented (amends [ADR 0184](0184-a-staging-factory-runs-beside-the-live-factory.md), whose deferral of browser-triggered staging deploys this reverses; extends [ADR 0151](0151-deploy-jobs-are-declared-by-kind.md) from three Deploy Kinds to four; builds on [ADR 0112](0112-factory-host-deployment-backend.md) and [ADR 0188](0188-factory-reservations-serialize-live-staging-and-host-work.md)). **Amended by** [ADR 0247](0247-remove-the-core-deployment-stack.md) (Core Deployment Stack removal).

Operators deploy the Live Factory, the Resources Dashboard, and Factory Docs from the Deployment Dashboard, with a durable record, logs, and recovery. The Staging Factory could only be deployed from the command line (`modal-sandbox infra dashboard --staging`). This ADR gives it the same path, without the browser ever connecting to the Factory Host.

## Decisions

1. **A fourth card, Deploy Staging Factory, submits a `staging` Deploy Kind job.** The job has its own identifier prefix (`stg-`), record, queue worker (`staging-worker`), and `/api/staging/deploy` route. The Deployment Dashboard proxies the route; the browser sends only the testing-worker option.
2. **The job pins `main` when it is created.** Deployment Backend resolves the full 40-character commit from the active configuration snapshot. A submission that cannot resolve `main` is refused with 503 and creates no job. The card shows the pinned commit from the start.
3. **The worker runs the existing `deploy_staging()`.** That is the path `modal-sandbox infra dashboard --staging` takes: sync `dashboard/`, pull the GHCR images for the pinned commit, write `/opt/factory-staging/.env`, start the isolated stack, wire its Caddy route, and verify health. The job becomes `ready` only when the public Staging Factory reports `instance_role: "staging"` and the pinned `dashboard_commit`. A failed job is terminal and is redeployed, not rolled back.
4. **The staging job shares the VPS host slot and holds the `staging` Factory Reservation.** A Factory Dashboard, Resources Dashboard, or staging job never runs at the same time as another job in that slot: the store rejects a conflicting submission, and the console disables the other buttons while one runs. A `live` reservation may coexist with a `staging` one; a `host` reservation conflicts with both. The job never closes Live maintenance and never touches `/opt/sandbox-dashboard`, so the Live backend-first replacement, draining, and rollback do not apply to it.
5. **Recovery is explicit.** An interrupted staging job is recovered with `finalized` when the Staging Factory serves the pinned commit, or `failed` when it serves another healthy commit. Recovery never restores an earlier revision.
6. **Deploy Kinds are declared once.** Each `DEPLOY_KINDS` entry names its host slot (`group`). Worker, recovery and CLI choices, the archive prefixes, the forwarding route pattern and the conflict sets derive from the table. The SQLite schema no longer lists kinds in `CHECK` constraints; a database created before this ADR is rebuilt once when its store opens.
7. **The Staging Factory's Basic-auth pair reaches workers.** `STAGING_WEB_UI_USERNAME` and `STAGING_WEB_UI_PASSWORD` join the Deployment Backend's configuration snapshot, so a staging worker uses the staging-specific pair as the command line does, and does not fall back to the shared pair.

## Rejected

- **A `target: "staging"` option on the Live `dashboard` job.** The Live pipeline's maintenance window, backend-first swap, and rollback do not apply to staging, and the two histories would share one record.
- **A commit chosen in the browser.** It would let an unmerged branch reach the Staging Factory through the Deployment Dashboard. Pre-merge testing stays with `modal-sandbox infra dashboard --staging --local-build`.

## Consequences

- `deployment-backend/compose.yml` runs a fourth worker container, `staging-worker`. The restart command in [deployment-backend.md](../guides/deployment-backend.md) names it.
- A staging submission is the only Deployment Backend submission that contacts GitHub (to resolve `main`). Reading the saved Commit Comparison still never does.
- A release that predates this ADR cannot read `staging` job rows. Roll back only after the staging jobs are archived or finished.
- Not covered: Factory Project Staging Environments, Vercel staging releases, and Per-PR Preview Factories, which [ADR 0184](0184-a-staging-factory-runs-beside-the-live-factory.md) still defers. Dashboard and web-route reservations remain as [ADR 0188](0188-factory-reservations-serialize-live-staging-and-host-work.md) left them.

## Amendment (2026-12-23, #765): the staging job becomes Deploy Preview Factory

The `staging` Deploy Kind is shown as **Deploy Preview Factory** and extended to release the Vercel Preview environment and alias after the backend deploy. Its wire names (the `staging` kind, the `staging` reservation scope, and `staging` checkpoints) are unchanged. Tracked by #765.

- **Data paths:** the Production Factory uses `/opt/factory-production/.data` and the Preview Factory uses `/opt/factory-preview/.data`. Each holds its own `factory.db` and `t3-usage/`, and each stack sets `FACTORY_DATA_DIR` explicitly with no existence-based default.
- **Vercel:** one project, `factory-dashboard`, has a Production environment at the apex and a Preview environment aliased to `preview.<APPS_BASE_DOMAIN>` (`vercel deploy --environment=preview`, then `vercel alias set`). Custom environments are not used on the Hobby plan.
- **Deploy Preview Factory and retirements:** the staging job becomes Deploy Preview Factory (backend deploy, then the Vercel Preview release and alias, with a saved checkpoint and explicit Refresh). Per-PR Preview Factories are retired, and `factory-staging-web` retires after the Preview move.
- **Wire values kept:** `FACTORY_INSTANCE_ROLE=live` and `staging`, the `instance_role` field, the reservation scopes, `STAGING_WEB_UI_*`, `staging-worker`, the `stg-` job prefix, and the install directories `/opt/sandbox-dashboard` and `/opt/factory-staging`.
- **Preview alias (supersedes the Vercel bullet above, #765):** the Preview environment is aliased to the Vercel-provided host `sf-factory-preview.vercel.app`, not `preview.<APPS_BASE_DOMAIN>`. Vercel rejected a custom subdomain under the App Base Domain for this team, and the operator accepted a Vercel-provided domain on Hobby. The job aliases the deployment there, verifies `instance_role` and `dashboard_commit` at that origin, and redirects retired staging browser pages there. The Preview backend is verified at `preview-api.<APPS_BASE_DOMAIN>` (#773).
