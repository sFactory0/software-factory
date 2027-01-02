# Password SSH Connections for Modal Sandboxes

**Status**: Accepted (operator design confirmation through Align Design, issue #1169); implemented in the repository. Complements [ADR 0003](0003-externalize-ssh-private-key-and-decouple-runners.md), [ADR 0041](0041-automatic-ssh-config-registration-for-sandboxes.md), [ADR 0130](0130-host-configuration-in-the-factory-dashboard.md) decision 8, and [ADR 0229](0229-factory-database-browser.md) alongside the unchanged key-based SSH surfaces.

## Context

[ADR 0003](0003-externalize-ssh-private-key-and-decouple-runners.md) externalized the SSH private key to `~/.ssh/modal-sandbox` on the operator's workstation, and [ADR 0041](0041-automatic-ssh-config-registration-for-sandboxes.md) automated client `~/.ssh/config` registration for key-based access. [ADR 0130](0130-host-configuration-in-the-factory-dashboard.md) decision 8 keeps `ssh_public_key` in Host Configuration and forbids caller-supplied SSH key injection over HTTP.

Those key-based surfaces stay unchanged, but an operator on a device without `~/.ssh/modal-sandbox` cannot open a Development Sandbox over SSH. Docker Cloud and OpenShell expose no inbound TCP port 22 tunnel, so only Modal sandboxes can offer an inbound SSH endpoint.

## Decisions

1. **On-demand password SSH Connections on Modal only.** `sandboxes/sandbox/ssh_connections/` exposes `GET`, `POST`, and `DELETE` under `/api/sandboxes/{sandbox_id}/ssh-connections` (with optional `profile`), modeled on `sandboxes/sandbox/t3_pairing/`. The backend resolves port 22 from `sb.tunnels(timeout=2)` and rejects non-Modal backends cleanly. Responses carrying passwords set `Cache-Control: no-store`.
2. **Root-only in-sandbox credential store.** Each connection has a unique `sf-<8hex>` username and a 32-character `secrets.token_urlsafe(24)` password. Username, password, and creation time live only in `/etc/factory/ssh-connections.json` (mode `0600`, root-only) inside the running sandbox. The Factory Backend never writes them to `factory.db` and never puts a password in logs or exception text. Passwords remain re-copyable until deleted or the sandbox stops, with no separate expiry timer because Modal sandboxes cap at 24 hours.
3. **UID-0 alias users and isolated OpenSSH drop-in.** Each generated user is UID 0, GID 0, home `/root`, shell `/bin/bash`, created by editing `/etc/passwd` and `/etc/shadow` atomically (never `useradd -r` and never `userdel -r`). Access is enabled solely by `/etc/ssh/sshd_config.d/00-sf-connections.conf` containing `Match User sf-*`, `PasswordAuthentication yes`, `PermitRootLogin yes`, `KbdInteractiveAuthentication no`, terminated by `Match all` so the `Match` block cannot leak into `modal.conf` or affect `root`. `root` itself remains key-only under `PermitRootLogin prohibit-password`. No `sudo` install and no Development Sandbox Environment Image rebuild are required. The drop-in is validated with `sshd -t` before reloading `sshd`, with rollback on failure; deleting the last connection removes the drop-in and reloads `sshd`.
4. **Exact-match teardown.** Deleting one connection signals only `sshd` session processes whose command line names that exact `sf-<8hex>` username (never `pkill -u` or UID-based kill), removes only that user's `/etc/passwd` and `/etc/shadow` lines without touching `/root` or other accounts, and leaves other generated connections intact.
5. **Snapshot hygiene.** On Filesystem Snapshot resume, `_sandbox_startup.py` (`_INSTALL_DEFAULTS_TEMPLATE`, `SNAPSHOT_RESTORE`) removes `/etc/factory/ssh-connections.json`, `/etc/ssh/sshd_config.d/00-sf-connections.conf`, and `sf-<8hex>` lines in `/etc/passwd` and `/etc/shadow` before `startup.sh` starts `sshd`, covering historical snapshots too.

## Alternatives

- **Store generated accounts and passwords in `factory.db`.** Rejected: the Factory Database browser ([ADR 0229](0229-factory-database-browser.md)) and its credential boundary add an unnecessary exposure path, and credentials would outlive the sandbox.
- **Create non-root users with their own home and `sudo`.** Rejected: `sudo` is absent from the Image Manifest, and non-root homes would not share `/root`'s sandbox environment and workspaces without an image rebuild.
- **New SSH key pair per connection.** Rejected: public-key injection over HTTP conflicts with [ADR 0130](0130-host-configuration-in-the-factory-dashboard.md) decision 8, and password connections are needed on devices without an existing private key.

## Consequences

- Existing key-based SSH surfaces remain unchanged: `ssh_public_key` in Factory Settings → Host Defaults, `LaunchResultModal` snippets, and `modal-sandbox` CLI `~/.ssh/config` registration (amended by [ADR 0261](0261-factory-managed-sandbox-ssh-key.md): the tracked `sandboxes/shared/ssh-key.pub` file and fallback are removed). Only the `/sandboxes` card/row SSH button gains the SSH Connections modal.
- Generated passwords are visible on demand to an authenticated dashboard operator; they are not masked like Factory Host credentials because they belong to the sandbox, not the Factory Host.
- `factory.db` and logs hold no generated password; a lost sandbox or resumed snapshot discards its connections.

## Verification

`pytest` tests under `sandboxes/tests/test_ssh_connections/` cover backend routes and HTTP statuses, Modal tunnel parsing, OpenSSH drop-in generation and `sshd -t` rollback, exact-match session teardown, root-only store permissions, snapshot-resume scrubbing, and absence of passwords in `factory.db` and logs. Live end-to-end verification remains with issue #1169's live check on a deployed Core Factory Stack.
