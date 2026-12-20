# Test Runs Execute on a Dedicated Testing Worker

**Status**: Accepted; implemented; the live suite is operator-run (tracking issue [#483](https://github.com/sFactory0/software-factory/issues/483), builds on [ADR 0111](0111-factory-host-backend-and-sqlite-state.md), [ADR 0119](0119-dashboard-domain-modules.md), [ADR 0130](0130-host-configuration-in-the-factory-dashboard.md), [ADR 0131](0131-local-factory.md), [ADR 0147](0147-automation-tasks-outlive-their-authoring-sandboxes.md), [ADR 0175](0175-factory-db-has-one-owner.md) and [ADR 0179](0179-github-workflows-run-only-by-manual-dispatch.md)). **Superseded by [ADR 0224](0224-retire-automations-and-testing-from-the-core-factory-stack.md)**

The Factory Dashboard needs a Testing section where an operator starts a live end-to-end suite of a factory component, watches it, and later plays back a recorded browser journey. The first suite drives the existing live Issues journey against the Automations component. A Test Run is none of the things the factory already runs: it is not an Automation Run, which would make Automations the system under test while it also executes the test, and it is not an Issue Verification Session. This decision places Test Runs so that their execution, storage and control do not leak into each other.

## Decisions

1. **A Test Run is its own record.** One Test Run is one execution of one suite of one Testing Component. It lives in a `test_runs` table in `factory.db`, owned by the Factory Backend under [ADR 0175](0175-factory-db-has-one-owner.md). It is never written as an Automation Task or Automation Run.
2. **The Factory Backend owns control and history.** It declares the components and suites, checks prerequisites, creates and cancels Test Runs, records progress and outcomes, and serves reports and artifacts behind the same Basic-Auth dependency as the rest of the API. The browser never sends secrets to these routes.
3. **A dedicated testing worker owns execution.** A separate process (the Testing Worker) claims one queued Test Run at a time, starts an isolated dashboard, backend and automation worker, runs the suite, and reports back through the Backend API. It never opens `factory.db`. Hosted, it runs as a service of the Factory Host; on a Local Factory, the local launcher starts it beside the other processes.
4. **At most one Test Run is active.** A partial unique index over an `active_slot` column (set to `1` while a run is `queued` or `running`, `NULL` otherwise) makes a second active run fail at the database, not only in application code. Creating a run with a `client_request_id` that already exists returns that run, so repeated clicks never start a second execution.
5. **Leases recover interruptions.** A claimed run holds a lease that the worker renews with heartbeats. When a lease expires, the Backend marks the run `interrupted`, clears its `active_slot` and records the external identities it knows. The Backend never restarts an interrupted run by itself, so a restart cannot launch duplicate live work.
6. **Reports are durable and outside disposable state.** The worker writes `report.json`, videos, screenshots and the suite log into `FACTORY_TESTING_REPORTS_DIR/<run id>/` (default `<state dir>/testing-reports`). The temporary Local Factory state (SQLite, workspaces, staged credentials) is never an artifact. Artifacts are served only by name from the run's registered artifact list.
7. **Components are declared once.** The component and suite registry is typed data in `sandboxes/sandbox/testing/`. The Backend serves it and the dashboard renders from it. A suite id that the worker does not implement is a deployment error reported by the readiness check, not a silent skip.

## Contract

### Records

`test_runs` columns: `id` (text primary key, `trun_` prefix), `component`, `suite`, `status` (`queued`, `running`, `passed`, `failed`, `error`, `cancelled`, `timed_out`, `interrupted`), `active_slot` (`1` or `NULL`, unique), `client_request_id` (unique, nullable), `cancel_requested` (0/1), `worker_id`, `lease_expires_at`, `stage` (current stage id), `stage_message`, `stages` (JSON list of stage rows), `report` (JSON, set on finish), `artifacts` (JSON list), `error` (text), `created_at`, `started_at`, `finished_at`, `updated_at`, `revision` (integer incremented on every write).

Terminal statuses are `passed`, `failed`, `error`, `cancelled`, `timed_out` and `interrupted`. `passed` requires every required stage to pass and every required artifact, including a finalized `video.mp4`, to be present; the Backend rejects a `passed` finish that lacks them.

### Routes (Basic Auth, same router dependency as the rest of the API)

| Method | Route | Purpose |
| --- | --- | --- |
| GET | `/api/testing/components` | Declared components and suites, each with prerequisites (`ready`, `missing`, `unknown`, with detail and an action link) and `can_start`. |
| GET | `/api/testing/runs?component=&limit=` | Runs, newest first, with the active run first when one exists. |
| POST | `/api/testing/runs` | Body `{component, suite, client_request_id}`. Creates a `queued` run. `409` when another run is active (body names it); `412` with the unmet prerequisites; returns the existing run for a repeated `client_request_id`. |
| GET | `/api/testing/runs/{id}` | One run with stages, stage message, report (when finished) and artifact list. |
| POST | `/api/testing/runs/{id}/cancel` | A queued run becomes `cancelled` at once. A running run gets `cancel_requested=1`; the worker observes it on heartbeat. |
| DELETE | `/api/testing/runs/{id}` | Deletes a terminal run, its rows and only its own artifact directory. `409` while active. |
| GET | `/api/testing/runs/{id}/artifacts/{name}` | Streams one registered artifact with its media type. Names outside the registered list return `404`. |
| POST | `/api/testing/worker/claim` | Body `{worker_id, lease_seconds}`. Atomically moves the oldest queued run to `running`, sets the lease and returns it, or returns `null`. Also records worker presence. |
| POST | `/api/testing/runs/{id}/heartbeat` | Body `{worker_id, stage, stage_message, stages}`. Renews the lease and returns `{cancel_requested}`. A stale `worker_id` gets `409`. |
| POST | `/api/testing/runs/{id}/finish` | Body `{worker_id, outcome, report, artifacts, error}`. Moves the run to its terminal status and clears `active_slot`. A second finish or a stale worker gets `409`. |

### Artifact names

`report.json`, `video.mp4` (H.264 in MP4, `yuv420p`, `+faststart`), `screenshots/desktop.png`, `screenshots/mobile.png`, `logs/harness.log`. The worker lists only names it actually wrote; the Backend derives the allowed set from that list, and a missing video on a passing run is a rejected finish.

### Report

`report.json` contains: `outcome`, `component`, `suite`, `started_at`, `finished_at`, `duration_ms`; `revision` (tested source commit); `runtime` (mode such as `next-dev`, automation base image id, testing runner image id); `stages` (id, label, status `pending|running|passed|failed|skipped`, times, message); `failures` (stage, reason, `kind` of `infrastructure` or `behavior`); `fixture` (repository, Issue, pull request, comment URL, fixture main before and after); `model` and delegated-child evidence; `independent_verification`; `reload`; `recording` (`recorded` with bytes and frame count, or `not_recorded` with the reason, or `failed`); `artifacts`; `cleanup` (`completed`, `partial` or `failed`, with per-item detail); `service_logs` (`not_archived` with reason in v1).

A run whose browser never started has `recording.status = not_recorded` and says why. Recording or cancellation failure never produces `passed`.

### Prerequisite keys

`opencode_sign_in` (Provider Sign-in `opencode` is signed in), `github_access` (GitHub token configured for the fixture), `fixture_repository` (the fixture repository is in the Repository Catalog), `testing_worker` (a worker claimed within the last 60 seconds), `runner_image` (the worker reported its runner image identity in its last claim). Each key is declared once in the registry; the readiness check reads only the stores that already own the fact.

## Alternatives

- **Dispatch the suite as an Automation Task.** Rejected: Automations is the system under test, so its own queue would run the test that judges it, and the test's sandboxes would show up in the operator's Automation history.
- **Run the suite inside the Factory Backend process.** Rejected: a browser, Docker runs and minutes of live inference would share the request server's lifetime, and a restart would lose the run rather than record an interruption.
- **Let the worker write `factory.db` directly.** Rejected by [ADR 0175](0175-factory-db-has-one-owner.md): one database owner keeps the single-active invariant in one place.
- **Store videos in SQLite.** Rejected: artifacts are large, and the report directory can be backed up and deleted without touching the database.
- **Record the operator's desktop.** Rejected by the issue: the recording is the automated browser's viewport, so a report never captures unrelated work.

## Consequences

- Test history survives factory restarts and Local Factory cleanup, and each report links to the revision and images it tested.
- A worker outage shows up as readiness, not as a silent queue: `testing_worker` turns `missing` and `can_start` turns false.
- The Node harness keeps one implementation of the journey and evidence rules; the CLI and the worker call the same suite module.
- Live runs consume GitHub and model quota. The dashboard states this beside the Test action, and no scheduled or automatic execution exists in this decision.
- Deleting a report removes its files and rows only; it never touches the fixture repository or unrelated factory work.

## Verification

Backend contract tests cover idempotent creation, the single-active rule under concurrent claims, the atomic claim, heartbeats and cancellation, lease-expiry interruption, finish validation, artifact name allowlisting and path containment, deletion scope and authentication. Harness tests cover incremental report writes and recording status. Live verification on the fixture repository is an operator-run step recorded in the PR evidence; a local run does not establish Factory Host behaviour.
