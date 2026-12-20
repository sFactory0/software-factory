# One Provider Registry

**Status**: Accepted and implemented. Extended by [ADR 0176](0176-one-issues-browser-and-shared-repository-settings.md) for OpenCode automation capability. Applies [ADR 0148](0148-factory-facts-are-declared-once-in-tables.md) (principle 12 of `VISION.md`) to Providers. Builds on [ADR 0117](0117-profile-pool-behind-provider-adapters.md), [ADR 0127](0127-configurable-quota-refresher-settings.md) and [ADR 0147](0147-automation-tasks-outlive-their-authoring-sandboxes.md). **Amended by [ADR 0224](0224-retire-automations-and-testing-from-the-core-factory-stack.md)**

Four Providers exist (Codex, Claude, Antigravity and OpenCode), and each fact about them is written in several modules:

- **Titles**: `quotas/_policy.py` (`PROVIDER_TITLES`), `settings_transfer/_quota.py` (`_PROVIDERS`) and `ProviderAdapter.title`.
- **Credential files**: `automation_runtime/_credentials.py` (`_FILES`) and an inline mapping in `host_signins/_service.py`.
- **T3 driver and image binary**: `automation_runtime/_credentials.py` (`_PROVIDER`, `_T3_DRIVER`) and `automation_runtime/_images.py` (`_PROVIDERS`).
- **Which Providers have a Sign-in Pool**: `profile_pool/_launch.py` (`PROVIDERS`), `host_config/_modal_usage.py` (`CLAIM_PROVIDERS`), four `provider not in {"codex", "claude"}` guards in `apps/_sqlite.py`, and the hard-coded loop in `quotas/_runner.py`.
- **The Factory Dashboard**: one sign-in page and one card component per Provider.

Adding or changing a Provider means finding all of them. [ADR 0117](0117-profile-pool-behind-provider-adapters.md) already declares the Codex and Claude pool in `ProviderAdapter`, but only for those two.

## Decisions

1. **`sandbox/providers/` holds the Provider Registry**: `PROVIDERS`, an ordered tuple of `Provider` entries in dashboard order. An entry declares:
   - `id` (`codex`, `claude`, `antigravity`, `opencode`) and `title`;
   - `pool`: the existing `ProviderAdapter` for Codex and Claude, `None` for the others, so the adapter stays the pool seam and the registry references it;
   - `quota`: how the Quota Refresher opens the account (`pool` for the reserved Sign-in B, `accounts` for the configured Antigravity tokens, `signin` for the saved OpenCode Sign-in), or `None`;
   - `automation`: the T3 driver name and the image binary used by Automation Tasks (`codex`/`codex`, `claudeAgent`/`claude`, `antigravity`/`antigravity`), `None` for OpenCode;
   - `host_signin_files`: the credential files a Factory Host Sign-in must contain (`auth.json` for Codex; `.credentials.json` and `.claude.json` for Claude), `None` for the others.
   The module exposes small helpers (`get`, `ids`, `titles`, `with_pool`, `with_automation`, `with_quota`) behind `__init__.py`.
2. **Every site above derives from the registry.** The title maps, the credential-file and driver maps, the pool provider tuples, the guards in `apps/_sqlite.py` and the quota runner's loop (which iterates the entries by their `quota` kind and keeps only the three small account openers as code) all read it. Adding a Provider is one registry entry plus the module that implements its login or account opener.
3. **Typed and persisted shapes stay explicit.** `PingSettings` keeps one explicit field per Provider and the `Provider` `Literal` unions stay written out. An agreement test fails when the fields or unions differ from the registry's ids.
4. **The dashboard reads a manifest.** The Factory Backend serves `GET /api/providers` (Basic-authenticated like the other routes) with the structural facts only: `id`, `title`, whether the Provider has a pool (and its `labels`, `sandbox_labels`, `refresher_label` and prefix setting key), whether it has a quota and whether it supports Automation Tasks. User-facing copy and component choice stay in the dashboard, in a `PROVIDER_UI` table keyed by Provider id (sign-in guidance text, card component). The Codex and Claude sign-in pages become one configuration-driven pair, and a dashboard test asserts that the `PROVIDER_UI` keys equal the manifest ids.
5. **No external change.** Volume prefixes and names, environment variable names, T3 driver ids, stored records and every existing API payload are unchanged. Characterization tests pin the derived maps before the refactor.

