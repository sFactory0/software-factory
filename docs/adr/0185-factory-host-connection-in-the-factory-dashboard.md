# The Factory Host Connection Lives in the Factory Dashboard

**Status**: Accepted; implementation present, with the explicit Project Store candidate added on 2026-12-11. Amends [ADR 0112](0112-factory-host-deployment-backend.md) (the Factory Backend may hold the Factory Host SSH connection), [ADR 0130](0130-host-configuration-in-the-factory-dashboard.md) (one more Connection, managed by a dedicated panel), and [ADR 0143](0143-the-factory-hosts-ssh-key-is-pinned-once-in-the-central-config-store.md) (a connection activated in the Dashboard owns its pin). Builds on [ADR 0093](0093-central-config-store-and-dashboard-scratchpad.md) and [ADR 0175](0175-factory-db-has-one-owner.md); **Amended by** [ADR 0211](0211-factory-config-store-lives-on-the-factory-host.md) (the pin is stored in the Factory Config Store on the Factory Host); **Amended 2026-12-16**: the Factory Backend uses the saved connection to stage pinned files and start the fixed Core Deployment Stack host-side upgrade script, with no Docker socket or arbitrary SSH command in the HTTP container. **Amended by** [ADR 0247](0247-remove-the-core-deployment-stack.md) (Core Deployment Stack removal).

**Amended by**: [ADR 0220](0220-live-verification-runs-from-factory-repository-sandboxes-through-the-factory-host.md) (Admin Sandbox delivery on every Sandbox Backend, amended 2026-12-30). **Amended 2026-12-30**: decision 4 delivery follows the `admin` Launch Option, not repository identity.

The Factory Host's SSH address, user, port, private key, and pinned host keys were Bootstrap Configuration: changing them meant editing `.env` and redeploying. The operator asked for the Factory Dashboard to manage the complete connection, including host-key confirmation and an SSH test, so that factory-repository sandboxes and new deployment jobs use it without a manual `.env` edit. ADR 0112 deliberately kept host-administration credentials out of the Factory Backend and gave them only to Deployment Backend workers and recovery tooling. This decision reopens that boundary in one narrow place.

## Decisions

1. **One verified connection record.** The Host Configuration gains the secret key `factory_host_connection`, stored in `factory.db`'s credentials record. It holds the host name or IP, SSH user, port, the unencrypted private key, and the public host keys the operator confirmed. It is never part of Settings Export or Credentials Transfer. The generic `PUT`/`DELETE /api/host-config/{key}` routes refuse it; only the dedicated `/api/factory-host` routes manage it.
2. **Probe, confirm, verify, activate.** `POST /api/factory-host/probe` fetches the host's public keys with `ssh-keyscan` without trusting them. The Dashboard shows each SHA256 fingerprint. After the operator confirms, `POST /api/factory-host/activate` rescans the host, refuses a fingerprint that changed since the probe, and runs one strict, non-interactive SSH command with the candidate key against a temporary `known_hosts` containing only the confirmed keys. Only after that succeeds does it replace the stored record. A failed probe, fingerprint check, or SSH test leaves the working connection untouched.
3. **The record is authoritative on a Factory Host.** A saved connection outranks `.env` for the Dashboard, host-side SSH configuration, factory-repository sandbox launches, and the deployment configuration it delivers. Removing a value from `.env` after activation cannot undo the saved connection. `.env` remains for first installation and explicit recovery, including `modal-sandbox deployment refresh-config`; the UI says when it is still the source.
4. **Scoped delivery.** A factory-repository launch receives `RESOURCE_PLANE_SSH_HOST`, `RESOURCE_PLANE_SSH_USER`, `RESOURCE_PLANE_SSH_PORT`, `RESOURCE_PLANE_SSH_PRIVATE_KEY`, and `FACTORY_HOST_KNOWN_HOSTS`. A project or standalone launch receives none of them, even when a stale `.env` carries them. The existing `launch_scope="factory-repository"` mechanism gates the record's presence in a factory launch.
5. **Strict SSH uses the saved pin.** `ensure_known_hosts` prefers the launch environment's `FACTORY_HOST_KNOWN_HOSTS`, then the saved connection's pin on a Factory Host, and only then the local file or Central Config Store. Activating a replacement is therefore a deliberate re-trust: it replaces the local lines for that host. Outside a saved connection, ADR 0143 still governs: a changed key is refused and never refreshed automatically.
6. **Deployment workers keep independent snapshots.** Activation sends the connection to the Deployment Backend's private `POST /api/config/connection` endpoint, which merges the SSH fields into the currently active immutable snapshot and activates the new identity. Existing jobs retain the snapshot they captured; new jobs use the new one. Workers never call the Factory Backend while executing a job, so deployments continue during a Factory Backend outage. If the Deployment Backend is unreachable or has no active configuration, activation still succeeds for sandbox and host use and the Dashboard reports that the deployment snapshot was not updated.
7. **The private key never returns.** The view exposes the address, user, port, a masked key hint, and public fingerprints. Responses, logs, and public job records never carry the key. The Deployment Backend's API container gains the snapshot mount needed to merge the active configuration; its workers keep the same protected snapshot boundary.
8. **The pin is not a second truth.** A confirmed pin in the saved connection is the same public key material already pinned by ADR 0143, not a replacement for the Factory Config Store ([ADR 0211](0211-factory-config-store-lives-on-the-factory-host.md)). `modal-sandbox host pin` remains the CLI path for machines that have no saved Dashboard connection, and `doctor credentials` reports a pin that comes from the connection.

