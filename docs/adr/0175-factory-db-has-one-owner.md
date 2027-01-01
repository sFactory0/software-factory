# The Factory Host SQLite Database Has One Owner

> **Amended by [ADR 0241](0241-core-secrets-stack-and-secrets-store.md)** (2026-12-25): the Secrets Store is a separate SQLite file with its own owner, the Secrets Store API. It is the one exception to the one-owner rule, and it reuses this database policy. `factory.db` keeps one owner.

> **Amended by [ADR 0260](0260-serverless-vercel-control-plane.md) (2026-12-31, issue #1176).**

The one-owner-per-database principle stands: the Resource Plane System Database, the Factory state database and the Secrets Store each have one owning service and a dedicated PostgreSQL 16 database on the VPS (Local Factory uses local PostgreSQL on the same schema). This record's SQLite database policy (`FactoryDatabase` WAL, 0600 files and per-path lock) and its rejection of PostgreSQL in favor of SQLite isolation are replaced; the SQLite file policy and `factory.db` location retire. Historical rationale remains as context.

**Status**: Accepted; implemented on 2026-12-08 (builds on [ADR 0111](0111-factory-host-backend-and-sqlite-state.md), [ADR 0116](0116-drop-the-state-rpc-transport.md), [ADR 0147](0147-automation-tasks-outlive-their-authoring-sandboxes.md), and [ADR 0148](0148-factory-facts-are-declared-once-in-tables.md); applies principle 12 of `VISION.md`).

`factory.db` is the Factory Host's one durable SQLite database. Every store behind the Factory Backend persists into it: Factory Apps and Launch Requests, Automation Tasks and Runs, Issue Verification Sessions, Factory Host Sign-ins, and the runtime check queue. The database started as one `FactoryStateStore` with one connection policy ([ADR 0111](0111-factory-host-backend-and-sqlite-state.md)), and [ADR 0116](0116-drop-the-state-rpc-transport.md) made that store the interface callers and tests cross. Later stores were added beside it, each opening its own connection, holding its own instance lock, and choosing its own WAL, timeout and permission behaviour. `RuntimeCheckQueue` also read and rewrote `automation_tasks.data` directly, duplicating the invalidation `AutomationStore` already owned. `web.py` constructed the stores again on every request, so the in-process locks did not serialize competing requests; SQLite's busy timeout did the real work.

## Decisions

1. **`FactoryDatabase` owns the database policy.** `sandboxes/sandbox/factory_db.py` is the one module for the per-path reentrant lock, WAL mode, the 15000 ms busy timeout, 0600 permissions on the database and its WAL/SHM sidecars, schema registration, and `transaction()`/`read()` boundaries. Stores accept a `FactoryDatabase`; path-only callers are coerced so existing construction sites keep working.
2. **Stores keep their SQL and Pydantic serialization.** Each store registers its own schema with `register_schema(name, sql, migrate=...)` and keeps its `BEGIN IMMEDIATE` write boundaries, conflict types and payloads. A migration hook runs after the idempotent schema script for databases created by an older release.
3. **The queue delegates task invalidation.** `RuntimeCheckQueue` no longer reads or rewrites `automation_tasks.data`; it calls `AutomationStore.invalidate_for_runtime_check()` inside the same database transaction, so the task revision, readiness and queue row commit or roll back together.
4. **One composition, reused by request-scoped services.** `automation_runtime/_integration.py` builds `AutomationStore`, `IssueWorkspaceStore`, `HostSignInStore` and `RuntimeCheckQueue` once on the default store's database, keyed by database path. `web.py` route factories reuse that composition instead of constructing stores per request; `web.py` is 476 lines.
5. **Behaviour is unchanged.** The SQLite schema, indexes, JSON payloads, transaction boundaries, rollback and conflict semantics, conflict messages, routes and status codes are preserved. The database file, its WAL mode and its backups are unchanged, so a rollback needs no data migration.
6. **The database stays private.** The file is created with mode 0600, and the database and existing sidecars are narrowed to 0600 after each transaction. The database and its backups remain credential files under [ADR 0130](0130-host-configuration-in-the-factory-dashboard.md).

## Alternatives

- **Keep the per-store connection policy.** Rejected: the in-process locks were per instance, so they did not serialize the request-scoped stores `web.py` created; WAL, timeouts and permissions had already drifted; and the queue's raw table write duplicated another store's invariants.
- **Share one connection object across all stores.** Rejected: a SQLite connection is not safe to use from several threads without external serialization, store lifetimes differ, and the reentrant transaction depth is thread-local. The lock plus one connection per transaction keeps the same guarantees without sharing a connection.
- **Introduce a connection pool.** Deferred: the Factory Host has one writer and serialized writes; a pool becomes worthwhile only if measured read concurrency in WAL mode justifies it. This decision does not close that door.
- **Move the shared state to PostgreSQL.** Rejected by the isolation decision of [ADR 0111](0111-factory-host-backend-and-sqlite-state.md): Resource Plane Postgres upgrades and restarts must not interrupt Factory Dashboard availability.
- **Give each store its own database file.** Rejected: the automation lease, Issue Verification Sessions and Host Sign-ins are read and claimed across stores, so they need one transactional database.
- **Adopt a migration framework now.** Deferred: schema changes are still idempotent `CREATE TABLE IF NOT EXISTS` scripts plus small idempotent hooks. A framework is a separate decision; this one only makes schema registration a single owned operation.

## Consequences

- One contention policy replaces five. Within a process, reads and writes serialize on the per-path lock; across processes, `BEGIN IMMEDIATE` and the 15000 ms busy timeout serialize. A read can wait behind a writer, which is acceptable for the host's low write volume and is the price of one predictable policy.
- `register_schema` is remembered per `FactoryDatabase` instance. A second instance, in another process or a path-only caller, repeats the idempotent schema script and migration hooks, so every hook must be idempotent.
- `secure_files()` chmods the database and its existing sidecars after each transaction. The cost is small at the current scale; if profiling shows it matters, the permission check can be narrowed without changing the seam.
- A rollback restores the previous per-store connection ownership. The schema and JSON payloads are unchanged, so no data migration is required.
- This decision does not add read concurrency, a migration framework, or a second database owner. Those remain separate decisions.

## Verification

`sandboxes/tests/test_factory_db_ownership.py` covers one WAL database across every store, atomic runtime-check invalidation and stale-write rollback, a failed verification round leaving the session unchanged, two stores contending for the one host lease, 0600 database and sidecar modes, and the persisted payloads. `sandboxes/tests/test_apps/test_coordination.py` keeps the real spawned-process multi-process evidence. The full suite passed with 4083 tests, 2 skipped and 89 subtests; `test_standards.py` passed, and `web.py` (476), `apps/_sqlite.py` (389) and `factory_db.py` (198) stay within the 500-line budget.
