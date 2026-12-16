# Trusted Devices Reach the Factory Host and GitHub

**Status**: Accepted; implementation present. Builds on [ADR 0185](0185-factory-host-connection-in-the-factory-dashboard.md) (the saved Factory Host connection is the SSH source), [ADR 0130](0130-host-configuration-in-the-factory-dashboard.md) (GitHub access is a Connection), [ADR 0168](0168-the-factory-host-runs-its-own-t3-code-server.md) (Pairing URLs are single-use and operator-requested), and [ADR 0171](0171-factory-dashboard-reports-t3-usage-through-t3-code.md) (a public scoped-Bearer route reaches the Factory Backend directly). Extended by [ADR 0205](0205-trusted-devices-connect-and-run-commands-over-tailscale.md) for the tailnet, Connect, and the Tailscale SSH command transport. **Amended by**: [ADR 0219](0219-github-organization-connection-replaces-runtime-pats.md) for decisions 4, 5, 6, and 8 (bundle format 2 and device-fetched short-lived GitHub tokens).

A computer that runs its own T3 Code Server, such as a spare machine at home, could use GitHub and the Factory Host only after the operator copied credentials to it by hand. Software-factory Development Sandboxes already receive the saved Factory Host SSH connection and the runtime GitHub token at launch. The operator asked for the same access on another computer by pasting that computer's T3 Pairing URL in the Factory Dashboard, with an explicit confirmation, a repeatable refresh, and a cleanup action.

## Decisions

1. **A Trusted Device is an operator-approved T3 Code computer.** In **Factory Settings → Devices**, the operator pastes a T3 Pairing URL. Factory exchanges it once at the device (directly or through a hosted `host=` Pairing URL), reads the T3 environment descriptor, and runs a short terminal probe for the operating system, host name, user, home directory, tools, and T3 Code version. The probe is read-only. The single-use Pairing URL is consumed by this step, so every later action uses the renewable T3 session stored with the device.
2. **Compatibility is checked before anything is installed.** The device must run the T3 Code version the factory pins (`T3_VERSION`, 0.1.11 at this writing) and provide `curl`, `openssl`, `ssh-keygen`, `ssh`, and `git`. A mismatch refuses the device with the version and the missing tools named; the operator updates the device and creates a new Pairing URL. The terminal transport requests only `terminal:read`, `terminal:operate`, and `orchestration:read`, the minimum scopes the probe and installer need.
3. **Keys are generated on the device, not sent to it.** The installer generates an ed25519 SSH key and a self-signed RSA encryption certificate in a private temporary directory. Only the SSH public key reaches the Factory Host. Factory adds it to the device user's `$HOME/.ssh/authorized_keys` with the comment `software-factory-device:<id>`, replacing any earlier key for the same device, and removes it on cleanup.
4. **The reusable bundle is encrypted to the device's key.** Factory sends the GitHub token, its organization, the Factory Host address, user, port, and confirmed `known_hosts` lines over public HTTPS as an S/MIME AES-256 bundle encrypted to the certificate. The device decrypts with the private key it generated. The one-time install token visible in the T3 terminal transcript authorizes only the first use, which atomically binds that certificate and SSH key; a later request with a different key is refused. A persistent device client token, stored only in the device's `device.env`, authorizes **Refresh access**, and responses are always encrypted to the certificate bound at install.
5. **The installed agent owns persistence, refresh, and cleanup.** The installer installs itself at `~/.local/bin/software-factory-device` and writes:
   - `~/.ssh/software-factory_id_ed25519`, a managed block in `~/.ssh/config` for `Host factory-host`, and `~/.ssh/software-factory_known_hosts` with the confirmed pin.
   - `~/.config/software-factory/` (mode 0700) holding `device.env`, the encryption key and certificate, the GitHub token file, and a git credential-store file (all mode 0600).
   - Managed `GH_TOKEN`/`GH_ORG_NAME` blocks in `~/.profile` and any existing `.bash_profile`, `.bashrc`, `.zshrc`, and `.zprofile`, plus a `credential.https://github.com.helper` entry pointing at the managed credential file. Git commands therefore work without a T3 restart, and a new login terminal also receives `GH_TOKEN`/`GH_ORG_NAME` for `gh`.
   The agent supports `status`, `refresh`, and `remove`. **Test access** runs `status`; **Refresh access** runs `refresh`, which fetches the current saved Connections again and re-applies them. **Remove installed access** first revokes the device's key on the Factory Host, then runs `remove` to delete the managed files and blocks; the record is deleted only after both succeed, so an offline device remains visibly incomplete while its host access is already revoked.
