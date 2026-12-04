# Filesystem Snapshots and Persistence

The factory captures sandbox root filesystem state as a Modal Image and can launch another sandbox from that image. This preserves files and installed packages, while startup restarts services; it does not resume running processes. See the [Modal snapshot guide](https://modal.com/docs/guide/sandbox-snapshots) for platform behavior.

A Filesystem Snapshot covers the entire sandbox root filesystem, including all Builder Workspaces hosted there. Builder Workspace tracking records live separately in the Factory Backend SQLite database (`factory.db` on the Factory Host), and mounted persistent volumes have their own lifecycles. Starting a new sandbox from a snapshot restores the captured files, not the source sandbox's Builder Workspace identities or mounted volume data.

## Capture

```bash
modal-sandbox --snapshot <sandbox-id> --snapshot-ttl 30 --snapshot-timeout 180

# Terminate the source only after capture succeeds.
modal-sandbox --snapshot <sandbox-id> --terminate
```

The factory default retention is 30 days, and capture timeout is 180 seconds. Both values must be positive. `--snapshot-ttl`, `--snapshot-timeout`, and `--terminate` are capture-only options; do not combine capture with launch flags such as `--repo`, `--name`, or `--vm`.

The snapshot module records metadata in the named Modal Dict `sandbox-snapshots`, with a local fallback at `~/.modal/sandbox-snapshots.json`. The hosted dashboard can list records, resume images, and delete registry records. Deleting a registry record does not delete the underlying image or its retained data.

New captures record the Source Sandbox's instance name separately from the editable snapshot label when the name can be resolved. This preserves the source name even if the operator gives the snapshot a different label.

## Resume

```bash
modal-sandbox --from-snapshot <image-id> --name resumed-box

# Reuse VM capabilities when appropriate for the saved image.
modal-sandbox --from-snapshot <image-id> --name resumed-box --vm
```

Use `--name` for a standalone restore or `--repo` for a repository launch, never both. Browser tooling is always available. T3 Code starts on port `3775` when it exists in the saved image; an older image without T3 restores without T3 services, and the launch log says T3 is absent. The snapshot is not migrated, and restoring does not rebuild an image with new tooling layers. See [ADR 0152](../adr/0152-t3-code-is-part-of-every-development-sandbox.md).

Startup resolves the saved workspace markers and preserves the existing virtualenv. It skips repository cloning and package installation. Updating `requirements.txt` in the factory therefore affects fresh launches, while a resumed sandbox needs a manual install to acquire new dependencies:

```bash
# Run inside the restored Software Factory checkout and its virtualenv.
python -m pip install -r requirements.txt
```

Review the resulting connection details. Each new sandbox has a new generated instance name and connection alias.

In the Factory Dashboard's snapshot launch form, the editable name defaults to the recorded Source Sandbox name. Older snapshots without that metadata use the snapshot label with a trailing `snapshot` suffix removed, or part of the image ID when no useful label exists. The form adds no `resumed-` prefix and preserves that text when it is part of the saved name. The launcher still adds its normal unique instance suffix to the submitted name.

Fresh and snapshot launches allocate available Codex and Claude Sign-ins from their configured Sign-in Pools. Each launch gets its own Sandbox Claims and mounted Sign-in volumes; claims are not inherited from the Source Sandbox. An unavailable or unconfigured pool leaves that provider available for manual sign-in. Reservation or volume validation failures fail the launch with the usual claim cleanup. Sign-in attachment does not install provider tools missing from an older image.

## Persistent volumes

| Data | Storage |
| :--- | :--- |
| T3 usage records | `t3code-usage-v2` mounted at `/root/.t3-storage`; startup merges per-sandbox usage-cache deltas and keeps slim Antigravity usage data and per-sandbox OpenCode databases |
| Codex saved authentication | Assigned Codex Sign-in volume mounted at `/root/.codex-profile`, configured independently from T3 history |
| Claude saved authentication | Assigned Claude Sign-in volume mounted at `/root/.claude-profile` (`CLAUDE_CONFIG_DIR`), configured independently from T3 history |
| Gradle cache and wrapper | `gradle-caches` at `/root/.gradle/caches` and `gradle-wrapper` at `/root/.gradle/wrapper` with `--react-native` |

T3 usage-record synchronization is enabled by default and uses `t3code-usage-v2`. The volume keeps usage records only; conversation history stays with the sandbox and its Sign-in profile while it runs. `--testing` launches do not mount the volume. The volume is not a backup of arbitrary repository files or worktrees. Preserve source changes in Git or a filesystem snapshot. Codex Sign-in assignment has its own configuration; see [AI tooling](../guides/ai-tooling.md) and [ADR 0156](../adr/0156-the-t3-code-persistent-storage-volume-keeps-usage-records-not-conversations.md).

## Credential handling

Snapshots can retain `.env`, `.git/env-vault/`, shell exports, provider authentication files, and other credentials written to the root filesystem. Capture performs no credential sanitization. Treat snapshot access as sensitive and review [the credential lifecycle](secrets.md) before sharing images. Persistent volumes also retain their data after a sandbox terminates.

Related decisions: [ADR 0024](../adr/0024-filesystem-snapshots-in-unified-sandbox-runner.md), [ADR 0048](../adr/0048-antigravity-acp-credential-preservation-in-filesystem-snapshots.md), [ADR 0069](../adr/0069-snapshot-workspace-target-persistence-and-venv-preservation.md), and [ADR 0071](../adr/0071-consolidate-filesystem-snapshot-lifecycle.md).
