# One Click Deploys the Whole Factory Stack

**Status**: Accepted (operator decision, 2026-12-16; amended 2026-12-16 to split the Core Factory Stack from the Core Deployment Stack; **amended 2026-12-20**: host dashboard web fallbacks retired and the Deployment Dashboard preflight uses the verified Factory Backend's saved deployer Vercel release marker; **amended 2026-12-29**: CLI live deployments use the public usage canary gate only, with no admission window or automatic rollback). Amends [ADR 0105](0105-combined-factory-backend-and-dashboard-deployment.md) (the sentence that keeps Deployment Backend and the Dashboard Deployer UI on explicit CLI deployments, and the button's scope), [ADR 0112](0112-factory-host-deployment-backend.md) (independent CLI upgrades, and "ordinary deployment jobs do not replace the infrastructure executing those jobs"), and [ADR 0201](0201-one-published-environment-image-for-all-development-sandboxes.md) decision 8 (where the environment image is built). **Amended by**: [ADR 0218](0218-official-release-channel-and-consumer-deployments.md) for Consumer Deployment Mode (Official Release Channel deployments require no GitHub token, org name, registry credential, or GitHub App for deployment). **Amended by**: [ADR 0221](0221-docker-hub-is-the-only-published-environment-image-registry.md) — Docker Hub is the sole published registry for the Development Sandbox Environment Image; GHCR mirroring and Factory Host image publication are removed. **Amended by** [ADR 0247](0247-remove-the-core-deployment-stack.md) (Core Deployment Stack removal). **Amended by [ADR 0248](0248-factory-backend-host-service.md)** (host-service packaging; one-click stack and manifest membership unchanged until cutover).

## Context

**Deploy Factory Dashboard** updates the Factory Backend and the Factory Dashboard. It does not update the Deployment Backend that runs it, the Deployment Dashboard's Factory Host fallback, or the Development Sandbox Environment Image. ADR 0105 and ADR 0112 kept those on explicit CLI upgrades, so after a merge one click could publish a Factory Backend that needs images nobody built, or run a pinned commit on a Deployment Backend older than it. The quota-cron incident in [the Deployment Backend guide](../guides/deployment-backend.md#deployment-behavior) was that mismatch.

A job cannot replace the Deployment Backend that is executing it, so the upgrade needs a handoff. Rebuilding and
replacing every component for each repository commit also made unrelated changes slow and needlessly restarted the
coordinator. The first implementation of this ADR therefore made every image commit-tagged and upgraded the coordinator
on every commit; this amendment keeps the one-button outcome while making artifact and component replacement selective.

## Decisions

1. **One button.** Deploy Factory Dashboard pins the newest `main` and updates the core Factory stack: the Deployment
   Backend, the Factory Backend, the Factory Dashboard (apex and Factory Host fallback), the Deployment Dashboard
   (`deploy.` and Factory Host fallback), and every image they need, including both Development Sandbox Environment
   Image variants. Resources Dashboard, Factory Docs and the Staging Factory keep their own buttons, because each has
   its own host slot or reservation.
2. **Artifacts are input-addressed from the pinned checkout.** The pinned target revision computes each image's
   fingerprint from its declared inputs (Dockerfile, copied files, and relevant deployment files) in a subprocess, so an
   older coordinator never fingerprints with its own renderer. `images.yml` in selective mode checks the
   `input-<fingerprint>` tag first and builds only missing components; the environment variants keep their existing
   content-fingerprint tags. Built images carry their source commit and input fingerprint as OCI labels.
3. **Provenance is truthful and digest-pinned.** Deployment resolves every required tag through GHCR to its manifest
   digest and source-commit label, pins the host Compose images by digest, and records the requested release commit plus
   each artifact's actual source commit and digest. An unchanged image is reused by identity, never retagged with a
   newer commit. Runtime health/release markers continue to name the requested release revision; artifact provenance
   distinguishes reused source commits from that release marker.
