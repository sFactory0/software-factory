# Sandbox Web Dashboard, Snapshot Registry, and Multi-Profile Workspace Discovery

**Status**: Accepted (Amends [ADR 0024](0024-filesystem-snapshots-in-unified-sandbox-runner.md), [ADR 0029](0029-constant-modal-app-and-named-sandboxes.md), and the retired hosted sandbox control-plane record (formerly ADR 0040))

We introduce a unified browser management dashboard (`sandbox/web.py`), a persistent snapshot catalog backed by `modal.Dict` (`sandbox/snapshots.py`), and multi-profile workspace discovery (`sandbox/profiles.py`) into the Hosted Sandbox Control Plane and local developer CLI.

## Context

Prior to this change, managing active Modal sandboxes required terminal commands (`scripts/manage_sandboxes.py`) or navigating Modal's generic web console. Inspecting sandboxes provisioned with custom tags, instance names, and forwarded ports lacked an integrated, visual dashboard.

Furthermore, filesystem snapshots captured via `--snapshot` recorded point-in-time container filesystems into `modal.Image`, but their image IDs and metadata (associated repository, description, timestamps, and size) were only printed to terminal logs without persistent indexing. Because Modal does not provide an image search API by tag or metadata, snapshot references were easily lost across developer sessions and machines.

Finally, developers often work across multiple Modal accounts and workspace profiles configured in `~/.modal.toml`. Discovering and terminating sandboxes or browsing snapshots in different profiles required manual shell environment switching (`MODAL_PROFILE=...`).

## Considered Options

- **Separate Full-Stack Web Application (Node/React/Next.js)**: Build an independent frontend dashboard hosted outside Modal (e.g. Vercel or cloud container). Rejected because it introduces external hosting dependencies, build toolchains (npm/vite), and separate credential synchronization away from the Python/Modal core codebase.
- **External Database for Snapshot Indexing (PostgreSQL/Turso)**: Store snapshot metadata in an external SQL database. Rejected to avoid third-party storage credentials and stateful database migrations for lightweight sandbox metadata that naturally belongs to the Modal workspace.
- **Embedded Single-Page Dashboard in Control Plane with `modal.Dict` Registry (Accepted)**:
  - Serve an embedded HTML5 single-page application (`sandbox/static/index.html`) directly through FastAPI (`sandbox/web.py`) with zero build step, dark/light theme, and live polling.
  - Store snapshot metadata in a named `modal.Dict` (`sandbox-snapshots`) with an automatic local JSON file fallback (`~/.modal/sandbox-snapshots.json`) when operating without active cloud Dict access.
  - Expose workspace profile inspection and client scoping (`sandbox/profiles.py`) by parsing `~/.modal.toml`, allowing users to query and switch workspaces from the UI or REST API.
  - Provide a standalone launcher script (`scripts/web_ui.py`) and mount the web routes directly onto the deployed cloud control plane (`sandbox/function.py`).

## Architecture & Components

### 1. Web UI & REST Endpoints (`sandbox/web.py`)

- **Frontend Delivery**: Serves `sandbox/static/index.html` at `GET /` and `/ui`.
- **REST Endpoints**:
  - `GET /api/sandboxes`: Lists active sandboxes across specified or active profiles with metadata (sandbox ID, app, state, instance name, created at).
  - `DELETE /api/sandboxes/{sandbox_id}`: Terminate a running sandbox.
  - `GET /api/snapshots`: Lists recorded filesystem snapshots from the registry.
  - `POST /api/snapshots`: Captures a snapshot from a running sandbox and registers its metadata.
  - `DELETE /api/snapshots/{snapshot_id}`: Removes snapshot metadata from the registry.
  - `GET /api/profiles`: Lists configured Modal profiles and identifies the active default.
  - `POST /launch`: Synchronous sandbox launch endpoint (delegating to `sandbox/core.py`).
  - `GET /health`: Health and readiness probe.

### 2. Snapshot Registry & Retention (`sandbox/snapshots.py`)

