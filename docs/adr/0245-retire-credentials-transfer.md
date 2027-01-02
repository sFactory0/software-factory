# Retire Credentials Transfer

**Status**: Accepted (operator decision on #1030, 2026-12-27); implemented in the repository on 2026-12-27. Amended 2027-01-02 (#1140 Q2): Google Drive T3 usage backup and restore is removed from decision 3. Amends [ADR 0132](0132-settings-export-and-credentials-transfer.md) decisions 4–6 only; decisions 1–3 (Settings Export) and 7 (`state backup` hardening) stand.

## Context

[ADR 0132](0132-settings-export-and-credentials-transfer.md) added a passphrase-encrypted **Credentials Transfer** beside the secret-free **Settings Export**. It moved every Connection (Modal Profiles, GitHub App credentials including the private key, Cloudflare tunnel token, configuration-store and Staging decryption keys, Resource Plane admin token, and Exa and Context7 keys) and the host-held Antigravity and OpenCode Sign-ins, and required re-entering the dashboard login through a `LoginGate` before export or import.

The operator decided on 2026-12-27 (#1030) that moving to another Factory can reconnect Connections and sign in to Providers again instead of exporting and importing stored credentials, so the feature is no longer wanted.

## Decision

1. **Remove Credentials Transfer end to end.** Delete the Factory Settings Credentials Transfer card, its search entry and hash mapping, the dashboard client and types, `POST /api/credentials-transfer/export` and `/import`, the `sandboxes/sandbox/credentials_transfer/` service and routes, and its transfer-only helpers: Antigravity's `_transfer.py`, OpenCode's `save_key` and `stored_key`, and the `LoginGate` password re-entry checks. No database or schema migration and no credential cleanup is needed.
2. **Previously exported files get no import path.** A `.age` file exported by Credentials Transfer is not importable through the Factory Dashboard, and there is no compatibility or import-only route. It stays decryptable with the standard `age` command if its passphrase was kept.
3. **Keep Settings Export and backup features.** Settings Export and import, Google Drive T3 usage backup and restore, encrypted `modal-sandbox state backup`/`restore`, and the shared `age_passphrase` module remain unchanged.
4. **Moving to another Factory is manual reconnect after Settings Export.** Import the Settings Export, refresh the Repository Catalog, then reconnect each Connection and Sign-in manually under **Settings → Connections** and **Providers**. The operator retrieves or recreates values such as the GitHub App private key (a new GitHub App may be needed if it was not retained), Cloudflare tunnel token, decryption keys, Resource Plane admin token, and Exa and Context7 keys, and signs in to Providers again.
5. **`LoginGate` goes; operator confirmations stay.** Removing the Credentials Transfer routes removes the only user of the dashboard password re-entry route. Agent Sessions keep normal dashboard permissions, and exact-text operator confirmations remain in force.

## Considered options

- **Keep an import-only compatibility route.** Rejected: it would retain the transfer format and most of the retired backend surface for files the operator can still open with `age`.
- **Migrate existing exported files automatically.** Rejected: there is no safe automatic destination for previously exported credentials, and the operator decision chose manual reconnection.

## Consequences

- Older Credentials Transfer files remain outside the Dashboard's import surface; retaining them as an offline `age` archive is the operator's choice.
- A move now costs manual reconnection and depends on the operator keeping or recreating values that were not in the secret-free Settings Export.
- The Dashboard no longer has a credential-moving export/import surface or a password re-entry gate, and the host has fewer transfer-only helpers to maintain.
- ADR 0132 decisions 4–6 are retired; decisions 1–3 and 7 remain in force, and the earlier amendments to ADR 0132 are unchanged.

## Amendment (2027-01-02): Google Drive backup removed (#1140 Q2)

The operator answered [#1140](https://github.com/sFactory0/software-factory/issues/1140) Q2 on 2026-12-30: remove Google Drive backup code only, with no Google Drive folder deletion or OAuth revocation follow-up. Decision 3's retention of "Google Drive T3 usage backup and restore" is superseded: the Drive backup package, routes, worker, Dashboard cards, direct-transfer grants, and host state are removed, and startup retirement deletes the `drive_backup` singleton and Drive key and restore files. Settings Export and import, encrypted `modal-sandbox state backup`/`restore`, and the shared `age_passphrase` module remain unchanged, as do the rest of this record's decisions.
