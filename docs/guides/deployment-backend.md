# Deployment Backend

**Factory Backend** manages sandboxes and workspaces. **Deployment Backend** runs combined backend/dashboard deployments, single-unit Resources Dashboard deployments, and independent Factory Docs deployments. **Deployment Dashboard** is the browser interface to Deployment Backend. See [ADR 0105](../adr/0105-combined-factory-backend-and-dashboard-deployment.md) and [ADR 0107](../adr/0107-resources-dashboard-deployment-and-naming.md).

Deployment Backend is the separate Modal App `sandbox-deployment-backend`, defined in `sandboxes/sandbox/deployment_function.py`. Its single state writer owns `factory-deployment-state-v1`; Factory Backend's state writer continues to own `factory-state-v1`. Neither deployment workers nor HTTP containers mount either state Volume directly.

## Bootstrap

Use a clean, committed revision pushed to the configured GitHub repository and containing both deployment definitions and maintenance tracking. Install the [factory requirements](../getting-started/prerequisites.md). All Modal commands below must use the same workspace/environment as Factory Backend.

1. Configure complete factory root `.env`, including shared `WEB_UI_USERNAME` / `WEB_UI_PASSWORD`, `GH_TOKEN`, `GH_ORG_NAME`, VPS SSH settings, `APPS_BASE_DOMAIN`, and Cloudflare settings. `RESOURCE_PLANE_SSH_KEY` must point to the actual private key file during bootstrap; its contents are captured for headless deployment.
2. Configure explicit deployment credentials with `MODAL_TOKEN_ID` / `MODAL_TOKEN_SECRET` and `MODAL_ENVIRONMENT` (default `main`), or select an active profile in `MODAL_TOKENS` using `MODAL_PROFILE` or its `active` field. A single configured profile can be selected automatically. Local Modal credentials can supply the token pair when no factory token configuration exists. Ambiguous multiple profiles fail validation.
3. Publish Deployment Backend:

   ```bash
   modal deploy sandboxes/sandbox/deployment_function.py
   ```

4. Set `DEPLOYMENT_BACKEND_URL` in root `.env` to its printed `fastapi_app` origin. Keep `SANDBOX_CONTROL_PLANE_URL` pointing to Factory Backend's Modal origin. Deployment Dashboard needs both origins and the shared Basic credentials, but never GitHub, VPS SSH, or Modal deployment credentials.
5. For the initial migration from the old backend, stop accepting traffic and background dispatch at ingress, then wait for old web/launch/quota/deploy workers to finish. Stop the old `sandbox-control-plane` App and confirm its old containers are stopped before publishing the maintenance-aware revision. Do not run this stop while user work is still active. The reserved API App must not own Development Sandboxes; the normal launcher uses separate named Apps.

   ```bash
   modal app stop sandbox-control-plane
   modal deploy sandboxes/sandbox/function.py
   ```

6. Publish the VPS interfaces:

   ```bash
   modal-sandbox infra dashboard
   modal-sandbox infra deployer
   ```

Initial CLI publication is separate from clicking the browser button. Subsequent **Deploy Factory Dashboard** clicks deploy Factory Backend first, verify the full revision, and deploy Factory Dashboard from that same revision. A backend without maintenance capability, a dirty/unknown deployed revision, or a mismatched Modal identity/environment fails before maintenance begins.

## Configuration snapshots

Deployment Backend captures the complete root factory configuration when published, including arbitrary keys and resolved VPS SSH key material. It does not reconstruct factory configuration from a runtime allowlist or assume the generic Central Config Store bundle is complete. Refresh settings and credentials through an explicit Deployment Backend CLI update.

Each combined job preserves immutable named Modal Secret references for its intended configuration and the previous backend configuration. Public job records contain references and revision identities, never configuration values. Factory Backend exports its complete captured configuration only through a workspace-authenticated Modal Function, not an HTTP endpoint. Previous snapshots remain available for restoration; do not remove Secrets referenced by retained deployments.

Dashboard-only retry requires the backend to still report the pinned full commit and the original configuration snapshot. It obtains dashboard settings from that verified backend snapshot, so refreshing Deployment Backend's configuration does not silently change a retry's deployment target.

## Maintenance and outcomes