- **Named Dict Persistence**: Uses `modal.Dict.from_name("sandbox-snapshots", create_if_missing=True)` to persist snapshot records containing:
  - `snapshot_id`: Canonical snapshot identifier.
  - `image_id`: Modal image identifier for container resurrection (`--from-snapshot`).
  - `description`: Human-readable label or purpose.
  - `created_at`: ISO 8601 UTC timestamp.
  - `ttl_days` / `ttl_seconds`: Expiration horizon matching Modal image retention.
  - `tags`: Key-value tags including repository provenance and author.
- **Local Fallback**: Automatically falls back to reading/writing `~/.modal/sandbox-snapshots.json` when cloud Dict access is unavailable.
- **Snapshot Retention & Invariant Pruning**: To prevent displaying unlaunchable snapshot images, snapshot records are bounded by TTL and pruned when underlying image references expire or become unavailable.

### 3. Multi-Profile Workspace Discovery (`sandbox/profiles.py`)

- Parses `~/.modal.toml` using Python's standard `tomllib` without invoking shell subshells or exposing secrets.
- Maintains an in-memory client cache (`_CLIENT_CACHE`) of authenticated `modal.Client` instances keyed by profile name.
- Enables multi-tenant sandbox enumeration and administration from a single dashboard instance.
- **Ambient Cloud Fallback**: When deployed in cloud container environments lacking `~/.modal.toml`, profile resolution degrades gracefully to the ambient execution client (`modal.Client.from_env()`) with a default profile label, avoiding parsing errors while restricting multi-profile switching to local environments.

### 4. Sandbox Lifecycle Extraction (`sandbox/lifecycle.py`)

- Centralizes sandbox discovery, instance name extraction (inspecting tags, Antigravity logs, and configs), and termination routines into a reusable module shared between `sandbox/web.py` and `scripts/manage_sandboxes.py`.

## Consequences

- Developers can visually manage sandboxes and snapshots via `python3 scripts/web_ui.py` or the hosted cloud control plane endpoint.
- Captured snapshots are permanently indexed and searchable by description and tags, preventing lost image identifiers.
- Multi-workspace switching is seamless locally, while cloud deployments operate reliably under ambient authentication.
- All modules remain strictly within the universal <= 500 lines budget ratchet (ADR 0027 / AGENTS.md).

## Amendment (2026-12-24): static index path does not exist

`sandbox/static/index.html` (cited under Considered Options and in Architecture & Components) is not in the tree: `sandboxes/sandbox/static/` does not exist. `GET /` in `sandboxes/sandbox/web.py` serves a minimal status page, not a static file. [ADR 0096](0096-nextjs-sandbox-dashboard-and-bff.md) retired the legacy page, and the historical-path note in the [ADR index](index.md) applies to the citation. Those citations are kept as historical text. The decision text is unchanged.

## Amendment (2026-12-26): client cache key

Line 55 describes the client cache as keyed by profile name. That was the key before PR #956 (`5fa338f8`) added the config source to it. PR #956 made this change without amending this record, so this section records it. The decision text is unchanged.

The cache is `_CLIENT_CACHE`, typed `dict[str | tuple[str, str], modal.Client]` (`sandboxes/sandbox/profiles.py:25`). `get_client_for_profile` chooses the key (`profiles.py:254-262`):

- `__default__` when there is no target Modal Profile, that is, no name is requested and no active one is found.
- The bare Modal Profile name, only when `config_path is None` and the Host Configuration store is in use (`on_factory_host()`, i.e. `FACTORY_BACKEND_LOCAL=1`).
- Otherwise, `(resolved config file path, Modal Profile name)`, where the path is `get_config_path(config_path)`.

With the default `use_cache=True`:

- A target Modal Profile with token credentials is cached under its key (`profiles.py:274-275`).
- A target Modal Profile without credentials, or an unknown name, gets an uncached `modal.Client.from_env()` client (`:278-280`).
- Only the environment client for the `__default__` target is cached (`:281-282`).

## Amendment (2026-12-27): named profiles use their own credentials; configured profiles do not degrade to the environment