6. **Removal is cleanup, not revocation.** The GitHub token is shared with Development Sandboxes and deployment tooling, so removal cannot invalidate copies elsewhere; rotating it in Connections is the way to do that. The device's T3 session is not revoked by removal either. The Dashboard says both. An offline or failed step leaves the device visible with its error and a **Retry** action; a device is deleted only after its files and host key were cleaned up (or when a pending, never-installed record is dismissed).
7. **One private record, one public view.** `factory.db` stores one singleton with the device list, the T3 identity, the renewable session, token hashes, the bound certificate, and the SSH public key. It is mode 0600 like the other stores. The Dashboard view never returns the identity, session, certificate, token hashes, or SSH key. The factory db still holds the T3 session secret, as it already does for Device Sign-ins.
8. **The delivery route bypasses the Dashboard Basic gate.** Caddy routes `/api/device-access/*` directly to the Factory Backend because the device authenticates with its install or client token, not the operator's Basic credentials. The management routes stay under `/api/trusted-devices`, are served through the Dashboard BFF with Basic authentication, and are `Cache-Control: no-store`. The installer script contains no secret.
9. **A public address is required.** Installation is refused when the Factory Backend has no public origin (`FACTORY_PUBLIC_URL`, else `https://<APPS_BASE_DOMAIN>`), because an external device cannot reach `localhost`. The probe and confirmation remain available so the operator sees why.

## Routes

| Method | Route | Auth | Purpose |
| --- | --- | --- | --- |
| GET | `/api/trusted-devices` | Basic | List devices, installed access, and what the saved Connections can deliver |
| POST | `/api/trusted-devices/probe` | Basic | Exchange a Pairing URL, check compatibility, and create a pending device |
| POST | `/api/trusted-devices/{id}/install` | Basic | Mint an install token and run the installer through T3 terminal |
| POST | `/api/trusted-devices/{id}/test` | Basic | Run the device agent's `status` and update the reported access |
| POST | `/api/trusted-devices/{id}/refresh` | Basic | Run the device agent's `refresh` against the current saved Connections |
| DELETE | `/api/trusted-devices/{id}` | Basic | Dismiss a pending device, or remove installed access and the host key |
| GET | `/api/device-access/installer.sh?device=<id>` | Bearer install token | Serve the installer script |
| POST | `/api/device-access/install` | Bearer install token | Bind the certificate and SSH key, add the host key, and return the encrypted bundle |
| POST | `/api/device-access/bundle` | Bearer client token | Return the current Connections encrypted to the bound certificate |

## Alternatives

- **Send an SSH private key and GitHub token through the T3 terminal.** Rejected: terminal input and output are retained history, so reusable credentials would be readable from the conversation and any transcript.
- **Fetch the bundle over HTTPS without device-bound encryption.** Rejected: the install token, which is visible in the terminal command, would be enough to read the GitHub token.
- **Keep the T3 pairing credential and re-exchange it for every action.** Rejected: a Pairing URL is single-use by design (ADR 0168). The renewable DPoP session is the protocol's own continuation.
- **Require a second device-side confirmation in the T3 UI.** Rejected as the only confirmation: the operator is already confirming the named device and the exact access in the Dashboard, and T3's terminal session is reached through the Pairing URL they pasted.
- **Rotate the shared GitHub token on removal.** Rejected: the token is shared by sandboxes and DevOps tooling, so the Dashboard would break unrelated work. The operator can rotate it in Connections when that is the intent.

## Consequences

- The Factory Backend can run shell commands as the device user through T3 terminal, limited to the scopes granted. That authority exists only while the operator keeps the device record; the T3 session is renewable for 30 days of use and can be revoked on the device.
- A device gains root SSH access to the Factory Host when the saved Factory Host user is `root`. The key is generated on the device and removable from the Dashboard, but it is a powerful grant and must be confirmed deliberately.
- The shared GitHub token is present at rest in the device's `~/.config/software-factory/github_token` and in git's credential-store file. The device is trusted to the same degree as a Development Sandbox that receives `GH_TOKEN`.
- The installer is POSIX shell for Linux and macOS. Windows-native T3 Code is not supported; WSL works as a Linux device.
- Pull requests and deployments from the device use the shared credentials; a per-device GitHub App or fine-grained token is deferred.

## Verification

Unit tests cover probing and compatibility, pending/install/test/refresh/remove transitions (including host-key-first removal for an offline device), secret-free views, the token-bound form routes, oversized-body refusal, certificate encryption round-trips, and the installer's full install/status/refresh/remove cycle against a local HTTP double. Dashboard tests cover the Devices section, the confirmation step, and the incomplete-access warnings. Live verification remains operator-run: paste a Pairing URL from a second computer, confirm the two access rows, install, run a fresh conversation that uses `git` and `ssh factory-host`, refresh after changing GitHub access, and remove.

## Amendment: Plain HTTP over a Verified Tailscale Path

