# ADR 0188: Factory Reservations Serialize Live, Staging, and Factory Host Work

**Status**: Accepted; implemented on 2026-12-11 for the command-line and Deployment Backend entry points listed under Decisions (builds on [ADR 0112](0112-factory-host-deployment-backend.md), [ADR 0151](0151-deploy-jobs-are-declared-by-kind.md), [ADR 0175](0175-factory-db-has-one-owner.md), and [ADR 0184](0184-a-staging-factory-runs-beside-the-live-factory.md); applies principles 8, 9, and 12 of `VISION.md`). **Amended by** [ADR 0247](0247-remove-the-core-deployment-stack.md) (Core Deployment Stack removal).

Several agents now work on one Factory Host at once. The Live Factory and the Staging Factory are isolated stacks, but they share one VPS, one Caddy, one Docker daemon, and one Deployment Backend. Before this decision, a deployment serialized only against other deployments of the same target, and only for the moment a remote command ran. Nothing reserved a factory while an agent deployed, verified, and cleaned up. Another agent could redeploy the same factory, reload shared ingress, or restore its database in the middle of that session.

## Decisions

1. **Three scopes, one ledger.** A **Factory Reservation** claims `live` (the Live Factory), `staging` (the Staging Factory), or `host` (the whole Factory Host). Live and Staging reservations coexist. A `host` reservation conflicts with both, because host maintenance can disrupt either factory. The conflict table is declared once in `sandboxes/sandbox/factory_reservations/_scopes.py`.
2. **Authority is the Deployment Backend's state volume.** The ledger is `factory-reservations.sqlite3` beside `deployment.sqlite3` in `/opt/deployment-backend/.data/state`. The Deployment Backend is independent of both factories, so its ledger survives a Live or Staging restart. Operator machines and factory sandboxes reach it over SSH by running a one-shot operator in the `dashboard-worker` image, which is the same path `modal-sandbox deployment` uses. A process on the Factory Host opens the file directly.
3. **Session ownership with heartbeat and release.** `modal-sandbox reservation acquire --scope <s> --purpose ...` returns an id and a token once. Only the SHA-256 digest of the token is stored. `renew` moves the expiry forward. `release` ends the session. Work run under the session carries `FACTORY_RESERVATION_ID` and `FACTORY_RESERVATION_TOKEN`, and each command verifies the reservation covers its scope before it acts.
4. **Commands reserve for themselves when no session exists.** A guarded command acquires its scope with a 5-minute lease, renews it every minute while it runs, and releases it on exit. A command refused by another holder prints the holder's id, owner, purpose, and heartbeat age, then exits with status 3. It changes nothing.
5. **Stale is not free.** A reservation that misses its heartbeat becomes **stale**. It still blocks other work. Only `takeover` replaces it, and only with `--confirm-previous-work-stopped`, because a lost SSH connection does not prove that the remote command has stopped. A holder whose reservation has gone stale is refused further operations under it.
6. **Work mapped to scopes.** The scope of each operation is declared in `_scopes.py` and enforced by the guard at the entry point named here.

   | Operation | Scope |
   |---|---|
   | `infra dashboard`; Deployment Backend `dashboard` jobs; `deployment recover dashboard` | `live` |
   | `infra dashboard --staging` and `--staging --down` | `staging` |
   | `state migrate`, `import-decisions`, `restore` on a Factory Host `factory.db` (chosen by path) | `live` or `staging` |
   | `infra deploy` (Resource Plane); Deployment Backend `resources` jobs; `deployment recover resources` | `host` |
   | `infra deployer` (Deployment Dashboard) | `host` |
   | `infra caddy` and `infra caddy restore` (shared Host Ingress Proxy) | `host` |
   | `infra deployment-backend bootstrap` and `upgrade` | `host` |
   | `infra t3-host` | `host` |
   | `deployment restore` and `deployment import` | `host` |
   | `docs` deploys; backups; status, logs, health; sandbox launches; a Local Factory database | none |

   The Staging dashboard deploy also writes the staging Caddy route. It is treated as part of that factory's deploy rather than as shared Caddy configuration, because the route file belongs to one factory. `infra caddy` is host scope.
