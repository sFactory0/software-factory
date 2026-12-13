# Trusted Devices Connect and Run Commands over Tailscale

**Status**: Accepted; OpenShell launches, their transcripts, and cancellation were live-verified on 2026-12-12, and the tailnet join, scan, and Connect still depend on operator-run tailnet verification. Consolidates the four retired Trusted Device networking records into one contract. [ADR 0186](0186-trusted-devices-reach-the-factory-host-and-github.md) remains the installer and credential record, and [ADR 0163](0163-device-local-codex-sign-ins.md) remains the device-local Codex Sign-in record.

A computer that runs its own T3 Code Server becomes a **Trusted Device** when the operator approves it in **Factory Settings → Devices**. Its network path is the operator's tailnet, and its command path is Tailscale SSH from the Factory Host. This record states that contract once: how the host joins, what a scan may and may not do, how Connect and the T3Code link are minted, how a device is driven, and what removal does. T3 Code keeps the roles that only it can fill: the enrollment probe, the T3Code session, and the fallback transport for a device whose Tailscale address is unknown.

## The Factory Host joins the tailnet by browser sign-in

1. **Browser sign-in, not a stored credential.** Guided setup installs Tailscale with its official script when needed, then runs over the saved Factory Host connection: `tailscale up --hostname=<name> --accept-routes=false --accept-dns=false --timeout=12s`. Factory reads `AuthURL` from the following `tailscale status --json` and shows **Sign in to Tailscale**; the operator signs in and approves the machine if the tailnet requires device approval. Factory never receives a node key or an auth key.
2. **A tag is optional and recommended.** The form accepts a tag such as `tag:factory-host` and passes `--advertise-tags`. A tagged host has no user identity, does not expire by default, and is not shown personal devices merely because they belong to the same user. An untagged host still works, but the card warns that Tailscale treats it as one of the operator's own devices and that the default allow-all policy lets it reach them. The card offers a copyable scoped-grant example; Factory never edits the tailnet policy.
3. **The OAuth-client path is retired.** The factory stores no Tailscale API client, makes no Tailscale API request, and deletes the retired credentials record on the first view after upgrade. The earlier `devices:core:read` client, its save and delete routes, and its `authorized` and `clientVersion` fields are gone.
4. **The auth-key join is no longer a setup path.** It remains only as an advanced fallback for tagged or automated enrollment, sent over SSH standard input into a mode-0600 temporary file and never stored. The normal path is the browser sign-in.
5. **The host advertises no routes and is not an exit node.** An already-connected host is reported rather than re-enrolled, and a changed tag is picked up by **Check Factory Host** after the machine is tagged in the Tailscale console.

## A Tailnet Scan grants nothing

1. **The scan reads the host's netmap, not the Tailscale API.** `tailscale status --json` on the Factory Host supplies each visible peer's hostname, operating system, owner login name, tags, addresses, online state, last-seen time, direct or relayed path, and key expiry. The host marks its own row and cannot be connected.
2. **The view is the host's policy-filtered view.** Because the netmap is already filtered by policy, a scoped policy shows Factory only the devices the host may use. Pending-approval devices and devices shared into the tailnet are not listed; they are not connectable.
3. **The scan is explicit and cached.** It runs only when the operator presses **Scan devices**, records the time of the last successful scan, and keeps the last known inventory with the host node state. No background scan runs, and a failed scan shows its error without discarding the inventory.
4. **Scanning or listing grants no access.** Selecting **Connect** and confirming the device's T3 user is the access decision; the explicit **Install access** confirmation follows it. The scan itself never enrolls, installs, or touches a device.

## Connect mints the enrollment Pairing URL

