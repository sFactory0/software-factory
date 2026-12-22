# Tailscale provider networking: agreed design

**Status:** Product decisions accepted through Q20 on November 30, 2026. Not implemented or live-verified. Working baseline: `origin/main` at `51a3d4d`.

## Purpose and scope

One operator connects one tailnet to Software Factory and selects their Android phone as the **Preferred Egress Gateway**. The phone is normally on and accompanies the operator outside; home Wi-Fi and mobile-carrier egress are both acceptable. This is preferred-device egress, not a promise of a fixed residential IP, larger subscription allowance, or protection from provider enforcement.

Route Claude/Codex provider connections, including applicable Factory Host login exchanges, token refresh, quota checks, Quota Refresher, and Writing Model operations. Keep Git, package downloads, deployments, other providers, T3 Connect, and sandbox management on their existing paths. Browser-side authorization remains on the operator's browser connection.

Retain native Claude/Codex authentication and the existing exclusive Profile Pool claims. Provider credentials remain in their assigned Modal profile volumes; neither the phone nor a transport proxy needs a copy of provider OAuth. CLIProxyAPI and its centralized provider-account management are deferred.

## Paths and routing policy

The preferred sandbox path is native provider process → sandbox-local HTTP CONNECT proxy → Tailscale → Android exit node → provider. The Factory Host is not an obligatory hop on this path. The precise proxy implementation and pinned-runtime compatibility remain to be verified.

For sandbox provider connections, the fallback order is **phone → Factory Host/VPS → default Modal networking**. The last path must remain usable when the Factory Host is unavailable. Factory Host provider calls use **phone → VPS direct**; they do not acquire a Modal relay.

Expose three sandbox modes:

- **Prefer phone:** use the preferred gateway, with the agreed fallback chain.
- **Use VPS:** select Factory Host egress, with Modal direct as the remaining sandbox fallback if that path is unavailable.
- **Use Modal directly:** bypass the managed provider egress path.

Factory Settings has a separate selector for host-side provider operations, using the routes available to the host. Changing it does not change running sandbox modes. Both host and newly launched sandboxes default to Prefer phone after setup is verified. Existing sandboxes require an explicit enable/change action.

Routing mode, applied policy, and observed active route are separate states. Enrollment failure must not appear as successful phone routing. A recent egress probe describes one path at one time, not every later provider operation.

## Failure, recovery, and switching

Fallback is automatic for route/connectivity failure, not provider authentication errors, policy denials, quota exhaustion, or model capacity errors. Determine path health through bounded end-to-end probes and connection outcomes, rather than tailnet presence alone.

After selecting a working fallback, retain it until the operator explicitly changes the route or requests return to the phone. Background probes may update availability observations without automatically returning traffic to the preferred gateway. Persist sufficient state to avoid inadvertently returning to the phone after a backend restart.

Normal dashboard changes affect new connections while existing connections drain. Reused HTTP/2 or WebSocket connections may continue carrying operations on the previous route; show Switching until observations justify completion. An explicit immediate-disconnect action may close old connections and interrupt responses. Do not transparently replay opaque inference requests after ambiguous interruption; supported retries belong to the native client.

Switching provider routes does not disable Tailscale membership or unlink T3 Connect. The existing T3 Code Android app → T3 Connect → sandbox access path remains independent of provider routing. This does not guarantee access during a separate Modal, phone-network, or T3 Connect outage.

## Enrollment, identity, and lifecycle

Factory Settings configures one tailnet. Reusable, narrowly scoped automation authority stays on the Factory Host in private credential storage; dashboard responses redact it. The backend issues a restricted, temporary enrollment credential for each sandbox. Every sandbox has a unique node identity. Factory Host has a separate identity for its own provider traffic.

Phone enrollment, exit-node advertisement, and administrative approval are explicit device setup steps. A browser login to Factory Dashboard does not configure the phone's Tailscale app. Select and verify the intended phone rather than infer a gateway from the browser's network location.

Give sandbox nodes only the intended gateway/internet and designated fallback access; avoid broad LAN or unrelated tailnet access. Exact tags, API scopes, and access policy are implementation details to verify against the current account and required inventory/cleanup operations.