This amendment supersedes, in part, two accepted statements:

- Line 57 (Ambient Cloud Fallback), for two cases only: a named profile request, and a list of configured profiles in which every profile fails. Neither degrades to the ambient client any more. Line 57 still applies when no profile is configured.
- The 2026-12-26 amendment's bullets at lines 86-88 of this record, which describe an uncached environment client for a named target without credentials or with an unknown name.

Line 67 is unchanged.

**Named profiles (ADR 0236 decision 2).** The operator answered #827 question 2 with answer A, recorded in [issue #810](https://github.com/sFactory0/software-factory/issues/810): a named unknown or credential-less profile raises an explicit error instead of falling back to the environment client. The precondition, that no launch or billing path relies on environment-only credentials, was confirmed on 2026-12-25. Applying a recorded answer needs no new approval.

**Configured profiles that all fail (#827 question 3).** Wrong data must not be shown: when profiles are configured and none can be built, no environment `default` row appears in profile listings, cost statuses or lookups. Each failed profile is named by its own error.

**Unchanged.** An unnamed default target keeps its environment client, cached under `__default__`. With no configured profile, the environment client is the one target and is still listed as `default` by the listing, cost, lookup and snapshot-discovery paths. The label `default` requested with no configured profile resolves to that same environment client, as the default-profile label of line 57 does; T3 Connect stores that label on such a host. Line 57 and line 67 keep their text for that case.

- `get_client_for_profile` with a profile name other than `all` raises `ProfileConfigError` (`profile '<name>' is not configured` or `has no token credentials`) when the name is unknown or has no credentials. The one exception is the label `default` while no profile is configured, which resolves to the environment client, as the unchanged paragraph above states. Otherwise it never calls `modal.Client.from_env()` and caches nothing. Both launch routes reach this error: the `profile=` route answers 400 from `_resolve_client`, and the CLI route answers 500 from the launcher.
- Snapshot capture and billing for a named profile raise or report the same error. Neither captures or reads through the environment client.
- Consequence of the `default` label, not migrated here: a T3 Connect link stored as `default` while no profile existed (`t3_connect/_integration.py`, where the link profile is the given profile, else the active one, else `default`) becomes unreachable once a profile is configured. `SandboxAdapter._lookup` (`t3_connect/_sandbox.py`, around lines 104-106) then raises `SandboxAccessError` for every operation on that link. The worker's poll (`t3_connect/_worker.py`, around lines 182-184) skips the link silently on every pass. Its cleanup (around lines 231-237) records a failure and retries; it does not clear the link. Migrating stored `default` links is out of scope for this change and is a follow-up.
- `get_all_clients` lists `default` only when no profile is configured. Its environment client is then the one target, as before.

## Amendment (2026-12-28): the unnamed target raises for an unusable active profile

The operator answered #1039 block 2 as option A on 2026-12-27: the unnamed target with a configured credential-less active profile raises, as a named credential-less profile does. The answer was routed to #810 and is implemented here. An active profile that is unknown gets the same rule, because a named unknown profile already raises (#827 question 2, the 2026-12-27 amendment). Recording an already-approved decision in an ADR needs no new approval ([ADR 0236](0236-routine-engineering-decisions-belong-to-agents.md) decision 2).

This amendment supersedes, in part, the **Unchanged** paragraph of the 2026-12-27 amendment. Its sentence "An unnamed default target keeps its environment client, cached under `__default__`" now holds only when no profile is configured. Line 57 and line 67 keep their text.

- **Unnamed target, profiles configured.** `get_client_for_profile` with no name resolves the active Modal Profile (`get_active_profile_name`). When any profile is configured and that profile is unknown or has no token credentials, it raises `ProfileConfigError` with the two messages of the named target: `profile '<name>' is not configured` or `profile '<name>' has no token credentials`. It never calls `modal.Client.from_env()` and caches nothing. An active profile with its own credentials keeps its own client.
- **Unnamed target, no profile configured.** The environment client remains the one target. This includes an active name set by `MODAL_PROFILE` when no profile exists in any source.
- **Named targets.** Unchanged: the same messages, no environment client and no cache entry.
- **Callers.** The unnamed listing (`_profile_listing.get_sandboxes`), the unnamed cost read (`costs._resolve_profile_clients`) and the unnamed billing read (`billing._resolve`) record the error under the active profile's name and show no environment rows under it. The lookup (`_sandbox_lookup`) reports the active profile as an error, still asks the other configured profiles, and still finds an owner there.
- **Consequence.** An unnamed listing or cost read on a host whose active profile lacks credentials shows fewer rows and an error. A default `GET /api/sandboxes` (no `profile=all`) passes no failure list, so its error is logged and the response has no rows; the status object stays the opt-in for `profile=all` (#847, #929).
- **Not decided here.** Unnamed launches, the unnamed sandbox probe (`apps/_hosting.probe_sandbox_observation`) and snapshot capture without a client do not call `get_client_for_profile`. They still use the SDK's own environment client (`launcher.py`, `_outcomes._resolve_client`, `snapshots.py`). #1039 did not decide those paths, so they are unchanged and need their own decision before they raise.

## Amendment (2026-12-28): unnamed launches, probes and snapshots use the active profile

The operator answered #1076 Q1 with option A on 2026-12-28: unnamed launches, the unnamed sandbox probe and snapshot capture without an explicit client or profile route through `get_client_for_profile(None)` and refuse a configured active profile that is unknown, credential-less or unusable. The environment client remains only when no profile is configured. Applying the recorded answer needs no new approval ([ADR 0236](0236-routine-engineering-decisions-belong-to-agents.md) decision 2).

This amendment supersedes the **Not decided here** paragraph of the 2026-12-28 amendment. Its description of those three paths using the SDK's environment client without calling `get_client_for_profile` is superseded.

- **Unnamed launches.** An unnamed Modal launch resolves the active profile through `get_client_for_profile(None)` in `_outcomes.launch` for the Dashboard, tracked launch and host routes and in `SandboxLauncher` for direct CLI and Builder callers. A configured active profile that fails resolution refuses the launch; routes through `_outcomes.launch` answer 400 `Invalid active profile: {exc}`, while a direct launcher raises `ProfileConfigError`. With no configured profile the environment client remains the one target. An explicit named profile keeps precedence and its existing mappings: Dashboard routes resolve it eagerly to 400, the host `/launch` and direct callers resolve it in the launcher.
- **Unnamed probe.** `apps/_hosting.probe_sandbox_observation` resolves the client with `get_client_for_profile(profile)` for every probe, including `profile=None`, and passes that client to `modal.Sandbox.from_id`. An unnamed probe propagates a resolution failure such as `ProfileConfigError`; an explicit named profile keeps the probe's unknown outcome for a resolution failure. Sandbox lookup and poll errors keep their terminated/unknown mappings.
- **Unnamed snapshot capture.** `snapshots.capture_sandbox_snapshot` without an explicit `client` or `profile` resolves the active profile through `get_client_for_profile(None)` instead of discovering an owner across `get_all_clients`. An unusable configured active profile raises `ProfileConfigError` before any Modal capture call; the HTTP snapshot routes keep their 500 `Snapshot capture failed` mapping. The active profile is recorded when its own credentials served the capture; the environment client is used only when no profile is configured. Explicit named profiles keep precedence, and [ADR 0238](0238-agents-never-terminate-sandboxes-they-did-not-create.md) termination refusal is unchanged: a capture served by another profile that the environment client cannot see still refuses `terminate` before capture.
- **Unnamed Builder attach.** `apps/_coordinator.LaunchCoordinator._attach_sandbox` resolves the same way for an app without a profile, so a sandbox launched unnamed under the active profile remains attachable.
- **Consequence.** On a host whose active profile is configured but unusable, unnamed launches, probes and snapshot captures are refused instead of creating or reading through environment credentials. Hosts with no configured profile keep the environment client, and explicit named profiles are unchanged.