Deployment Backend closes admission to state-mutating Factory Backend requests, background dispatch, and conditional state-modifying reads (such as pruning terminated Builder Workspaces), lets active admitted operations finish, and lets pure read-only `GET` routes remain untracked so dashboard refreshes avoid `deployment_state_operation` contention. Health and version probes also remain available. A drain exceeding 15 minutes fails without replacing the old backend, reopens admission, and reports the blocking operations. Existing Development Sandboxes keep running.

After draining, the worker stops the old backend App and confirms the old authority has no containers, running inputs, or queued inputs before publishing a replacement. The worker verifies the intended full backend revision before reopening normal requests and deploying the dashboard. The dashboard's live health response must report the same full revision before the job becomes ready.

- **Backend deployment/verification failure:** stop any partial backend revision, attempt restoration of the previous revision and its configuration, verify it, and reopen admission. The job remains failed even after successful restoration.
- **Restoration failure:** leave maintenance closed and retain the failed job and recovery references for CLI intervention.
- **Dashboard failure after backend verification:** retain the verified new backend, report `partial`, and offer **Retry Dashboard** at the same pinned commit. Do not automatically roll back a backend that may have accepted work. Releases must support the previous UI against the new backend during this interval.
- **Interrupted deployment worker:** keep its durable claim and checkpoints; never allow automatic stale takeover of a possibly active deployment. Use CLI recovery after the worker is confirmed idle.

**Resources Dashboard** deployments (`POST /api/resources/deploy`, `GET /api/resources/deploy`, `GET /api/resources/deploy/{deploy_id}`, worker `run_resources_deploy`) run without closing Factory Backend maintenance admission (blocking only during `deployment-backend-upgrade`), require `/opt/resource-plane/.env` to already exist from an earlier `modal-sandbox infra deploy` bootstrap, preserve `.env` and `.data/`, sync `WEB_UI_USERNAME` / `WEB_UI_PASSWORD`, embed `NEXT_PUBLIC_RESOURCES_COMMIT`, run `./deploy.sh`, converge `/opt/caddy/conf/apps/resource-plane.caddy` (`resources-web:3000`), and verify `https://resources.<APPS_BASE_DOMAIN>/api/health` (`resources_commit`, `postgres.status === "healthy"`, `seaweedfs.status === "healthy"`). Active **Factory Dashboard** and **Resources Dashboard** VPS builds reject each other with `409 Conflict`, and `resources-deploys/` jobs expire after 20 minutes (`STALE_DEPLOY_MINUTES`). Failed Resources Dashboard deploys surface `docker compose logs --tail=40 web` without `partial` retry or automatic rollback.

Factory Docs deployments use their own worker and records in Deployment Backend, and remain available while Factory Backend is under maintenance. Its existing deployment API paths are also forwarded by Factory Backend for compatibility; Deployment Dashboard talks directly to Deployment Backend to avoid that maintenance dependency.

## CLI recovery and independent upgrades

To recover a combined deployment whose worker exited or restoration failed, use the job ID shown in Deployment Dashboard:

```bash
modal run sandboxes/sandbox/deployment_function.py::recover --deploy-id dash-example
```

Recovery refuses to run while the deployment worker has running or queued inputs. Before backend replacement, it abandons the interrupted deployment without cancelling active backend work. After replacement started, it uses the retained previous revision/configuration to restore service. If the new backend was already verified, it verifies that revision and enables dashboard-only retry instead of rolling it back. Failed recovery leaves maintenance closed. Keep the original Modal deployment identity and complete configuration available on the recovery host. Activity reservations deliberately do not expire: a process dying before release can leave a reservation that prevents draining. Reconcile such reservations through the workspace-authenticated deployment state interface only after confirming the old backend containers are stopped; never clear reservations merely because they are old.

Deployment Backend and Deployment Dashboard are never updated by **Deploy Factory Dashboard**. For a Deployment Backend upgrade or configuration refresh, wait for all dashboard/resources/docs jobs to finish, drain backend activity, stop the old deployment state writer, publish the new service, then reopen admission:

```bash
modal run sandboxes/sandbox/deployment_function.py::prepare_upgrade
modal deploy sandboxes/sandbox/deployment_function.py
modal run sandboxes/sandbox/deployment_function.py::finish_upgrade
```

The first command closes admission and stops the deployed Deployment Backend after draining. Admission remains closed durably across this CLI update. Do not overlap deployment state authority revisions by skipping that command. Update Deployment Dashboard's configuration/build separately with `modal-sandbox infra deployer`.
