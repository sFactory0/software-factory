# Tailscale Scans and Connect for Trusted Devices

**Status**: Accepted; implementation present; decisions 2 and 3 amended by [ADR 0193](0193-tailscale-browser-sign-in-and-host-netmap-scans.md); decision 5 and the Tailscale SSH rejection amended by [ADR 0195](0195-tailscale-ssh-connect-and-device-t3code-links.md); live tailnet verification pending. Extends [ADR 0186](0186-trusted-devices-reach-the-factory-host-and-github.md) and builds on [ADR 0185](0185-factory-host-connection-in-the-factory-dashboard.md) and [ADR 0130](0130-host-configuration-in-the-factory-dashboard.md).

> **Amendment (ADR 0193, 2026-12-12):** The Factory Host now joins through its own browser sign-in and the scan reads the host's Tailscale netmap, so Factory stores no auth key or OAuth client. Decisions 2 and 3 below remain as the original record; see ADR 0193 for the current contract, the tag guidance, and the security boundary.

> **Amendment (ADR 0195, 2026-12-12):** Connect now mints the scanned device's enrollment Pairing URL over Tailscale SSH instead of requiring a pasted URL, and the rejection of Tailscale SSH below is superseded for that setup path. Installed devices also offer a **T3Code** action that mints a separate 24-hour link from the saved session. See ADR 0195 for the prerequisites, routes, and the current security boundary.

Finding a computer for **Factory Settings → Devices** currently starts on that computer: the operator opens T3 Code, creates a Pairing URL, and pastes it into the Dashboard. The Factory Host may already share a Tailscale tailnet with the computer, but the Dashboard does not know which devices exist or whether the Factory Host can reach them. The operator asked for one place to join the Factory Host to Tailscale, scan the tailnet, and start a device's connection.

## Decisions

1. **Tailscale is the preferred device network, not a replacement for T3 authorization.** Joining a tailnet proves a network path. It does not grant a shell, a T3 session, or installed Factory access. The existing Pairing URL exchange and the explicit **Install access** confirmation remain the authority for command access.
2. **The Factory Host joins with a one-off auth key.** Guided setup installs Tailscale with its official install script when needed, then runs `tailscale up` over the saved Factory Host SSH connection with `--accept-routes=false` and `--accept-dns=false`. The auth key travels on SSH standard input into a mode-0600 temporary file and is never stored. The operator may name the node; the default is `software-factory`. An already-connected host is reported rather than re-enrolled.
3. **Scanning uses one read-only OAuth client.** The operator saves a Tailscale OAuth client ID and secret with `devices:core:read`. Factory stores them in `factory.db` mode 0600 and mints short-lived API tokens only when scanning. The Dashboard view exposes the client ID, a masked secret hint, the tailnet, and verification times, never the secret or an API token. Removing the connection forgets the client and leaves the Factory Host joined.
4. **Scanning grants nothing.** A scan lists device names, addresses, operating system, tags, owner, last seen, and readiness. Factory Host peers are read in the same SSH pass and mark a device reachable only when the Factory Host sees it online, with direct or relayed routing. A device already connected as a Trusted Device is marked connected; the Factory Host itself is marked and cannot be connected.
5. **Connect binds the scanned device to its T3 Pairing URL.** The operator still copies the one-time Pairing URL from T3 Code on the device, because T3 requires a credential minted on that device. Factory resolves the URL's origin (including a hosted `host=` parameter) and refuses it before contacting the device unless the origin names the scanned device's Tailscale address or MagicDNS name. The existing probe, compatibility checks, confirmation, and install then run unchanged, and the device record keeps its Tailscale identity.
6. **Connection health is measured where the agent runs.** **Test access** keeps running the installed device agent. For a Tailscale-linked device it also asks the Factory Backend, not just the Factory Host, for `/.well-known/t3/environment` over the device origin, records latency, and reports the direct or relayed route from the last Factory Host scan. A failed path measurement never hides the separate command-access result.
7. **Failure is visible and non-destructive.** A rejected OAuth client never replaces working credentials. An unreachable Factory Host leaves the inventory visible with the host error. A failed install or join leaves the previous state in place and returns a safe message; no auth key, client secret, API token, or pairing token appears in an error.

## Routes

| Method | Route | Purpose |
| --- | --- | --- |
| GET | `/api/trusted-devices/tailscale` | Saved client view, Factory Host state, last scan time |
| POST | `/api/trusted-devices/tailscale` | Verify and save the scoped OAuth client |
| DELETE | `/api/trusted-devices/tailscale` | Forget the API client; leave the host joined |
| POST | `/api/trusted-devices/tailscale/host/check` | Read the Factory Host's Tailscale state over SSH |
| POST | `/api/trusted-devices/tailscale/host/install` | Install Tailscale with the official script |
| POST | `/api/trusted-devices/tailscale/host/join` | Join the Factory Host with a one-off auth key |
| POST | `/api/trusted-devices/tailscale/scan` | List tailnet devices and their reachability |
| POST | `/api/trusted-devices/probe` | Extend the existing probe with an optional `tailscale_device_id` |

All management routes remain behind the Dashboard Basic gate and `Cache-Control: no-store`.

## Alternatives

- **Treat Tailscale membership as authorization.** Rejected: any tailnet member could then run commands on any other device, bypassing T3's scoped session and the operator's install confirmation.
- **Log in with a browser OAuth app instead of an OAuth client.** Deferred: Tailscale OAuth apps support the authorization-code flow for device provisioning, but the API client credentials flow gives the read-only inventory scope this feature needs with fewer moving parts. The setup links to the Tailscale console and can adopt a browser flow later without changing the stored connection contract.
- **Use Tailscale SSH for Factory access.** Rejected for now: it requires a device-side `--ssh` flag and tailnet ACL changes, and it would grant a shell outside T3's scoped, revocable session.
- **Auto-enroll every scanned device.** Rejected: scanning must remain read-only, and T3 pairing credentials cannot be minted by Factory on another computer.

## Consequences

- The operator needs a Tailscale account, a host auth key, and a read-only OAuth client. The Dashboard explains each step and links to the console.
- The Factory Host gains a Tailscale node and a `tailscale0` interface. Existing plain-HTTP Tailscale pairing (the ADR 0186 amendment) continues to use the route check.
- `factory.db` holds the OAuth client secret. It is an operator-managed credential like the Factory Host private key and is protected the same way.
- Tailscale can improve responsiveness when it establishes a direct path, and falls back to an encrypted relay when it cannot. It does not raise either machine's internet bandwidth; the Dashboard reports the observed route rather than promising a speed change.
- The scan depends on the Factory Host connection and the Tailscale API being reachable. Both failures are shown without discarding the last known inventory.

## Verification

Python tests cover OAuth verification and replacement, secret-free views, host join command construction with the auth key on stdin, host status parsing, scan readiness and routing, origin-to-device matching before device contact, duplicate rejection, and the existing Trusted Device suite. Dashboard tests cover the status and scan schemas, the guided setup, and Connect only for ready, unconnected devices. Live verification remains operator-run: join a real Factory Host, scan a tailnet, connect a device through it, change the device's network, and confirm Test access still reports command health and the observed route.
