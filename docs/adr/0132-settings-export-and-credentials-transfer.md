# Settings Export and Credentials Transfer

**Status**: Accepted; implemented by the Host Configuration migration (S0–S7). Extends [ADR 0111](0111-factory-host-backend-and-sqlite-state.md) (the `state backup` command) and relates to the age-encrypted Deployment Backend backup of [ADR 0112](0112-factory-host-deployment-backend.md). **Amended by** [ADR 0185](0185-factory-host-connection-in-the-factory-dashboard.md): the host-specific Factory Host connection is excluded from a Credentials Transfer. **Amended by** [ADR 0235](0235-per-entry-model-catalog-merge.md) for `models.writing`: decision 3 yields to per-entry merge, and the Settings Export schema version moves from 3 to 4 with a v3 migration once that slice lands. The bodies of those ADRs are unchanged. **Amended by**: [ADR 0239](0239-retire-builder-and-model-fallback-from-the-core-factory-stack.md) — Settings Export no longer names `work_on_issues_template` or the Model Fallback defaults, and imports ignore them. **Amended by** [ADR 0235](0235-per-entry-model-catalog-merge.md) (Builder catalog retirement, 2026-12-27): the Settings Export schema version moves from 4 to 5, carrying only the Writing Model delta and dropping the retired Builder catalog and `models` bookkeeping (see [Settings Export schema v5](#amendment-settings-export-schema-v5-2026-12-27)). **Amended by** [ADR 0245](0245-retire-credentials-transfer.md): decisions 4–6 are retired; decisions 1–3 and 7 stand. **Amended by** [ADR 0251](0251-retire-scratchpad-from-the-core-factory-stack.md): the Settings Export schema version moves from 5 to 6 and drops the retired Prompts section and prompt keys (see [Settings Export schema v6](#amendment-settings-export-schema-v6-2026-12-29)). **Amended 2026-12-30** under issue #1142: the Settings Export schema version moves from 6 to 7 and drops retired `t3.driver_order` and `t3.models` from `customized.t3` (see [Settings Export schema v7](#amendment-settings-export-schema-v7-2026-12-30)).

Because the Factory Dashboard now holds the factory's configuration ([ADR 0130](0130-host-configuration-in-the-factory-dashboard.md)), operators need to move it: from a Local Factory ([ADR 0131](0131-local-factory.md)) to a Factory Host, to a new host, or to a teammate. Two features cover this, as two sections under **Backup and Transfer** in Factory Settings, with two separate files. A **Settings Export** is a plain, shareable, secret-free JSON file. A **Credentials Transfer** is a passphrase-encrypted file for Connections and the host-held Sign-ins.

## Decisions

1. **Credentials never ride in the settings file.** Settings and credentials are different features with different files. An "include secrets" checkbox would put the dangerous file one click from the safe one.
2. **Settings Export content.** An allowlist, not "everything minus secrets": every exportable key of the `host_settings` record, the `factory_settings` record (Writing Model, Default Repository, Work on Issues Template, Issue Improvement Prompt), and the Quota Refresher policy (Ping Settings, Ping Interval, No-ping Period). It is JSON with a `schema_version`, and it contains no credential by construction because credentials live in a different record. It excludes Issue Drafts (user content), the Repository Catalog and Scratchpad Catalog (rebuildable caches), quota runs and the change log, Launch Requests, Builder Workspaces, the Snapshot Registry, and browser preferences. No existing record has a schema version, so the file carries its own.
3. **Import rules.**
   - Import shows a preview marking each section new, changed, or unchanged, and the operator selects sections.
   - Each section is applied atomically and replaces that section; it is never merged.
   - A field that cannot validate on the target host is skipped and listed with its reason, and does not fail the import. For example, a Default Repository outside the host's Repository Catalog is skipped with "connect GitHub and refresh the Repository Catalog, then import again". A Writing Model whose provider has no Sign-in on the host is applied with a warning.
   - Importing the Quota Refresher policy adds one "Imported settings" entry to its change log.
   - A file with a newer `schema_version` than the backend knows is refused with a clear message, and an older one is migrated.
   - Import never reads or writes a credential.
4. **Credentials Transfer content.** It covers every Connection (Modal Profiles, GitHub access, the Cloudflare tunnel token, the configuration-store decryption key, the Resource Plane admin token), the Antigravity Sign-ins, and the OpenCode Sign-in. The Factory Host connection is host-specific: it is never transferred, and the target Factory must verify its own under Settings → Connections (ADR 0185). It does not cover Codex or Claude Sign-ins: their credentials live in Modal Volumes under the Modal Profile, so a host with the same Modal Profile already sees them. It does not cover the T3 Connect Account, whose device sign-in is quick to repeat, or T3 Connect links, which are specific to a host and its sandboxes.
5. **Credentials Transfer protection.**
   - The file is always encrypted with a passphrase chosen at export, in the age format via `pyrage`. There is no unencrypted option, and the file can be decrypted with the standard `age` command without the Factory.
   - Export and import both require the dashboard login to be re-entered.
   - Import verifies each item with its own check without spending allowance: a Modal Profile against Modal and the OpenCode key against its usage endpoint. Results are reported per item, and a failure stores nothing for that item.
   - Antigravity credentials are *moved, not copied*. Two hosts sharing one refresh token may conflict (ADR 0204 records that rotation across concurrent processes was never exercised), so import warns the operator to remove them from the source host.
6. **UI and API only.** Export and import are dashboard sections backed by HTTP routes. There is no new `modal-sandbox` subcommand for now.
7. **`state backup` hardening.** `modal-sandbox state backup` copies every table, including secrets and the Builder Workspace `xfce_password`, without encryption. It would write its file with 0600 permissions, offer a passphrase option using the same encryption module, accept encrypted input on `state restore`, and warn that an unencrypted backup now contains credentials.

## Considered Options

- **One file with an "include credentials" option.** Rejected for the blast-radius reason in decision 1.
- **Export Codex and Claude Sign-ins.** Rejected. They are not on the host, and the Modal Profile already carries them.
- **`cryptography` with a custom envelope, or bundling the `age` binary.** Rejected in favor of `pyrage`. A custom format is something to maintain and cannot be opened without the Factory. The `age` binary exists only in the Deployment Backend image and would add binary provisioning to the Local Factory.
- **A `modal-sandbox settings export|import` command.** Deferred. The API can back one later if scripting is needed.

## Consequences

- The backend gains a Python dependency (`pyrage`), and `state backup` and `state restore` change behavior for the new options.
- The order for a move to a fresh host is: bootstrap the host, import the Credentials Transfer (GitHub and Modal first), refresh the Repository Catalog, then import the Settings Export. The Default Repository precondition makes that order matter.
- The Deployment Backend's own encrypted backup keeps using the `age` binary and is unchanged.
- A Settings Export is safe to attach to an issue or commit; a Credentials Transfer file is not, and its passphrase must not travel with it.

## Unverified

- That `pyrage` publishes wheels for macOS arm64 and for Python 3.11 to 3.13. The first slice must confirm this before the dependency is committed.
- The file mode that `state backup` produces today.

## Amendment: Settings Export schema v5 (2026-12-27)

**Status**: Accepted and implemented under #1038 Slice B. Applies decision 3's migration rule to the current schema; decisions 1, 2, and 7 stand; decisions 4–6 are retired by [ADR 0245](0245-retire-credentials-transfer.md). Supersedes the earlier schema-version wording in this record and in [ADR 0235](0235-per-entry-model-catalog-merge.md) decision 7.

The Settings Export bumps its `schema_version` from 4 to 5 as `models.builder` leaves the Orchestration Spec (ADR 0239 decision 4 amendment; ADR 0235 decisions 1, 4, and 7 amendment). The `orchestration_spec` section carries only the Writing Model `writing_delta`; `models` is no longer listed in `customized` or `following`, and no Builder catalog content is exported. A version 4 file migrates to version 5 by dropping its Builder catalog and `models` bookkeeping, so importing an old file cannot reintroduce builder data. The version 1–3 migrations continue to reach the same delta shape, and a file newer than version 5 is refused with the clear message decision 3 requires. Settings Export still carries no credential by construction.

## Amendment: Settings Export schema v6 (2026-12-29)

**Status**: Accepted and implemented by PR #1114 under [ADR 0251](0251-retire-scratchpad-from-the-core-factory-stack.md). Applies decision 3's migration rule to the current schema; decisions 1, 2, and 7 stand; decisions 4–6 are retired by [ADR 0245](0245-retire-credentials-transfer.md).

The Settings Export bumps its `schema_version` from 5 to 6 as the Issue Improvement Prompt and the `prompts` section leave the Orchestration Spec and Factory Settings ([ADR 0251](0251-retire-scratchpad-from-the-core-factory-stack.md)). The export carries the non-secret Host Configuration values, the Orchestration Spec (`customized`, `following`, and `writing_delta` over `t3`, `models.writing`/Writing Model, `writing_model`, and `opencode`), the Factory Settings record with only Default Repository, and the Quota Refresher policy; `prompts` and the Issue Improvement Prompt are gone. The v1–v5 migrations drop retired `prompts` entries from `customized` and `following`, and the v1 migration ignores the retired prompt keys in `factory_settings` (`issue_improvement_prompt` and already-retired `work_on_issues_template`), so an older export imports without failing. A file newer than version 6 is refused with the clear message decision 3 requires. Settings Export still carries no credential by construction.

## Amendment: Settings Export schema v7 (2026-12-30)

**Status**: Accepted and implemented under issue #1142. Applies decision 3's migration rule to the current schema; decisions 1, 2, and 7 stand; decisions 4–6 are retired by [ADR 0245](0245-retire-credentials-transfer.md).

The Settings Export bumps its `schema_version` from 6 to 7 as the unconsumed `t3.driver_order` and `t3.models` leave the Orchestration Spec ([ADR 0155](0155-the-orchestration-spec-declares-how-agents-and-subagents-work.md) amendment). Exports carry the Orchestration Spec over `t3` (`default_thread_env_mode`, `auto_settle`, `favorites`), `models.writing`/Writing Model, `writing_model`, and `opencode`, with neither retired field in `customized.t3`. A version 1–6 file migrates to version 7 by dropping `driver_order` and `models` from `orchestration_spec.customized.t3` when it is an object, so an older export imports without failing. A file newer than version 7 is refused with the clear message decision 3 requires. Settings Export still carries no credential by construction.