A computer on the operator's tailnet often has no public HTTPS name, so its T3 Pairing URL names a Tailscale IPv4 address such as `http://100.x.y.z:3773`. Factory accepts that origin, and only that origin, under this policy. Decisions 1 through 9 otherwise stand.

1. **Plain HTTP needs a Tailscale IPv4 address and a verified route.** The address must be an IP literal in `100.64.0.0/10`; domain names are refused over HTTP. Before the device is contacted, the Factory Host reports its kernel route to the address over the saved Factory Host connection (`ip -o route get`). The route must leave through `tailscale0`. Otherwise the operation is refused, names the interface the route uses, and sends no request to the device.
2. **Every device action repeats the check.** Pairing, session renewal, installation, Test access, Refresh access, and removal each verify the route at the time, because a route can change after pairing. A failed check on Test or Refresh records the device as offline with that message. Removal still revokes the Factory Host key first, as decision 5 requires, and leaves the device visible for retry.
3. **HTTPS remains the rule for every other origin.** HTTPS origins take the existing path and make no route check. Installation still delivers the encrypted bundle over the Factory's public HTTPS origin (decisions 4 and 9), so `APPS_BASE_DOMAIN` is still required.
4. **Python and Node agree on one origin.** The Factory Backend verifies the origin it reads from the Pairing URL, and passes it to the Node transport. The transport sends requests only to that exact origin, and only when it is a Tailscale IPv4 address. A mismatch, a domain name, or an address outside the range is refused before any request.

**Consequences.** The Pairing URL token, the device's DPoP session, and the install-time requests travel as plain HTTP inside Tailscale's WireGuard tunnel. This is an accepted trade-off of this amendment, limited to addresses that pass the route check. A plain-HTTP device also needs a verified Factory Host connection, because the route check runs over SSH; the probe reports that requirement instead of contacting the device.

**Verification.** Node transport tests cover the edges of the Tailscale range, domain refusal, exact-origin matching, hosted `host=` pairing, and WebSocket setup with no request before refusal. Python tests cover origin parsing, the route check and its failures, refusal before device contact, and the route re-check on Test, install, and removal.

## Amendment: The Installed Agent Reports Its Device Identity

A device can be installed by one Factory and then reached by another Factory that has a record for a similar computer. Installing, testing, or refreshing access must not accept an agent bound elsewhere.

1. **The agent reports its identity as status data.** `status` emits `__SF_DEVICE_STATUS__device_id=<id>` alongside its access checks, and the installer's final status includes the same line.
2. **Install, Test, and Refresh compare the reported identity to the record.** When the reported `device_id` is present and differs, the action is refused, the record stays, and the Dashboard shows **Agent bound to another Factory** with instructions to remove the device and install access again from this Factory. Removal is unchanged, so the misplaced installed files can still be cleaned up.
3. **Older agents keep the previous behavior.** An agent that reports no identity performs no comparison until it is refreshed or reinstalled.

**Verification.** Python tests cover matching, mismatched, and identity-less installer output for install, test, and refresh; the installer round-trip asserts the reported status line; Dashboard tests render the mismatch state.


## Amendment: Short-lived GitHub tokens on Trusted Devices

**Status**: Accepted (2026-12-16). Amends decisions 4, 5, 6, and 8 through [ADR 0219](0219-github-organization-connection-replaces-runtime-pats.md).

1. **The bundle no longer carries a GitHub token.** Device bundles use `format=2`: the encrypted bundle contains the Factory Host connection, confirmed host key, organization, and the bound client credential, never a broad GitHub token or App private key. The device creates no saved `github_token` or git credential-store file, and install/refresh/remove delete legacy copies.
2. **The installed agent fetches short-lived tokens.** The installed agent supports `github-token` and the managed git credential helper calls it; it authenticates to `POST /api/device-access/device-token` with the device's bound client token and receives a short-lived GitHub App installation token cached only in memory. Login-profile shutdown/startup blocks fetch a transient `GH_TOKEN` through the agent instead of storing one. The App key stays on the Factory Host.
3. **Removal and refresh semantics.** Removal still cleans up the device's installed files and Factory Host SSH key without revoking the shared Factory-wide GitHub Organization Connection; rotating or removing that Connection in Settings → Connections and removing the device affect access separately. Refresh re-fetches the current bundle, re-applies the connection and org, and refreshes the installed agent.
4. **Routes.** The unauthenticated device delivery routes are `/api/device-access/installer.sh`, `/install`, `/bundle`, and `/device-token`; the last accepts only an installed, bound, non-removing device's client token and returns `Cache-Control: no-store`.

**Verification.** `sandboxes/tests/test_trusted_devices/test_bundle.py` covers format 2 bundles without GitHub tokens; `test_installer.py` covers the device token fetch, transient shell environment, git helper, and removal cleanup; `test_routes.py` and `test_service.py` cover the token route's authentication/state checks and availability reporting.
