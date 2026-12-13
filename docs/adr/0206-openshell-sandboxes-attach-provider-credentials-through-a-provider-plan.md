# OpenShell Sandboxes Attach Provider Credentials Through a Provider Plan

**Status**: Accepted; implemented 2026-12-13 (builds on [ADR 0189](0189-workstation-context-and-openshell-sandboxes.md), [ADR 0201](0201-one-published-environment-image-for-all-development-sandboxes.md), and [ADR 0204](0204-provider-sign-ins-share-one-lifecycle-and-storage-contract.md); amends ADR 0189's initial provider scope and ADR 0204's Factory Host Sign-in consumer scope).

An OpenShell sandbox started the same environment image and T3 Code as a Modal sandbox, but it started with no Provider configuration: no Antigravity accounts, no OpenCode key, no Codex or Claude credential home, and no T3 `providerInstances`. Its policy also omitted several OAuth and token endpoints and named none of the executables that make model calls. The result was a sandbox that could run an agent but could not authenticate any Provider.

## Decisions

1. **One secret-free Provider Plan and one interpreter.** The Factory Backend builds a **Provider Plan** from the existing Provider Registry: each Provider's driver, binary, credential home, setup mode, and the files the sandbox needs. The plan contains no credential value. `shared/provider_setup.py` applies it under `/root` on Modal or `/sandbox` on OpenShell and writes T3 `providerInstances`, Antigravity ACP credentials and model caches, `opencode.env`, and the compiled OpenCode settings. New Modal launches send a plan too; an older snapshot or pinned image without a plan keeps the previous inline startup block.
2. **OpenShell uses Host-held credentials.** Antigravity accounts, the OpenCode Go key, Exa, and Context7 are read from the same Host Configuration and Provider services Modal uses and passed as launch environment. `provider_launch_env()` is the shared source; Modal wraps its result in a Secret and OpenShell adds the provider-only subset to `openshell sandbox create --env`.
3. **Codex and Claude use leased Factory Host Sign-ins.** The launch claims the first ready, unreserved Factory Host Sign-in for each Provider. Credential files travel over Tailscale SSH stdin and `openshell sandbox exec`, never as process arguments; the startup waits for a readiness marker before T3 starts. Termination reads the rotated files, saves them under the reservation, confirms the sandbox is gone, and only then releases the lease. An unconfirmed save keeps the Sign-in reserved rather than reusing a stale credential.
4. **A lease is bounded and manual sign-in is the fallback.** A lease lasts at most 24 hours, matching Modal's maximum. When no Host Sign-in is ready, the Provider is enabled for manual sign-in inside T3 instead of failing the launch. A sandbox that needs to outlive its lease is a later renewal feature.
5. **The policy names the real traffic.** `shared/openshell-policy.yaml` adds Claude's `claude.com` and `platform.claude.com`, Antigravity's `oauth2.googleapis.com` and `accounts.google.com`, and the Codex, Claude, and Antigravity executables. A test pins the hosts and binaries.
6. **Access is visible, not inherited.** The Workstation Context records each Provider's attachment kind (`host-sign-in`, `host-accounts`, `host-key`, or `manual`). The Fresh Launch dialog shows the plan and the launch attaches the first ready Host Sign-in. The Trusted Device's own T3 sign-ins and GitHub credential still never enter the sandbox, and the Modal A/C Sign-in Pool keeps its existing roles.

## Alternatives

- **Copy a Modal A/C profile into the sandbox.** Rejected for this change. It is literal same-Sign-in parity, but ADR 0204 rejects sharing a rotating `.credentials.json`, the pool's claims verify liveness through Modal only, and OpenShell would need a continuous rotation write-back. Factory Host Sign-ins already have a lease and write-back contract outside Modal Volumes.
- **Manual sign-in only for Codex and Claude.** Rejected as the only path. It is the smallest change and matches Modal's no-profile fallback, but it does not give OpenShell the automatic access the change is for. It remains the fallback when no Host Sign-in is ready.
- **OpenShell provider profiles for the static keys.** Deferred. OpenShell's native providers would hide the key behind a placeholder, but they add gateway profile and provider state and require endpoint and binary matching for each client. Launch environment matches Modal and is the first change; provider profiles are a later hardening.
- **Inherit the Trusted Device's T3 Provider sign-ins.** Rejected. The Device Sign-in belongs to the device, and ADR 0189's access boundary says a sandbox's access is separate from its parent device's.

## Consequences

- An OpenShell launch needs a new Development Sandbox Environment Image revision because the shared interpreter and startup are baked into the image. A launch still refuses when the revision's image is not published.
- Codex and Claude can consume a Factory Host Sign-in that an Automation Run would otherwise use; the dashboard shows the Sign-in as busy while the sandbox holds it. The operator can create another named Sign-in for either workload.
- A failed launch keeps a Sign-in reserved when its credential files cannot be read back, and an operator releases or re-logs in on the Providers page.
- The plan and the launch response carry attachment kinds and Sign-in names, never credential values. The launch transcript redacts pairing tokens, GitHub capabilities, and bearer values, and credential files are transferred over stdin.
- Modal's old inline Provider block remains only as a compatibility fallback for snapshots and pinned images. Removing it is a later cleanup after all supported images carry the interpreter.

## Verification

`test_provider_setup.py` checks the interpreter's provider instances, Antigravity files, OpenCode environment, Modal inferred homes, T3 defaults, and path confinement. `test_openshell/test_provider_attachments.py` checks Host Sign-in selection, previews, staging over stdin, save-back, and the held reservation on a failed read. `test_openshell/test_launch_providers.py` checks the launch env, the plan, staging, failure release, and termination reattachment. `test_openshell/test_policy.py` pins the OAuth hosts and provider executables. `test_openshell/test_launch_script.py` checks the startup applies the plan and waits for staged credentials, and `test_sandbox/test_launcher_provider_plan.py` checks the Modal plan env. The full live path on a Trusted Device with real Provider accounts remains operator-run evidence.