## Rejected

- **Generating the pydantic models from the registry.** The persisted settings schema (`extra="forbid"`) and the `Literal` types are easier to review as written classes, and an agreement test keeps them honest.
- **Moving the sign-in guidance copy into the backend.** It is dashboard copy, and the backend has no other use for it.

## Slices

The backend slice (decisions 1 to 3, 5, and the manifest route) comes first. The dashboard slice (decision 4's consumption) follows it.

## Implementation record

- **The registry.** `sandbox/providers/` holds `PROVIDERS`, an ordered tuple of `Provider(id, title, pool, quota, automation, host_signin_files)`; `automation` is an `Automation(driver, binary)`. The quota kinds are `accounts`, `pool` and `signin`: the Quota Refresher opens each kind in turn, in registry order within a kind. Helpers (`get`, `ids`, `titles`, `with_pool`, `with_automation`, `with_quota`, `pool_ids`, `pool_adapters`, `host_signin_files`, `pool_setting_key`) are exported from `__init__.py`. The registry validates itself when it loads: ids are unique and non-empty, the quota kind is known, a `pool` quota names a pool adapter whose name and title match the row, and every pool maps to exactly one volume-prefix Host Configuration key (found by the variable that key is seeded from).
- **Derived from it.** The title maps of the quota policy and the settings transfer, the credential-file maps of the automation runtime and the host Sign-ins, the driver and image-binary maps, the pool provider tuples (the `PROVIDERS` constant of the profile pool launch and the `CLAIM_PROVIDERS` constant of the modal usage are gone, and their consumers are pinned by behavior), the four guards of `apps/_sqlite.py`, the launch-profiles preview of `web.py`, the readiness check of the automation integration, and the Quota Refresher's loop, which iterates by quota kind and keeps only the three small account openers as code.
- **Checked, not derived.** `ProviderAdapter.title` stays written and is validated equal to the registry title. `PingSettings` and the two `Literal` unions (`quotas/_models.py`, `automations/_models.py`) stay explicit and are pinned by agreement tests.
- **Left as code.** The branch on `"claude"` in `host_signins/_flows.py` (how a login starts is behavior, not a fact) and the Sign-in Pool prefix defaults of Host Configuration.
- **The route.** `GET /api/providers` is Basic-authenticated and returns `id`, `title`, `pool` (`labels`, `sandbox_labels`, `refresher_label`, `prefix_setting_key`, or `null`), `quota` and `automation`. Review found that it was missing from the maintenance gate's read-only allowlist (`_READ_ONLY_EXACT_PATHS` in `deployments/_admission.py`), so the dashboard could not read it during a deployment window; it is listed now. The dashboard slice then found that `prefix_setting_key` was serving the environment variable name instead of the Host Configuration key; it now serves the key, and a test ties it to the dashboard table.
- **The dashboard.** `components/provider-ui.tsx` holds `PROVIDER_UI`, keyed by Provider id (the sign-in copy, labels, API base and card component). One configuration-driven page serves Codex and Claude, the tabs enumerate the table, and `useProviderManifest` reads the manifest (validated with Zod). The page shows an alert only if the backend declares no pool for a Provider that has a pool row. `tests/fixtures/provider-manifest.json` is pinned to the route's output by a Python test and compared with `PROVIDER_UI` by a vitest, so neither side can drift without a failing test.
- **Left for a follow-up.** `QUOTA_PROVIDER_LABELS` and the `ping` keys in `lib/quota-policy.ts`, `PROVIDER_LABELS` and `AUTOMATION_PROVIDERS` in `lib/dashboard/automations.ts`, and the `providerLabel` literals of the Codex and Claude cards stay written: deriving them would make a `lib/` module import React components, and the ping keys are explicit typed fields by decision 3.

## Amendment: OpenCode automation (ADR 0176)

[ADR 0176](0176-one-issues-browser-and-shared-repository-settings.md) makes OpenCode an automation Provider. Its registry row now declares `Automation(driver="opencode", binary="opencode")`, so the automation driver and image-binary maps, the automation Provider `Literal`, the runtime image preflight, and the dashboard Automation choices include it. The existing host-held OpenCode Go Sign-in remains the only credential store; the runtime stages its key privately for T3. A Customized `t3` Orchestration Spec section gains the OpenCode model once, without changing its other choices.
