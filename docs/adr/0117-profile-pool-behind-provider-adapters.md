# Profile Pool Behind Provider Adapters

**Status**: Accepted and implemented (Amends [ADR 0104](0104-quota-refresher-and-vps-cron.md); its Profile Pool is now part of the Provider Sign-in contract in [ADR 0204](0204-provider-sign-ins-share-one-lifecycle-and-storage-contract.md); applies the retired serialized state authority record (formerly ADR 0094) to launch rollback; builds on [ADR 0111](0111-factory-host-backend-and-sqlite-state.md) and [ADR 0116](0116-drop-the-state-rpc-transport.md)).

One **Profile Pool** module, `sandbox/profile_pool/`, owns every hold on a provider's Codex or Claude Profiles: **Sandbox Claims**, **Quota Refresher** holds on B, and **Login Attempt** holds. Each provider shrinks to an adapter over its credential files, and Modal sits behind a backend seam with an in-memory second adapter, so the lease rules live once and the tests stop patching private names.

## Context

Codex and Claude each had a full parallel stack: `codex_profiles.py` and `claude_profiles.py`, two login authorities (`_authority.py`, 217 and 355 lines), two launcher allocators that differed only in provider names and formatting, two quota leases (`quotas/_codex.py`, `quotas/_claude.py`) and two 71-line test conftests that differed in three lines. A shared `_provider_profiles.py` exposed functions keyed by provider strings, with `home_key`, `sandbox_labels` and `owner_inspector` parameters standing in for the variation. The stacks had already drifted:

- The Codex lease raised its write-back failure from a `finally`, replacing the body's own error. The Claude lease guarded that case. Claude passed an empty scope when publishing and releasing, so a changed active Modal Profile could retarget them. Claude hardcoded the `-b` volume suffix. Codex reported every refused claim as "active or unknown owner".
- `quotas/_runner.py` ran Codex B unconditionally and Claude B only when `CLAUDE_PROFILE_VOLUME_PREFIX` was set.
- Launch rollback and owner-ID recording wrote `owner.json` from the launcher process, outside the serialized authority, with no fencing: ownership rules belong in named transitions, not callers, per the retired serialized state authority record (formerly ADR 0094).
- `quotas/_codex.py` imported a private `_owner_state` from `codex_profiles`, and tests monkeypatched it in five places.

## Decisions

1. **One module, `ProfilePool`, per provider**, reached through `FactoryStateStore.profile_pool("codex" | "claude")`. Typed verbs replace the 13- and 14-action string operations: `status`, Sandbox Claim (`claim_for_sandbox`, `bind_sandbox`, `release_failed_launch`, `refresh_claim`), Quota Refresher (`refresher_hold`), and Login Attempt (`begin_login`, then `login(...)` for the provider's steps). Every transition runs under the store lock, so volume writes are fenced the same way as before, now including rollback and bind.
2. **Two real seams, each with two adapters.** `ProviderAdapter` (Codex, Claude) carries credential files, sandbox mount, status path, and the login flow. `PoolBackend` (Modal, in-memory) carries workspace scope, Volumes, sandbox liveness, and the clock. `select_profile` and `Profile.attach(reserved=False)` were called only by tests and are deleted.
3. **Launch claims are one scoped block.** `sandbox_claims(...)` claims on enter, gives every claim back if the block fails before `bind`, and keeps them once `bind(sandbox_id)` records the created sandbox, so a launcher cannot forget the rollback. Hosted launches run the transitions in-process; CLI launches reach the same transitions through `POST /api/<provider>-admin/sandbox/bind` and `/sandbox/release`, which share `/sandbox/reserve`'s operator authentication. `bind` refuses a claim that is no longer the launch's; `release` never clears another launch's claim or a sandbox that may exist.
4. **Login holds share primitives; providers keep their payload.** The pool owns starting, expiring, cancelling and fenced publication of a Login Attempt. Codex keeps the device-code steps and its worker; Claude keeps PKCE and the code exchange. Per-provider record models stay at `sandbox.<provider>_login._models`, so `apps/_sqlite.py` and `server.py` are unchanged.
5. **Status, refresh, cancel and the three claim endpoints are one shared router**; the dashboard contract is unchanged. `codex_profiles.py` and `claude_profiles.py` remain the adapters and still export `list_profiles`, `pool_prefix` and `decode_status_access`, which `web.py` imports by module name.
6. **Fresh launch profile review (#159).** `preview_for_sandbox(scope)` shares Sandbox Claim selection, including saved-login preference and A/C eligibility, without placing a hold. `GET /api/sandboxes/launch-profiles` returns both providers' selections and optional saved account metadata. The form submits an optional `profile_preview`; the claim transition compares its fingerprint under the same lock used to select and claim. The fingerprint covers provider, scope, selected volume, saved-login presence, account, and last login time, and contains no credential material. A changed selection raises a review conflict, rolls back earlier claims, and refreshes the form before an explicit retry. This avoids reserving profiles while operators fill in the form. Callers omitting the preview keep automatic allocation.

## Intentional behaviour changes

Each has a test.

1. A body error wins over a rejected credential write-back, for both providers (Codex used to replace it).
2. Write-back and release carry the scope the hold was claimed in (Claude re-resolved the active Modal Profile).
3. The refresher volume is named from the refresher label (Claude hardcoded `-b`).
4. A refused claim reports its real reason (Codex reported every refusal as "active or unknown owner").
5. Modal errors while preparing a Claude hold report "saved login could not be read", as Codex always did.
6. The runner skips a provider whose pool is not configured, for both, and logs a line naming it. A deployment without `CODEX_PROFILE_VOLUME_PREFIX` no longer shows a Codex B error row. A run that checks nothing says "No quota profiles are configured".
7. `bind` and rollback now run in the authority under its lock, serialized with reservation and refresh, so their read-then-write can no longer interleave with another transition. `bind` also refuses a claim that was replaced while the sandbox was starting.

## Deploy order

Deploy the Factory Backend first, then its ingress (`modal-sandbox infra dashboard` re-renders Caddy, whose CLI path matcher now lists `bind` and `release`), then upgrade CLIs. A new CLI against an older backend or ingress gets a 404 on `bind` and `release`; both are best-effort, logged ("Could not save <provider> owner ID", "Kept the <provider> profile ... claim (unknown)"), and recoverable with **Refresh claim**.

## Considered Options

- **Keep both stacks and share more helper functions.** Rejected: the existing shared module already had the shape of provider-keyed functions with variation parameters, and the stacks drifted regardless.
- **One generic module keyed by provider strings.** Rejected for the same reason; the adapter is the explicit place provider differences live.
- **Leave rollback and bind unfenced in the launcher.** Rejected: it keeps a second writer of `owner.json` outside the serialized authority.
- **A volume-level lock for rollback.** Rejected for the reasons in the retired serialized state authority record (formerly ADR 0094): a shared lock file leaves ownership rules in callers.

## Consequences

- A lease or claim fix lands once and applies to both providers. Nothing outside the pool writes or removes `owner.json` (checked by search of `sandboxes/sandbox` and `sandboxes/scripts`).
- Tests assert behaviour through the pool once per provider, over in-memory Volume and backend adapters, with a Modal-adapter test against SDK mocks. `_owner_state` is no longer patched anywhere.
- Adding a provider means a new adapter and login flow, not a new stack.
