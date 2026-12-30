# Filesystem Snapshots and Persistence

The factory captures sandbox root filesystem state as a Modal Image and can launch another sandbox from that image. This preserves files and installed packages, while startup restarts services; it does not resume running processes. See the [Modal snapshot guide](https://modal.com/docs/guide/sandbox-snapshots) for platform behavior.

A Filesystem Snapshot covers the entire sandbox root filesystem, including all Factory Apps hosted there. Factory App tracking records live separately in the Factory Backend SQLite database (`factory.db` on the Factory Host), and mounted persistent volumes have their own lifecycles. Starting a new sandbox from a snapshot restores the captured files, not the source sandbox's Factory App identities or mounted volume data.

## Capture

```bash
modal-sandbox --snapshot <sandbox-id> --snapshot-ttl 30 --snapshot-timeout 180

# Terminate the source only after capture succeeds.
modal-sandbox --snapshot <sandbox-id> --terminate
```

The factory default retention is 30 days, and capture timeout is 180 seconds. Both values must be positive. `--snapshot-ttl`, `--snapshot-timeout`, and `--terminate` are capture-only options; do not combine capture with launch flags such as `--repo`, `--name`, or `--vm`.

The snapshot module records metadata in the named Modal Dict `sandbox-snapshots`, with a local fallback at `~/.modal/sandbox-snapshots.json`. The hosted dashboard can list records, resume images, and delete registry records. Deleting a registry record does not delete the underlying image or its retained data.

New captures require a complete recorded [Sandbox Launch Configuration](../reference/glossary.md) on the source sandbox (validated before touching Modal), copy it into the snapshot metadata, and record the Source Sandbox's instance name separately from the editable snapshot label when the name can be resolved. Sandboxes whose launch configuration was not recorded cannot be snapshotted (HTTP `409` / CLI error).

Capture uses the Modal Profile whose own credentials serve it: the configured active Modal Profile when none is supplied, or the explicit Dashboard `profile`. An unusable configured active profile refuses capture with `ProfileConfigError`; the environment client is used only when no Modal Profile is configured. When `terminate` is requested and the environment client cannot see the sandbox, the CLI and both HTTP snapshot routes (`POST /api/sandboxes/{sandbox_id}/snapshot` and `POST /snapshot`) refuse before any capture or termination and name the serving profile (CLI error / HTTP `409`). Capture without `terminate` still runs through that profile. This is the profile-scope refusal in [ADR 0238](../adr/0238-agents-never-terminate-sandboxes-they-did-not-create.md); [ADR 0118](../adr/0118-translate-launch-and-snapshot-failures-in-one-module.md) translates it to `409` at the shared HTTP seam. The unnamed-target rule is recorded in [ADR 0045](../adr/0045-sandbox-runner-web-ui-and-snapshot-registry.md) (2026-12-28 amendments).

## Resume

```bash
modal-sandbox --from-snapshot <image-id> --name resumed-box
```

Restoring a snapshot preserves the snapshot's retained runtime and tooling settings (`vm`, `memory`, `admin`, `modal`, `sops`, `react_native`, `metro_port`, `no_cloudflare`, `xfce`, `xfce_port`, `xfce_password`, and `testing`), regardless of later default changes. The retained `admin` setting is shown read-only on restore, and an older snapshot whose saved configuration lacks the field restores non-admin rather than becoming frozen. Only the sandbox `name` and destination Modal `profile` remain editable on restore; omitted runtime/tooling fields or matching explicit values are accepted, while conflicting overrides are rejected across the API, dashboard, and CLI. Legacy snapshots captured without a complete launch configuration are marked **Frozen** in the dashboard (Launch Sandbox disabled; Delete remains available) and refused by the backend. See [ADR 0166](../adr/0166-dashboard-launch-dialogs-share-launch-options.md) and [ADR 0152](../adr/0152-t3-code-is-part-of-every-development-sandbox.md).

Browser tooling is always available. T3 Code starts on port `3775` when it exists in the saved image; an older image without T3 restores without T3 services, and the launch log says T3 is absent. The snapshot is not migrated, and restoring does not rebuild an image with new tooling layers.

Startup resolves the saved workspace markers and preserves the existing virtualenv. It skips repository cloning and package installation. Updating `requirements.txt` in the factory therefore affects fresh launches, while a resumed sandbox needs a manual install to acquire new dependencies:

```bash
# Run inside the restored Software Factory checkout and its virtualenv.
python -m pip install -r requirements.txt
```

Review the resulting connection details. Each new sandbox has a new generated instance name and connection alias.

In the Factory Dashboard's snapshot launch form, the editable name defaults to the recorded Source Sandbox name. Older snapshots without that metadata use the snapshot label with a trailing `snapshot` suffix removed, or part of the image ID when no useful label exists. The form adds no `resumed-` prefix and preserves that text when it is part of the saved name. The launcher still adds its normal unique instance suffix to the submitted name.

Fresh and snapshot launches lease Codex and Claude Sign-ins from the Factory Host store, by the automatic choice, a named Sign-in, or Selected Accounts. Each launch takes its own leases and stages its own credential files directly inside the sandbox at the primary and numbered account homes; leases are not inherited from the Source Sandbox, and no Modal working Volume is mounted. A Provider with no eligible Sign-in is disabled in T3 Code (`enabled: false`) and the Provider Plan and restored settings overwrite stale `enabled: true` values. A failed lease or staging failure rolls back the leases it took and removes the sandbox. Controlled termination reads the credential files back before stopping, then releases leases only after Modal confirms the stop; a timeout, crash or external stop leaves the lease as a held Unknown Sign-in. Sign-in attachment does not install provider tools missing from an older image.

Restoring a snapshot removes copied Codex and Claude credential files from primary and numbered account homes before Provider and T3 startup: `auth.json` under the Codex homes and `.credentials.json` and `.claude.json` under the Claude homes. Other files in those homes and elsewhere are preserved. The retained snapshot image itself still contains the raw credential bytes until the image is deleted, so treat snapshot access as sensitive.

## Persistent volumes

| Data | Storage |
| :--- | :--- |
| T3 usage records | Synced from the Factory Host (`t3-usage/`) over HTTPS into local `/root/.t3-storage`; startup merges per-writer usage-cache deltas and keeps slim Antigravity usage data and per-writer OpenCode databases |
| Codex saved authentication | Staged inside the sandbox at `/root/.codex-profile` and numbered account homes while leased; saved back to the Factory Host on controlled termination and stripped on snapshot restore. It is not a persistent volume; a snapshot captures its raw bytes until the image is deleted |
| Claude saved authentication | Staged inside the sandbox at `/root/.claude-profile` (`CLAUDE_CONFIG_DIR`) and numbered account homes; handled as the Codex Sign-in is |
| Gradle cache and wrapper | `gradle-caches` at `/root/.gradle/caches` and `gradle-wrapper` at `/root/.gradle/wrapper` with `--react-native` |

T3 usage-record synchronization is enabled by default and stores authoritative `records-1` history on the Factory Host (`<state_root>/t3-usage/`), synced over HTTPS with writer-scoped Bearer tokens. The store keeps usage records only; conversation history stays with the sandbox and its Sign-in profile while it runs. `--testing` launches sync usage like any other launch, so the quota they consume is counted; a snapshot without T3 syncs nothing ([ADR 0169](../adr/0169-t3-usage-records-stored-on-factory-host.md), amendment of 2026-12-11). `/root/.t3-storage` is not a backup of arbitrary repository files or worktrees. Preserve source changes in Git or a filesystem snapshot. Codex Sign-in assignment has its own configuration; see [AI tooling](../guides/ai-tooling.md), [ADR 0156](../adr/0156-the-t3-code-persistent-storage-volume-keeps-usage-records-not-conversations.md), and [ADR 0169](../adr/0169-t3-usage-records-stored-on-factory-host.md).

## Credential handling

Snapshots can retain `.env`, `.git/env-vault/`, shell exports, provider authentication files, and other credentials written to the root filesystem. Capture performs no credential sanitization: a snapshot of a sandbox with leased Codex or Claude Sign-ins retains their raw credential bytes in the image until it is deleted. Restoring the snapshot strips those credential files before Provider and T3 startup, but it cannot remove bytes already captured in the image. Treat snapshot access as sensitive and review [the credential lifecycle](secrets.md) before sharing images. Persistent volumes also retain their data after a sandbox terminates.

Related decisions: [ADR 0024](../adr/0024-filesystem-snapshots-in-unified-sandbox-runner.md), [ADR 0048](../adr/0048-antigravity-acp-credential-preservation-in-filesystem-snapshots.md), [ADR 0165](../adr/0165-snapshot-workspace-target-persistence-and-venv-preservation.md), and [ADR 0071](../adr/0071-consolidate-filesystem-snapshot-lifecycle.md).
