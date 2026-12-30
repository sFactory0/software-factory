# Android phone as home egress for Factory sandboxes

**Reviewed:** November 30, 2026

## Initial platform assessment

An Android phone can be advertised as a Tailscale exit node, and another tailnet device can route its public internet traffic through it. That makes the phone's current upstream connection the onward path: on home Wi-Fi this is normally the home ISP connection; on cellular it is the carrier's connection (often behind carrier NAT). The destination sees the phone's exit path's public egress address, not the remote sandbox's Modal address. This is a viable experiment, but not a dependable always-on home gateway.

Prefer a small always-on Linux device at home for routine provider egress. Tailscale documents Android exit nodes as userspace-routed, still undergoing optimization, potentially too slow for many use cases, and recommends external power for extended use. A phone also depends on Android/OEM background behavior, remaining online, and whichever network is currently active. Android supports only one active VPN service per user/profile; another VPN app may displace Tailscale. These constraints make the phone useful as an optional fallback or prototype, not a stable primary gateway. A Linux gateway is the better candidate for sustained availability and throughput; the user still needs to handle power, internet, and key expiry there.

## Operator constraints and revised recommendation

The operator subsequently clarified that their computer is powered off at night, while their everyday Android phone stays on and travels with them. They accepted Android as the Preferred Egress Gateway, including changes between home Wi-Fi and carrier egress (Q11). An always-on Linux gateway remains a general performance alternative, but the existing computer does not meet the availability requirement. Proceed with Android as the design target, subject to device-specific feasibility verification.

On a typical home IPv4 network, NAT lets the computer and phone share the router's public IPv4 address despite having separate local addresses. [Cloudflare's NAT explanation](https://blog.cloudflare.com/multi-user-ip-address-detection/) describes this sharing. Exact address equality is not guaranteed: IPv6 can give devices distinct public addresses, and separate VPNs or upstream paths can change observed egress. The actual provider route should be measured rather than inferred from Wi-Fi membership alone.

A phone leaving home follows the active mobile or Wi-Fi network; retaining the same Tailscale node identity does not retain the same public source IP. Manual return after fallback prevents the factory from repeatedly changing routes, but cannot prevent the phone's underlying network from changing. Validate screen-off/background operation, Wi-Fi-to-cellular transitions, battery/thermal cost, and the pinned provider transports before relying on the phone for unattended sessions. No such live trial has been authorized or performed yet.

## What Tailscale supports

Tailscale's Android app supports both advertising the Android device as an exit node and selecting an available exit node on another Android device. The admin must approve the advertised route, and custom ACL/grant policies must permit public internet destinations. Exit-node selection is explicit per client. The client can check its observed public IP to confirm routing.

An Android phone acting as the gateway forwards through its active upstream network. Thus Wi-Fi normally exits through the home router/ISP; cellular exits through the carrier path, and could show a carrier public/NAT address. Changing from Wi-Fi to mobile data can change the apparent egress address and connectivity characteristics. Tailscale's core guarantee is that the exit-node public address is shown to the client; the Wi-Fi-versus-cellular distinction follows from ordinary IP forwarding and the selected upstream interface, not a Tailscale promise of a fixed home IP.

Android's VPN system allows only one active VPN connection per user/profile. The Tailscale app uses that VPN facility, so a consumer VPN or another VPN-based filtering app can conflict or replace it. Tailscale also documents that other VPN products can conflict with its routing configuration. Avoid assuming that Tailscale can coexist with a second full-device VPN.

## T3 Connect is not the proxy path

The upstream [T3 Connect relay README](https://github.com/pingdotgg/t3code/blob/main/infra/relay/README.md) describes it as a control plane for environment discovery, link records, and connection credentials. It says normal client API and WebSocket traffic goes directly to the selected environment after connection. The [T3 Connect architecture note](https://github.com/pingdotgg/t3code/blob/main/docs/internals/t3-connect.md) likewise says clients use the environment tunnel hostname after bootstrap; the relay does not proxy normal HTTP or WebSocket sessions. T3 Connect is therefore remote access/control transport, not a generic outbound Internet gateway, HTTP CONNECT proxy, or setting that makes sandbox provider requests originate from the phone.

The local Factory integration agrees: [ADR 0114](../adr/0114-factory-dashboard-t3-connect.md) says the Factory Host retains T3 Connect account OAuth credentials and gives a sandbox a scoped environment credential and relay configuration. Its T3 Connect protocol code calls Clerk device authorization/token endpoints and the relay for link management. That is distinct from traffic generated by Claude Code or Codex.

Tailscale does offer a separate userspace networking mode for constrained runtimes: `tailscaled` can expose SOCKS5 and/or an HTTP proxy for applications in the same runtime. This is a proxy client access pattern, not the Android exit-node feature. Tailscale's docs say HTTP proxying covers HTTP and HTTPS and SOCKS5 is more general; the [Claude Code network configuration](https://code.claude.com/docs/en/network-config) supports HTTP/HTTPS proxies and explicitly excludes SOCKS. For Claude, an HTTP proxy is the relevant documented interface. Whether the factory's pinned Codex client and Modal Standard/VM launchers can use the exact proxy mode reliably has not been live-tested here. A gateway exposed to the sandbox would also need narrow tailnet access and must not grant broad home-LAN access unintentionally.

## Credentials remain separate from packet routing

The factory's provider sign-ins are not stored in T3 Connect. Codex and Claude Sign-ins are held in the Factory Host's store ([sign-in store](../../sandboxes/sandbox/sign_ins/)), and a sandbox that leases one receives credential files staged directly inside the sandbox at the provider's primary or numbered home ([Modal Sign-ins](../../sandboxes/sandbox/modal_signins/)). The files are saved back before controlled termination and the lease is released only after the sandbox stops; no Modal working Volume is used ([ADR 0214](../adr/0214-sign-ins-are-held-on-the-factory-host-and-leased.md)). The T3 Connect account token is separately retained by the Factory Host per ADR 0114, with only scoped connection credentials/configuration passed to the sandbox.

So routing a provider request through a phone changes its network path/source IP; it does not move, replace, or expose the Claude/Codex authentication files. Native provider authentication can remain in the sandbox's staged credential files whether requests use Modal's default egress, a Tailscale HTTP proxy, or an exit node. This separation does not itself decide provider policy or guarantee a particular account outcome.

## Sources and limits

- [Tailscale exit nodes](https://tailscale.com/docs/features/exit-nodes) — Android setup, per-device selection, observed egress, userspace limitations, and power recommendation.
- [Tailscale exit-node troubleshooting](https://tailscale.com/docs/features/exit-nodes/troubleshooting) — relative performance and platform notes.
- [Android VPN service API](https://developer.android.com/develop/connectivity/vpn) — one active VPN service per user/profile.
- [Tailscale other VPNs FAQ](https://tailscale.com/docs/reference/faq/other-vpns) — routing conflicts and exit-node incompatibility with other VPNs.
- [Tailscale userspace networking](https://tailscale.com/docs/concepts/userspace-networking) — SOCKS5 and HTTP proxy modes.
- [T3 Connect relay README](https://github.com/pingdotgg/t3code/blob/main/infra/relay/README.md) and [architecture](https://github.com/pingdotgg/t3code/blob/main/docs/internals/t3-connect.md) — relay boundaries.
- [Claude Code network configuration](https://code.claude.com/docs/en/network-config) — supported proxy configuration.

No test or live-network experiment was run. Android vendor power management varies by device, so exact background persistence on the user's phone remains unverified. Fixed residential egress also requires the phone to remain on home Wi-Fi; the mobile carrier path is not equivalent to home egress.