1. **Connect uses Tailscale SSH from the host.** The operator chooses a scanned, online Tailscale device and confirms the operating-system user that runs T3 Code. The Factory Backend runs, on the Factory Host over the saved host connection, `ssh <user>@<tailnet address>` followed by `t3 pair --base-dir "${T3CODE_HOME:-$HOME/.t3}" --ttl 24h --label 'Factory Enrollment'`. T3 Code must already accept LAN and tailnet connections (`t3 up --lan`, or `t3 serve --lan`), so the command prints a plain-HTTP Pairing URL for the device's own network address.
2. **The URL moves to the verified Tailscale address.** Factory keeps the URL's port and token, replaces the host with the peer's scanned Tailscale IPv4 address, and consumes the result in the same action through the existing probe, version and tool checks, and **Install access** confirmation. The device-generated URL is never shown or stored.
3. **Connect refuses what it cannot do safely.** It refuses the Factory Host itself, offline or expired peers, a second connection for a peer before an unused credential is minted, and a loopback-only or HTTPS Pairing URL that cannot be moved to the verified Tailscale route. A scan stays read-only, so no device is enrolled without the operator's explicit Connect.
4. **Prerequisites are stated beside the form.** The device must carry `tag:trusted-device` (or an identity the policy permits), run `tailscale set --ssh`, be allowed by the tailnet policy to accept `tag:factory-host` as the T3 user, expose the `t3` CLI to that user, and accept LAN and tailnet connections. Enabling LAN mode restarts the device's T3 service and can stop running agent turns; Connect does not silently restart it. Factory stores no device SSH key.
5. **T3Code mints a separate 24-hour link.** After enrollment, each installed device offers **T3Code**, which asks its saved T3 terminal session to run `t3 auth pairing create --base-dir "${T3CODE_HOME:-$HOME/.t3}" --ttl 24h --label 'Trusted Device Pairing' --base-url <device origin> --json`. Factory builds the URL from the device's stored origin and returns it for copying. The link is single-use, valid for 24 hours, minted only when requested, displayed once, and never saved in `factory.db`. The T3 HTTP pairing endpoint is not used because it issues a one-hour link.
6. **Manual Pairing URL entry remains the fallback.** A device that cannot run Tailscale SSH, does not expose the `t3` CLI, is not in the scan, or has no derivable Tailscale address can still be added by pasting a Pairing URL. A plain-HTTP origin is accepted only for a Tailscale IPv4 address in `100.64.0.0/10`, and only after the Factory Host confirms its kernel route leaves through `tailscale0`; every later device action repeats that check ([ADR 0186](0186-trusted-devices-reach-the-factory-host-and-github.md), plain-HTTP amendment).

## Tailscale SSH is the command transport

1. **Two hops, one identity-based policy.** The Factory Backend runs a command on the Factory Host over the saved, host-key-verified SSH connection; the host runs `ssh <device-user>@<tailscale-ipv4>` to the device. The device user is the operating-system user reported by the T3 probe, so the same account owns the T3 and OpenShell commands. No device SSH key is stored in `factory.db`.
2. **Output streams instead of arriving at the end.** The host command merges stdout and stderr, so a launch reports image-pull progress and each phase as it happens.
3. **The transport covers OpenShell launches.** A launch, its complete transcript, streaming, and cancellation all use this path ([ADR 0189](0189-workstation-context-and-openshell-sandboxes.md), [ADR 0201](0201-one-published-environment-image-for-all-development-sandboxes.md)). The parent device's T3 server is not a prerequisite: the acceptance test stops it before exercising launch and cancellation.
4. **T3 keeps three roles.** It is the enrollment probe and the T3Code link source, and it is the fallback for a device whose Tailscale IPv4 address is not known: test, refresh, install, remove, and OpenShell control use the saved T3 session until the device is connected through the scan. Test access also asks the Factory Backend, not just the Factory Host, for `/.well-known/t3/environment` over the device origin, records latency, and reports the direct or relayed route from the last scan; a failed path measurement never hides the separate command-access result.
5. **The T3Code link is the same authority, not a new one.** An enrolled device's saved T3 terminal can already run commands; minting a pairing link from it does not widen that boundary.

## Durable launch records

1. **A launch has an identity.** The dashboard sends a client-generated launch ID and receives a `started` event. `factory.db` keeps the record: device, status, phase, label, transport, redacted transcript, sandbox name and id, device port, response, error, and timestamps. A refresh can reopen the record or its stream.
2. **The transcript is redacted before storage.** Pairing tokens, bearer values, GitHub tokens and launch capabilities, and credential fields are replaced before a line is stored or shown. The transcript is capped for storage; terminal records older than 48 hours are pruned when a new launch starts.
3. **SSE replays and follows.** The stream emits `started`, `log`, `done`, `error`, or `cancelled`, replays what a refreshed dashboard missed, and follows the launch to its terminal state.
4. **Cancellation is explicit and cleans up.** `POST /api/sandbox-launches/{id}/cancel` marks the record `cancelling`, stops the current device command, waits for the sandbox name the worker recorded, and deletes the sandbox, its port forward, and its PID file over Tailscale SSH. Success settles on `cancelled`; an unreachable device settles on `cleanup_pending` with the reason. A finished launch is not cancellable — its sandbox is terminated from the Sandboxes list — and a cancelled worker never overwrites the terminal record.
5. **Sandbox Features still own the sandbox.** The launch record is not a second source of truth for a running OpenShell sandbox.

## Readiness and the policy boundary