Do not bake reusable enrollment authority or live Tailscale node identity into images or Filesystem Snapshots. Snapshot clones receive fresh identities and current managed routing configuration before providers start. Clean up temporary enrollment material after use.

On termination, remove only the sandbox's recorded managed registration, retry failed cleanup, and reconcile registrations left behind after abrupt loss. Never remove the phone or unrelated tailnet nodes. Show pending cleanup instead of claiming success prematurely.

If enrollment fails after bounded retries, finish creating the sandbox on Modal direct egress, with a visible routing-setup warning and an explicit retry action. Do not block sandbox access, silently buy capacity, or claim that preferred routing is ready.

## Sandbox selection and routing mode

Routing is a Development Sandbox property shared by its Factory Apps. Record the configured routing mode in the Sandbox Features that launch selection filters on (see [ADR 0121](../adr/0121-explicit-sandbox-selection-replaces-prime-sandbox.md)). If a running sandbox's mode differs from the one requested, the operator selects a matching sandbox or launches a new one instead of silently changing the shared one. Compare configured mode, not a temporary observed fallback route.

An explicit routing change on a Development Sandbox applies to every workspace sharing that sandbox; the dashboard should make that scope visible.

## History and disconnection

Retain connection-level route observations for **five days**. Record source sandbox or Factory Host, selected gateway, route, fallback reason, and timestamps. Separate probes, failed attempts, and established connections. Do not collect prompts, responses, provider credentials, authorization headers, or sensitive query strings. Connection counts are not model-request or quota counts.

Disconnecting Factory from Tailscale first switches managed provider traffic to its available direct route and drains existing managed connections. Then remove Factory-managed registrations and forget enrollment credentials. Leave the phone's enrollment, unrelated devices, and T3 Connect untouched. Preserve history only for the agreed five-day retention period.

If cleanup fails, show **Disconnect pending**, retain only the authority necessary to finish it, and retry. Global revocation of the operator's Tailscale OAuth client is a separate admin action, not a side effect of disconnecting Factory.

## Technical verification before relying on this design

These are engineering gates, not additional product decisions:

1. Verify the actual Android phone forwards with screen off and under battery management; measure sustained operation and battery/thermal impact. Test Wi-Fi-to-cellular transitions and loss/recovery. Device power-on alone does not prove exit-node availability.
2. Verify userspace HTTP proxy and exit-node behavior in both Standard and VM Sandboxes, including DNS, IPv4/IPv6, HTTPS, and the pinned Claude/Codex streaming and WebSocket transports.
3. Prove provider-only routing. Per-provider environment variables can reach tool subprocesses; use an explicit provider-destination policy and test that unrelated traffic and T3 Connect retain their paths. A stable localhost proxy endpoint is the candidate seam for switching policy without repeatedly editing provider environments.
4. Cover Factory Host native subprocesses and HTTP clients explicitly. Some Codex login/quota subprocesses construct restricted environments, so a global proxy variable alone is insufficient.
5. Verify phone failure → VPS and VPS failure → Modal with bounded timing, healthy-stream draining, immediate disconnect, native-client reconnect, manual return, and no opaque-request replay. Verify final direct fallback when the shared host/proxy is unavailable.
6. Verify fresh and snapshot launches, sandbox selection by routing mode, enrollment rejection, termination cleanup, backend restarts, pending disconnect, and five-day history expiry.
7. Check the actual tailnet's tagged-resource and ephemeral-resource allowances and API behavior; do not infer unlimited automated sandbox capacity from unlimited personal devices.

If a gate exposes a product trade-off, reopen that specific decision. The current design does not claim these paths work in a deployed factory yet.

## Evidence and recovery material

- [Theo's recommendation and provider documentation](home-egress-theo.md).
- [CLIProxyAPI comparison](home-egress-cli-proxy.md).
- [Android, credentials, and T3 Connect findings](home-egress-android.md).
- [PR #153 recovery findings](home-egress-pr-153.md). Its old automatic-return and 30-day-history assumptions are superseded here; its unrelated T3 runtime changes are excluded.
- [Architecture decision](../adr/0122-provider-egress-through-preferred-android-gateway.md).

The design interview is complete. This document records agreed behavior and verification needs; no implementation, deployment, provider sign-in, or live tailnet configuration has been performed as part of it.