## Routes

| Method | Route | Purpose |
| --- | --- | --- |
| GET | `/api/factory-host` | The saved or bootstrap address, user, port, key hint, fingerprints, and timestamps; never the key |
| GET | `/api/factory-host/candidate` | Load an explicit candidate from the Project Store; returns only host, user, port, source, a masked key hint, and key availability |
| POST | `/api/factory-host/probe` | Scan and return untrusted host keys and fingerprints; writes nothing |
| POST | `/api/factory-host/activate` | Rescan, require the confirmed fingerprints to match, test SSH, store, and update the deployment snapshot |
| POST | `/api/factory-host/test` | Test the saved connection without changing it |

All routes use the Factory Backend's Basic authentication and `Cache-Control: no-store`.

## Alternatives

- **Keep the connection in `.env` and only add a test button.** Rejected by the operator: changing the host or rotating the key would still need a redeploy, and sandboxes would still receive stale copies.
- **Store separate registry keys for host, user, port, key, and pin.** Rejected: activation must be atomic across them, and a partially saved address or key is never a valid connection. One record makes the verified state one value and gives the Dashboard one place to hide the key.
- **Let the Deployment Backend fetch the connection from the Factory Backend per job.** Rejected: it would make job execution depend on the Factory Backend and violate ADR 0112's independence goal for retained deployment state.
- **Store the connection in the Central Config Store only.** Rejected: the Dashboard already owns Host Configuration, and the store is not a write surface for the browser during host recovery.

## Consequences

- The Factory Backend now holds host SSH key material, reversing the narrow restriction in ADR 0112. It is limited to this one Connection, delivered only to factory-repository sandboxes and the Deployment Backend's active snapshot.
- A new Factory Host still bootstraps from `.env`; after activation the Dashboard is the source of truth, and `.env` is recovery input.
- Project sandboxes no longer inherit host SSH variables from a stale `.env` on a Factory Host.
- The Deployment Backend API container mounts the snapshot directory so it can merge the active configuration. It still has no direct Docker socket access and no host credentials at rest beyond the protected snapshot.
- Rotating the SSH key is one verified Dashboard action; existing deployment jobs are unaffected until they finish, and new jobs use the new key.

## Verification

Backend tests cover probe without storage, fingerprint mismatch refusal, failed SSH verification preserving the previous record, atomic storage, scoped delivery, saved-over-environment resolution, saved-pin materialization, and the deployment snapshot merge keeping unrelated values and old job identities. Dashboard tests cover the write-only card and the render of its states. Live verification remains operator-run: save a replacement key in Settings and confirm a new factory-repository sandbox connects and a new deployment job uses the new snapshot.

