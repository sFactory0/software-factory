# Remove Testing Credential Volumes

**Status**: Accepted (Amends the Provider Sign-in contract in [ADR 0204](0204-provider-sign-ins-share-one-lifecycle-and-storage-contract.md); the Antigravity design it was written against already had no testing toggle).

Codex and Claude Sign-in Pools no longer have a separate set of credential volumes for Testing Mode. A Testing Mode launch uses the same production A/B/C pool and the same Sandbox Claims as any other launch. Testing Mode itself is unchanged: the `--testing` CLI flag, the Builder and Fresh Sandbox **Testing Mode** checkbox, `test-` repository naming, the `features.testing` Sandbox Feature and its exact matching, and launch requests carrying `testing` all stay.

## Context

The retired Codex and Claude Sign-in pages, now consolidated in [ADR 0204](0204-provider-sign-ins-share-one-lifecycle-and-storage-contract.md), gave each page a **Testing volumes** toggle. With it on, the pages and the pool read and wrote a second set of volumes named `test-<prefix>-a/b/c`, and a `--testing` launch claimed from them instead of the production volumes. The status token handed to every sandbox encoded that choice, and the pool scope, Sandbox Claim identity, Login Attempt index and pool views all carried it.

The toggle was page-local state that defaulted to off and applied only to what that page showed. A Testing Mode launch targeted the test volumes whether or not anyone had signed in to them, and the Quota Refresher always used the production pool. The Antigravity Sign-ins in [ADR 0204](0204-provider-sign-ins-share-one-lifecycle-and-storage-contract.md) already had no testing toggle.

## Decision

1. **One pool per provider.** `pool_prefix` no longer derives `test-<prefix>`; the volume prefix is the configured `CODEX_PROFILE_VOLUME_PREFIX` or `CLAUDE_PROFILE_VOLUME_PREFIX`. The pool `Scope`, request models, pool views, Sandbox Claim identity, Login Attempt index scope, refresher scope, launch preview and routes drop `testing`. A `testing` field sent by an older client is ignored.
2. **Status tokens.** New tokens encode `[profile, expiry]`. Decoding still accepts the earlier `[profile, testing, expiry]` form and ignores the testing element, so sandboxes already running keep reading their status.
3. **Dashboard.** The Codex and Claude Sign-in pages (the Codex and Claude tabs of **Providers** after [ADR 0125](0125-merge-provider-sign-ins-into-providers.md)) lose the **Testing volumes** checkbox and the Testing or Production wording; the destination line keeps the Modal Profile, environment and volume prefix. The Fresh Sandbox launch preview depends on the Modal Profile only, while the modal's own Testing Mode checkbox still sets `testing` on the launch.
4. **Login Attempts in flight.** An attempt indexed before this change with `testing` false stays current; one indexed with `testing` true belongs to a pool that no longer exists and is stale.

## Considered Options

- **Hide only the dashboard toggle**: rejected. A Testing Mode launch would keep claiming `test-<prefix>` volumes that nobody can sign in to, so every Testing Mode sandbox would start without a saved sign-in.
- **Keep the feature**: rejected by the product owner.

## Consequences

- Testing Mode sandboxes now compete with real sandboxes for the production A and C Sandbox Claims. When A and C are both held, a further launch of either kind starts with manual sign-in, as before.
- Existing `test-<prefix>-a/b/c` volumes are orphaned. Nothing reads them; delete them by hand when they are no longer wanted.
- Sandboxes launched earlier keep working: their status tokens still decode and read the production pool.
- Sandbox Features still record `testing` and the Builder still offers a sandbox only when `testing` matches exactly. That remains a repository and naming distinction, no longer a credential one.