7. **Deployment jobs wait rather than fail.** The Deployment Backend refuses a new `dashboard` or `resources` submission with HTTP 409 when a conflicting reservation exists. A queued job holds its scope while it executes. A job whose scope is reserved elsewhere stays queued, and the worker retries it when the scope is free. Existing deployment locks and recovery rules are unchanged underneath.
8. **Fail closed.** If the ledger cannot be reached, a guarded command does not run. It prints that the Factory Host ledger did not answer and exits with status 1. The one exception is the `infra deployment-backend` command (`bootstrap`, `deploy`, and `upgrade`, which all install the stack that holds the ledger) on a Factory Host where the Deployment Backend is not installed yet. It prints a warning and runs without a reservation. It also creates the shared `dbhost-network` when it is missing, so it is the first step on a fresh host. Every other guarded command on such a host is refused with exit status 1 and told to bootstrap the Deployment Backend first. Once the backend is installed, an unreachable ledger fails closed everywhere.

## Alternatives

- **A flock held for the whole session.** Rejected. A lock that is held by a process cannot be inspected by another agent, cannot show an owner or purpose, and cannot distinguish a live holder from a crashed one. A lease with a heartbeat can.
- **Store the ledger in each factory's `factory.db`.** Rejected. A Factory Host reservation has to be visible to both factories at once, so no single factory database can own it. A Staging database is also not reachable from Live.
- **Automatic takeover of stale reservations.** Rejected. A missed heartbeat does not prove the work stopped, and a takeover during an active `docker compose` run is the failure this decision exists to prevent.
- **Pass the token on the command line.** Rejected. Process lists and transcripts would expose it. The operator receives the request on stdin.

## Consequences

- An agent verifying the Live Factory can coexist with another agent changing Staging settings. An agent that reboots the VPS or reloads Caddy waits for both.
- The stored record for each reservation contains the owner, purpose, and timestamps. It never contains a token. The ledger file is mode 0600 in a 0700 directory.
- A deploy command adds about one SSH round trip at start and one at finish, and one per minute while it runs. A refusal is immediate.
- A crashed command leaves a stale reservation. The next agent is refused and must confirm the crashed work stopped before taking over. This is deliberate, and the refusal message names the command.
- The ledger is a separate file beside `deployment.sqlite3`. Deployment Backend backups do not include it, because reservations describe work that is running now and should not be restored.

## Not Yet Covered

These entry points still act without a reservation. Each needs a decision on how it reaches the ledger.

- **Factory Backend web routes.** Settings import and apply, Credentials Transfer apply, and host-ingress changes made from the Factory Dashboard run inside the factory containers. The Staging container has no Deployment Backend URL ([ADR 0184](0184-a-staging-factory-runs-beside-the-live-factory.md)), so it cannot reach the ledger without a configuration change. A follow-up ADR will decide how it reaches the ledger; until then these routes are unguarded.
- **Dashboards.** Factory Dashboard and Deployment Dashboard do not yet display reservations. `modal-sandbox reservation status` is the only view.
- **Break-glass recovery.** When an installed Deployment Backend's ledger is unreachable, guarded commands fail closed. There is no documented override for disaster recovery. Decision 8 has one exception, the backend install on a host with no ledger yet; no other command runs without a reservation.
- **Deployment Backend control.** `deployment pause`, `resume`, and `refresh-config` change admission and configuration for both factories and are not yet reserved.
- **Live verification.** This implementation did not run against the Factory Host. The SSH transport and the Deployment Backend container path are verified only through the in-container operator and fake transports.

## Verification

The unit tests use real SQLite files and an injected clock, and they run in the default suite. `test_reservations_ledger.py` covers conflicts across all scope pairs, stale blocking, takeover, token hashing, and an eight-way concurrent acquire with one winner. `test_reservations_guard.py` covers acquisition and release around a command, release on failure, heartbeats, session reservations, the backend-install exception, refusal of other commands while no ledger exists, and an unreachable ledger that still stops the command. `test_reservations_transport.py` covers the operator, token-on-stdin, refusal mapping, fail-closed behaviour, and the distinct exit status for a Factory Host without the Deployment Backend. `test_reservations_entry_points.py` covers the deploy commands, state writes, the Deployment Backend worker and API, and the Local Factory exemption. `test_reservations_scopes.py` checks that every Deploy Kind declares a scope.