4. **Only changed components are replaced.** The job records applied fingerprints for the backend, host dashboards,
   Vercel dashboards, and effective configuration. Deployment Backend handoff runs only when its artifact group
   fingerprint differs from the running coordinator's reported fingerprint (an old coordinator without one falls back to
   comparing its revision). Backend replacement, host dashboard fallback replacement, and each Vercel dashboard release
   run only when their inputs changed; a configuration change invalidates the applicable components. A dashboard-only
   change leaves unchanged coordinator, environment, backend, and Deployment Dashboard components alone, and host
   fallback updates target only the `web` service while the backend is managed separately.
5. **The coordinator upgrades by handoff.** When the target Deployment Backend group fingerprint differs from the
   running one, the job (a) ensures the plan's artifacts, (b) records a coordinator handoff with the target fingerprint
   and pauses claims, (c) requeues itself and starts a host-side upgrade detached from both containers, and (d) returns.
   The upgrade waits for the Factory Host to be quiescent, installs the pinned Deployment Backend files and images,
   verifies both its revision and fingerprint, and completes the handoff. The requeued job then runs under the new
   coordinator and sees its fingerprint unchanged.
6. **Old and new controllers never both execute jobs.** Claims stay paused from the handoff request until the new
   coordinator is verified.
7. **Failures leave the previous state.** Failing before the swap fails the job and replaces nothing. Failing after the
   swap restores the previous compose files and images, verifies the previous revision, and fails the job. If restoration
   fails, claims stay paused and the operator resolves the handoff with the recovery command in decision 13.
8. **Every coordinator reports its revision and fingerprint.** `/health` and `/api/status` report the release revision
   and `FACTORY_ARTIFACT_FINGERPRINT`, which the pinned Compose environment supplies from the handoff. A job compares the
   fingerprint to decide whether a handoff is needed; the release revision remains compared with the pinned commit for
   downgrades and handoff completion.
9. **No downgrades.** A pinned commit must equal the running revision or be ahead of it on `main`. The job checks this
   with GitHub's compare API and refuses otherwise.
10. **Images come from one workflow.** The `factory` stack images are built by `images.yml`; the environment build is a
    job of that workflow and uses the composite action that `openshell-image.yml` also uses. Before maintenance the job
    verifies every required digest is published and fails closed if the workflow leaves one missing.
11. **Pull before maintenance.** Before closing Factory Backend maintenance, the job logs in and pulls every target host
    image reference (backend, worker, automation runtime, and both host dashboard images), so the outage period contains
    only replacement and verification, not image downloads. The backend replacement itself runs Compose from the
    already-pulled digest-pinned images.
12. **Post-backend work overlaps only where safe.** After the backend is verified, the Vercel dashboard release runs
    concurrently with the sequential Factory Host fallback updates. Job-record and phase-progress writes are serialized,
    and both branches must finish before the job is ready. Only changed Vercel dashboard kinds are submitted; an
    unchanged kind keeps its previously recorded deployment and is verified against its own commit.
13. **Recovery and retries are precise.** Every job records `phase_timings`, `component_outcomes`, and artifact
    provenance on the durable record. A partial dashboard retry copies that history; components whose applied
    fingerprint already matches are skipped, while a component or phase marked failed runs again. An unchanged
    component records an `unchanged` outcome. Requests record the dashboard-only retry and operator recovery tools stay
    as they were.
14. **Host privileges stay where they are.** The host-side upgrade runs on the Factory Host under the SSH trust
    deployment workers already use ([ADR 0112](0112-factory-host-deployment-backend.md)). Its compose file and script
    come from the pinned commit. HTTP containers still receive no host credential and no Docker socket.
15. **One bootstrap.** Installing this mechanism the first time needs
    `modal-sandbox infra deployment-backend upgrade --commit <sha>` from the Factory Host or a
    factory-repository Development Sandbox through the Factory Host ([ADR 0220](0220-live-verification-runs-from-factory-repository-sandboxes-through-the-factory-host.md)),
    because the running Deployment Backend cannot hand off yet. After that, routine upgrades need no CLI step. The CLI
    remains for bootstrap and recovery.
16. **Recovery.** If the Factory Host restarts during a handoff, the handoff stays visible and claims stay paused.
    `modal-sandbox deployment handoff-status` shows it, and `modal-sandbox deployment handoff-clear` fails the waiting
    job and resumes claims after the operator has checked the host.

