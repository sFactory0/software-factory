# Home Routing in the Factory Dashboard

Design interview started 2026-11-30 using `grill-with-docs`. This is a working design, not an implementation specification or an accepted architecture. Provider/IP evidence is in [the earlier investigation](residential-ip-ai-usage.md); primary-source integration findings are in [Tailscale integration facts](tailscale-integration-facts.md), with current plan constraints in [capacity limits](tailscale-capacity-limits.md).

## Current repository baseline

The user requested the latest `origin/main` before further design. This branch was fast-forwarded from `ac215ed` to `83d59d6`, preserving the earlier research note. The updated baseline includes [Profile Pool](../adr/0117-profile-pool-behind-provider-adapters.md), [Dashboard Domain Modules](../adr/0119-dashboard-domain-modules.md), and [Antigravity account management](../adr/0120-factory-dashboard-antigravity-login.md). Integration recommendations must use these current seams.

## Settled product decisions

1. One Factory owner and one tailnet per installation in the first version. Several named home exit devices are allowed. Separate users and their private tailnets are outside this initial scope.
2. Home Routing covers Claude/Codex provider traffic. Ordinary sandbox traffic should continue through Modal.
3. If home connectivity fails, use the ordinary direct route automatically rather than pausing affected agents. For a Development Sandbox, that fallback exits through Modal.
4. Retain route observations for later review, distinguishing traffic sent through home from traffic sent directly because home connectivity failed. Counting and retention are settled in item 9.
5. Include Factory Host Claude/Codex login, quota checks, Quota Refresher and Writing Model calls in Home Routing. A direct fallback for these calls exits through the Factory Host, not Modal, and must be labeled accordingly.
6. Once a home exit device has passed verification, enable Home Routing by default for new sandboxes with an on/off launch option. Existing running sandboxes remain unchanged until explicitly updated.
7. The header Home Routing switch is installation-wide for Factory Host provider calls and enrolled sandboxes, with a per-sandbox opt-out. Existing sandboxes join its scope only after an explicit enable action.
8. Route changes let active connections finish on their existing route. Show Switching until the old connections finish; provide a separate Disconnect now action when immediate interruption is intended.
9. The first version retains 30 days of honestly labeled connection history: Home, Direct by choice, Direct after home failure, and failures, identifying sandbox/Factory Host, selected device and timestamps. It does not claim exact inference-request counts.
10. Accept a one-time administrator setup, keeping reusable Tailscale enrollment authority on Factory Host. Each sandbox receives only a fresh temporary enrollment key and its own node identity.
11. Use one explicitly selected home exit device at a time. Switching between named devices is manual. Network failure falls back directly; successful recovery probes automatically restore the selected home path for new connections. Do not silently switch to a different home device.
12. Reuse a Prime Sandbox only when its Home Routing opt-in matches the requested launch option; otherwise create a compatible sandbox. Routing remains a sandbox property shared by its Builder Workspaces.
13. Automatically remove each sandbox's own recorded Tailscale node on termination and reconcile known stale sandbox nodes after crashes. Never remove home devices or unrelated tailnet nodes as part of that cleanup.
14. Disconnect Factory by switching managed traffic to direct, draining active connections, removing Factory's own connections and forgetting saved credentials. Retain route history for the agreed 30 days and leave the home setup intact. Global OAuth-client revocation remains a separate Tailscale admin-console action.
15. If Tailscale enrollment fails because of limits, credentials, an expired trial or persistent throttling, finish launching the sandbox with direct routing and a visible Home Routing setup failure. Bound retries and do not purchase additional capacity automatically.

These decisions came from the user's answers to Q1–Q14 (Q1–Q5 settled items 1–6; Q6–Q14 settled items 7–15). The user also requested verification of Tailscale capacity limits before committing to a practical sandbox allowance. The word **Home Routing** denotes the capability in the glossary; it does not assert that the implementation exists.

## Design tree

- Audience: one owner/tailnet — settled.
  - Connection setup and authorization — research supports an owner-configured OAuth client for unattended enrollment; proposal below.
  - Credential authority — host-only reusable credentials confirmed by Q9; temporary sandbox enrollment keys.
  - Several named exit devices — one manually selected device, direct fallback and automatic return after recovery confirmed by Q10.
  - Plan/resource capacity and burst enrollment — research complete; separate tagged-resource and ephemeral-minute budgets apply. Q14 confirms bounded retries followed by direct launch with a visible routing setup failure.
