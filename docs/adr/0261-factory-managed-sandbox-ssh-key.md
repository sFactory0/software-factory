# Factory-Managed Sandbox SSH Key and One-Time Rotation Reveal

**Status**: Accepted; implemented in the Factory Backend, dashboard, deployment helper, docs and tests (operator design confirmation through Align Design, Q1–Q5 answered yes, 2027-01-02). Amends [ADR 0003](0003-externalize-ssh-private-key-and-decouple-runners.md), [ADR 0130](0130-host-configuration-in-the-factory-dashboard.md) decision 8, and the key-surface list in [ADR 0258](0258-password-ssh-connections-for-modal-sandboxes.md).

## Context

The tracked `sandboxes/shared/ssh-key.pub` became the implicit authorization fallback, while the deployment preflight expected an operator key at `~/.ssh/modal-sandbox` on the deployment runner. A Factory Host or Admin Sandbox does not have that key, and when a key existed it could differ from the fallback; launches and acceptance could not agree. The operator also needs to obtain a private key for manual SSH without storing it in the repository or displaying it again.

## Decision

1. **One Factory-managed key pair.** The Factory Backend stores a generated Ed25519 private key as a hidden, non-exportable credential in `host_credentials` and derives the public key stored as `ssh_public_key` in `host_settings`. The public key is the only launch authorization value; there is no repository key or fallback.
2. **Generate when absent, rotate on demand.** When a backend starts with neither a generated private key nor a legacy saved public key, it generates and stores the initial pair without returning the private key. The **Rotate SSH key** action in Factory Settings → Host Defaults atomically replaces both parts and returns the private key once in a no-store response; the modal clears it on close, and no later API view returns it. A legacy saved public key stays effective for launches until the operator rotates, but host-managed acceptance requires a generated pair. Running sandboxes keep their launch key.
3. **Direct CLI launches use local input only.** A direct `modal-sandbox` launch authorizes explicit `SSH_AUTHORIZED_KEY` when set, otherwise the user's `~/.ssh/modal-sandbox.pub`; it refuses with key-generation guidance when neither exists. The tracked `ssh-key.pub` file, loader, package data and fallback are removed.
4. **Host-owned acceptance.** Deployment preflight checks the Factory-managed key on the Factory Host; an Admin Sandbox invokes the check through the strict Factory Host connection. Acceptance SSH runs on the Factory Host through `modal-sandbox sandbox-ssh`, which materializes the stored private key to a temporary `0600` file for one SSH command and deletes it afterwards. No private key is delivered to Admin Sandboxes or reused from the Factory Host connection key, and `FACTORY_HOST_SSH_KEY` remains separate.
5. **Explicit key setup only.** Host Defaults shows the public key and fingerprint with only **Generate SSH key** or **Rotate SSH key**; generic save and remove routes refuse the managed public key. Settings Export excludes both the public setting and the private credential, so an import cannot create a half pair.

## Consequences

- A new or upgraded Factory Host starts launches without operator key handling; a legacy manually saved public key requires one rotation for host-managed acceptance.
- Operators obtain a private key only through a rotation, which changes the key for future launches; existing sandboxes keep their old authorized key.
- The preflight no longer checks `~/.ssh/modal-sandbox` on the runner, and the deployment docs describe the host helper instead.
- The ADR 0130 setting and ADR 0003 fallback text are historical; this record supersedes those key assumptions.
