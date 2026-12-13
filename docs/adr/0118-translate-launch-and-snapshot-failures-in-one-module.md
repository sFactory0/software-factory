# Translate Launch and Snapshot Failures in One Module

**Status**: Accepted (Amends [ADR 0071](0071-consolidate-filesystem-snapshot-lifecycle.md) Decision 3 and [ADR 0072](0072-retire-sandbox-core-launcher-passthrough.md) Decision 2)

We add one private module, `sandbox/_outcomes.py`, that runs sandbox launches and snapshot captures and turns every failure into an HTTP error. The four launch routes and two snapshot routes become thin adapters over it, one failure class gets one status code and one `detail` on every surface, and the deprecated `sandbox.core.capture_snapshot_core` is deleted.

## Context

[ADR 0052](0052-collapse-sandbox-provisioning-seam.md) and [ADR 0072](0072-retire-sandbox-core-launcher-passthrough.md) made `sandbox.launcher.launch_sandbox` the single seam for provisioning, and [ADR 0071](0071-consolidate-filesystem-snapshot-lifecycle.md) made `sandbox.snapshots.capture_sandbox_snapshot` the single seam for capture. What those seams do not own is how an outcome becomes an HTTP response, so each route re-implemented it:

1. **Four copies of the launch exception ladder** (`ValueError` is 400, `FileNotFoundError` is 404 or a missing-credentials 500, `AlreadyExistsError` is 409, anything else is 500): `POST /api/sandboxes`, `POST /api/sandboxes/stream` (as SSE error events), `POST /api/snapshots/{image_id}/launch`, and the host `POST /launch`. Two copies of the snapshot ladder (`POST /api/sandboxes/{sandbox_id}/snapshot` and the host `POST /snapshot`).
2. **The copies had drifted.** Only the host route matched `gh_token` as a missing-credentials marker. Snapshot-launch had no 409 and no credentials branch. Each route worded its generic 500 differently, and the SSE route sent the bare exception text.
3. **Profile resolution was duplicated**: three dashboard routes each wrapped `get_client_for_profile` in a 400.
4. **Tests were coupled to where each route imported its dependencies.** They patched `sandbox.web.launch_sandbox`, `sandbox._host_routes.launch_sandbox`, `sandbox.web.get_client_for_profile`, and one `capture_snapshot_core` per route module. None of them verified that a Modal Profile reached `capture_sandbox_snapshot`.
5. **`capture_snapshot_core` was a deprecated pass-through** (ADR 0071 Decision 3) with exactly these two callers. By the deletion test, removing it removes complexity without scattering it.
6. **`web.py` was at 468 of its 500-line budget**, mostly from these ladders.

An earlier control-plane decision already required the credentials mapping on both `POST /api/sandboxes` and `POST /launch`. The drift in item 2 therefore departed from an accepted decision rather than documenting a choice.

The consumers do not depend on the drifted text. The Factory Dashboard modals check `res.ok` and display `detail` verbatim, and the Modal Sandbox CLI prints `Remote control plane error (<status>): <detail>`. Nothing branches on a status code or parses a message.

## Decisions

1. **One private module owns the HTTP edge of launch and snapshot outcomes (`sandbox/_outcomes.py`).** It sits beside the route modules rather than in `sandbox/core.py`, because raising `fastapi.HTTPException` couples it to the HTTP edge, which is its whole purpose. Its interface is two functions that return the response model or raise `HTTPException`:

   ```python
   launch(req, *, profile=None, log_cb=None) -> LaunchResponse
   capture_snapshot(sandbox_id, *, ttl_days, terminate, name, profile, timeout) -> SnapshotResponse
   ```

   Behind the seam: resolving `profile` to a `modal.Client` (an invalid Modal Profile is a 400), the call to the launcher or to capture, the exception-to-status table, and logging.

2. **Routes are thin adapters.** They build a request and call the module. `POST /api/sandboxes` and `POST /api/sandboxes/stream` then call `auto_link_launch`, which is T3 Connect policy under [ADR 0114](0114-factory-dashboard-t3-connect.md) and not failure translation. The host `/launch` and snapshot-launch routes do not auto-link, as before. The SSE route keeps its `except HTTPException` and emits `exc.detail` as the error event, so it shares the JSON routes' text. A final `except Exception` there covers only failures outside the launcher.

3. **Profile handling is unchanged in behavior.** Dashboard routes resolve `payload.profile` eagerly, and an invalid profile is a 400 before any launch. The host `/launch` keeps today's behavior: no eager resolution, and the launcher resolves `req.profile` itself. `SnapshotRequest` stays without a `profile` field, so the host `/snapshot` passes none and `capture_sandbox_snapshot` discovers the owning Modal Profile.

4. **Dependencies resolve at call time through their defining modules.** The module calls `launcher.launch_sandbox`, `snapshots.capture_sandbox_snapshot`, and `profiles.get_client_for_profile`, and never holds a from-import reference. Tests patch those definition sites, never a route module's import names, and one test fails if a stale from-import reference appears.