- Traffic: Claude/Codex provider traffic — settled.
  - Include Factory Host login, quota, refresher and Writing Model operations — settled yes.
  - Keep unrelated traffic direct — settled goal; routing boundary needs design.
  - Apply by default to new sandboxes after verification — settled yes, with per-launch opt-out.
  - Existing sandboxes — explicit enrollment only.
  - Prime Sandbox compatibility — routing opt-in must match (Q11).
  - Snapshot launches — fresh identity and current managed proxy settings required.
- Availability: direct fallback — settled.
  - Connection failure versus a provider error or an interrupted response — mechanics must be defined.
  - Return to the selected home device after recovery — settled by Q10; probe timing is an implementation detail to verify.
  - Accurate observations — connection counts rather than model-request counts settled by Q8.
  - History retention — 30 days settled; details panel shows route and transition state.
- Device lifecycle and trust:
  - Home desktop enrollment and verification — separate local setup and administrator approval required.
  - Fresh identity for each sandbox and restored clone — recommended by the identity/copy constraints.
  - Cleanup — remove only recorded managed sandbox nodes (Q12).
  - Disconnect — direct route, drain, detach Factory, forget credentials, retain home setup/history (Q13).
  - Revoked credentials — do not automatically reauthorize; show setup failure and allow reconnection. Existing authorized node connectivity must be observed separately from enrollment authority.
  - Device replacement — explicit selection and new egress verification; do not silently switch homes (Q10).
- Final shared understanding, accepted ADR if warranted, and implementation authorization — pending.

## Important factual constraints