- **Readiness is measured on the device.** The installer and the T3 probe report Linux x86_64, a running Docker daemon, the OpenShell CLI, Landlock, and Tailscale SSH, with the SSH capability read from the device's `tailscale status --json`. OpenShell readiness requires all of them. The dashboard names the missing item, and a launch refuses rather than silently falling back to T3.
- **The tailnet policy is the security boundary.** The recommended policy grants `tag:factory-host` only the T3 origin port on `tag:trusted-device`, grants tailnet members that same port so the operator's own client can open a generated T3Code link, and adds one `ssh` rule from `tag:factory-host` to `tag:trusted-device` as the T3 user. The example uses the default T3 port `3775`, `autogroup:member`, and `autogroup:nonroot`, and tells the operator to replace them with a narrower group, the actual port, and the device's T3 user. Grants add to ACLs and do not override them.
- **What a compromised host can and cannot do.** It can use its own node identity and the T3 sessions of devices the operator connected. It cannot use a phone's node key, read that device's other Tailscale traffic, change the tailnet policy, or reach an unconnected device.
- **Join proves a path; it does not authorize.** Membership grants no shell, T3 session, or installed Factory access. The Pairing URL exchange, the T3 user confirmation, and the install confirmation remain the authority.

## Approval, removal, and revocation

1. **Approval is explicit at each step.** The operator approves the named device and its T3 user in Connect, confirms the two access rows, and presses **Install access**. A tailnet that requires machine approval adds its own approval screen. The device generates its own SSH and encryption keys; only the public key reaches the Factory Host, and the reusable bundle is encrypted to the device's key ([ADR 0186](0186-trusted-devices-reach-the-factory-host-and-github.md)).
2. **The installed agent owns persistence and refresh.** **Test access** runs the agent's `status`; **Refresh access** fetches the current saved Connections again and re-applies them; an agent that reports another Factory's device id is refused and shown as **Agent bound to another Factory**.
3. **Removal is cleanup, not revocation.** **Remove installed access** revokes the device's key on the Factory Host first, then runs the agent's `remove` to delete the managed files and shell blocks; the record is deleted only after both succeed, so an offline device stays visible with its error and a retry action. The shared GitHub token and the device's T3 session are not revoked by removal: rotate the token in Connections, or revoke the T3 session on the device, when that is the intent.
4. **Cancellation is best-effort on a disappearing device.** A device that goes offline after the request leaves `cleanup_pending` visible; the operator can terminate the sandbox on the device or retry.
5. **Failures are visible and non-destructive.** A rejected credential, an unreachable host, or a failed install leaves the previous state in place and returns a safe message. No auth key, client secret, API token, pairing token, or SSH key appears in an error. The `AuthURL` is returned only through the authenticated dashboard, never logged, and never stored in an error message.

## Routes

| Method | Route | Purpose |
| :--- | :--- | :--- |
| GET | `/api/trusted-devices/tailscale` | Factory Host node state and the last netmap scan time |
| POST | `/api/trusted-devices/tailscale/host/install` | Install Tailscale with the official script |
| POST | `/api/trusted-devices/tailscale/host/login` | Start the host's browser sign-in and return `AuthURL` and state |
| POST | `/api/trusted-devices/tailscale/host/check` | Read the host's node and netmap peers over SSH |
| POST | `/api/trusted-devices/tailscale/host/join` | Advanced auth-key join over SSH standard input |
| POST | `/api/trusted-devices/tailscale/scan` | List the host's visible netmap peers and their Trusted Device linkage |
| POST | `/api/trusted-devices/tailscale/connect` | Mint the scanned device's enrollment Pairing URL over Tailscale SSH, then probe it |
| POST | `/api/trusted-devices/{device_id}/t3-links` | Mint a single-use 24-hour T3Code link for the operator's own client |
| POST | `/api/trusted-devices/probe` | Exchange a Pairing URL, with an optional `tailscale_device_id`, and create a pending device |
| POST | `/api/trusted-devices/{device_id}/install` | Install access through the device agent |
| POST | `/api/trusted-devices/{device_id}/test` | Run the device agent's status and path measurement |
| POST | `/api/trusted-devices/{device_id}/refresh` | Re-apply the current saved Connections |
| DELETE | `/api/trusted-devices/{device_id}` | Dismiss a pending device, or remove installed access and the host key |
| POST | `/api/sandboxes/stream` | Start a tracked OpenShell launch; SSE `started`, `log`, `done`, `error`, `cancelled` |
| GET | `/api/sandbox-launches/{id}` | Read the durable record and its redacted transcript |
| GET | `/api/sandbox-launches/{id}/stream` | Replay the transcript and follow the launch |
| POST | `/api/sandbox-launches/{id}/cancel` | Stop the launch and clean up what it created |
| GET | `/api/sandbox-launches/active` | List launches that have not reached a terminal state |

All management routes remain behind the dashboard Basic gate and return `Cache-Control: no-store`. The device delivery routes (`/api/device-access/*`) authenticate with the device's own install or client token instead, and Caddy routes them directly to the Factory Backend.

