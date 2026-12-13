# Sandbox Startup Scripts Live in a Hidden Directory

**Status**: Accepted and implemented. Amends [ADR 0008](0008-unified-base-image-for-standard-and-vm-sandboxes.md) and [ADR 0150](0150-launch-options-are-declared-once.md); applies [ADR 0043](0043-sandbox-dot-directories-for-secrets-and-scripts.md).

ADR 0043 moved the factory's staged secrets and helper scripts to `/root/.secrets` and `/root/.scripts`, so a sandbox's home directory lists the active project and explicit user files instead of factory staging. The startup artifacts were the exception: `startup.sh` and its `startup.d` stages were baked at `/root/startup.sh` and `/root/startup.d`, so `ls /root`, a file tree, or a project picker offered `startup.d` as if it were another project directory.

## Decisions

1. **Both startup artifacts live in `/root/.startup/`.** The launcher runs `/root/.startup/startup.sh`, and the stage scripts are `/root/.startup/startup.d/<phase>/<rank>-<name>.sh`, beside the script as before. The source layout (`sandboxes/shared/startup.sh` and `sandboxes/shared/startup.d/`) and the package data do not change; only the in-image paths move.
2. **A snapshot launch falls back to the visible script.** A Filesystem Snapshot captured before this change holds its own `/root/startup.sh` and `/root/startup.d`, which still work. The snapshot startup command runs `/root/.startup/startup.sh` when it exists and otherwise `/root/startup.sh`, so both generations resume. A fresh launch always gets the hidden path from the current Shared Base Image.
3. **The dispatch stays relative.** `startup.sh` still finds `startup.d` beside itself, so moving the pair into `.startup` needs no path registry or second copy of the directory name.

## Rejected

- **Hiding only `startup.d`** (for example `/root/.startup.d`): `startup.sh` would remain the one visible factory artifact, and the pair would be split across two top-level names.
- **Moving the scripts into `/root/.scripts`**: that directory is the staged developer-tool directory of ADR 0043, and bootstrap should not share it with commands a sandbox may replace.
- **Renaming the source directory** to `.startup.d`: the repository layout is not what the operator sees in a sandbox, and ADR 0150's package data and tests are written against the source name.
- **Migrating existing snapshots**: they are immutable captures, so the launcher fallback is enough and preserves ADR 0150's compatibility promise.

## Consequences

- A fresh sandbox's `/root` no longer lists `startup.sh` or `startup.d`; T3 Code and file trees see only the project directory and dot-directories.
- The Shared Base Image's staged-file list changes one path, so the layers after `startup.sh` rebuild once. The stage directory is still staged by one `add_local_dir`.
- Existing snapshots keep their visible startup scripts and resume through the fallback; they are not migrated.
- The credential stage runs `/root/.scripts/setup.sh` from its own location (falling back to the legacy `/root/scripts/setup.sh`), never from the cloned repository, so a guest repository needs no factory setup file ([ADR 0162](0162-the-sandbox-image-is-declared-in-one-manifest.md) decision 8).
