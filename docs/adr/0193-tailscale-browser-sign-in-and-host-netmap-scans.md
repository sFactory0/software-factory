# ADR 0193: Tailscale Browser Sign-In and Host Netmap Scans

**Status**: Accepted; implemented 2026-12-12; decision 4 amended by [ADR 0194](0194-tailscale-ssh-connect-and-device-t3code-links.md) (amends [ADR 0191](0191-tailscale-device-scans-and-connect.md) decisions 2 and 3; builds on [ADR 0185](0185-factory-host-connection-in-the-factory-dashboard.md) and [ADR 0186](0186-trusted-devices-reach-the-factory-host-and-github.md)).

> **Amendment (ADR 0194, 2026-12-12):** The recommended policy now grants `tag:factory-host` Tailscale SSH to `tag:trusted-device` as the T3 user, because Connect mints the enrollment Pairing URL on the device, and grants tailnet members the device's T3 origin port so the operator's own client can open a generated T3Code link. Scanning and listing still grant no access; see ADR 0194 for the current boundary.

ADR 0191 joined the Factory Host with a one-off auth key and listed devices with a read-only `devices:core:read` OAuth client. Both are operator-created Tailscale artifacts, so the guided setup asked for two credentials before it could list a device. Its live tailnet verification also remained operator-run.

Tailscale now has two browser flows. OAuth apps use an authorization-code grant, but an Owner or Admin must first create one through the API with an admin-scope token; its only provisioning scope is `auth_keys:create:once`, and the exchange returns a single-use auth key, not API read access. The host's own `tailscale up` login is simpler: it prints a login URL, the user signs in, and the daemon becomes `Running`. The daemon's `tailscale status --json` is also the complete inventory the feature needs: `Peer` for hostname, addresses, OS, tags, online state, last seen, direct or relayed path, and key expiry; `User` for owner login names; `CurrentTailnet` for the tailnet; and `AuthURL` and `BackendState` for sign-in.

## Decisions

1. **The Factory Host joins through its own browser sign-in.** Factory runs `tailscale up --hostname=… --accept-routes=false --accept-dns=false --timeout=12s` over the saved SSH connection, reads `AuthURL` from the following `tailscale status --json`, and shows a **Sign in to Tailscale** link in **Settings → Devices**. The operator signs in and approves the machine if the tailnet requires it. Factory never receives a node key or an auth key. An auth-key join remains an advanced fallback for tagged or automated enrollment, still sent on SSH standard input and never stored.
2. **The scan reads the Factory Host's netmap, not the Tailscale API.** `tailscale status --json` supplies the peers, owner, tags, addresses, online state, last-seen time, direct or relayed path, and key expiry. Factory stores no Tailscale API client and makes no Tailscale API request. Because the netmap is already policy-filtered, a scoped tailnet shows Factory only the devices the host may use. Pending-approval devices and devices shared into the tailnet are not listed; they are not connectable, and ADR 0191's API fields `authorized` and `clientVersion` are retired.
3. **A tag is optional but strongly recommended.** The sign-in form accepts a tag such as `tag:factory-host` and passes `--advertise-tags`. A tagged host has no user identity, does not expire by default, and is not shown personal devices merely because they belong to the same user. An untagged host still works, but the card warns that Tailscale treats it as one of the operator's devices and that the tailnet's default allow-all policy lets it reach them. The card offers a copyable scoped-grant example; Factory does not edit the tailnet policy.
4. **The security boundary is the tailnet policy.** The recommended policy grants `tag:factory-host` only the T3 origin port on `tag:trusted-device`, and grants `tag:trusted-device` SSH to the Factory Host. Personal devices stay user-owned and outside `tag:trusted-device`. The Factory Host advertises no routes and is not an exit node. A compromised host can use its own node identity and the T3 sessions of devices the operator connected; it cannot use a phone's node key, read the phone's other Tailscale traffic, change the tailnet policy, or reach an unconnected device.
5. **The retired OAuth client secret is removed.** The stored Tailscale state keeps the host node and its peer snapshot; the credentials record is deleted on the first view after upgrade. The `Tailscale Connection` and `Tailnet Scan` glossary terms describe the host node and its netmap instead of an API client.

## Routes

| Method | Route | Purpose |
| --- | --- | --- |
| GET | `/api/trusted-devices/tailscale` | Factory Host node state and the last netmap scan time |
| POST | `/api/trusted-devices/tailscale/host/login` | Start the host's browser sign-in and return `AuthURL` and state |
| POST | `/api/trusted-devices/tailscale/host/check` | Read the host's node and netmap peers over SSH |
| POST | `/api/trusted-devices/tailscale/host/install` | Install Tailscale with the official script |
| POST | `/api/trusted-devices/tailscale/host/join` | Advanced auth-key join over SSH standard input |
| POST | `/api/trusted-devices/tailscale/scan` | List the host's visible netmap peers and Trusted Device linkage |

The routes removed from ADR 0191 are the OAuth client save and delete routes. All management routes remain behind the Dashboard Basic gate and `Cache-Control: no-store`.

## Alternatives

- **Use a Tailscale OAuth app for sign-in.** Rejected. It needs an admin API token and an app client secret before the first sign-in, adds a public callback route, and returns only a single-use auth key. It does not give the API read scope the old scan used.
- **Keep the read-only OAuth client for inventory.** Rejected. The host netmap already provides the fields the scan uses, and removing the client removes a stored Tailscale credential from the Factory Host.
- **Require a tag on every host.** Rejected as the default. A tailnet may not define tags, and requiring one would block the one-click path. The untagged warning and policy example make the safe configuration visible without making setup impossible.
- **Keep pending-approval and shared devices in the list.** Rejected. Those devices are not connectable, and listing them is the reason the API client existed.
- **Treat tailnet membership as authorization.** Rejected in ADR 0191 decision 1 and unchanged here. Join proves a path; the Pairing URL exchange and the install confirmation still grant access.

## Consequences

- The guided setup needs one browser consent and no copied Tailscale credential. The auth-key path remains available for operators who need a tagged key before the host can sign in.
- A browser-joined host is user-owned unless tagged. Its node key expires on the tailnet's schedule (180 days by default); the connected view shows the expiry. A tagged host does not expire by default.
- The scan is the host's view. A scoped policy intentionally hides personal devices, and a permissive default policy shows them; the untagged warning explains the difference.
- The `AuthURL` is a short-lived login link. It is returned only through the authenticated Dashboard, never logged, and never stored in an error message.
- Live tailnet verification remains operator-run: sign in a real Factory Host, approve it if required, scan, Connect a device, change its network, and confirm Test access.

## Verification

- `sandboxes/tests/test_trusted_devices/test_tailscale.py` covers the browser login command without an auth key or secret, auth-URL and tag parsing, netmap scan statuses, host self-row marking, pairing-URL matching from the host peers, the auth-key fallback, and removal of a legacy OAuth client secret.
- Route tests keep every management route behind the Dashboard Basic gate and `Cache-Control: no-store`, and cover the login route's host-connection refusal.
- Dashboard tests cover the status and scan schemas, the sign-in link, the missing-tag warning, and Connect visibility for online, unconnected devices.
- Live verification remains operator-run, as recorded above.