## Considered Options

- **Treat tailnet membership as authorization.** Rejected. Any tailnet member could then run commands on any other device, bypassing the scoped T3 session and the operator's install confirmation.
- **Use a Tailscale OAuth app for sign-in.** Rejected. It needs an admin API token and an app client secret before the first sign-in, adds a public callback route, and returns only a single-use auth key; it gives no read scope for inventory.
- **Keep the read-only OAuth client for inventory.** Rejected. The host netmap already supplies the fields the scan needs, and removing the client removes a stored Tailscale credential from the Factory Host.
- **Require a tag on every host.** Rejected as the default. A tailnet may not define tags, and requiring one would block the one-click path; the untagged warning and the policy example make the safe configuration visible.
- **Keep pending-approval and shared-in devices in the list.** Rejected. They are not connectable, and listing them is why the API client existed.
- **Keep pasting the Pairing URL as the normal path.** Rejected. It makes the operator switch to the device before the dashboard can identify it, and the dashboard already knows the device from the netmap. It remains the fallback.
- **Use the T3 HTTP pairing endpoint for T3Code.** Rejected because it issues a one-hour link; the CLI is the only current way to request the agreed 24-hour lifetime.
- **Use `t3 pair --tailscale` with Tailscale Serve HTTPS.** Rejected. The Serve URL uses MagicDNS, which the Factory Backend container does not resolve, and the Factory Host joins with `--accept-dns=false`; moving the URL to the scanned Tailscale IPv4 over the verified plain-HTTP path avoids both a DNS dependency and a new TLS trust path.
- **Store an SSH key for the device.** Rejected. It adds a long-lived credential and a cleanup path; Tailscale SSH is already gated by the operator's tailnet identity and policy.
- **Store a generated T3Code link in `factory.db`.** Rejected. It is a short-lived credential; the device's own T3 state is the authority and a fresh link is one click away.
- **Keep the T3 terminal transport for launches and stream its output.** Rejected. T3 has no cancellation operation for a running command, and the transport depends on the parent device's T3 server. Writing progress to a file and reading it afterwards was also rejected: that is the quiet launch the change replaced.
- **Keep launch state only in the browser.** Rejected. A refresh would lose the transcript and the ability to cancel, while the backend already owns `factory.db`.
- **Treat Tailscale SSH as optional readiness.** Rejected. It would show a device as ready and then fail on the transport the operator selected.

## Consequences

- Setup needs one browser consent and no copied Tailscale credential. A browser-joined host is user-owned unless tagged; its node key expires on the tailnet's schedule (180 days by default), and the connected view shows the expiry.
- The scan is the host's view. A scoped policy intentionally hides personal devices; a permissive default policy shows them, which the untagged warning explains.
- A device must enable Tailscale SSH (`sudo tailscale set --ssh`), carry a tag or identity the policy permits, and allow the Factory Host as the T3 user. Until then OpenShell readiness is false with that reason, and test, refresh, install, and remove still use the saved T3 session.
- The parent device's T3 server can be stopped while an OpenShell sandbox runs; the sandbox's own T3 server is still how the operator codes inside it.
- Launch records, including redacted logs, are retained for 48 hours; the record is not a second source of truth for a running sandbox.
- Cancellation is best-effort on a device that goes offline after the request. `cleanup_pending` is visible and the operator can remove the sandbox on the device or retry termination.
- A device that cannot run Tailscale SSH, does not expose the `t3` CLI to the T3 user, or does not accept LAN and tailnet connections still needs the manual Pairing URL fallback. A device with a custom T3 data directory can be connected and managed, but its T3Code link must be created on the device.
- Enabling LAN mode with `t3 up --lan` restarts the device's T3 service and can stop running agent turns; the operator owns that step.
- Two Tailscale SSH paths exist by design: Connect mints a Pairing URL, and the command transport runs device commands. They share the target address and user rules; merging them is optional cleanup, not a requirement of this decision.
- Tailscale can improve responsiveness when it establishes a direct path and falls back to an encrypted relay otherwise. It does not raise either machine's internet bandwidth, and the dashboard reports the observed route rather than promising a speed change.
- Live evidence recorded on 2026-12-12 on a registered Linux Trusted Device: Tailscale SSH enabled and approved; the published environment image pulled cold in 172s and a warm launch reused the cache in 21.1s; T3 Code 0.1.15 started in the sandbox with the correct Workstation Context; cancellation during the image pull settled `cancelled` in 8.9s and during sandbox creation in 8.0s, leaving no sandbox, container, forward, or PID file; a warm launch finished in 10.6s while the parent device's T3 server was paused; the durable record and SSE replay were exercised through the API. The dashboard controls are covered by the dashboard test suite and were not opened in a live browser.