## Rejected

- **Keep the ADR 0105 and 0112 split.** The operator chose one button instead.
- **Replace the coordinator from inside the job.** The job cannot finish after its own container is replaced.
- **A Docker socket in an HTTP container, or an always-on updater that runs arbitrary commands.** Both widen host access beyond what the handoff needs.
- **Dispatch the environment build from the coordinator alone** (the approach in PR #592). It needs the coordinator upgraded before it works and duplicates the image workflow.
- **Rebuild every component for every commit, or retag old images as a new commit.** Both hide real provenance and pay unnecessary build, transfer, and restart time.
- **Fingerprint with the running coordinator's image renderer.** The running coordinator can predate the target's manifest/Dockerfile rules and predict the wrong tags; the pinned checkout computes the plan.

## Consequences

- A click only builds missing input-addressed images and only replaces components whose fingerprints changed. A click that
  changes the Deployment Backend or environment still pays for new image builds (about ten minutes when a fingerprint is
  new), then a coordinator restart (one to three minutes) only when the Deployment Backend group changed.
- Reused artifacts remain pinned by digest with their actual source commit and digest recorded on the job; components can
  legitimately run code from different source commits while the requested release revision stays visible in health checks.
- The Deployment Dashboard is briefly unreachable only when the coordinator restarts.
- Other deployments wait behind a handoff, because claims are paused.
- Image downloads happen before maintenance closes; the backend outage no longer includes registry transfer time.
- Vercel releases overlap with host fallback updates, while shared job-record writes stay serialized.
- The host-side upgrade script holds host privileges and is reviewed like the existing deploy scripts.
- Resources Dashboard, Factory Docs and the Staging Factory remain separate buttons (decision 1).

## Verification

- Unit tests cover the handoff state machine, the operator commands, the revision/fingerprint and downgrade rules, and
  the image workflow pins.
- `sandboxes/tests/test_deployment_artifacts.py` covers input fingerprints, target-revision plan generation, digest and
  source-commit resolution, selective workflow dispatch, reused/built component outcomes, pre-pull ordering, parallel
  Vercel/host updates, phase timings, and precise partial retries.
- `sandboxes/tests/test_deployment_handoff/` covers the handoff record and its transitions, the revision and downgrade
  rules, staging and the detached start, the pipeline routing, the operator commands, and `deployment-backend/upgrade.sh`
  run against fake `docker` and `curl`: a healthy install, a busy host, a revision that never reports, a failed completion,
  and the two rollback outcomes.
- The Vercel dashboard tests cover per-kind releases that preserve an unchanged dashboard and verify each deployment
  against its own recorded commit.
- The one-time bootstrap is run by the operator. The first click after it is checked against the job's logs, artifact
  provenance, and the live revision.

## Amendment (2026-12-16): the Core Factory Stack and the Core Deployment Stack

The operator split the earlier one-button scope into two named stacks. The **Core Factory Stack** is the deployable set that makes a Factory Dashboard work: the Factory Backend (automation worker and runtime), the Factory Dashboard (Vercel release and Factory Host fallback), both Development Sandbox Environment Image variants, and the Host Ingress Proxy route configuration for the apex and `api.` origins. The **Core Deployment Stack** is the deployment machinery: the Deployment Backend (API and dashboard, docs, resources, and staging workers, with its SQLite state and snapshots preserved), the Deployment Dashboard (Vercel release and Factory Host fallback), the deployment images (`deployment-backend-api`, `deployment-backend-worker`, and `deployer-web`), and the Host Ingress Proxy route configuration for `deploy.` and `/deployment-api`. Visible UI uses these names; internal identifiers (Deploy Kind `dashboard`, `/api/dashboard/deploy`, `dash-` IDs, `DashboardDeployRecord`, and environment variables) stay unchanged. Where the decisions above place Deployment Backend or Deployment Dashboard in the button's scope or use the coordinator handoff, this amendment supersedes them.

1. **Core Factory Stack only in the Deployment Dashboard button.** The Deployment Dashboard's **Deploy Core Factory Stack** button (renamed from **Deploy Factory Dashboard**) deploys only the Core Factory Stack at one pinned `main` commit. It no longer performs the coordinator handoff of decisions 5–7, updates Deployment Backend, updates the Deployment Dashboard fallback, or releases the Vercel Deployment Dashboard. Preflight refuses when Deployment Backend or Deployment Dashboard inputs changed, naming the Factory Dashboard's **Deploy Core Deployment Stack** button and the CLI fallback.
2. **Rollback before admission for the Core Factory Stack.** The job keeps Factory Backend admission closed through Factory Backend replacement, host Factory Dashboard fallback update, and the public usage canary. On any failure before reopening, it restores the previous Factory Backend and host fallback and fails the job. It runs a compatibility preflight between the target backend and the previously published Vercel dashboard. A Vercel release failure reports a partial outcome with retry at the same commit only when the host stack is verified healthy and compatibility is proven. The job still pins one commit and replaces only changed, input-addressed artifacts (decisions 2–4).
3. **Core Deployment Stack upgrades from the Factory Dashboard.** The Factory Dashboard gains a **Factory Settings → Deployment** section showing the running Deployment Backend and Deployment Dashboard commits against target `main` and the **Deploy Core Deployment Stack** button, available only with a saved Factory Host connection and no active deployment job. A new Factory Backend route uses the saved Factory Host connection to stage pinned files on the Factory Host and start a fixed detached host-side upgrade script (`deployment-backend/deployment-stack.sh`), replacing and verifying Deployment Backend and then the host Deployment Dashboard fallback. The Factory Backend releases and verifies the Vercel Deployment Dashboard (the `deployer` kind) through the existing `/api/vercel/dashboards/*` routes. Progress is recorded in `factory.db` and the host log. The HTTP container has no Docker socket and runs no arbitrary SSH command; the CLI remains for bootstrap and recovery.
4. **Same guarantee for the Core Deployment Stack.** The upgrade keeps admission closed through replacement and verification. On failure it restores the previous Deployment Backend files and images and the host Deployment Dashboard fallback, and fails the job. It verifies `deploy.<domain>/api/status` at the pinned commit; a Vercel release failure reports a partial outcome with retry only when the host stack is verified healthy and compatibility is proven.
5. **Bootstrap stays CLI-first.** Fresh-host commissioning remains CLI-bootstrapped before either button is available: Docker and SSH setup, host key pin, Deployment Backend bootstrap, Caddy wildcard TLS and DNS, and root `.env`. Older ADR references to **Deploy Factory Dashboard** name what is now **Deploy Core Factory Stack** in this narrower scope.


## Amendment (2026-12-16): Consumer Deployment Mode

**Status**: Accepted. Amends the deployment input source through [ADR 0218](0218-official-release-channel-and-consumer-deployments.md).

The Core Factory Stack, Core Deployment Stack, Resources Dashboard, Staging Factory and Factory Docs deployment paths can run in **Consumer Deployment Mode** (`FACTORY_DEPLOYMENT_CHANNEL=official-release`). In that mode they resolve a verified Official Release manifest instead of Git/GitHub, pin every image by the manifest's anonymous GHCR digest, fetch the checksummed source archive, and require no `GH_TOKEN`, `GH_ORG_NAME`, GHCR credential, or GitHub App for deployment. The default Source Deployment Mode keeps the GitHub/GHCR build and checkout behavior described above for contributors and forks. `modal-sandbox onboard` drives the consumer installation from a loopback pre-dashboard wizard.

## Amendment (2026-12-20): host dashboard fallbacks retired and the Deployment Dashboard marker

The Factory Host dashboard web fallbacks are retired ([ADR 0200](0200-dashboards-use-an-authenticated-host-api-and-saved-provider-snapshots.md), 2026-12-20 amendment). The **Core Factory Stack** no longer deploys, updates, health-checks, or rolls back a host Factory Dashboard web fallback. It still deploys and verifies the Factory Backend first, keeps admission closed through replacement and verification, restores the previous Factory Backend on failure before reopening, releases the Vercel Factory Dashboard (`kinds: ["dashboard"]`), reports a partial outcome with retry for a Vercel-only failure, and preserves rollback-before-admission and compatibility preflight semantics. The **Core Deployment Stack** host script replaces and verifies Deployment Backend only; it no longer stages, deploys, health-checks, or rolls back `/opt/dashboard-deployer` web. The Factory Backend or CLI then releases and verifies the Vercel Deployment Dashboard (`kinds: ["deployer"]`). Recovery verifies the Factory Backend and Vercel releases without host fallback container health checks. `modal-sandbox infra deployer` is retired and refused with guidance to **Factory Settings → Deployment → Deploy Core Deployment Stack**, `modal-sandbox infra deployment-backend upgrade`, and `modal-sandbox infra dashboards`; `modal-sandbox infra dashboard` deploys Factory Backend and host API/CLI routes without a host web upstream or apex fallback while preserving `--staging` and `/opt/sandbox-dashboard/.data`.

The Core Factory Stack preflight keeps refusing when Deployment Backend or Deployment Dashboard inputs changed. The Deployment Dashboard input marker is no longer `/opt/dashboard-deployer/.env`; the verified Factory Backend persists an unambiguous `input_fingerprints.deployer` marker with the saved deployer Vercel dashboard release/checkpoint (from the pinned `vercel-deployer` plan group, or `FACTORY_DEPLOYER_VERCEL_FINGERPRINT` in Official Release mode). Preflight reads the saved deployer Vercel dashboard state through the authenticated host API `GET /api/vercel/dashboards` (the deployment dashboard worker has no direct `factory.db` access) and compares that marker. Missing, unreadable, unverified, or mismatched deployer state is stale and refuses with the **Deploy Core Deployment Stack** button and `modal-sandbox infra deployment-backend upgrade --commit <commit>` guidance, without retired `infra deployer` guidance. Deployment Backend input-change refusal keeps comparing its running fingerprint (or revision fallback) from `/opt/deployment-backend/.env`.

The Official Release manifest and CI image list are the 9 images left after [ADR 0225](0225-retire-automations-and-testing-from-the-core-factory-stack.md) removed `automation-worker`, `automation-runtime`, and `testing-runner`, including `dashboard-web` for Staging Factory and Installed Local Factory ([ADR 0209](0209-installed-local-factory-on-linux.md)); `deployer-web` publication remains a separate future decision ([ADR 0218](0218-official-release-channel-and-consumer-deployments.md), [ADR 0221](0221-docker-hub-is-the-only-published-environment-image-registry.md)). Where this amendment and the earlier decisions or the 2026-12-16 amendments mention host dashboard fallbacks, the earlier text is superseded.

Both stacks use the shared durable `waiting` status and `WaitingCheckpoint` contract ([ADR 0200](0200-dashboards-use-an-authenticated-host-api-and-saved-provider-snapshots.md), 2026-12-20 amendment). A missing image build or submitted Vercel release persists a checkpoint and exits `waiting`; explicit **Refresh build status** / **Refresh deployment status** advances only that scope once. For the Core Factory Stack, maintenance still closes only after required images are available and verified; rollback-before-admission, backend-first verification, partial dashboard retry, and the 2026-12-20 deployer-marker preflight are unchanged. For the Core Deployment Stack, the host script wait is local process tracking, while provider readiness is explicit Refresh; a waiting run keeps the same-kind guard until Refresh, Retry, or explicit supersede and never blocks unrelated Deploy Kinds.

## Amendment (2026-12-24, interim): previous-release preflight

The previous-release preflight does not require the compose file; it ends when a Core Factory Stack rollout's accepted record names the pinned commit. The pinned target release keeps the compose-file requirement, and the server, host-route, Dockerfile and maintenance-route checks still apply to the previous release. Operator decision, run 10, option 1. This is an interim waiver, not a new decision. A rollback to a commit without the compose file is refused or needs recovery; that is the accepted interim risk.

## Amendment (2026-12-25): the stack image lists drop retired and Vercel-released images

The Core Factory Stack gates on `factory-backend` and both environment variants only; the Factory Dashboard is a Vercel source release, so `dashboard-web` is no longer a stack gate ([ADR 0200](0200-dashboards-use-an-authenticated-host-api-and-saved-provider-snapshots.md), 2026-12-25 amendment). The Core Deployment Stack gates on `deployment-backend-api` and `deployment-backend-worker`; `deployer-web` is retired. The `vercel-deployer` marker is the fingerprint of the `dashboard-deployer/` source tree in Source Deployment Mode, and the release commit in Consumer Deployment Mode, because no image is pinned for either Vercel dashboard. The one-time change of that marker means the first Core Factory Stack preflight after this change asks for a Core Deployment Stack upgrade before it proceeds.

On 2026-12-25 the Official Release manifest lists the 7 required images: five GHCR stack images (`factory-backend`, `t3-host`, `resources-web`, `deployment-backend-api`, `deployment-backend-worker`) and the two Docker Hub environment variants, and the required-image check in `.github/workflows/official-release.yml` expects the same 7 names. CI still publishes `dashboard-web` for the Installed Local Factory only, outside the manifest, and `deployer-web` is retired. This supersedes the 9-image count in the 2026-12-20 amendment above. It states a count that [ADR 0200](0200-dashboards-use-an-authenticated-host-api-and-saved-provider-snapshots.md), [ADR 0218](0218-official-release-channel-and-consumer-deployments.md) and [ADR 0221](0221-docker-hub-is-the-only-published-environment-image-registry.md) already record in their 2026-12-25 amendments, so it is a dated clarification of a fact, not a substantive amendment.

## Amendment (2026-12-26, #971): a host-verified waiting Core Deployment Stack run refuses supersede

The waiting paragraph of the 2026-12-20 amendment is narrowed for a Core Deployment Stack run whose Factory Host stack is verified. Such a run waits only for its Vercel Deployment Dashboard checkpoint, so any new start, including explicit supersede, is refused with `409`, the saved Vercel checkpoint and run stay unchanged, and **Refresh deployment status** is the only continuation. Build-waiting Core Deployment Stack runs keep explicit supersede.


## Amendment (2026-12-27, #880): host-service slices and the transition

[ADR 0248](0248-factory-backend-host-service.md) adds the Factory Backend host service, dependency lock and host-service install/update/rollback path without changing the one-click Core Factory Stack deployment or the Official Release image set. `factory-backend` stays in the Core Factory Stack and Official Release manifest, and the container stack remains the default until Preview and Production cutovers are accepted and explicitly authorized (#723/#901). Removing `factory-backend` from the manifest, the accepted-deployment record and automatic rollback retired by [ADR 0247](0247-remove-the-core-deployment-stack.md), and the Local Factory backend migration remain deferred; pinned CLI reuse (#948/#1039) was implemented on 2026-12-28 for the Factory Backend host-service release environment ([ADR 0248](0248-factory-backend-host-service.md) S2.5 amendment).

## Amendment (2026-12-29, #584): CLI live deployments use the public usage canary gate only

Operator decision D-A ([#1100](https://github.com/sFactory0/software-factory/issues/1100) Q1, 2026-12-29, option A) settles the live CLI deployment contract after [ADR 0247](0247-remove-the-core-deployment-stack.md) removed the deployment jobs and automatic rollback. `modal-sandbox infra dashboard` is the only live deployment path. It replaces the Factory Backend and wires the apex and `api.` routes before running the public usage canary (`/api/t3-usage/*` on the Factory Host API origin, retrying up to 120 seconds). A passing canary completes the deployment; a failed canary exits `1` after the Factory Backend and routes are already replaced, leaving the stack in place. The CLI path closes no maintenance or admission window and performs no automatic rollback or restoration. Recovery is operator-driven: redeploy a known-good commit or fix forward through the existing Factory Reservation and CLI.

The public-usage-canary requirement of the 2026-12-16 amendment decision 2 is retained. Its admission-closed, rollback-before-admission, and partial-retry clauses, and the conflicting admission and rollback wording in the 2026-12-20 amendment, are superseded for the CLI path and are historical. The same conflicting wording in [ADR 0105](0105-combined-factory-backend-and-dashboard-deployment.md)'s 2026-12-16 amendment is likewise superseded by this amendment and [ADR 0247](0247-remove-the-core-deployment-stack.md).