The dashboard runs on the Factory Host. Opening it from a home browser does not give the backend control of the desktop's Tailscale daemon. Tailscale's documented exit-node setup requires installing/configuring the client on the device and advertising/approving it. A home designation must not be inferred from the fact that the operator opened the dashboard. [Exit-node setup](https://tailscale.com/docs/features/exit-nodes/configure).

The documented Tailscale OAuth-client integration uses a client ID/secret and the client-credentials grant to obtain API tokens. It is distinct from signing a person or a device into a tailnet. [OAuth clients](https://tailscale.com/docs/features/oauth-clients). Tailscale also documents **OAuth Apps** with a real authorization-code consent flow for user-owned device provisioning. That flow grants one device enrollment per consent, returns no refresh token and requires consent again for each additional device. Therefore a working dashboard consent button does not by itself grant ongoing unattended sandbox enrollment. [OAuth Apps device provisioning](https://tailscale.com/docs/features/oauth-apps/device-provisioning).

An HTTP CONNECT proxy blindly forwards bytes after a tunnel is established. With end-to-end TLS, it cannot count the encrypted HTTP requests or provider operations inside that tunnel. Reused connections and WebSocket sessions mean tunnel count and model-request count differ. [HTTP CONNECT semantics](https://www.rfc-editor.org/rfc/rfc9110.html#name-connect).

For the confirmed fallback policy, a proxy can choose a direct route when it cannot establish a home tunnel. An already established TLS/WebSocket stream cannot simply be moved to a different TCP connection. Reconnection should use the next viable route; the routing layer must not replay opaque inference data after an ambiguous interruption. The official client retains responsibility for its own supported retries. These are design implications of the tunnel model, not a claim that uninterrupted recovery has been demonstrated.

Counting and failure handling need an explicit boundary. The design must not label successful tunnel establishment as a successful inference request, nor treat a provider's authentication, quota, or capacity error as proof that home networking failed. Telemetry must avoid prompts, responses and credentials.

## Provisional architecture direction

These are recommendations to evaluate, not settled user decisions:

- Keep tailnet-management authority on the Factory Host. Give each sandbox only the authority needed to enroll itself and its own unique node identity. Do not mount a single shared Tailscale device-state volume into concurrent sandboxes or model a tailnet connection as an exclusively claimed Claude/Codex Profile.
- Separate a named Tailscale connection from its selectable home exit devices. Saving a friendly name does not establish a device, advertise an exit node, or verify its internet egress.
- Enroll and verify the home device once. Enroll sandboxes automatically during launch and report separate setup, tailnet-membership, exit-selection and route-verification outcomes.
- Put networking behind its own backend interface and dashboard domain module. Reuse existing state/auth/lifecycle patterns where appropriate; do not force networking into the Profile Pool's exclusive credential-claim semantics.
- Select the route at the intended provider boundary. Setting proxy variables globally on the T3 Code Server would also affect unrelated providers and potentially child tools. Verify the per-provider boundary and the behavior of shell/tool subprocesses before promising provider-only routing.
- Treat route selection, observed route and inferred network type as distinct. Connection telemetry can record a chosen home device and route; a public-IP check is an observation with a timestamp, not proof that every later request used a residential ISP.

No Factory deployment, Tailscale credential, network route, or running sandbox has been changed by this interview.

## Proposed dashboard setup and credential ownership

For the initial one-owner installation, recommend **Factory Settings → Home routing** with a guided setup:

1. **Connect a tailnet.** Set a friendly connection name and configure a tailnet-owned OAuth client once. Keep its client secret and API tokens on the Factory Host in private credential storage with redacted public responses. Do not send that reusable authority to sandboxes. A connection name identifies the saved setup; it does not prove that any home device exists.
2. **Prepare the home device.** Explain the local Tailscale installation/sign-in and exit-node advertisement, then link to the admin approval step. Show these steps independently; opening Factory Dashboard from the desktop cannot perform them. A “Sign in” button must not imply that the browser can configure its host device.
3. **Select and name a home device.** Let the owner identify the intended approved exit device, then verify an actual path from Factory Host. Display device identity and observed public egress with a timestamp. Do not infer that the network is residential from the friendly name, public IP alone or a Tailscale login.
4. **Enable the default.** After successful verification, offer the agreed default for new sandboxes. Each new sandbox gets a short-lived, single-use enrollment key minted for its launch, a unique ephemeral node and its own verification result. A host verification does not automatically verify all sandbox paths.
5. **Review operation.** The header opens routing details; settings manage connection/device replacement and credential recovery; sandbox details show enrollment and applied routing. The exact actions for forgetting a connection, revoking authority and terminating active tunnels remain a later decision branch.

Tailscale's OAuth-client credentials support ongoing API access, whereas OAuth Apps device provisioning consumes one user consent per enrolled device without a refresh token. Therefore the proposed experience includes a one-time administrator setup rather than claiming that one user login silently authorizes every future sandbox. [OAuth clients](https://tailscale.com/docs/features/oauth-clients), [OAuth Apps](https://tailscale.com/docs/features/oauth-apps/device-provisioning).

Use only the required enrollment tags and scopes. Device discovery and cleanup need additional device API permissions beyond creating enrollment keys; read-only discovery and write access should be considered separately. Home exit advertisement/approval can stay in the Tailscale admin console rather than granting Factory authority to change arbitrary routes or tailnet policy. The exact permissions must be checked against the desired dashboard actions before implementation.

This is a shared networking capability, so it should not acquire A/B/C Profile Pool claims or a shared Claude/Codex credential volume. The Factory Host needs its own node identity, separate from sandbox identities. A Filesystem Snapshot must not preserve reusable enrollment credentials or a node identity for a future clone; reset identity before restored agents start. In-memory node state is one candidate, with explicit credential-file cleanup as well. Routine sandbox termination should attempt logout, while ephemeral-node cleanup handles abrupt loss. [Ephemeral nodes](https://tailscale.com/docs/features/ephemeral-nodes).

## Header control proposal

The user proposed a header switch to make home-network use visible and allowed improvements to that idea. Keep **Home routing** as the control's label, with a separate observation of actual routing. Turning routing off should not sign devices out of Tailscale; membership, enrollment authority and provider egress have separate lifetimes.

The agreed control is installation-wide, independent of the header's Modal Profile filter. It gates Factory Host provider calls and sandboxes explicitly enrolled in Home Routing. A sandbox that opted out stays direct even when the installation switch is on. New sandboxes inherit the verified default already agreed above. Existing sandboxes join the control only after an explicit enable action; the header must show how many remain outside its scope. This reconciles the requested global control with the earlier decision not to update running sandboxes automatically. **Confirmed by Q6.**

Do not show an unconditional green “On” badge for distributed routing. Suggested display states are:

| Display | Meaning |
| --- | --- |
| Set up home routing | No usable home connection has been configured. |
| Off · Direct | Applied participants use direct routing for new connections. |
| Home available · verified at … | The selected device passed a recent egress probe; this does not prove every participant or later connection uses it. |
| Direct fallback | At least one participant used the direct route because its home path failed; identify the participant and reason. |
| Switching | Some participants have not acknowledged the desired setting, or connections still use the previous route. |
| Mixed | Participants have different observed routes; show home/direct/fallback and unenrolled participant counts. |
| Unknown · last seen … | Observations are missing or stale; preserve the last observation with its age. |

The details panel should identify the selected home device, each participant's desired and applied setting, current/last observed route, last verification time and any active connections on the previous route. A recent public-IP probe verifies one path at one instant. Neither tailnet membership nor an exit device being listed online is enough to label provider traffic as home-routed.

For a graceful switch, route newly established connections according to the new applied setting and let existing ones finish. A reused HTTP/2 or WebSocket connection can continue carrying operations, so the interface must not promise that every subsequent model request has switched. A separate **Disconnect now** action closes old connections, explicitly warning that responses may be interrupted. Do not label Off as fully applied until acknowledgments and remaining home connections justify it. **Confirmed by Q7.**

## Route-history proposal

Q8 confirmed 30 days of connection history, with categories **Home**, **Direct by choice**, and **Direct after home failure**, plus failed connection attempts. Record the source (sandbox or Factory Host operation), selected home device, timestamps, policy revision and bounded failure codes; do not capture prompts, responses, authorization headers or URL query strings. Home failures and successful direct fallback must remain distinguishable even if the fallback also fails.

The UI must call these **connections**, not model requests or quota usage. Count successful provider tunnels separately from connection attempts, probes and failure events. One tunnel can carry several operations, and one operation can open several tunnels. Exact request counts require additional supported client instrumentation and are not provided by this proxy proposal. **Counting scope and retention were confirmed by Q8.**

## Repository integration findings

Read-only inspection found no existing Home Routing implementation. The following seams support a proposal, not a verified networking integration:

- **T3 provider configuration:** the installed T3 0.1.11 bundle exposes per-instance `environment` name/value entries and provider `binaryPath`/`launchArgs`. It merges instance variables into the Codex app-server and Claude process environments. This avoids global T3 proxy variables, but the provider process can pass those variables to its shell/tool children. Exact child-environment filtering and live reload of settings were not verified.
- **Recommended routing boundary:** inject a stable localhost proxy address into Claude/Codex instances, then choose home versus direct by provider destination in that proxy. Non-provider destinations go direct even if a tool inherits proxy variables. Calls by a tool to the same recognized provider destination would share this routing policy. Unknown/new provider destinations must be visible as unclassified/direct rather than silently counted as home. This needs an explicit destination inventory, bypass tests, WebSocket tests and DNS/egress verification. Do not globally set proxy variables on the T3 server or Factory Backend.
- **Factory Host:** [`claude_login/_oauth.py`](../../sandboxes/sandbox/claude_login/_oauth.py) and [`quotas/_claude.py`](../../sandboxes/sandbox/quotas/_claude.py) call `httpx` directly; [`codex_login/_rpc.py`](../../sandboxes/sandbox/codex_login/_rpc.py) and [`quotas/_codex.py`](../../sandboxes/sandbox/quotas/_codex.py) build restricted subprocess environments that currently exclude proxy variables. Add explicit provider client/proxy and subprocess configuration at these boundaries. [`writing_model/_run.py`](../../sandboxes/sandbox/writing_model/_run.py) dispatches through the quota provider adapters, so those seams also cover host Writing Model work. Browser-side provider authorization stays on the operator's browser connection; Factory can control only its own backend exchanges.
- **Dashboard:** [`dashboard-shell.tsx`](../../dashboard/apps/web/components/dashboard-shell.tsx) owns the shared header. A Home Routing domain module can follow [ADR 0119](../adr/0119-dashboard-domain-modules.md) with its own settings/status, polling, mutations and stale-response guards. The existing Writing Model apply action does not update routing.
- **Prime Sandboxes:** [`apps/_pipeline.py`](../../sandboxes/sandbox/apps/_pipeline.py) can reuse a sandbox without re-running startup. The shared T3/provider configuration makes routing opt-in a sandbox property; Builder Workspaces sharing that sandbox cannot independently control the same proxy policy. Q11 confirmed that Prime compatibility must include this property; create a compatible sandbox when it differs rather than silently adopting the Prime's routing preference.
- **Snapshots:** [`_t3_snapshot.py`](../../sandboxes/sandbox/_t3_snapshot.py) resets T3 Connect identity, while [`startup.sh`](../../sandboxes/shared/startup.sh) reads retained T3 settings. A routing integration must independently clear old Tailscale identity/credentials and overwrite captured proxy settings before provider startup. Merely installing the fresh-launch path would leave restored sandboxes unsafe or misconfigured.

Dynamic routing should change the stable proxy's applied policy rather than require editing provider environment variables for each toggle. Switching between exit devices may require draining the old daemon/path before changing it, or keeping separate daemon generations while old connections finish; this remains an implementation verification gate for the confirmed graceful-switch behavior.

## Current interview frontier

Q1–Q14 are confirmed. The user then asked whether storing Tailscale credentials on a shared volume could avoid resource limits, by analogy with Codex Profiles. The distinction is recorded below; persistent shared device identity is not a capacity solution.

Capacity research found a resource-budget consideration rather than a demonstrated client-count blocker. Tailscale counts short-lived identities by a monthly minute pool, with nodes present at least four hours falling under standard tagged-device accounting. Fresh identity and automatic cleanup remain the recommendation. See the capacity note for source details and account-specific unknowns.

Display Factory-managed node counts, cleanup failures and a link to Tailscale's authoritative usage/billing console. Do not present local observations as exact whole-tailnet resource usage. Pending disconnect cleanup should have a visible result; if cleanup fails, report remaining nodes and allow admin-console removal before forgetting authority, or clearly explain the remaining ephemeral cleanup. No home device or shared OAuth client should be globally revoked as a side effect.

Final shared understanding remains pending. No implementation authorization has been requested or inferred from the header discussion.

## Credential persistence is separate from node capacity

The saved Factory Host OAuth-client credentials already remove the need for the owner to log in for every sandbox. The host requests enrollment keys automatically. An enrollment key is permission to join; each device still generates its own identity. A reusable auth key can enroll multiple devices, but those remain distinct nodes. Reusing that key therefore does not consolidate their resource usage. [Auth keys](https://tailscale.com/docs/features/access-control/auth-keys), [OAuth clients](https://tailscale.com/docs/features/oauth-clients).

Persisted node state is the identity of an already enrolled device. It can preserve that same device across a daemon/container restart, reducing registration churn, while applicable resource accounting continues. It is not a shared account-login profile. Sharing or copying it between simultaneously running sandboxes creates duplicate identities/Tailscale addresses and can disrupt connectivity. [Persistent container state](https://tailscale.com/docs/features/containers/docker/docker-params), [Duplicate-device troubleshooting](https://tailscale.com/docs/reference/troubleshooting/network-configuration/multiple-devices-same-100-x-ip-address).

The Codex analogy applies to avoiding repeated sign-in, not to removing provider allowance consumption. Likewise, saving Tailscale credentials does not remove node/resource accounting. A managed identity pool with strictly exclusive use could reduce repeated registration for sequential replacements, but still needs an identity for every simultaneous node and introduces lifecycle/lease complexity. It is not proposed for the first version.

A genuine alternative architecture is an authenticated provider gateway on Factory Host: sandboxes reach that gateway over their ordinary network connection, and only the gateway joins Tailscale to reach the home exit device. This consolidates real network clients rather than cloning identities, but adds a shared data-path dependency and an extra hop. Direct fallback at each sandbox must remain possible if the gateway is unavailable. This is an architecture inference, not an implemented or verified feature, and is outside the currently agreed per-sandbox enrollment design unless the owner chooses to reopen that decision.
