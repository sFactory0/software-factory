# ADR 0195: Tailscale SSH Connect and Trusted Device T3Code Links

**Status**: Accepted; implementation present; live tailnet verification pending (amends decision 5 and the Tailscale SSH rejection of [ADR 0191](0191-tailscale-device-scans-and-connect.md), and decision 4 of [ADR 0193](0193-tailscale-browser-sign-in-and-host-netmap-scans.md); builds on [ADR 0186](0186-trusted-devices-reach-the-factory-host-and-github.md) and [ADR 0168](0168-the-factory-host-runs-its-own-t3-code-server.md)).

ADR 0191 made the operator copy a Pairing URL from the device into **Factory Settings → Devices**, and it rejected Tailscale SSH because that would grant a shell outside T3's scoped session. The Factory Host itself already mints 24-hour Pairing URLs on request. The operator asked for the same experience for a Trusted Device reached over the tailnet: connect it from the scanned-device list, then obtain a link for the operator's own T3 client.

## Decisions

1. **Connect mints the enrollment Pairing URL over Tailscale SSH.** The operator chooses a scanned, online Tailscale device, confirms the operating-system user that runs T3 Code, and clicks **Connect device**. The Factory Backend runs, on the Factory Host over the saved host connection, `ssh <user>@<tailnet address>` followed by `t3 pair --base-dir "${T3CODE_HOME:-$HOME/.t3}" --ttl 24h --label 'Factory Enrollment'`. T3 Code must already accept LAN and tailnet connections (`t3 up --lan`, or `t3 serve --lan`), so the command prints a plain-HTTP Pairing URL for the device's own network address. Factory keeps that URL's port and token, replaces the host with the peer's scanned Tailscale IPv4 address, and consumes the result in the same action through the existing probe, version and tool checks, and **Install access** confirmation. The device-generated URL is never shown or stored.
2. **Tailscale SSH is a narrow, operator-approved setup path.** The device must carry `tag:trusted-device`, run `tailscale set --ssh`, and be allowed by the tailnet policy to accept `tag:factory-host` as the T3 user. Factory stores no SSH key for the device; Tailscale authenticates the Factory Host's node. The install script, device agent, and later management still run through T3's scoped session. A manually pasted Pairing URL remains the fallback, including for devices that cannot run Tailscale SSH.
3. **The T3Code button mints a separate 24-hour link from the saved session.** After enrollment, each installed Trusted Device offers **T3Code**, which asks its saved T3 terminal session to run `t3 auth pairing create --base-dir "${T3CODE_HOME:-$HOME/.t3}" --ttl 24h --label 'Trusted Device Pairing' --base-url <device origin> --json`. Factory builds the URL from the device's stored origin and returns it for copying. The link is single-use, valid for 24 hours, minted only when requested, and is never saved in `factory.db`. The T3Code CLI is therefore a device prerequisite; the T3 HTTP pairing endpoint is not used because it issues a one-hour link.
4. **Scanning still grants nothing, and Connect remains explicit.** A scan lists peers; selecting **Connect** and confirming the T3 user is the access decision. Factory refuses the Factory Host itself, offline or expired peers, a second connection for the same peer before minting an unused credential, and a loopback-only or HTTPS Pairing URL that cannot be moved to the verified Tailscale route.
5. **The tailnet policy carries all three paths.** The recommended policy grants `tag:factory-host` the device's T3 origin port, grants tailnet members the same port so the operator's own T3 client can open a generated link, and adds an `ssh` rule from `tag:factory-host` to `tag:trusted-device`. The example uses the default T3 port `3775`, `autogroup:member`, and `autogroup:nonroot`, and tells the operator to replace them with a narrower group, the actual port, and the device's T3 user. The Factory Host still advertises no routes and is not an exit node.

## Routes

| Method | Route | Purpose |
| --- | --- | --- |
| POST | `/api/trusted-devices/tailscale/connect` | Mint the scanned device's enrollment Pairing URL over Tailscale SSH, then probe it |
| POST | `/api/trusted-devices/{device_id}/t3-links` | Mint a single-use 24-hour T3Code link for the operator's own client |

Both remain behind the Dashboard Basic gate and return `Cache-Control: no-store`.

## Alternatives

- **Keep pasting the Pairing URL.** Rejected for the normal path. It makes the operator switch to the device before the Dashboard can even identify it, and the Dashboard already knows the device from the netmap.
- **Use the T3 HTTP pairing endpoint for the T3Code button.** Rejected because it issues a one-hour link. The CLI is the only current way to request the agreed 24-hour lifetime.
- **Use `t3 pair --tailscale` with Tailscale Serve HTTPS.** Rejected. The Serve URL uses MagicDNS, which the Factory Backend container does not resolve, and the Factory Host joins with `--accept-dns=false`. Moving the pairing URL to the scanned Tailscale IPv4 over the existing verified plain-HTTP path avoids both a DNS dependency and a new TLS trust path.
- **Store an SSH key on the device for Factory.** Rejected. It adds a long-lived credential and cleanup path; Tailscale SSH is already gated by the operator's tailnet identity and policy.
- **Auto-enroll every scanned device.** Rejected. The scan stays read-only; Connect and the T3 user confirmation remain explicit.
- **Store generated T3Code links in `factory.db`.** Rejected. They are short-lived credentials; the device's own T3 state is the authority, and the Dashboard mints a fresh link on request.

## Consequences

- A device that cannot run Tailscale SSH, does not expose the `t3` CLI to the T3 user, or does not accept LAN/tailnet connections still needs the manual Pairing URL fallback. The Dashboard states these prerequisites beside the Connect form. The T3Code action reads the default `~/.t3` data directory (or `T3CODE_HOME` when the remote shell provides it); a device with a custom data directory can still be connected and managed, but its T3Code link must be created on the device.
- Enabling LAN mode with `t3 up --lan` restarts the T3 Code service and can stop running agent turns. The operator owns that setup step; Connect does not silently restart the device's service.
- The Factory Host uses the device's non-root user for the pairing command. Root or check-mode SSH policies are not suitable for automatic Connect and must be relaxed to an `accept` rule for the Factory Host.
- Enrolled devices gain a second access path: T3 terminal access (already required for install, test, refresh, and removal) can mint a pairing link. That is the same authority as the existing terminal, not a new privilege boundary.
- A generated T3Code link is displayed once in the Dashboard and is not retrievable later; generating another link is one click.

## Verification

- Python tests cover the Tailscale SSH command and marker handling, peer and user validation, moving a LAN Pairing URL to the peer's Tailscale address, loopback and HTTPS refusal, the refusal of an already linked peer, the 24-hour CLI command, output parsing, saved-session updates, missing-CLI and offline errors, and both authenticated routes returning `no-store`.
- Dashboard tests cover the Connect form without a pasted URL, the T3Code button, the link modal, and the API request bodies.
- Live verification remains operator-run: enable Tailscale SSH and LAN/tailnet connections on a real Linux device, permit the Factory Host in the tailnet policy, Connect from the scan, install access, generate a T3Code link, and open it in a second T3 client. Repeat with the manual Pairing URL fallback.
