# ADR 0203: The Vercel Dashboards Are Not Connected to GitHub and Release Through the Vercel CLI

**Status**: Accepted; operator procedure implemented 2026-12-13; `infra dashboards` source-upload path pending (builds on [ADR 0200](0200-dashboards-use-an-authenticated-host-api-and-saved-provider-snapshots.md) and [ADR 0199](0199-manual-external-data-refresh-and-direct-bulk-transfers.md); amends ADR 0200 decision 7 and its live-verification note).

ADR 0200's live cutover used the Vercel CLI because the connected Vercel account had no GitHub Login Connection. The `infra dashboards --deploy` command still assumed both dashboard projects were Git-linked, so it refused with "Vercel project … is not connected to a GitHub repository." Connecting the projects to GitHub would give Vercel a standing repository integration that the Factory does not need and would make release behavior depend on a second provider connection. The Factory already has an explicit Vercel connection and a pinned commit; the release should use them.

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
4. **`infra dashboards` must use the source upload.** Its `--deploy` path must not require or create a Git link, and it must not use the Vercel API's `gitSource` deployment for the dashboards. The saved release record and `--refresh` remain the verification path: the record names both deployment ids and the pinned commit, and `--refresh` checks both deployment states and the live `/api/health` commits. Until the command is rewired, the documented CLI procedure is the release path; the Git-linked path is not.
5. **Bulk bytes cannot fall back through Vercel.** A Vercel dashboard build requires `NEXT_PUBLIC_FACTORY_HOST_API_ORIGIN`; the build fails without it. On a Vercel deployment the BFF refuses artifact, backup-archive, backup-upload, and launch-stream paths with `409` instead of proxying them, so a missing client origin cannot silently spend Fast Data Transfer. Non-bulk BFF responses forward `Range` and range response headers.
6. **The Vercel projects keep their domains and environment.** The apex and `deploy.` domains remain assigned to the projects; no Git connection is needed for aliases, environment variables, or the explicit production deployment.

## Alternatives

- **Connect Vercel to GitHub.** Rejected: it grants Vercel a standing repository integration, requires a GitHub Login Connection, and makes the release depend on a provider link the Factory does not use.
- **Keep `infra dashboards` Git-only and document the failure.** Rejected: the release command would contradict the decision, and the next operator would try to connect GitHub to make it work.
- **Build locally and upload `.vercel/output`.** Rejected for the normal release: the Vercel build already has the project settings and environment; a prebuilt upload adds a local toolchain dependency without improving the pinned-commit guarantee.
- **Connect only one project.** Rejected: both dashboards share the release record and the same commit; they must use one procedure.

## Consequences

- The operator needs Node and the Vercel CLI on the machine that runs the release (the Factory Host or an operator machine). The CLI is pinned by the installed `vercel` package and can be run through `npx`.
- A release uploads the tracked source tree (about 32 MB at this commit); this is deployment traffic, not Fast Data Transfer.
- The saved release record still needs to be written by the rewired `infra dashboards` command, or explicitly when using the manual procedure. `--refresh` cannot verify a deployment it never recorded.
- The build guard makes the direct host origin a required production configuration. A Vercel project without it fails the build instead of deploying a dashboard whose bulk links proxy through Vercel.
- The BFF guard is defense in depth; a host dashboard (non-Vercel) continues to proxy bulk paths because it has no direct origin.

## Verification

- `dashboard/apps/web/tests/vercel-build-guard.test.ts` covers the Vercel build guard: missing origin fails, a valid origin passes, and a host build is unaffected.
- `dashboard/apps/web/tests/auth-and-proxy.test.ts` covers bulk-path recognition, the Vercel 409 refusal without an upstream call, the host-dashboard proxy path, and `Range`/range-header forwarding.
- The dashboard typecheck, 833 tests, and production build pass.
- Live verification is the explicit Vercel CLI release documented above; the apex and `deploy.` domains remain Vercel-hosted and report the pinned commit through `/api/health`.
