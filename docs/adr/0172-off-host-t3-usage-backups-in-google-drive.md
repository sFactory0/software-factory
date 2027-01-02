# Off-Host T3 Usage Backups in Google Drive

**Status**: **Superseded by the operator decision on issue [#1140](https://github.com/sFactory0/software-factory/issues/1140) Q2 (2026-12-30)**: Google Drive backup and restore code and its host state are removed; this record stands as history. Historical status: Accepted; implemented on 2026-12-08. Extends [ADR 0169](0169-t3-usage-records-stored-on-factory-host.md) and introduces an explicit encrypted-credential exception to decision 5 of [ADR 0130](0130-host-configuration-in-the-factory-dashboard.md). Builds on the `records-1` archive and restore contract of [ADR 0156](0156-the-t3-code-persistent-storage-volume-keeps-usage-records-not-conversations.md).

The Factory Host keeps authoritative T3 Code usage records ([ADR 0169](0169-t3-usage-records-stored-on-factory-host.md)). A host failure currently loses every record since the last full `factory.db` backup, and the existing `modal-sandbox state backup` workflow asks the operator to run it. This decision adds one shared Google Drive connection in the Factory Backend, daily age-encrypted usage snapshots in a dedicated Drive folder, and a reviewed restore path that does not depend on the original host.

## Decisions

1. **One shared connection, owned by the Factory Backend.**
   - **Factory Settings → Backup & Transfer** gains **Google Drive backup** and **Restore T3 usage** cards.
   - The backend stores one connection in `factory.db`; no sandbox and no project runtime receives the refresh token, OAuth client secret, or recovery passphrase.
   - The operator supplies a Google Cloud OAuth **Web application** client ID and secret in the card. The card shows the exact public redirect URI (`<Factory URL>/api/drive-backup/callback`).
   - Connect opens Google's consent screen. The callback validates a one-time OAuth state and PKCE verifier, exchanges the code, and stores an offline refresh token.

2. **Only `drive.file`, and a folder enforced by our code.**
   - The authorization request asks for `https://www.googleapis.com/auth/drive.file`, `access_type=offline`, and `prompt=consent`. A token response that does not grant that scope is rejected.
   - `drive.file` limits the app to files it created or the operator explicitly opened with it. It does **not** restrict the app to one folder, so the backend creates and remembers **Software Factory Backups** and passes only that folder ID as a parent.
   - Listing, upload, download, and delete are scoped to the stored folder. Before a download or delete, the file's own `parents` metadata is checked again, and only names matching `software-factory-usage-<UTC timestamp>.tar.gz.age` are accepted.

3. **Encrypted at rest, with the key outside SQLite.**
   - The refresh token, OAuth client secret, pending PKCE verifier, and backup passphrase are age-encrypted with a random key in `<state_root>/.drive-backup.key` (mode 0600, generated once).
   - This is the explicit exception to [ADR 0130](0130-host-configuration-in-the-factory-dashboard.md) decision 5: a copy of `factory.db` alone cannot reach Drive or open a backup. The key file is not part of the database backup; losing it requires reconnecting Drive, which is why the recovery passphrase is also kept outside the host.
   - Responses never return the refresh token, client secret, or passphrase. Status carries only a client ID, a "secret set" flag, the account email, and the folder link. The operator can explicitly reveal the recovery passphrase to save it in a password manager.
   - Logs record only the failure type, never a token, passphrase, or Google response body.

4. **A complete snapshot every day at 03:00 UTC.**
   - A scheduler in the Factory Backend wakes once a minute. A backup is due when the last success precedes the most recent 03:00 UTC run; after downtime it catches up as soon as the worker is running.
   - **Back up now** runs the same path manually.
   - Each run builds the complete `records-1` store through the existing archive code, age-encrypts it with the recovery passphrase, uploads it to **Software Factory Backups**, and verifies Google's MD5 when one is returned.
   - A temporary failure retries after 5, 15, 30, and 60 minutes (five attempts), then waits for the next daily run. A failed attempt never prunes and never replaces an older archive.
   - After a success, the newest **30** matching backups are kept. Deletion failures leave the extra archives in Drive and are reported as a warning on the successful run.

5. **Recovery is reviewed, and writes pause before replacement.**
   - The operator can choose a Drive archive or upload one downloaded earlier. This covers a replacement host whose Drive connection and tokens are gone.
   - A preview decrypts and validates the whole archive into an isolated staging directory and reports file count, bytes, pending deltas, OpenCode databases, conversation databases, and latest activity. The live store is not touched.
   - A successful preview opens a write hold: `PUT /api/t3-usage/files/*` answers `503` with `Retry-After` until the operator confirms or cancels. The usage sync client already retains unacknowledged writes and retries.
   - Confirmation atomically swaps the staged directory into `<state_root>/t3-usage/`. An expired, cancelled, or invalid preview leaves the current store untouched.
   - The recovery passphrase is required for both Drive and uploaded archives. After a host loss it comes from the operator's password manager, not from the failed host.

6. **Tests and verification use synthetic data.**
   - Service, route, archive, and dashboard tests use temporary state directories and scripted Google HTTP responses. No test reads or writes the operator's `t3-usage/` directory or calls Google.
   - If real usage data is needed for an investigation, the operator first makes and verifies a backup and works on a separate copy.
   - The acceptance check is an upload followed by an isolated restore whose usage data matches, without relying on the original host or its key file.

## Considered Options

- **Request the broad `drive` scope and let the operator choose any folder.** Rejected: it grants access to every Drive file and makes an application mistake capable of reaching unrelated data.
- **Use `drive.file` and describe it as a folder boundary.** Rejected as inaccurate. `drive.file` is a file-grant boundary; this decision enforces the folder in code and documents the distinction.
- **Store the refresh token and passphrase in plaintext like other Host Configuration connections.** Rejected: a Drive refresh token is long-lived off-host access, and the passphrase opens every backup. The key-file exception keeps a database copy insufficient.
- **Keep the passphrase only in the operator's password manager and prompt for it on every daily run.** Rejected: unattended backups would stop. The backend keeps an encrypted copy and the operator keeps an independent copy for host loss.
- **Restore by overwriting the live store during upload.** Rejected: an invalid or wrong archive would destroy current usage. The preview stages and validates before any replacement.
- **Let the preview run while writers continue.** Rejected: records accepted between preview and confirmation would be silently discarded by the swap. The hold makes the cost explicit and lets the usage sync retry.
- **Back up the full Factory Host.** Out of scope. This protects T3 usage records; `factory.db`, Automations workspaces, Docker images, and deployments keep their existing recovery paths.

## Consequences

- Factory Settings shows a Drive connection and its last success, failure, next attempt, and recovery-passphrase action. A disconnected or unconfigured connection leaves every other Settings section usable.
- The Factory Backend runs one more timer thread. A backup holds the usage store lock while the tar is built, so a large store can delay writer uploads briefly; writers already tolerate retries.
- `factory.db` now contains an encrypted Drive refresh token, client secret, and passphrase. The key file must be protected like a credential and is deliberately excluded from `factory.db` backups.
- A stale or revoked Google grant stops backups with a visible "Reconnect Google Drive" error. Existing archives remain readable with the recovery passphrase.
- The acceptance path is exercised with synthetic usage in tests; a live Google consent and a real Drive upload remain an operator verification step when OAuth credentials are available.

## Amendment (2027-01-02): Google Drive backup removed (#1140 Q2)

**Status**: Retired. On 2026-12-30 the operator answered Q2 on [#1140](https://github.com/sFactory0/software-factory/issues/1140): remove Google Drive backup code only, with no Google Drive folder deletion or OAuth revocation follow-up. The `sandboxes/sandbox/drive_backup/` package, `/api/drive-backup/*` routes, Drive backup worker, Drive direct-transfer grants, `X-Backup-*` CORS headers, Dashboard Drive backup and restore cards, and dashboard and types modules are deleted. On startup against an existing data directory, idempotent retirement deletes the `singletons.drive_backup` record and the `.drive-backup.key`, `.drive-backup-*`, `.drive-restore-*`, and `.drive-restore-upload-*` host files while preserving unrelated state. Factory Settings → Backup & Transfer keeps Settings Export and import. No Google Drive files are deleted by this change. Retirement of the remaining custom T3 usage stack stays gated by [#1143](https://github.com/sFactory0/software-factory/issues/1143).
