# ADR 0203: The Vercel Dashboards Are Not Connected to GitHub and Release Through the Vercel CLI

**Status**: Accepted and implemented 2026-12-13 (builds on [ADR 0200](0200-dashboards-use-an-authenticated-host-api-and-saved-provider-snapshots.md) and [ADR 0199](0199-manual-external-data-refresh-and-direct-bulk-transfers.md); amends ADR 0200 decision 7 and its live-verification note; amended 2026-12-15 by [ADR 0200](0200-dashboards-use-an-authenticated-host-api-and-saved-provider-snapshots.md#amendment-2026-12-15-the-combined-dashboard-job-releases-the-vercel-dashboards), which makes the combined Deployment Backend job submit and verify these same source-upload releases; amended 2026-12-16: each project is released by its own stack — the Factory Dashboard project by the Core Factory Stack job and the Deployment Dashboard project by the Core Deployment Stack action). **Amended by** [ADR 0247](0247-remove-the-core-deployment-stack.md) (Core Deployment Stack removal).

ADR 0200's live cutover used the Vercel CLI because the connected Vercel account had no GitHub Login Connection. The `infra dashboards --deploy` command assumed both dashboard projects were Git-linked, so it refused with "Vercel project … is not connected to a GitHub repository." Connecting the projects to GitHub would give Vercel a standing repository integration that the Factory does not need and would make release behavior depend on a second provider connection. The Factory already has an explicit Vercel connection and a pinned commit; the release uses them.

## Decisions

1. **No GitHub connection for either dashboard project.** `factory-dashboard` and `factory-deployer` stay unlinked from `sFactory0/software-factory`. A Vercel GitHub Login Connection is not a prerequisite, and the Factory does not install the Vercel GitHub app for them. This applies to the two Factory dashboards only; a Factory Project's Vercel Hosting still links its own Vercel project to its repository under [ADR 0196](0196-vercel-hosting-deploys-only-when-requested.md).
2. **A release is a Vercel CLI source upload at a pinned commit.** The operator exports the exact commit to a clean directory (`git archive <commit> | tar -x -C <dir>`), then runs:
   ```bash
   vercel deploy --prod --yes --no-wait --json \
     --project <project-id> \
     --build-env NEXT_PUBLIC_DASHBOARD_COMMIT=<commit> \
     --meta factoryCommit=<commit>
   ```
   from that directory for each project. The project's Root Directory (`dashboard/apps/web` or `dashboard-deployer`) and its install/build commands stay in the Vercel project settings. The Vercel token comes from the saved connection through `VERCEL_TOKEN`, never a URL or the source tree.
3. **The source copy contains tracked files only.** `git archive` excludes `.git`, `.env`, `.secrets`, untracked files, dependency directories, and local build output. A deployment never uploads a credential or a working-tree change.
4. **`infra dashboards` uses the source upload.** `--deploy --commit <40-character-commit>` validates the full commit, writes `NEXT_PUBLIC_DASHBOARD_COMMIT` to each Vercel project, exports the exact commit with `git archive` into an empty temporary tree, and runs `vercel deploy --prod --yes --no-wait --json --project <project-id> --build-env NEXT_PUBLIC_DASHBOARD_COMMIT=<commit> --meta factoryCommit=<commit>` from that tree for both projects, adding `--scope <team>` when the saved connection names a team. It requires no Git link and does not use the Vercel API's `gitSource` deployment for the dashboards. The token comes from the saved connection as `VERCEL_TOKEN` in the child environment, never argv. The CLI resolves as `vercel` on `PATH`, then `npx --yes vercel`, or an explicit `VERCEL_CLI` override. The command saves one release record with both deployment ids, URLs, and the commit; it does not wait for or verify readiness. `--record --commit <sha>` saves an existing production release without deploying, by matching each project's production deployment `meta.factoryCommit` to the commit. `--refresh` is the verification path: it checks each deployment's provider state and then the public production domains, and a failed refresh keeps the saved record and reports the error. `--status` reads the saved record without contacting Vercel.
5. **Bulk bytes cannot fall back through Vercel.** A Vercel dashboard build requires `NEXT_PUBLIC_FACTORY_HOST_API_ORIGIN`; the build fails without it. On a Vercel deployment the BFF refuses artifact, backup-archive, backup-upload, and launch-stream paths with `409` instead of proxying them, so a missing client origin cannot silently spend Fast Data Transfer. Non-bulk BFF responses forward `Range` and range response headers.
6. **The Vercel projects keep their domains and environment.** The apex and `deploy.` domains remain assigned to the projects; no Git connection is needed for aliases, environment variables, or the explicit production deployment.

## Alternatives

- **Connect Vercel to GitHub.** Rejected: it grants Vercel a standing repository integration, requires a GitHub Login Connection, and makes the release depend on a provider link the Factory does not use.
- **Keep `infra dashboards` Git-only and document the failure.** Rejected: the release command would contradict the decision, and the next operator would try to connect GitHub to make it work.
- **Build locally and upload `.vercel/output`.** Rejected for the normal release: the Vercel build already has the project settings and environment; a prebuilt upload adds a local toolchain dependency without improving the pinned-commit guarantee.
- **Connect only one project.** Rejected: both dashboards share the release record and the same commit; they must use one procedure.

## Consequences

- The operator needs Node and the Vercel CLI on the machine that runs the release (the Factory Host or a factory-repository Development Sandbox through the Factory Host). The command resolves `vercel` on `PATH`, then `npx --yes vercel`; `VERCEL_CLI` overrides both.
- A release uploads the tracked source tree (about 32 MB at this commit); this is deployment traffic, not Fast Data Transfer. Provider limits and the quota each release consumes are recorded in [Vercel dashboard releases](../guides/vercel-dashboards.md), verified 2026-12-13.
- `--deploy` saves the release record but does not wait for readiness. `--refresh` marks it complete only after both deployments are `READY` and both production domains serve the recorded commit; it cannot verify a deployment that was never recorded.
- The build guard makes the direct host origin a required production configuration. A Vercel project without it fails the build instead of deploying a dashboard whose bulk links proxy through Vercel.
- The BFF guard is defense in depth; a host dashboard (non-Vercel) continues to proxy bulk paths because it has no direct origin.

## Verification

- `dashboard/apps/web/tests/vercel-build-guard.test.ts` covers the Vercel build guard: missing origin fails, a valid origin passes, and a host build is unaffected.
- `dashboard/apps/web/tests/auth-and-proxy.test.ts` covers bulk-path recognition, the Vercel 409 refusal without an upstream call, the host-dashboard proxy path, and `Range`/range-header forwarding.
- The dashboard typecheck, 833 tests, and production build pass.
- `infra dashboards --deploy` exports tracked files only: it validates a full 40-character commit, refuses a non-empty source directory, hands the tree to the Vercel CLI, and passes the saved token as `VERCEL_TOKEN` in the child environment. `--record` matches each project's production deployment `meta.factoryCommit`; `--status` reads the saved record without contacting Vercel.
- `--refresh` checks each saved deployment's provider state and then the public production domains: `https://<APPS_BASE_DOMAIN>/api/health` must report `dashboard_commit`, and `https://deploy.<APPS_BASE_DOMAIN>/api/status` must report `deployer_commit`. Only both deployments `READY` with both commits matching the record mark the release `complete`; a failure keeps the saved payload and reports the error.
- Live verification on 2026-12-13: `--record --commit 306fa691` saved both production deployment ids and URLs, and `--refresh` marked the release `complete` because `https://<APPS_BASE_DOMAIN>/api/health` and `https://deploy.<APPS_BASE_DOMAIN>/api/status` both reported `306fa691`. The saved record kept the protected deployment URLs but verified only the two production domains. The 2026-12-13 cutover recorded in ADR 0200 used the same manual source-upload procedure at `9c030d12`; a live `--deploy` was not repeated for this record because it would have created a new release.

## Amendment (2026-12-16): each project releases through its own stack

The two projects keep their unlinked Vercel CLI source-upload procedure, but automatic releases are split. The Core Factory Stack job releases `factory-dashboard` (`kinds: ["dashboard"]`), and the Core Deployment Stack action releases `factory-deployer` (`kinds: ["deployer"]`) after the host Deployment Dashboard fallback is verified. The manual `modal-sandbox infra dashboards --deploy`, `--record`, and `--refresh` commands remain the explicit manual path for both projects. The 2026-12-15 amendment to [ADR 0200](0200-dashboards-use-an-authenticated-host-api-and-saved-provider-snapshots.md) is superseded where it describes one job releasing both dashboards.

## Amendment (2026-12-23, #765): one Factory Dashboard project with a Preview environment

The Factory Dashboard stays one unlinked Vercel project; Preview is an environment of that project, not a second project. Preview releases use `--environment=preview` rather than `--target`. Tracked by #765.

- **Data paths:** the Production Factory uses `/opt/factory-production/.data` and the Preview Factory uses `/opt/factory-preview/.data`. Each holds its own `factory.db` and `t3-usage/`, and each stack sets `FACTORY_DATA_DIR` explicitly with no existence-based default.
- **Vercel:** one project, `factory-dashboard`, has a Production environment at the apex and a Preview environment aliased to `preview.<APPS_BASE_DOMAIN>` (`vercel deploy --environment=preview`, then `vercel alias set`). Custom environments are not used on the Hobby plan. Where the `npx` fallback applies, the CLI is the pinned `vercel@69.1.0` (the same version as the image builds), not an unpinned `npx --yes vercel`.
- **Role per target:** before a release uploads, each Vercel target it writes receives `FACTORY_INSTANCE_ROLE` (production `live`, preview `staging`). A refused role write stops the release before any deployment is created. The alias step records `aliased`, `failed`, or `uncertain` (a timeout) in its checkpoint.
- **Deploy Preview Factory and retirements:** the staging job becomes Deploy Preview Factory (backend deploy, then the Vercel Preview release and alias, with a saved checkpoint and explicit Refresh). Per-PR Preview Factories are retired, and `factory-staging-web` retires after the Preview move.
- **Wire values kept:** `FACTORY_INSTANCE_ROLE=live` and `staging`, the `instance_role` field, the reservation scopes, `STAGING_WEB_UI_*`, `staging-worker`, the `stg-` job prefix, and the install directories `/opt/sandbox-dashboard` and `/opt/factory-staging`.

## Amendment (2026-12-23, #765): Preview alias

The Preview Factory's Vercel alias is `sf-factory-preview.vercel.app`, not `preview.<APPS_BASE_DOMAIN>`. Vercel rejected a custom subdomain under the App Base Domain for this team, and the operator accepted a Vercel-provided domain on Hobby. Where this ADR names `preview.<APPS_BASE_DOMAIN>` as the Preview alias, read the Vercel alias instead. The Preview backend is verified at `preview-api.<APPS_BASE_DOMAIN>` (#773). The job is described in [ADR 0212](0212-staging-factory-deploys-from-the-deployment-dashboard.md).
