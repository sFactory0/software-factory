# Drop the State RPC Transport

**Status**: Accepted and implemented (Reopens the seam introduced by the retired serialized state authority record (formerly ADR 0094) and amends it. Builds on [ADR 0111](0111-factory-host-backend-and-sqlite-state.md), which had already retired the Modal state authority).

Delete the state RPC transport (`sandbox/apps/_state_rpc.py`: `FactoryStateClient`, `dispatch_state_operation`, the hand-maintained `_OPERATIONS` allowlist, and `READ_ONLY_STATE_OPERATIONS`). Every caller and test now uses `FactoryStateStore` directly. Production already did; only tests crossed the transport.

## Context

The retired serialized state authority record (formerly ADR 0094) introduced a seam between workers and the Factory State Authority, so that only named, serializable transitions crossed a Modal function boundary and competing workers had one serialization point. [ADR 0111](0111-factory-host-backend-and-sqlite-state.md) moved `FactoryStateStore` onto the **Factory Host** as local WAL SQLite and ran the launch, **Quota Refresher** and **Codex Profile** login workers inside the single `factory-backend` process. `server.py` wires one in-process store with `set_default_store`, and every worker reads it through `get_default_store()`. With the Modal adapter gone, the seam had one production behaviour (a direct call) and one test loopback, which is a hypothetical seam rather than a real one.

## Decision

Delete the transport and its allowlist. `FactoryStateStore` is the interface; tests construct it over a temporary SQLite file, a local-substitutable dependency. The named transitions (`claim_prime`, `bind_prime_sandbox`, `fail_launch_request`, `codex_profile_operation`, and the rest) stay as store methods, and their behaviour stays covered by tests at that interface.

**The named-transitions guard is retired with no replacement.** The allowlist was the only mechanism that rejected callbacks and unlisted operations, and it only ran across the transport. It had already drifted in both directions before this change:

- Eight allowlisted names no longer exist on the store: the dashboard-deploy and docs-deploy operations (`create_dashboard_deploy`, `update_dashboard_deploy`, `get_dashboard_deploy`, `get_latest_dashboard_deploy`, and the four docs equivalents), which live on their own deploy stores in `docs_deploy.py` and `dashboard_self_deploy.py` (built on `_deploy_state.py`), not on `FactoryStateStore`.
- Fourteen public store methods were not on it, including the callback-taking `modify_launch` and `modify_prime`, which in-process callers already use (`_coordination.py` calls `modify_launch` for stage and log updates), plus `save_*`, `update_*`, `delete_prime`, and the maintenance-gate methods.

The ownership rules of the retired serialized state authority record (formerly ADR 0094) (stale-owner fencing, persisted slug and port reservations, duplicate Launch Request suppression, published-Prime protection) live in the transitions and are proven by behavioural tests, not by a name list.

**The dispatch lock was redundant.** `dispatch_state_operation` wrapped each call in `store._lock`. That is a per-database `RLock` which `_tx()` and both profile operations already take. Removing the wrapper in an experiment left all 174 tests in the affected suites passing, and production never took it at all, because production never called the dispatcher.

**`READ_ONLY_STATE_OPERATIONS` is retired.** The retired read-only bypass introduced it so `factory_state_operation` would skip admission tracking for pure reads. That Modal function is gone, and the store never calls the admission tracker. Its only reader was a test that asserted the constant and then asserted a mock was not called by code that never calls it; that test is deleted. Admission tracking on HTTP routes (`MaintenanceMiddleware`) is unchanged, and pure read-only routes still bypass it ([ADR 0112](0112-factory-host-deployment-backend.md)).

**The unused `FactoryStateStore.volume` field and constructor argument are removed.** Nothing in `apps/` read it, and its one test caller's `volume.commit` call-count bound had been vacuous since the SQLite migration.

**`sandboxes/scripts/test_live_factory_state.py` is deleted**, with its one sentence in `docs/guides/control-plane.md`. It deployed an ephemeral Modal authority app to verify the RPC seam. The SQLite store never runs inside Modal now.

## Cross-process coverage is kept

The separate-process guarantee is real: `modal-sandbox state backup|restore|migrate` (`state_cli.py`) opens its own `FactoryStateStore(db_path=...)` from a second process while the backend may be running. `test_coordination.py` therefore keeps its multi-process tests as real spawned OS processes, but each worker now opens its own `FactoryStateStore` on one shared `db_path` instead of calling a `multiprocessing.Manager` authority. They assert the same behaviours: competing claims share one owner, slugs and ports are unique, takeover fences a late owner, duplicate delivery is inert, and a new process sees the claims and reservations of an exited one. Commit-failure rollback is asserted against the store directly.

`state_cli.py` is unaffected. It constructs the store with `db_path` only, never used the removed `volume` field or the transport, and reads Modal Volumes only through its own migration helper.

## Considered Options

- **Keep the transport and regenerate the allowlist by reflection.** Rejected: it preserves a seam with no production adapter and a guard no production caller crosses.
- **Replace the allowlist with a test asserting the store exposes no callback-taking public methods.** Rejected: `modify_launch` and `modify_prime` are legitimate in-process helpers behind named transitions, and a name-based test would drift the same way.
- **Keep the transport only as a test double.** Rejected: tests that cross a loopback exercise a path production never takes, and the dispatch lock they exercised was not the lock production used.

## Consequences

- One fewer module and 57 hand-maintained names; fixtures in the Codex login, Claude login, Issue draft and Quota suites build `FactoryStateStore(tmp_path)` and call it directly, and the Codex and Claude login conftests no longer wrap it in a client.
- Tests now exercise the same locking path as production.
- Nothing polices that new store operations stay named transitions rather than callbacks; review and the behavioural tests are the guard.
- Historical ADRs that mention `factory_state_operation`, the Modal authority or `READ_ONLY_STATE_OPERATIONS` are left unedited; this ADR records the amendments.
