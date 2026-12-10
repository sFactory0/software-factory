# ADR 0184: A Staging Factory Runs Beside the Live Factory on the Factory Host

**Status**: Accepted; implementation delivered (amends [ADR 0099](0099-standalone-dashboard-deployer-and-staging-removal.md); builds on [ADR 0131](0131-local-factory.md), [ADR 0175](0175-factory-db-has-one-owner.md), [ADR 0179](0179-github-workflows-run-only-by-manual-dispatch.md) and [ADR 0183](0183-test-runs-execute-on-a-dedicated-testing-worker.md)).

Operators and AI agents can test uncommitted changes on a Local Factory, but the next step was a deploy straight to the **Live Factory** on the Factory Host at `https://<APPS_BASE_DOMAIN>`. Nothing exercised the real containerized Factory Host environment before that cutover. This decision adds a second, isolated control-plane stack on the same host, served at `https://staging.<APPS_BASE_DOMAIN>`.

## Decisions

1. **A Staging Factory is a whole stack, not a frontend copy.** `/opt/factory-staging` runs its own Factory Backend, Next.js dashboard, automation worker, and optional testing worker. It deploys either prebuilt commit images (`--commit <sha>`) or sources from the working tree (`--local-build`). It is distinct from a Factory Project's **Staging Environment**, which is the project's hosted application.
2. **The CLI owns the lifecycle.** `modal-sandbox infra dashboard --staging` deploys, and `--staging --down` stops. `--purge-data` additionally removes staging state. `--with-testing-worker` starts the opt-in testing worker. The Live Factory command keeps its existing flags and meaning.
3. **State, Docker objects, and network names are instance-scoped.** Staging keeps `factory.db`, `t3-usage/`, `automations/`, and `testing-reports/` under `/opt/factory-staging/.data`. Automation runtime containers and their run labels carry the `FACTORY_INSTANCE_ROLE`, so staging and live runs can execute concurrently without either reclaiming the other's container. Staging mounts an empty local directory in place of the Factory Host's `/opt/t3-host/state`.
4. **Docker DNS aliases must be unique, so staging uses its own Compose service names.** Compose adds the service name as a network alias on every network it joins. Two stacks sharing `dbhost-network` with a `factory-backend` service make that name ambiguous and can route the Live Factory's traffic to staging. `dashboard/docker-compose.staging.yml` therefore mirrors the production services as `factory-staging-backend`, `factory-staging-web`, and their workers with unique service names. Internal worker traffic uses the `factory-staging-private` network; only the web and backend services also join `dbhost-network` for Caddy. The production stack gains a per-instance `private` network for the same reason.
5. **Caddy gets a split route.** `/opt/caddy/conf/apps/factory-staging.caddy` sends CLI and `/api/t3-usage/*` paths to `factory-staging-backend:8000` and browser traffic to `factory-staging-web:3000`, mirroring the apex split. Staging never bootstraps or replaces the wildcard site.
6. **Staging is fenced from host-wide side effects.** A `FACTORY_INSTANCE_ROLE=staging` backend does not start the Quota Refresher, Google Drive backup, or T3 Connect reconciler unless `FACTORY_STAGING_BACKGROUND_WORKERS=1` is set explicitly. The dashboard reports its role at `/api/health` and shows a Staging badge, a banner naming the disabled features, and no Deployment Dashboard link.
7. **Credentials and callbacks stay inside staging.** `STAGING_WEB_UI_USERNAME` and `STAGING_WEB_UI_PASSWORD` may override the shared Basic-auth pair. `MODAL_SANDBOX_ENDPOINT_URL` points at `https://staging.<APPS_BASE_DOMAIN>`, so sandboxes launched from staging call back to staging. Staging receives no `DEPLOYMENT_BACKEND_URL` and never clones the Live `factory.db`; Connections and Sign-ins are entered in staging's own Settings or imported with an explicit Credentials Transfer.

## Consequences

- An operator or agent can verify a change against the real host images, Caddy, SQLite, Docker socket, and Modal integration before merging or deploying it to the Live Factory.
- Staging costs the host a second backend, web container, and worker set while it runs; `--down` releases them and keeps `.data` for the next session.
- A staging deploy cannot change `/opt/sandbox-dashboard`, live containers, live `factory.db`, or apex routes. The reverse is also true: a live deploy does not touch staging.
- Credentials are not shared automatically. Testing against real providers requires a staging-specific Sign-in, a dedicated Modal Profile, or an explicit Credentials Transfer.
- Per-PR Preview Factories and browser-triggered staging deploys from the Deployment Dashboard remain deferred; this decision covers one operator-triggered Staging Factory.

## Verification

Unit tests cover the staging target, environment builder, CLI dispatch, teardown scope, Compose service names, health role, server worker fencing, and automation container scoping. Live verification is `modal-sandbox infra dashboard --staging --local-build`, checking `/api/health` reports `instance_role: "staging"`, the usage routing canary passes, and the Live Factory stays reachable; `--staging --down` then leaves live state untouched.