5. **Missing-credentials detection stays string-sniffing, contained in the module.** The launcher signals missing Factory Host credential files with a plain `FileNotFoundError`, so the module matches `credentials`, `github-orgs`, or `gh_token` in the message. A future typed exception would replace this in one place (see Follow-ups).

6. **`sandbox.core.capture_snapshot_core` is deleted**, which amends ADR 0071 Decision 3. HTTP routes reach capture through `_outcomes.capture_snapshot`, which calls `capture_sandbox_snapshot(..., echo=False).to_response()`. The Pydantic schema re-exports in `sandbox/core.py` from ADR 0072 stay. ADR 0072 Decision 2 named `sandbox/web.py` as a direct binder of `sandbox.launcher.launch_sandbox`; the route modules now reach the launcher only through `_outcomes`.

## Intentional contract changes

Status codes are otherwise unchanged. The only changes are the wording unification, two additive snapshot-launch fixes, and `gh_token` matching on every launch surface.

| Surface | Failure class | Old | New |
|---|---|---|---|
| `POST /launch` | Other exception | 500 `Sandbox launch failed: {exc}` | 500 `Failed to launch sandbox: {exc}` |
| `POST /api/snapshots/{image_id}/launch` | Other exception | 500 `Failed to launch from snapshot: {exc}` | 500 `Failed to launch sandbox: {exc}` |
| `POST /api/sandboxes/stream` (error event) | Other exception | `{exc}` | `Failed to launch sandbox: {exc}` |
| `POST /api/snapshots/{image_id}/launch` | `AlreadyExistsError` | 500 `Failed to launch from snapshot: {exc}` | **409** `Sandbox already exists: {exc}` |
| `POST /api/sandboxes/stream` (error event) | `AlreadyExistsError` | `{exc}` | `Sandbox already exists: {exc}` |
| `POST /api/snapshots/{image_id}/launch` | `FileNotFoundError` mentioning `credentials` or `github-orgs` | 404 `{message}` | **500** `Factory Backend missing credentials: {message}. Ensure GH_TOKEN is present in .env and redeploy.` |
| `POST /api/sandboxes`, `POST /api/sandboxes/stream`, `POST /api/snapshots/{image_id}/launch` | `FileNotFoundError` mentioning `gh_token` (and neither marker above) | 404 `{message}` (stream: `{message}`) | 500 `Factory Backend missing credentials: {message}. Ensure GH_TOKEN is present in .env and redeploy.` |

The two additive snapshot-launch fixes are the **409** for `AlreadyExistsError` and the **missing-credentials 500**. `POST /launch` already had `gh_token` matching.

Unchanged on every surface that already had them:

- `ValueError` is 400 with `{exc}`.
- A non-credential `FileNotFoundError` is 404 with `{message}`.
- `POST /api/sandboxes` and `POST /launch` keep their 409 text `Sandbox already exists: {exc}`.
- `POST /api/sandboxes` keeps its generic 500 text.
- An invalid Modal Profile on the three dashboard launch routes is 400 `Invalid profile '{name}': {exc}`, including as the SSE error event.
- Snapshot capture failure is 500 `Snapshot capture failed: {exc}` on both snapshot routes. The host route now also logs it, as the dashboard route did.

## Consequences

- A launch or snapshot failure mapping is fixed once, in `sandbox/_outcomes.py`. The routes cannot re-diverge, and one parametrized test asserts the same status and detail across all launch surfaces.
- `web.py` drops from 468 to 411 lines and `_host_routes.py` from 133 to 103. `core.py` drops from 162 to 126 lines and no longer imports `modal`.
- Route tests assert observable outcomes through the new seam. Tests that patched route modules' import names, and the per-route `capture_snapshot_core` patches, are removed or retargeted to the launcher and snapshot definition sites. The tests now verify that a Modal Profile reaches `capture_sandbox_snapshot`.
- No new domain term is introduced. This is a structural change to where the existing launch and snapshot behavior is translated into HTTP.

## Follow-ups

1. **Typed missing-credentials exception.** Raise a dedicated `FileNotFoundError` subclass from the launcher and drop the message sniffing in `_outcomes.py`. This was not done here because `sandbox/launcher.py` is at 497 of its 500-line budget and outside this change's scope.
2. **Suspected pre-existing issue: dashboard launches never export `MODAL_PROFILE`.** `web.py::_build_fresh_launch_request` and the snapshot-launch route build a `LaunchRequest` without `profile`. The Modal Profile reaches the launcher only as a resolved `client=` through `_outcomes.launch(profile=...)`. `sandbox/launcher.py:287` exports `MODAL_PROFILE` only `if req.profile:`, and otherwise falls back to the Factory Host's own `MODAL_PROFILE`. The host `POST /launch` receives `profile` from the CLI payload, so it does export it. A sandbox launched from the dashboard under a non-default Modal Profile may therefore run with a different or missing `MODAL_PROFILE`. This ADR does not change that behavior; it belongs to a separate fix in `launcher.py`.
