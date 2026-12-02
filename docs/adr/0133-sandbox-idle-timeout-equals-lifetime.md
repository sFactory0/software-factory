# Sandbox Idle Timeout Equals Its 24-Hour Lifetime

**Status**: Accepted and implemented (Replaces the 22-hour lifetime and 4-hour idle timeout that [ADR 0089](0089-prompt-homepage-and-t3-launch-coordinator.md) and `docs/architecture/runtimes.md` describe for new launches).

New Development Sandboxes get a **24-hour** maximum lifetime and a **24-hour** idle timeout. The idle timeout is set equal to the lifetime, so in practice a sandbox ends only when it is terminated or its lifetime runs out, never because Modal judged it idle.

## Context

Launches passed `timeout=22h` and `idle_timeout=4h` to `modal.Sandbox.create` (`TIMEOUT_SECS` and `IDLE_TIMEOUT_SECS` in `sandboxes/sandbox/config.py`). On 2026-12-02 an operator working in a sandbox through the Factory Dashboard lost it mid-session.

The investigation (Factory Host `factory-backend` logs, Modal sandbox status, and the `t3code-usage-v1` volume) found:

- The sandbox, `software-factory-f60cbd6e`, was created at 02:35:49 UTC. Its transcripts kept syncing until 06:30 UTC, and a replacement was launched at 06:42 UTC. The 4-hour idle deadline was 06:35:49 UTC, inside that gap.
- No terminate request reached the backend for it, and the Factory Host and `factory-backend` had not restarted.
- Modal reported exit code **0** for it. A probe on Modal confirmed the mapping: an idle timeout ends with `0`, a hard timeout with `124`, and an explicit terminate with `137`.

Modal treats a sandbox as active only while a command started with `sb.exec` is running, its stdin is being written, or a **Modal Tunnel** has an open TCP connection. Operators use T3 Code through the Cloudflare ingress, which reaches the sandbox through an outbound `cloudflared` connection and not a Modal Tunnel, so none of that traffic counts. A sandbox used only through the web UI therefore looks idle from the moment it boots and is stopped exactly 4 hours after creation, however busy it is. The dashboard showed only the 22-hour countdown, so nothing warned the operator.

## Decisions

1. **Lifetime is 24 hours**, Modal's maximum for a sandbox. `TIMEOUT_SECS` becomes `24 * 60 * 60`.
2. **Idle timeout equals the lifetime.** `IDLE_TIMEOUT_SECS = TIMEOUT_SECS`, so the two cannot drift apart and the idle timeout can never end a sandbox before its lifetime does.
3. **Both stay passed explicitly** to `Sandbox.create`, and the recorded `timeout_secs` tag becomes `86400`. The dashboard countdown and the Builder picker read that recorded value, so they need no change; the Sandboxes list shows it as "1 day timeout".
4. **Existing sandboxes are untouched.** Modal fixes both limits at creation, so a running sandbox keeps its original 22-hour and 4-hour values and its recorded `timeout_secs` of `79200`. Sandboxes resumed from a Filesystem Snapshot are new launches and get the new limits.

## Considered Options

- **Keep 4 hours.** Rejected: it kills sandboxes that are in use. The activity Modal measures does not match how the Factory is used.
- **Raise the idle timeout to an intermediate value such as 8 or 12 hours.** Rejected: it only moves the cliff. Any value below the lifetime still ends a busy sandbox at a surprising moment for the same reason.
- **Keep an `exec` or Modal Tunnel connection open from the Factory Backend.** Rejected for now: it would make "idle" truthful, but it adds a long-lived connection per sandbox, ties sandbox survival to Factory Backend availability and restarts, and still could not tell a busy sandbox from a forgotten one. It remains the route to take if idle reaping is wanted again.
- **Drop `idle_timeout`.** Rejected in favour of setting it equal to the lifetime: the behaviour is the same, but the launcher keeps one explicit pair of values and a test that guards them.
- **Warn in the dashboard instead.** Rejected as the only fix: a countdown for a timeout that fires regardless of use is a warning about something the operator cannot influence.

## Consequences

- A sandbox no longer disappears mid-session after 4 hours; the only automatic end is the 24-hour lifetime.
- **Forgotten sandboxes cost more.** An unused sandbox now runs, and bills, for up to 24 hours instead of 4. The Sandboxes page's lifespan bar, per-sandbox cost estimates and **Terminate** action are the controls; there is no idle reaper.
- Operators should snapshot work worth keeping before the 24-hour end, as before; nothing can extend a sandbox past Modal's maximum.
- Sandboxes launched before this change still end after 4 idle hours or 22 hours, whichever comes first, and operators can see the difference in each sandbox's recorded timeout.
- The T3 pairing token minted at startup (`--ttl 24h`, [ADR 0025](0025-t3-code-server-and-agent-control-surface.md)) is created after the sandbox starts, so it outlives a 24-hour sandbox.
- Provider Sign-in claims already pad the status token to `TIMEOUT_SECS + 300`, so they follow the new lifetime without change.
