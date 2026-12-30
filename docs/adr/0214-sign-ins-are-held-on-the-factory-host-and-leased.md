# Sign-ins Are Held on the Factory Host and Leased to Every Consumer

**Status**: Accepted; supersedes the storage and Sign-in Pool decisions of [ADR 0204](0204-provider-sign-ins-share-one-lifecycle-and-storage-contract.md) and amends [ADR 0206](0206-openshell-sandboxes-attach-provider-credentials-through-a-provider-plan.md) (Sign-ins held on the Factory Host are the only host-held Sign-ins). Amended 2026-12-16 so that one launch may select several Provider Accounts, see [the amendment](#amendment-2026-12-16-a-launch-selects-provider-accounts), and so that an exclusive Sign-in needs its account identity, see [the identity amendment](#amendment-2026-12-16-an-exclusive-sign-in-needs-its-account-identity); amended 2026-12-30 for per-account OpenCode `0600` auth files and non-secret `XDG_DATA_HOME`, see [the OpenCode amendment](#amendment-2026-12-30-per-account-opencode-auth-files), for in-sandbox Modal staging, save-back, snapshot restore scrubbing and legacy removal, see [the Modal staging amendment](#amendment-2026-12-30-modal-stages-sign-ins-inside-the-sandbox), for launch selection forms and explicit `none`, see [the launch selection amendment](#amendment-2026-12-30-launch-selection-forms-and-explicit-none), and so a launch with no eligible Codex or Claude Sign-in disables that Provider in T3 Code (#1130). Device Sign-ins remain outside, per [ADR 0163](0163-device-local-codex-sign-ins.md).

Codex and Claude Sign-ins lived in Modal Volume pools A, B, and C, one pool per Modal Profile, while Antigravity, OpenCode, and the Factory Host Sign-ins lived in `factory.db` under separate lease rules. OpenShell and Docker Cloud sandboxes had a third path. The Providers page showed one list, yet each kind of Sign-in was held, leased, and released differently. This record puts every LLM Sign-in in one store on the Factory Host and makes every consumer lease from that store.

## Decisions

1. **One canonical store.** The Factory Host's `factory.db` holds every LLM Sign-in: Codex, Claude, Antigravity, and OpenCode. Every consumer leases from that one list: Modal sandboxes, OpenShell sandboxes, Docker Cloud sandboxes, Automation Runs, the Quota Refresher, and short host-side token refreshes. A Modal sandbox that leases an exclusive Sign-in receives credential files staged directly inside the sandbox at the Provider's primary and numbered account homes; a shared Sign-in reaches the sandbox as launch environment (see Consequences). The Factory Host owns the saved Sign-in.

2. **Provider Account cards.** Every Provider supports zero or more Provider Account cards. "Add account" creates a card with its first Sign-in, which starts unsigned, and begins that Sign-in's login. "Remove" removes the card.

3. **Two sharing modes, fixed per Provider.** The Provider Registry's `sharing` field sets the mode for each Provider. Codex and Claude are `exclusive`. A card holds zero or more Sign-ins, named "Sign-in 1", "Sign-in 2", and so on. Names are editable, Sign-in IDs are stable, and numbers are never reused. Each Sign-in needs its own login, and copying a credential does not create another Sign-in. At most one consumer holds an exclusive Sign-in at a time, and a refreshed credential is saved back to the Factory Host before the Sign-in is leased again. Antigravity and OpenCode are `shared`. A card holds exactly one Shared Sign-in, and any number of consumers may hold it at once.

4. **Selection.** A consumer names a Sign-in or passes `automatic`. Automatic selection picks the first eligible Sign-in ordered by the card's primary rank (lowest first), then by Sign-in creation order. "Set primary" moves a card to the front of that order.

5. **Eligibility.** A Sign-in is eligible when it is ready, not removal pending, not held by a login attempt, and, for an exclusive Sign-in, has no active or held lease. A shared Sign-in is eligible whenever it is ready and not removal pending.

6. **No eligible Sign-in.** A sandbox launch proceeds with that Provider disabled in T3 Code rather than enabled for manual sign-in there. The Provider Plan writes `enabled: false` for the Provider's primary and extra-account instances, the launch log records the reason, and startup overwrites any saved `enabled: true` from an older image, snapshot, or manual in-sandbox login. Both CLIs stay installed and `setupMode` stays `managed`, so an operator can still turn the Provider on manually in T3 Settings until the next start; favorites for disabled Codex and Claude instances are filtered out. An eligible attached Sign-in writes `enabled: true` instead. An Automation Run takes the reason its Sign-in service reports for each selection: an automatic selection reports one aggregate reason for its Provider, and a named selection reports its own. A required selection waits, queued with the reason and retried, when that reason is busy (`all_in_use` or `login_in_progress`), not ready (`not_ready`), held (`unknown_held`), or unconfigured (`none_configured`). The aggregate ranks those reasons above removal pending, so a Provider with one removal-pending Sign-in and one busy Sign-in makes the run wait. A required selection whose reason is `not_found` or `removal_pending` is not substituted: the run records the reason (`Saved Sign-in is unavailable` or `Saved Sign-in is being removed`) and ends, as needs decision for a run-selected Orchestrator or Subagent Model and as failed for the primary model of a fallback chain. A later fallback choice that cannot lease a Sign-in is skipped, and the run moves to the next choice. If every choice of a fallback chain is unavailable, the run fails with the error "No configured Provider Sign-in is ready".

7. **Removal.** Remove sets `removal_pending` at once, so no new lease is granted. The row is deleted when its last active or held lease ends. Removing the last Sign-in of an exclusive card removes the card. Removal never revokes the provider's authorization, and the interface says so.

8. **Uncertain outcomes are conserved.** An exclusive lease whose save cannot be confirmed, or whose stop cannot be confirmed, becomes held. Its Sign-in becomes `unknown` and stays unavailable until an operator recovers it. An exclusive active lease that runs past its time limit becomes held and is never reused silently. An expired shared lease is dropped and logged. Recovery clears the held leases, and the interface warns that the stored copy may be older than the consumer's copy.

9. **Device Sign-ins stay outside.** Device Sign-ins are unchanged and remain outside this store, as [ADR 0163](0163-device-local-codex-sign-ins.md) decided. Codex device-local sign-ins are not imported, converted, or leased.

10. **Login verification.** A login publishes credentials only after verification. A Provider Account identity that already exists within one Provider is refused as a duplicate. A new login for a Sign-in, or a new Sign-in added to a card, must authenticate the card's identity once it is known. A mismatch is refused and the old credentials stay in place. A failed, cancelled, or expired login keeps the old credentials.

11. **Caveat kept.** Antigravity refresh-token rotation across concurrent consumers is still unverified, as [ADR 0204](0204-provider-sign-ins-share-one-lifecycle-and-storage-contract.md) recorded. Shared use is the intended policy. Live verification is required before the policy counts as proven, and the Verification section says where its result is recorded.

## Alternatives

- **Keep the Modal A/B/C pool beside the host Sign-ins.** Rejected. Two stores and two lease rules let one Sign-in be claimed in one place and leased in another, and the Codex and Claude stacks had already drifted apart ([ADR 0204](0204-provider-sign-ins-share-one-lifecycle-and-storage-contract.md)). A pool verifies liveness only through Modal, so it cannot serve OpenShell or Docker Cloud sandboxes, which need the same save-back contract anyway.
- **Allow concurrent exclusive leases.** Rejected for Codex and Claude. Their refresh tokens rotate and are single-use, so two consumers refreshing one credential invalidate each other. Concurrency comes from adding Sign-ins, not from sharing one.
- **Give Remove immediate revocation.** Rejected. Removal would cut off a sandbox or run in the middle of its work, and the factory cannot revoke every provider's authorization reliably. Removal waits for leases to end and then forgets the Sign-in locally.
- **One card per Sign-in instead of one card per account.** Rejected. A and C may deliberately share one subscription. Cards per Sign-in would show the same identity twice and hide the shared quota. The card is the identity boundary, and the duplicate-identity rule is enforced there.
- **Copy credentials to create another Sign-in.** Rejected. A copy of a rotating credential is a second consumer of the same session and fails in the same way as concurrent use. Each exclusive Sign-in needs its own login.
- **Name the rotating and non-rotating categories and choose each mode by category.** Rejected as the rule. Whether a credential rotates is not a property the factory can read directly for every Provider, and Antigravity is an OAuth credential whose concurrent behavior is unverified. The mode is a per-Provider registry field, so the verified answer for each Provider sits where the mode is used.
- **Keep Factory Host Sign-ins as a separate concept.** Rejected. Once every Sign-in lives in one store, a separate Factory Host Sign-in describes the same store twice. What differs between consumers is the lease, not the Sign-in.

## Consequences

- Modal sandboxes stage exclusive Sign-ins inside the sandbox, not on working Volumes. A controlled termination reads the latest credential files back before stopping and releases leases only after confirmed removal; an unreadable or unsaved copy or unconfirmed termination holds the lease. An abrupt timeout, crash or external stop leaves the lease as a held Unknown Sign-in, because no working Volume is left to reconcile.
- `factory.db` holds every LLM credential: Codex, Claude, Antigravity, and OpenCode. It is as sensitive as the logins themselves, and its backups receive the same care ([ADR 0204](0204-provider-sign-ins-share-one-lifecycle-and-storage-contract.md), [ADR 0130](0130-host-configuration-in-the-factory-dashboard.md)).
- Copies outside `factory.db` are limited to two kinds. A staged copy of an exclusive Sign-in exists only while its lease is active, inside the OpenShell, Docker Cloud or Modal sandbox at the account home, and is saved back and removed on controlled release. A shared Sign-in reaches its sandbox as launch environment (`ANTIGRAVITY_TOKENS` or `OPENCODE_GO_API_KEY`): on Modal, an inline secret built for that launch; on OpenShell, the create environment. This launch-time copy is never saved back and lasts as long as that sandbox. No repository or named Modal Secret holds a Sign-in credential; a Filesystem Snapshot image can retain raw staged credential bytes until the image is deleted, and restoring it scrubs the copied files before startup.
- The Antigravity concurrent-refresh verification gap stays open. Until the live result is recorded, a rotated refresh token that was not saved back can invalidate other holders of the shared Sign-in, and the interface reports that Sign-in as sign-in required.
- The one-time migration imports the legacy Codex and Claude Factory Host Sign-ins, the Antigravity accounts, and the OpenCode key into the unified store, keeping their names and IDs. Active legacy reservations become active leases, and expired ones become held until recovered. The legacy tables stay in place for one release, and no reader uses them.
- The retirement removes the Modal working-Volume table, reconciliation, import route/control, pool-prefix Host Configuration keys and working-Volume code with no drain path. One approved rollout action inventories configured Modal Profiles and clears only the retired Codex and Claude working Volumes; unrelated Modal Volumes are untouched.
- Sign-ins are host-wide. Provider pages show no Modal Profile selector. The Modal Profile decides only which workspace runs a Modal sandbox.
- A required Automation Run waits instead of failing while its Provider is busy, not ready, held, or unconfigured, so a busy exclusive Sign-in delays a run rather than failing it. A missing or removal-pending named Sign-in ends the run instead, as decision 6 describes.
- A launch request names a Sign-in per Provider, or `automatic`. The response and the launch log report each Provider's Sign-in, or the reason none was used.

## Amendment 2026-12-16: a launch selects Provider Accounts

This amendment changes the launch contract in Decisions 4 and 6 and the last Consequences bullet, for launches only. Leases, eligibility, release, held outcomes, and the working-copy rules are unchanged. Vocabulary is in GLOSSARY.md: **Selected Accounts** and **Primary Selected Account**.

1. **Selection forms.** A launch names one selection per Provider: **Automatic** (the default, one lease from the first eligible Sign-in as before), a Sign-in ID (kept for the CLI and saved configurations), or a set of Selected Accounts.
2. **One lease per selected account.** Each selected account contributes one lease, taken from its first eligible Sign-in in card order. Accounts are leased in account order: card primary rank, then creation order.
3. **Stop on unavailability.** When a selected account cannot be leased, the launch stops before its sandbox exists. Every lease the launch took is released, nothing is created, and the response names the account and reason (HTTP 409, code `sign_in_unavailable`). The form keeps the selections. Automatic still proceeds with that Provider disabled in T3 Code as Decision 6 states.
4. **Primary Selected Account.** The first selected account takes the Provider's default T3 provider instance and default CLI home, and the sandbox's Writing Model follows it. Each other selected account gets its own provider instance and home, named from the account, so concurrent threads and delegates can use every account. The primary is shown before launch and stays fixed for that sandbox.
5. **No exclusive slots (retired 2026-12-30).** A Modal launch stages each selected account directly inside its sandbox, so no Modal Volume slot or two-slot cache exists. Every backend supports explicit selection of three or more accounts of one Provider when each account has an eligible Sign-in; `all_slots_in_use` is no longer a selection reason.
6. **Shared accounts.** An Antigravity or OpenCode account reaches the sandbox as a launch-time environment copy, one entry per account: `ANTIGRAVITY_TOKENS` lists every Antigravity account, and `OPENCODE_GO_API_KEY` still carries the primary OpenCode key, as before, and `FACTORY_OPENCODE_ACCOUNTS` carries the keys of the OpenCode accounts after the primary. Each non-primary OpenCode account runs through a wrapper that reads its own key file under the sandbox home; see the [2026-12-30 amendment](#amendment-2026-12-30-per-account-opencode-auth-files) for its `0600` `auth.json` and non-secret `XDG_DATA_HOME`. No copy is saved back.
7. **Unchanged consumers.** Automations, issue panels, and the quota refresher keep one Sign-in per Provider, and the CLI keeps its Sign-in ID form.

**Consequences of the amendment.** The launch response's `sign_ins` lists one row per selected account, with the Sign-in, account, `primary`, and `instance_id`. A Provider that was not used keeps one `not_used` row. An unconfirmed save or stop on any account's lease still becomes a held lease, as before.

## Amendment 2026-12-16: an exclusive Sign-in needs its account identity

This amendment tightens Decision 10 for the exclusive Providers, Codex and Claude. Shared Providers are unchanged.

1. **One identity source per Provider.** Claude's identity is the `account.email` of Anthropic's profile for the new access token (`GET https://api.anthropic.com/api/oauth/profile`), read at every login. The account fields of the token reply and the output of `claude auth status` are not identity sources. A login whose profile gives no email publishes nothing and ends with a safe failure, and the previous credentials stay. Codex's identity stays the account email from `account/read`.
2. **Ready needs the identity.** The Sign-in store refuses a login or a direct write that would make an exclusive Sign-in ready while its card has no identity, and refuses one that confirms none for a card that has one. A refused login publishes nothing, and the flow ends its attempt with the refusal's safe text, as it does for a duplicate identity. Shared Sign-ins are unchanged.
3. **Check repairs a Claude card.** When an explicit **Check** finds a Claude card with no identity and an intact saved copy, it reads the profile of the saved access token under its `host_refresh` lease and records the email on the card. It refuses an email another card holds. Check runs no login and rotates no token, and it asks the profile only for a card without an identity. If Anthropic rejects the saved access token, the card is left as it was and the operator signs in again.
4. **Known gap.** Legacy imports can leave a Ready exclusive Sign-in on a card with no identity, for example a Claude row migrated without an account email. Check repairs a Claude card. Codex has no repair path yet, so a Codex card in that state stays without an identity until its Sign-in is signed in again.

Verification: `sandboxes/tests/test_sign_ins/test_sign_ins_identity.py` covers the store rule and the lease fence, and `sandboxes/tests/test_claude_login/` covers the profile identity, the login failures and Check's repair.

## Amendment 2026-12-30: per-account OpenCode auth files

This amendment refines the OpenCode shared-account delivery of Decision 6 and the launch-time copy rule in Consequences, so each selected OpenCode account has its own credential fingerprint in T3 Code. Leases, storage on the Factory Host, and the no-save-back rule are unchanged.

1. **Per-account `0600` auth files.** The shared Provider Plan interpreter writes `{"opencode-go": {"type": "api", "key": "..."}}` to a `0600` `auth.json` for the primary account at `$HOME/.local/share/opencode/auth.json` and for each extra account at `$HOME/.local/share/opencode-accounts/<instance_id>/opencode/auth.json`. Removing a key removes that account's `auth.json`.
2. **Secret-free instance config.** Each extra account's `providerInstances[<instance_id>].environment` carries only the non-secret `XDG_DATA_HOME` pointing at `$HOME/.local/share/opencode-accounts/<instance_id>`; `settings.json` and the account wrapper hold no API key. The wrapper sources its `0600` key file and exports `XDG_DATA_HOME` and `OPENCODE_API_KEY` for the OpenCode CLI.
3. **No global OpenCode key in T3's process.** Modal startup stops exporting `OPENCODE_API_KEY="$OPENCODE_GO_API_KEY"`; OpenShell and Docker Cloud leave it unexported. Sourcing `opencode.env` for other keys and the legacy inline startup fallback stay intact.
4. **Stale credential rows.** When writing or removing an account's `auth.json`, `opencode` and `opencode-go` rows in that account's `opencode.db` `credential` table are cleared if the database exists, so a restored Filesystem Snapshot cannot override the current key with an older imported one. Cleanup is best-effort and never creates a database.

## Amendment 2026-12-30: Modal stages Sign-ins inside the sandbox

This amendment replaces Modal working Volumes with direct in-sandbox staging, retires the Modal
`A`/`C` slot limit and removes the legacy working-Volume path. Leases, storage on the Factory Host,
and the OpenShell and Docker Cloud staging contract are unchanged.

1. **Direct in-sandbox staging.** A Modal launch stages each leased Codex or Claude account inside the
   sandbox at its primary or numbered home (`/root/.codex-profile`, `/root/.codex-profile-2`, and the
   matching Claude homes) with `0600` files. No Modal working Volume is created, mounted or recorded,
   no `sign_in_working_copies` row is written, and Provider and T3 startup waits for staging to finish.
   Three or more selected accounts of one exclusive Provider work as they do on Docker Cloud and OpenShell.
2. **Save-back before controlled termination.** Dashboard and CLI termination and
   `capture_sandbox_snapshot(..., terminate=True)` read the latest credential files back from the running
   sandbox before stopping it, then terminate it and release leases only after Modal confirms it stopped
   (`poll()` or `NotFoundError`). An unreadable or unsaved credential, or unconfirmed termination, holds
   the lease as an Unknown Sign-in. A launch that fails before staging completes rolls its leases back.
3. **Abrupt stops are held Unknown Sign-ins.** There is no periodic push loop, lease-scoped upload
   credential or sandbox-to-host upload endpoint. A timeout, crash or termination outside Factory leaves
   the lease held as an Unknown Sign-in until an operator recovers it, and any rotation since launch may
   require signing in again.
4. **CLI launches stay blob-free.** For a CLI Modal launch, the Factory Backend stages credentials into
   the created sandbox after bind; credential blobs are never sent to the CLI and the CLI mounts no Volume.
   The CLI launch transport remains under `/api/sign-ins/sandbox/*` with Basic authentication, HTTPS and the
   same `409` `sign_in_unavailable` body.
5. **Snapshot restore scrubs copied credentials.** Non-destructive snapshot capture leaves the live source
   sandbox untouched. Restoring a Filesystem Snapshot removes copied Codex and Claude credential files
   (`auth.json`, `.credentials.json`, `.claude.json`) from primary and numbered account homes before
   Provider and T3 startup while preserving every other file. The snapshot image itself still contains
   the raw credential bytes until the image is deleted, so snapshot access remains sensitive.
6. **Legacy removal.** The `sign_in_working_copies` table and reconciliation, the Modal login import route
   and **Import saved Modal logins** dashboard control, `codex_pool_prefix` and `claude_pool_prefix` and
   their guards/blockers, and the working-Volume code are removed now with no drain path. One approved
   rollout action runs `sandboxes/scripts/clear_modal_signin_volumes.py` read-only first and then with
   `--delete`, inventories configured Modal Profiles and clears only the retired Codex and Claude working
   Volumes; unrelated Modal Volumes, such as T3 usage storage, are untouched.

## Amendment 2026-12-30: launch selection forms and explicit none

This amendment refines Decisions 4 and 6 and the 2026-12-16 selection amendment for launches only. Leases on the Factory Host, eligibility, release, held outcomes, and non-launch consumers are unchanged.

1. **Sharing mode decides the launch form controls.** The Provider Registry's `sharing` field is projected into the dashboard's `PROVIDER_UI_DATA` / `ProviderUiData` from `GET /api/providers`, and the launch forms branch on it, never on hardcoded Provider names.
2. **Exclusive Providers (Codex and Claude).** Each keeps **Automatic** (the default) and **Select accounts**. **Select accounts** still requires at least one checked account, and an empty Exclusive Provider is hidden and sends `automatic`.
3. **Shared Providers (Antigravity and OpenCode).** Each shows account checkboxes directly, without **Automatic** or **Select accounts** radios. A Provider with no saved Sign-in is hidden, and the **Sign-ins for this sandbox** section is hidden when no row remains. While eligibility is loading or has failed, **Launch Sandbox** is disabled in both forms; there is no Automatic fallback before eligibility loads. Once loaded, every eligible account is pre-checked in account order, and ineligible accounts stay visible, disabled, and unchecked with their reason. Operator checkbox edits survive **Refresh sign-ins** and HTTP 409 refusals, and the first checked account in account order remains the **Primary Selected Account**. Zero checked accounts, or a hidden empty Shared Provider, sends explicit `"none"` instead of blocking launch.
4. **Backend selection contract.** Every Sandbox Backend launch path (Modal in-sandbox staging and CLI claim, Docker Cloud, and OpenShell) accepts explicit `"none"` as an unambiguous internal selection. It skips leasing for that Provider, records the reason `not_selected` in the launch response row, and logs `none (not_selected)` in the launch log. `"automatic"` and omitted `sign_ins` and Sign-in IDs keep working for CLI callers, older dashboards, and non-launch consumers; unknown values and unavailable explicit accounts keep their existing errors. No Modal slot cap rule applies because the working Volumes were retired. Roll out the Factory Backend before or together with the Factory Dashboard so `"none"` is recognized during a rolling upgrade.

**Consequences of the amendment.** A launch that omits `sign_ins` still selects Automatic for every Provider, so older callers continue to work. A Shared Provider launched with `none` keeps its response row with reason `not_selected` and starts for manual sign-in. The dashboard disables **Launch Sandbox** until the eligibility read answers, so a stale or failed read cannot silently replace a Shared selection with Automatic.

## Verification

Automated coverage lives in `sandboxes/tests/test_sign_ins/`: `test_sign_ins_exclusive.py` (one lease at a time, selection order), `test_sign_ins_shared.py` (concurrent shared holds), `test_sign_ins_holds.py` (held leases and recovery), `test_sign_ins_removal.py` (removal pending), `test_sign_ins_logins.py` and `test_sign_ins_save.py` (verified publication and fenced save-back), `test_sign_ins_migration.py` (the legacy import), `test_sign_ins_routes.py` (the REST contract), and `test_sign_ins_launch.py` (launch acquisition). `sandboxes/tests/test_modal_signins/` covers Modal in-sandbox staging (`test_modal_staging.py`: primary and numbered homes, three or more accounts, shared environment secret), CLI blob-free staging and routes (`test_modal_cli.py`), controlled termination save-back and held outcomes (`test_modal_termination.py`), snapshot restore scrubbing and the startup staging gate (`test_snapshot_restore.py`), and the retired working-Volume cleanup inventory and legacy removal (`test_modal_cleanup.py`). The consumer suites (`test_openshell/`, `test_docker/`, `test_automation*`, `test_quotas/`, `test_codex_login/`, `test_claude_login/`, `test_antigravity/`, and `test_opencode/`) cover each consumer's lease transitions. The account amendment adds `test_sign_ins_accounts.py` and `test_sign_ins_selections.py` (account selection, the stop that releases every lease, instance naming and homes), `sandboxes/tests/test_docker/test_launch_accounts.py` (per-account credential files and save-back), `sandboxes/tests/test_sandbox/test_outcomes_sign_in.py` (the HTTP 409 body), and the interpreter and environment cases in `test_provider_setup.py` and `test_antigravity/`. The launch selection amendment adds explicit `none` cases to `test_sign_ins_launch.py`, `test_openshell/test_launch_providers.py`, `test_docker/test_launch_accounts.py`, `test_modal_signins/test_modal_staging.py`, and `test_modal_signins/test_modal_selection_none.py`, plus dashboard cases in `dashboard/apps/web/tests/provider-ui.test.ts`, `launch-accounts.test.ts`, `launch-sign-in-preview.test.ts`, `modal-profile.test.ts`, and `snapshot-launch.test.ts`, and checks the documentation wording in `test_sign_ins_docs.py`. The new suites use real SQLite in a temporary path with a controlled clock, and make no live provider or Modal calls.

The following live checks are operator-run evidence. They are not part of the test suite, and no test calls a live provider or Modal.

1. **Antigravity shared use.** Two consumers use one Antigravity shared Sign-in at the same time against the live provider. The check records whether a refresh by one consumer invalidates the other, and whether the saved copy stays usable. Result: pending.
2. **Modal in-sandbox staging and save-back.** On a live Modal Profile, launch with leased Codex and Claude accounts, confirm staging at primary and numbered homes with no working Volume, refresh a credential in the sandbox, terminate under Factory control, and confirm the saved copy matches the sandbox and the lease is released (and held on failure). Recorded as the live check on issue #1129. Result: pending.
3. **Multi-account launch.** On a live Modal Profile and a live OpenShell sandbox, select two accounts of one Provider (for example two Codex accounts), and on Modal also three accounts when configured. All appear as separate T3 provider instances, each answers with its own account, and the primary takes the default instance and the default CLI home. For OpenCode, the second account's wrapper starts the server with that account's key. Result: pending.

The former **Modal working-copy round trip** live check is retired with the Modal working Volumes.

Each live result is recorded in this section with its date and the commit it ran against.
