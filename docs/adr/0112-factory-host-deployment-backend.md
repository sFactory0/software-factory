# Factory Host Deployment Backend

> **Amended by [ADR 0260](0260-serverless-vercel-control-plane.md) (2026-12-31, issue #1176).**

The serverless Vercel control plane supersedes this record's host-deployment assumptions: the Factory Backend runs as stateless Vercel Python Functions rather than a host container or host service, Host Ingress Proxy and host deployment services retire, and the VPS hosts only PostgreSQL 16 databases plus the cron/systemd job trigger. The historical deployment-backend decisions and recovery constraints remain as context.

**Status**: Accepted. Shared understanding confirmed, including implementation, required checks, backup/restore rehearsal, and verified live cutover. Amends the Deployment Backend hosting decisions in [ADR 0105](0105-combined-factory-backend-and-dashboard-deployment.md) and [ADR 0111](0111-factory-host-backend-and-sqlite-state.md). **Amended by** [ADR 0215](0215-one-click-deploys-the-whole-factory-stack.md) (independent upgrades; ordinary jobs never replace their own coordinator), [ADR 0185](0185-factory-host-connection-in-the-factory-dashboard.md): the Factory Backend may hold the Factory Host SSH connection to deliver it to factory-repository sandboxes and to merge it into the Deployment Backend's active snapshot; deployment workers keep independent snapshots and never depend on the Factory Backend during execution. **Amended by** [ADR 0247](0247-remove-the-core-deployment-stack.md) (Core Deployment Stack removal). **Amended by [ADR 0248](0248-factory-backend-host-service.md)** (host-service socket/host-credential policy and host-service package path; Core Deployment Stack stays removed).

Move the complete Deployment Backend from Modal to the Factory Host. The user selected this migration after investigation reproduced first-request timeouts between Deployment Dashboard and the Modal Deployment Backend. The observed timeouts motivate reconsidering deployment hosting; their precise cause has not been conclusively established.

ADR 0111 deliberately retains Deployment Backend outside the Factory Host so deployment state and orchestration remain available during host infrastructure failures. This proposal reopens that trade-off. Deployment Backend and Factory Backend remain distinct domain concepts under the existing glossary.

## Confirmed decisions

- Migrate Deployment Backend HTTP endpoints, all three deployment job types (Factory Backend/Dashboard, Resources Dashboard, and Factory Docs), deployment history, and configuration snapshots together. Deployment control and its retained state must no longer depend on Modal. Development Sandboxes continue to run on Modal.
- Accept that a Factory Host outage also takes deployment control offline. Recovery may require SSH or the VPS provider's console. Document and verify that recovery procedure as part of the migration; an always-running external deployment controller is not required.
- Run Deployment Backend in its own Docker Compose project, separate from Factory Backend, Factory Dashboard, and Deployment Dashboard. Give it automatic restart and independent CLI upgrades. Sharing the Factory Host does not combine their upgrade lifecycles. *ADR 0215 supersedes the upgrade rule for the one-click deploy: a job hands the upgrade to the host, and claims stay paused until the new revision is verified.*
- Give Deployment Backend its own SQLite database and persistent data directory, independent of Factory Backend's database and Resource Plane PostgreSQL. Deployment history, checkpoints, and execution ownership must remain available during changes to those stacks.
- An interrupted running job requires explicit recovery before another deployment may touch the same target. Preserve its checkpoints, report that recovery is required, and verify the actual target state before continuing or restoring. A worker restart must not blindly repeat operations whose outcome is uncertain.
- Separate Deployment Backend HTTP handling and job execution into different containers within its Compose project. Status handling must remain responsive while workers run deployment tools or restart.
- Keep explicit recovery as a CLI operation initially. Deployment Dashboard must identify jobs requiring recovery and display the required command.
- Provide manual backup and restore covering the deployment database and configuration snapshots together. Before cutover, save an encrypted backup outside the Factory Host and verify recovery from it. Automatic recurring external backups are outside this migration.
- Pause new deployment submissions during cutover, wait for running deployment jobs to finish, transfer final state, and switch the dashboard to the new backend. Running applications and Development Sandboxes remain available. The old and new controllers must never both be able to execute deployment jobs during the handover.
- Reuse SSH from deployment workers to the Factory Host for container replacements and host configuration changes. Only deployment workers and the recovery CLI receive host-management credentials. Their SSH access carries host administration privileges; the HTTP and dashboard containers receive no such credentials or direct Docker socket access.
- Expose Deployment Backend over the private Docker network and a host-loopback access point. Deployment Dashboard uses the private interface through its existing authenticated forwarding routes; local development uses an SSH tunnel. Preserve existing authenticated forwarding entrypoints used by callers. A new public Deployment Backend hostname is not required.
- Verify the migrated controller with controlled live deployments of all three job types, using explicitly selected pinned revisions and the normal maintenance procedure where required. Automated checks and a backup/restore rehearsal precede these live checks.

## Preserved deployment behavior

Pin one commit for combined Factory Backend/Dashboard deployment. Build or ensure GHCR images through the existing GitHub Actions workflow before entering maintenance; moving execution to the Factory Host does not move application image builds onto it. Verify Factory Backend before replacing Factory Dashboard, preserve the 15-minute drain bound, and abort before replacement when active work does not drain. Preserve backend rollback and verified-backend dashboard-only retry behavior. Retain existing exclusion between Factory Dashboard and Resources Dashboard deployments, while Factory Docs remains an independent target. Resources Dashboard keeps its existing failure policy; interrupted-job recovery does not introduce an automatic rollback of database migrations.

Deployment Backend and Deployment Dashboard retain independent CLI upgrades. Ordinary deployment jobs do not replace the infrastructure executing those jobs. *Superseded by [ADR 0215](0215-one-click-deploys-the-whole-factory-stack.md) for the one-click deploy.* Deployment history remains readable during maintenance, and shared authentication continues to apply to the HTTP interface.

## Implementation details

Give the deployment stack its own directory, proposed as `/opt/deployment-backend`, outside the stacks it replaces. Keep SQLite queue, history, checkpoint, and ownership metadata in its persistent data directory. Enqueue jobs and claim execution transactionally, and use short transactions so worker activity does not block status reads. Preserve queued jobs across restarts. An active job whose execution was interrupted requires explicit recovery; a stale timeout alone is not sufficient evidence for taking over a deployment.

Retain immutable, content-identified configuration snapshots in protected files mounted only into workers and recovery/backup tooling. SQLite records refer to snapshot identities without embedding host-management credentials. Preserve explicit CLI configuration refresh; changing unrelated host environment files does not silently change a job's bound configuration. Retain snapshots referenced by deployment or recovery records. Backup and restore capture the SQLite database and referenced snapshots as a consistent set, validate their contents before activation, and encrypt copies stored outside the host. Keep decryption material separately available for recovery.

Worker and recovery tooling must coordinate exclusive execution per deployment target, including host operations that might outlive an SSH connection. A worker process exit or missing heartbeat alone must not be treated as proof that all host commands have stopped. Recovery verifies that previous execution is quiescent, inspects the target against durable checkpoints, then deliberately restores or finalizes the recorded outcome before allowing another job on that target. An interrupted Factory Docs publication also requires inspecting publication state before repeating an operation with an uncertain outcome.

Add Deployment Backend API and worker packaging to the existing image workflow, including the Factory Docs toolchain. Replace Modal-dependent dispatch, state calls, configuration snapshots, and recovery/upgrade checks throughout deployment callers. Keep Modal credentials required by Development Sandbox provisioning separate from the identity needed to run Deployment Backend itself. Update CLI help, environment examples, the root README, architecture and operations guides, and relevant domain documentation alongside the implementation.

## Migration integrity

Preserving configuration snapshots requires their contents as well as the names referenced by deployment records. Before switching controllers, export and verify the retained deployment state and its referenced snapshots together. Validate record identities, snapshot references and contents, completed-job history, maintenance ownership, and jobs requiring recovery. Missing snapshot contents must be reported and resolved before cutover; substituting current credentials would change the retained configuration.

Execution ownership belongs to the running controller. Do not treat an imported claim from a retired Modal worker as evidence that a host worker owns the job. The handover must prove the old controller and its workers cannot execute jobs before enabling host execution. After host execution begins, rollback of the controller requires reconciling its newer durable state; the pre-cutover export is no longer a current execution ledger.

## Cutover and verification

1. Implement and check the host runtime, persistent state, dispatch, snapshot migration, recovery, backup/restore, client routing, and image packaging. Exercise failure and interruption scenarios before production use. Run required Python, dashboard, documentation, and file-budget checks.
2. Preflight historical deployment records and resolve their referenced configuration contents. Existing code stores Modal Secret names and does not provide a historical-snapshot exporter; implementing and verifying that export is part of the migration.
3. Deploy the new stack with job execution disabled. Verify private authenticated HTTP, persistent storage, worker-to-host SSH, and independent lifecycles. Rehearse backup/restore against an isolated destination that cannot execute production jobs.
4. Pause new submissions on the old controller and wait for running jobs to finish. If a job is interrupted or maintenance remains owned, explicitly recover it before the handover. Fence old execution, export final state and snapshots, save the encrypted backup outside the Factory Host, and validate the import with new execution still disabled.
5. Update the relevant authenticated forwarding clients to use the private host interface. Confirm only the new controller can execute jobs, then enable its worker and reopen submissions. Preserve all imported job identities and final outcomes; reconcile old claims rather than assigning them to new workers.
6. Run controlled live Factory Backend/Dashboard, Resources Dashboard, and Factory Docs deployments at explicitly selected pinned revisions. Use normal maintenance for the combined deployment and verify reported commits, status, logs, and target health. The submission pause itself leaves applications and Development Sandboxes available; these live deployments have their usual maintenance or container replacement effects.
7. Verify the documented SSH/provider-console recovery path and retire the old Modal Deployment Backend after successful handover and checks. Keep the verified backup and a recovery procedure that accounts for jobs executed since cutover.

The user confirmed the completed design and authorized implementation and verified production cutover.

## Amendment: Factory Host connection in the Dashboard

[ADR 0185](0185-factory-host-connection-in-the-factory-dashboard.md) lets the Factory Backend hold the Factory Host's SSH address, user, port, private key, and confirmed host keys as one write-only Host Configuration connection. The reason is deliberate delivery: newly launched factory-repository sandboxes and new deployment jobs use the connection the operator verified in Settings, and project sandboxes receive none of it.

The independence rule above still holds. Activation merges the SSH fields into the Deployment Backend's currently active immutable snapshot through its private API; existing jobs retain the snapshot they captured, and workers never call the Factory Backend while executing. A Factory Backend outage does not stop queued work. The API container now mounts the snapshot directory so it can apply that merge, while the public Deployment Dashboard still receives no host credentials.

## Amendment (2026-12-13): three rules absorbed from retired records

These rules govern the same code and are unchanged:

- **Factory Docs publishes to Cloudflare Pages, and nothing else hosts it.** The Factory Docs job clones the pinned commit, runs `zensical build --strict`, and uploads to Cloudflare Pages at `https://docs.<APPS_BASE_DOMAIN>` ([ADR 0100](0100-cloudflare-documentation-deployer-and-modal-docs-retirement.md)). This rule is superseded by the 2026-12-15 amendment below.
- **A deployment packages the pinned commit only.** The operator's local working tree is never packaged, and there is no dirty-tree override, so an uncommitted local change cannot reach a deployment ([ADR 0105](0105-combined-factory-backend-and-dashboard-deployment.md)).
- **Pure read-only routes bypass maintenance admission.** `sandboxes/sandbox/deployments/_admission.py` holds the allowlist and `MaintenanceMiddleware` lets those requests through without an admission ticket; state-mutating routes and lazy-caching reads stay gated. Admission tracking is what keeps a backend replacement safe, so a new read route is added there only when it cannot write.

## Amendment (2026-12-15): Factory Docs publishes to Vercel through the shared Vercel connection

The Cloudflare-only hosting rule is replaced by the 2026-12-15 amendment to [ADR 0100](0100-cloudflare-documentation-deployer-and-modal-docs-retirement.md): the independent Factory Docs job keeps its strict pinned-commit Zensical build on the Factory Host and publishes a Vercel Build Output API v3 prebuilt upload to a dedicated Vercel project at `https://docs.<APPS_BASE_DOMAIN>`.

The independence rule still holds. The docs worker does not call the Factory Backend HTTP API. It mounts the Factory Host state directory read-write solely to use the shared host-side Vercel credential module against the existing connection in `factory.db`, including coordinated token refresh under a SQLite lease when the Factory Backend is stopped. The Vercel token is never placed in configuration snapshots; the other workers receive no Vercel token or shared credential mount. Cloudflare Pages is retained temporarily for rollback.


## Amendment (2026-12-27, #880): host-service socket and credential boundary

[ADR 0248](0248-factory-backend-host-service.md) keeps this record's deployment-worker and host-boundary rules while packaging the Factory Backend itself as a host systemd service. The host-service unit mounts no Docker socket and has no systemd `LoadCredential=` or mounted host SSH private key; it runs as the service-manager default user (root, no `User=` line) and its runtime environment comes from its 0600 `EnvironmentFile`. The process owns `FACTORY_DATA_DIR/factory.db`, which holds the Host Configuration records (`host_settings` and `host_credentials`, including the saved Factory Host connection private key) and separately the Provider Sign-ins tables (`provider_accounts`, `sign_ins`, and `sign_in_leases`). Host deployment and host operations continue through the pinned strict SSH connection (ADR 0185), and the retired accepted-deployment record, deployment jobs, checkpoints and automatic rollback removed by [ADR 0247](0247-remove-the-core-deployment-stack.md) are not reintroduced. A future operation needing a scoped socket or host privilege requires a specific design decision rather than a blanket grant.
