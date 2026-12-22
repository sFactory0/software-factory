# Explicit Sandbox Selection Replaces Prime Sandbox

**Status**: Accepted (Replaces the retired Prime Sandbox mechanism; amends [ADR 0091](0091-github-repo-picker-and-opt-in-web-app-mode.md), the retired serialized state authority record (formerly ADR 0094), [ADR 0097](0097-shared-repo-worktrees-and-dashboard-defaults.md), [ADR 0114](0114-factory-dashboard-t3-connect.md), and [ADR 0119](0119-dashboard-domain-modules.md)). **Amended by**: [ADR 0239](0239-retire-builder-and-model-fallback-from-the-core-factory-stack.md) — the Builder's sandbox picker and Builder Workspace hosting are retired; Sandbox Features stay recorded for every launch.

The Builder no longer matches a hidden compatibility key to a lazily booted Prime Sandbox. The operator picks the Development Sandbox that hosts a Builder Workspace: any running sandbox whose recorded Sandbox Features cover what the Builder currently has selected, or "Launch new sandbox". The Prime Sandbox concept is retired.

## Context

The retired Prime Sandbox existed so a prompt could skip the 60-120 second container boot. The reuse is worth keeping; the mechanism is not:

- **The match was invisible.** The Prime key hashed the profile, VM, mobile app and 14 Advanced options. Toggling "Persist T3 Usage Volume" silently booted a different sandbox; changing nothing silently shared one. The Builder showed only a status pill.
- **A Prime Sandbox was a Standalone Sandbox plus the key.** The Builder launched it with no repository. Yet a sandbox launched from the Sandboxes tab, or resumed from a Filesystem Snapshot, could never host a new Builder Workspace.
- **The machinery existed to serve the implicit choice**: a `primes` table, a provisioning claim, a per-key dev-port counter, `/api/primes`, and special delete behaviour for shared sandboxes.

## Decisions

1. **Any Development Sandbox can host Builder Workspaces.** The Builder lists running sandboxes with a T3 Code Server in the selected Modal Profile and offers "Launch new sandbox" beside them. The sandbox the Builder last used is preselected while it still matches; otherwise "Launch new sandbox" is.
2. **Sandbox Features are recorded on the Factory Host.** Every launch the Factory Backend performs (Builder, Sandboxes tab including streaming, Filesystem Snapshot launch, remote CLI) writes one SQLite record per sandbox with its Modal Profile, testing mode and feature flags. A sandbox without a record is unknown and is not offered; this covers sandboxes launched by a local CLI without `--remote`.
3. **Matching.** Features (VM, React Native, browser, XFCE, Modal, SOPS, T3 usage persistence) match when the sandbox has at least the selected ones; a T3 Code Server is always required. The Modal Profile and testing mode must match exactly, because testing sandboxes use isolated test credentials. Settings (memory, ports, volume name, SSH host, XFCE password, full clone, Cloudflare) are never matched.
4. **Builder interface.** The feature checkboxes stay visible and editable: they filter the list and configure "Launch new sandbox". The settings group shows only for "Launch new sandbox". Selecting an existing sandbox shows a read-only summary (runtime, workspace count, cost, remaining lifespan). A filter change that excludes the selected sandbox falls back to the default. A sandbox still booting is selectable immediately, and later prompts wait for it instead of booting another.
5. **API.** `POST /api/apps` takes an optional `sandbox_id`; absent means "Launch new sandbox". The server re-validates the choice at launch (exists, running, same Modal Profile and testing mode, has T3, features cover the request) and rejects otherwise. `GET /api/sandboxes` returns each sandbox's features and workspace count and the dashboard filters in the browser. `GET /api/primes`, the `primes` table and `prime_key` are removed.
6. **Lifecycle.** Deleting a Builder Workspace never terminates its sandbox. A relaunch repeats the workspace's original choice: the same sandbox while it runs, or a new sandbox with the same features if it chose "Launch new" and never got one. It never re-picks, so a workspace whose sandbox has terminated is pruned as in ADR 0097.
7. **One Modal App.** Builder-launched sandboxes use the constant App `builder-sandbox`, replacing `prime-sandbox`, `prime-sandbox-vm` and `prime-sandbox-mobile`. Features live in the host record, not in the App name.
8. **Reuse survives as the operator's choice.** Any number of Builder Workspaces may share one running Development Sandbox, each in its own `/root/<slug>` directory with its own T3 project and thread, and there is no automatic workspace-count cap: the sandbox's lifetime and idle timeout are the only limits, and termination stays explicit on the Sandboxes tab. Deleting one Builder Workspace stops its processes and settles its thread without deleting its directory, T3 project or the shared sandbox ([ADR 0129](0129-removing-a-builder-workspace-settles-its-thread.md)).

## Considered Options

- **Keep the Prime key and add a picker on top**: Rejected. Two overlapping selection rules (the key and the operator's pick) would disagree.
- **Store Sandbox Features as Modal Sandbox tags**: Rejected. A sandbox allows at most 10 tags and 512 bytes across all keys and values, tags cannot be set after termination, and the launcher already writes six of them while cost attribution groups by tags. One compact tag would fit, but the budget is shared with features we do not control, and the record belongs with the other Factory state.
- **A dedicated sandbox per Builder Workspace**: Rejected for the reason the retired reuse record gave: boot latency and idle compute per prompt.
- **Backfill running Prime Sandboxes**: Unneeded. None were running when this was decided.

## Consequences

- Sandboxes launched by a local CLI without `--remote` are never offered in the Builder.
- Filesystem Snapshot launches are recorded from the resume request's options, so a snapshot captured from a richer sandbox is conservatively under-described rather than over-described.
- Sibling workspaces still share CPU, memory and lifetime. The picker shows the workspace count so the blast radius is visible before attaching.
- Dev ports (`3001+`) are allocated per sandbox from its hosted workspaces, and a port found busy inside the sandbox is skipped, because a sandbox launched outside the Builder may already use one.
- Records for terminated sandboxes are pruned with the existing termination cleanup.
