# Remove the Core Deployment Stack

> **Amended by [ADR 0260](0260-serverless-vercel-control-plane.md) (2026-12-31, issue #1176).**

The serverless Vercel control plane retires the Factory Reservation ledger (superseding decision 3) and the obsolete `infra` runtime commands (`infra dashboard`, `infra caddy`, `infra t3-host` and the Resource Plane Docker stack path) along with the host app runtime. Decision 5's Official Release image set shrinks to the remaining consumers: the Development Sandbox Environment Image, the Playwright companion image and any image the Local Factory still requires; inputs with no consumer retire. The Core Deployment Stack removal and CLI-only deployment decisions stand.

**Status**: Accepted (operator-confirmed decisions Q1–Q4, 2026-12-27; issue #1028); implemented in the repository. **Amended by [ADR 0248](0248-factory-backend-host-service.md)**: host-service packaging does not restore the removed Core Deployment Stack, jobs, accepted-deployment record, or automatic rollback; `factory-backend` remains in the manifest until cutover. **Amended by** [ADR 0252](0252-merge-complete-live-verification-into-complete-pending-work.md): `deploy-core-factory-stack` is used by `complete-pending-work` deploy mode.

The **Core Deployment Stack** is the separate deployment machinery Software Factory used to deploy itself and its other targets: the Deployment Backend at `/opt/deployment-backend`, the Vercel Deployment Dashboard at `deploy.<APPS_BASE_DOMAIN>`, the `deployment-backend-api` and `deployment-backend-worker` images, the Host Ingress Proxy routes for `deploy.` and `/deployment-api`, and the deployment job queue, waiting checkpoints, UI, CLI commands, and accepted-deployment record.

It is high-maintenance relative to the deployment work it performs. It couples deploying the factory to a second host stack and a second Vercel dashboard project, adds two worker images to the Official Release manifest, and owns the Factory Reservation ledger every guarded CLI command needs.

Remove the Core Deployment Stack end to end and make `modal-sandbox infra` the only deployment path. The Core Factory Stack, Resource Plane, Resources Dashboard, Factory Docs, Preview Factory, Factory Reservations and the rest of the factory stay.

## Decisions

1. **CLI-only deployments (Q1).** Delete the Deployment Backend, Deployment Dashboard, deployment images, `deploy.` and `/deployment-api` routes, deployment job APIs/UI, waiting checkpoints, and the `modal-sandbox deployment` and `modal-sandbox infra deployment-backend` command groups. Keep `modal-sandbox infra` for Factory Backend, the Vercel Factory Dashboard release, Resource Plane, Host Ingress Proxy, Factory Host T3 and Preview Factory, and add `modal-sandbox infra docs` for Factory Docs on Vercel. `infra dashboards` and `infra docs` run from a Factory Host or a factory-repository Development Sandbox through the Factory Host over the strict SSH boundary, using the host-side Vercel connection and database without copying host credentials into a sandbox.
2. **Skill stays, acceptance storage retires (Q2).** Keep `deploy-core-factory-stack` as a CLI deployment and acceptance-checklist procedure used by `complete-pending-work` deploy mode. Retire the stored **Accepted Core Factory Stack Deployment** record and automatic rollback; a regression is handled by redeploying a known-good commit or fixing forward.
3. **Factory Reservations stay (Q3).** Preserve acquire, renew, release and stale-reservation takeover behavior, but move the ledger to the standalone host path `/opt/factory-reservations/factory-reservations.sqlite3` (0700 directory, 0600 files), independent of both factories and the removed Deployment Backend. A fresh host's first guarded command creates it automatically. Guarded CLI commands still refuse conflicting `live`, `staging` or `host` work with exit status `3`.
4. **Existing host state is removed (Q4).** The first host CLI deployment or upgrade after this change idempotently stops and removes Deployment Backend containers and images, removes the `deploy.` and `/deployment-api` routes and rewrites the host API route without `/deployment-api` through the validated ingress apply, and deletes `/opt/deployment-backend` including its SQLite state, configuration snapshots and logs. No automatic backup is taken; operator guidance says to archive anything needed before upgrading. The cleanup never touches `/opt/factory-reservations`, and a host without the old stack changes nothing.
5. **Official Release set.** The Official Release manifest now requires five images: `factory-backend`, `t3-host`, `resources-web`, `environment-default` and `environment-modal`. CI keeps publishing `dashboard-web` for the Installed Local Factory outside the manifest and no longer builds deployment-backend images.
6. **Retired terms and records.** Retire **Core Deployment Stack**, **Deployment Backend**, **Deployment Dashboard**, **Waiting Checkpoint**, **Accepted Core Factory Stack Deployment**, **Deploy Kind** and **Commit Comparison**. Keep and update **Factory Reservation**, **Core Factory Stack** and **Official Release Channel**. Stop reading or removing `FACTORY_DEPLOYER_VERCEL_PROJECT_ID` and `FACTORY_DEPLOYER_VERCEL_FINGERPRINT`; the external `factory-deployer` Vercel project and DNS records are operator-managed retirement.

## Consequences

- `modal-sandbox infra` is the only deployment CLI: `dashboard` (including `--staging`, which owns the Preview Vercel release, alias, verification and web retirement), `deploy`, `dashboards` for the single Factory Dashboard project, `docs`, `caddy` and `t3-host`.
- Only one Vercel dashboard project remains, `factory-dashboard`; no `deployer` release kind, deployer input marker or Deployment Dashboard preflight remains.
- `sandbox.deployment_host`, `sandbox.deployment_stack`, `sandbox.deployment_cli`, `sandbox.deployment_migration`, `deployment-backend/` and `dashboard-deployer/` are removed.
- The core factory stack, secrets stack, resource plane, docs site, Preview Factory and factory reservations keep their existing behavior.

## Amendments

This record amends ADRs 0099, 0100, 0105, 0107, 0112, 0130, 0151, 0184, 0185, 0188, 0199, 0200, 0203, 0212, 0213, 0215, 0218, 0220, 0221, 0225, 0233, 0242 and 0244 where they describe the Core Deployment Stack, its templates, jobs, checkpoints, links, release set or acceptance record.


## Amendment (2026-12-27, #880): host service does not restore the stack

[ADR 0248](0248-factory-backend-host-service.md) packages the Factory Backend as a host service without restoring any removed Core Deployment Stack component. The Deployment Backend, Deployment Dashboard, deployment jobs, waiting checkpoints, accepted-deployment record and automatic rollback stay removed, and `factory-backend` stays in the Core Factory Stack/Official Release manifest until Preview/Production acceptance (#723/#901) and explicit operator cutover. Host-service state holds only active/previous release pointers for explicit rollback.

## Amendment (2027-01-01, #531): approved agent removal of the external factory-deployer project and DNS record

Decision 6's operator-managed retirement wording is amended: on 2027-01-01 the operator answered Q3 ("have the agent attempt removal later through a recorded approval action") and approved Q8, approving agent removal through Action 4 recorded in #531. The exact target is the external Vercel project `factory-deployer` (project ID `prj_NM2nYPx5LUrXXaB6pgFRv2DbrOEg`, team slug `anveshak71-6739s-projects`) and the Cloudflare DNS CNAME `deploy.sf.mahesh0.dev` in zone `mahesh0.dev` (record ID `3f84c14a14d64472bc4658e6482aed02`). The removal is irreversible and runs only through `complete-pending-work` with `deploy` in Phase 2, after Action 4's recorded read-only precondition rechecks, including this dated amendment. `FACTORY_DEPLOYER_VERCEL_PROJECT_ID` and `FACTORY_DEPLOYER_VERCEL_FINGERPRINT` stay unread and unremoved. No factory code or state changes; Action 4 remains pending.
