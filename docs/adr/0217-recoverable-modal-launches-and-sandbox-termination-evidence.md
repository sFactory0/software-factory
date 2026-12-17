# Recoverable Modal Launches and Sandbox Termination Evidence

**Status**: Accepted; implemented 2026-12-16 (builds on [ADR 0133](0133-sandbox-idle-timeout-equals-lifetime.md), [ADR 0205](0205-trusted-devices-connect-and-run-commands-over-tailscale.md), and [ADR 0210](0210-docker-cloud-sandboxes-are-a-third-sandbox-backend.md); applies the launch-outcome contract of [ADR 0118](0118-translate-launch-and-snapshot-failures-in-one-module.md)). Decision 4 amended 2026-12-17: stopped sandboxes are recorded but no longer listed.

A Modal Development Sandbox launch streamed its progress and result over the browser connection that submitted it. When that connection dropped while the operator switched tabs or the network stalled, the Modal launch kept running on the Factory Backend, but the Launch dialog lost its launch ID and showed a network error. The operator could neither see the finished result nor tell whether a second click would create a second sandbox. Separately, when a running sandbox stopped, the Sandboxes page simply omitted it, leaving no visible evidence whether it reached its 24-hour lifetime, was terminated by the operator, or stopped unexpectedly.

## Decisions

1. **A Modal launch is a durable tracked attempt.** `POST /api/sandboxes/stream` records the launch ID, status, phase, redacted transcript, and final response or error in `factory.db` (`modal_launches`) before starting a background worker. `GET /api/modal-launches/{id}`, `/active`, and `/{id}/stream` replay the record and follow it to a terminal state, matching the OpenShell and Docker Cloud tracked-launch APIs. A launch ID is idempotent: resubmitting the same ID returns the existing attempt without creating another sandbox.
2. **Reconnecting resumes the same attempt.** The Factory Dashboard saves the launch ID for every tracked backend before submitting. On a network loss, closed stream, or remount, it shows **Reconnecting…** while the status is unavailable, retries the saved record with bounded backoff and immediate wake on tab focus or online, then follows that launch's stream. It never re-submits the launch request on reconnect. Only a confirmed terminal record (ready or failed), cancellation, or a missing attempt (404) clears the saved attempt and shows a final state.
3. **The 24-hour lifetime stays unchanged; stopped sandboxes keep evidence.** ADR 0133's 24-hour lifetime and equal idle timeout stay as they are. A stopped sandbox is retained for three days in `sandbox_terminations` with its launch metadata, backend, exit code when available, observed time, and classification source:
   - **Terminated by operator** is confirmed when the Factory Backend's termination route succeeds for that sandbox.
   - **Lifetime reached** is confirmed when an observed exit code of `0` or `124` and the stop time are consistent with the recorded `created_at` plus `timeout_secs` (with a five-minute tolerance), or when an expired Docker Cloud record reaches its fixed deadline.
   - **Unknown** is used for every other stop. The record still shows the available evidence (for example exit code `137` before the deadline, observed time, source, and recorded lifetime) and never invents an operator or lifetime cause.
4. **Stopped sandboxes are recorded but not listed.** Amended 2026-12-17; this supersedes the original rule that stopped rows stay on the Sandboxes page. `GET /api/sandboxes` and the Sandboxes page return running sandboxes and sandboxes the Builder is still booting. Each listing still reconciles stops, so a stopped sandbox's Launch Capability is revoked and its evidence is kept for three days (Decision 3). No route or dashboard view lists that evidence; it stays in `factory.db`.

## Considered Options

- **Recreate the launch in the browser when the stream drops.** Rejected: it can create two sandboxes, lose an in-flight result, and turns a recoverable network interruption into a duplicate launch.
- **Keep an in-memory launch map on the Factory Backend.** Rejected: a backend restart loses the attempt, and a separate dashboard process cannot read it. The Factory State Store already owns durable launch records for OpenShell and Docker Cloud.
- **Show a "stopped" row without evidence.** Rejected: it would still hide whether a sandbox reached its deadline or died early. Storing evidence also makes an unexpected early stop investigable with the exit code and timing instead of looking like a normal expiry.
- **Keep stopped rows on the Sandboxes page.** Rejected in the 2026-12-17 amendment: the Inventory polls `GET /api/sandboxes` every five seconds, so up to three days of stopped rows would ship on every poll and crowd the active list. The evidence stays in `factory.db`.
- **Treat any exit code `137` as an operator termination.** Rejected: SIGKILL can come from an explicit Modal action, OOM, or another external kill. Only the Factory's own successful termination record confirms operator termination; otherwise the reason stays Unknown.

## Consequences

- A revisit or unstable connection during a Modal launch resumes the same sandbox creation and shows its progress or result once. One attempt ID creates at most one sandbox.
- Launch records are retained with the same 48-hour window as the other tracked launch backends; termination evidence is retained for three days. An operator investigating a stop reads the three-day evidence from `factory.db` and Modal's own history, because the dashboard no longer shows stopped sandboxes; older stops can still be checked in `factory.db` backups.
- Modal does not expose a dedicated stop-reason field. A stop caused outside the Factory and not matching a timeout pattern remains **Unknown**, with its exit code and timestamps as evidence. Earlier stops still need operator evidence from affected sandbox IDs before a root cause can be named.
- `GET /api/sandboxes` returns running and booting entries only, with no `termination` field, so termination evidence is not part of any API response. Active rows and existing actions keep their contracts.
- This change does not add cancellation for Modal launches; OpenShell and Docker Cloud keep their existing cancellation routes.
