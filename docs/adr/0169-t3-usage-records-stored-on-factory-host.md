# T3 Code Usage Records Are Stored on the Factory Host

**Status**: Accepted; implemented on 2026-12-07. Amends Decision 1 of [ADR 0111](0111-factory-host-backend-and-sqlite-state.md); builds on [ADR 0156](0156-the-t3-code-persistent-storage-volume-keeps-usage-records-not-conversations.md); **extended by** [ADR 0172](0172-off-host-t3-usage-backups-in-google-drive.md) with off-host Google Drive backups and reviewed restores. **Dated note (2027-01-02, #1140 Q2):** that Google Drive backup extension is retired; see the [amendment](#amendment-2027-01-02-google-drive-backup-extension-retired-1140-q2) below.

We move the authoritative store for T3 Code usage records (`records-1`) from the Modal-scoped `t3code-usage-v2` Volume onto the **Factory Host** under the host state directory (`/opt/sandbox-dashboard/.data/t3-usage` on VPS, `~/.software-factory/t3-usage` on Local Factory), served to sandboxes over writer-scoped HTTPS APIs so sandboxes launched across multiple Modal Profiles share combined usage history.

## Context

Under [ADR 0111](0111-factory-host-backend-and-sqlite-state.md) Decision 1, the factory moved `factory.db` onto the Factory Host while keeping the **T3 Code Persistent Storage Volume** (`t3code-usage-v2`, [ADR 0156](0156-the-t3-code-persistent-storage-volume-keeps-usage-records-not-conversations.md)) on Modal.

Modal Volumes are scoped to a single Modal Workspace (`profile`). When an operator launches sandboxes across multiple Modal profiles (e.g., to spread quota or separate workspaces), each workspace sees its own isolated `t3code-usage-v2` volume and misses usage recorded under other profiles. Meanwhile, all Development Sandboxes already communicate with the Factory Host over HTTPS, and all durable Factory state lives under `/opt/sandbox-dashboard/.data`.

## Decisions

1. **Authoritative usage store on the Factory Host.**
   - Store the `records-1` usage directory (`T3UsageStore`) on the Factory Host beside `factory.db` (`<state_root>/t3-usage/`, i.e. `/opt/sandbox-dashboard/.data/t3-usage` on VPS, `~/.software-factory/t3-usage` on Local Factory).
   - Preserve the exact `records-1` directory layout and data rules from [ADR 0156](0156-the-t3-code-persistent-storage-volume-keeps-usage-records-not-conversations.md): `.usage-layout`, base scan cache `cache/usage-scan-cache-v*.json` with canonical provider roots, `cache/usage-model-rates.json`, per-writer `cache/deltas/<writer_id>.json`, slim Antigravity databases `conversations/*.db`, and per-writer `opencode/opencode-<writer_id>.db`. No conversation transcripts or message blobs are stored.

2. **Local scratch cache inside each sandbox (no Modal Volume mount).**
   - Non-`--testing` sandboxes keep `/root/.t3-storage` as a regular local directory rather than mounting a Modal Volume (`--testing` launches keep `ENABLE_T3_PERSISTENCE=0` and receive no usage credentials).
   - On startup (`20-t3-server.sh`), `t3-usage-sync hydrate` creates `/root/.t3-storage`, pulls missing/changed records from the Factory Host before checking `.usage-layout` and exporting `OPENCODE_DATA_DIR`, merges caches into `/root/.t3/userdata`, and starts `t3 serve` followed by the 30-second background daemon (plus shutdown flush in `cleanup_t3`).

3. **Usage-scoped Bearer credential and writer isolation.**
   - Generate and persist `t3_usage_secret` in Host Configuration (`HostConfig`), excluded from Settings/Credentials Transfer and excluded from sandbox process secrets (`_HOST_ONLY_EXCLUDED_KEYS`).
   - On every non-`--testing` sandbox launch (fresh or snapshot), inject `T3_USAGE_URL`, `T3_USAGE_TOKEN` (HMAC-SHA256 `[writer_id, exp]`), and a globally unique `T3_USAGE_WRITER_ID`. Snapshot restores always receive a fresh writer ID and token, while `INSTALL_DEFAULTS` continues refreshing `t3_usage_*.py`.
   - Expose read endpoints (`GET /api/t3-usage/manifest`, `GET /api/t3-usage/bundle`, `GET /api/t3-usage/files/{path}`) and write endpoint (`PUT /api/t3-usage/files/{path}`) strictly gated on valid Bearer usage tokens; route `/api/t3-usage/*` directly through Caddy's `@sandbox_dashboard_cli` to `factory-backend`.
   - Enforce per-writer isolation on `PUT`: a writer may only write `cache/deltas/<writer_id>.json`, `opencode/opencode-<writer_id>.db`, `cache/usage-model-rates.json` (monotonic mtime), and validated slim-only `conversations/*.db` (`USED_TABLES` subset, monotonic mtime). Base scan caches, `.usage-layout`, other writers' files, and un-slimmed DBs are rejected (`403`).
   - Keep `GET` usage endpoints available during maintenance admission (`is_read_only_http_request`) while `PUT` yields `503 Retry-After`; `t3-usage-sync` tracks acknowledged SHA-256 hashes in `/root/.t3/userdata/.t3-usage-sync-ack.json` so offline or `503` writes stay local and retry idempotently without duplicating records.
   - Management endpoints (`POST /api/t3-usage/tokens`, `GET /api/t3-usage/status`, `POST /api/t3-usage/compact`, `POST /api/t3-usage/prune`) require dashboard Basic Auth.

4. **Multi-profile import, verification, and host backups.**
   - Provide `modal-sandbox t3-usage <import|verify|status|compact|prune|backup|restore>` to merge read-only exports from one or multiple Modal Profiles/Volumes (`t3code-usage-v2`, `t3code-usage-v1`, or local directories) without modifying source Modal Volumes, resolving cache delta and OpenCode filename collisions safely and verifying `(provider, model, day)` totals via `t3_usage_harness`.
   - Include `t3-usage/` automatically in `modal-sandbox state backup` / `restore` as a mode-0600 companion archive (`<output>.t3-usage.tar.gz` or encrypted `.t3-usage.tar.gz.age`) whenever `t3-usage/` exists beside `factory.db`.

## Consequences

- Sandboxes launched under different Modal Profiles see the combined usage history at launch (or relaunch) and publish incremental usage to one host store.
- Running sandboxes continue to reflect usage fetched at launch plus their own local session growth; live cross-sandbox mid-run tailing is not performed.
- Operators import existing profile volumes with `modal-sandbox t3-usage import` and retain source Modal Volumes untouched until verification passes.

## Amendment: testing launches count usage (2026-12-11)

Decision 1's statement that `--testing` launches keep `ENABLE_T3_PERSISTENCE=0` and receive no usage credentials is superseded. A testing launch now syncs usage like any other launch, so the quota it consumes is counted in the store. The `t3_persistence` hook (`sandboxes/sandbox/launch_options/_hooks.py`) no longer exempts testing, and usage credentials are minted for every launch that has T3. A launch from a snapshot without T3 still syncs nothing, because it has no T3 usage to record; the launcher sets `ENABLE_T3_PERSISTENCE=0` for it. Testing sandboxes therefore write into the production store.

**Known gap, not fixed here.** T3 Code 0.1.15 writes its scan cache as version 18, while the Factory Host store base is version 17. A delta is merged only when its version equals the base's (`_merged_storage` in `sandboxes/shared/t3_usage_layout.py`), so a 0.1.15 sandbox's delta is uploaded and counted in the store's status but is left out of the usage report. The base has to move to version 18 first (the pin-change runbook in [ADR 0156](0156-the-t3-code-persistent-storage-volume-keeps-usage-records-not-conversations.md) Consequences). Doing that is an operator decision.

## Amendment (2026-12-23): usage-only data, enforced on write and restore

Decision 1's "no conversation transcripts or message blobs are stored" is now enforced in code. Sandboxes send **Usage Copies** of OpenCode and Antigravity databases (see the ADR 0156 amendment of the same date). The Factory Host accepts only Usage Copies under `opencode/` and `conversations/`, and archive restores and imports redact to Usage Copies. Conversations stay in their Development Sandboxes and in Filesystem Snapshots of them.

Not yet done, by design: the live store and the pre-v18 backup folder on the Factory Host still hold conversation text written before this change, and the daily T3 Usage Backups in Google Drive keep it until the newest 30 successful backups age out (ADR 0172). Removing that is an explicit, confirmed operator action. The host write guard applies once the Factory Backend is deployed; sandboxes running the previous image push full copies, which the host refuses until they are relaunched.

## Amendment (2026-12-23, #765): usage records per stack

The authoritative `t3-usage/` store moves with each stack's data directory, so Preview usage is kept apart from Production usage (acceptance criterion 10 of #765). The `records-1` format and the `/api/t3-usage/*` endpoints are unchanged.

- **Data paths:** the Production Factory uses `/opt/factory-production/.data` and the Preview Factory uses `/opt/factory-preview/.data`. Each holds its own `factory.db` and `t3-usage/`, and each stack sets `FACTORY_DATA_DIR` explicitly with no existence-based default.
- **Vercel:** one project, `factory-dashboard`, has a Production environment at the apex and a Preview environment aliased to `preview.<APPS_BASE_DOMAIN>` (`vercel deploy --environment=preview`, then `vercel alias set`). Custom environments are not used on the Hobby plan.
- **Deploy Preview Factory and retirements:** the staging job becomes Deploy Preview Factory (backend deploy, then the Vercel Preview release and alias, with a saved checkpoint and explicit Refresh). Per-PR Preview Factories are retired, and `factory-staging-web` retires after the Preview move.
- **Wire values kept:** `FACTORY_INSTANCE_ROLE=live` and `staging`, the `instance_role` field, the reservation scopes, `STAGING_WEB_UI_*`, `staging-worker`, the `stg-` job prefix, and the install directories `/opt/sandbox-dashboard` and `/opt/factory-staging`.

## Amendment (2026-12-23, #765): Preview alias

The Preview Factory's Vercel alias is `sf-factory-preview.vercel.app`, not `preview.<APPS_BASE_DOMAIN>`. Vercel rejected a custom subdomain under the App Base Domain for this team, and the operator accepted a Vercel-provided domain on Hobby. Where this ADR names `preview.<APPS_BASE_DOMAIN>` as the Preview alias, read the Vercel alias instead. The Preview backend is verified at `preview-api.<APPS_BASE_DOMAIN>` (#773). The job is described in [ADR 0212](0212-staging-factory-deploys-from-the-deployment-dashboard.md).

## Amendment (2027-01-02): Google Drive backup extension retired (#1140 Q2)

The Google Drive backup and restore extension ([ADR 0172](0172-off-host-t3-usage-backups-in-google-drive.md)) is retired under [#1140](https://github.com/sFactory0/software-factory/issues/1140) Q2 (operator decision, 2026-12-30). No Drive backup code, worker, routes, Dashboard cards, or host state remain; startup retirement deletes the `drive_backup` singleton and Drive key and restore files. The Factory Host `t3-usage/` store and the rest of this record stand unchanged, while the remaining custom T3 usage stack is tracked by #1140 and gated by [#1143](https://github.com/sFactory0/software-factory/issues/1143).