## Amendment (2026-12-11): an explicit Project Store candidate

The operator can load candidate connection values from the Project Store instead of copying them from the archive. `GET /api/factory-host/candidate` reads `env/software-factory/default.env`, `env.map`, and the mapped `resource_plane_ssh` through the existing environment bundle; it decrypts server-side and returns only the host, SSH user, port, source, a masked key hint, and whether a key is available. The private key never returns. It is an explicit action: page load keeps using the saved connection or bootstrap `.env`.

Loading is not activation. The probe, fingerprint confirmation, and strict SSH test are unchanged. `POST /api/factory-host/activate` accepts `use_project_store_key`; it uses the stored key only when the requested host, user, and port equal the loaded candidate, and refuses a pasted key and the stored key together. A pasted key remains the path for a different host or a rotation. The saved connection stays authoritative. Manual entry remains the fallback when the Project Store has no environment or no readable key.

This is a separate typed consumer from the Projects page: decision 5 of [ADR 0182](0182-project-environments-live-in-the-project-store.md) still returns only names and masks there. Tests cover the allowlist, the masked hint, a missing environment, a missing key, a mismatched host, the route's no-key response, and activation with the stored key.

## Amendment (2026-12-15): canonical Factory Host SSH variable names

**Status**: Accepted. Amends decision 4.

The Factory Host connection's launch and deployment fields use `FACTORY_HOST_SSH_HOST`, `FACTORY_HOST_SSH_USER`, `FACTORY_HOST_SSH_PORT`, and `FACTORY_HOST_SSH_PRIVATE_KEY`. The saved `factory_host_connection` record is unchanged. New launches and deployment snapshots use the canonical names; the older `RESOURCE_PLANE_SSH_*` names and `DEPLOYMENT_HOST_SSH_*` overrides remain accepted compatibility aliases during migration, with canonical names taking precedence. Existing immutable snapshots stay readable, and activating or refreshing configuration writes canonical fields.

## Amendment (2026-12-18): factory-repository delivery on every Sandbox Backend

[ADR 0220](0220-live-verification-runs-from-factory-repository-sandboxes-through-the-factory-host.md) extends decision 4's scoped delivery to Modal, Docker Cloud and OpenShell: every launch for the exact factory repository receives the saved Factory Host connection in its canonical `FACTORY_HOST_SSH_*` fields and the pinned host key, plus `FACTORY_REPOSITORY_SANDBOX=1`; project and standalone launches receive none. The saved connection still outranks `.env`.

## Amendment (2026-12-16): the saved connection starts the Core Deployment Stack upgrade

The Factory Backend may use the saved Factory Host connection record to stage the Core Deployment Stack's pinned files on the Factory Host and start one fixed, detached host-side upgrade script (`deployment-backend/deployment-stack.sh`). This is a narrow exception: the Factory Backend uses the saved connection and host pin it already holds, the HTTP container receives no Docker socket, and it offers no arbitrary SSH command surface. The script replaces and verifies the Deployment Backend and then the host Deployment Dashboard fallback; the Factory Backend releases and verifies the Vercel Deployment Dashboard through its existing `/api/vercel/dashboards/*` routes using the stored Vercel connection. Progress is recorded in `factory.db` and the host log. The CLI remains the bootstrap and recovery path.

## Amendment (2026-12-30): Admin Sandbox launch scope

Decision 4's scoped delivery is governed by the `admin` Launch Option, not repository identity. Every Admin Sandbox launch on Modal, Docker Cloud or OpenShell — repository or standalone — receives the saved Factory Host connection (or bootstrap `.env` where no saved record exists) in the canonical `FACTORY_HOST_SSH_*` fields, the pinned host key and `ADMIN_SANDBOX=1`. Every non-admin launch receives none of these, including a launch targeting `owner/software-factory`. The saved connection still outranks `.env`; the Settings card and credentials map name Admin Sandboxes. Repository identity remains only for the factory-owned targets named in issue #1119 (Agent Feedback issue filing, dashboard source export, commit status, saved host-connection candidate lookup and the live-verifier default) and the `--testing` baseline naming rule (ADR 0063).
