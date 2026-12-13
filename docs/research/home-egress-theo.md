# Theo Browne on residential egress for Claude Code and Codex

The completed interview is consolidated in the [agreed networking design](tailscale-networking-design.md) and [ADR 0122](../adr/0122-provider-egress-through-preferred-android-gateway.md). The research and interview history below provide context; the consolidated design controls if earlier wording differs.

## Finding

The video is [“If you have a Claude sub, watch this” by Theo - t3․gg](https://www.youtube.com/watch?v=D8PikZ1KhUo). YouTube's embedded metadata gives its publication time as `2026-10-01T18:58:48-07:00` (October 2 UTC). Its description frames the topic as maximizing subscription usage. A reliable transcript could not be retrieved directly from YouTube; exact spoken wording and timestamps remain unverified.

There is now a stronger first-party source: [Theo's CLIProxyAPI hub guide](https://gist.github.com/t3dotgg/59a521d2ee8d70aaf90e280c175072af) explicitly links this video and describes his configuration. Accounts authenticate on an always-on home machine running CLIProxyAPI; other machines access its API endpoint over Tailscale. He recommends residential egress and explicitly acknowledges account-ban risk. This is an application gateway with centralized authentication, distinct from simply selecting a Tailscale exit node. The guide verifies his recommendation without relying on third-party video summaries.

## What official documentation establishes

- Anthropic says Claude Code is available through qualifying Claude subscriptions, and that consumer terms apply when using Claude Code with Free, Pro, or Max accounts ([Anthropic consumer-terms update](https://www.anthropic.com/news/updates-to-our-consumer-terms)). Anthropic's public supported-regions policy constrains where users may be physically located; it does not recommend residential IP routing as a Claude Code subscription requirement ([Supported Regions Policy](https://www.anthropic.com/legal/supported-regions)). The official materials reviewed do not state that home/residential egress is required or endorsed, nor do they document that residential IP avoids enforcement.
- OpenAI says Codex is included with ChatGPT plans subject to plan limits, and Codex Cloud runs on OpenAI-managed computers with configurable network access ([Codex with your ChatGPT plan](https://help.openai.com/en/articles/11369540-using-codex-with-your-chatgpt-plan), [Codex Cloud](https://help.openai.com/en/articles/20001545-using-codex-cloud)). This supports that remote/cloud Codex use is an official product path; the docs reviewed do not prescribe residential egress. This does not establish that every third-party arrangement for reusing a personal subscription is supported.

## Attribution and limits

The claim that residential routing lowers account-enforcement risk is therefore **Theo's operational advice/anecdotal risk assessment**, not a requirement or recommendation verified in the official documents above. Official docs' silence does not prove providers never consider IP reputation or location signals. Codex Cloud establishes an official remote product path, not blanket approval for third-party subscription gateways. Anthropic's supported-regions rules concern actual user location, so routing through a home IP would not itself change a user's physical location or eligibility.

## Factory-specific findings

- Working baseline updated at the operator's request from `83d59d6` to `origin/main` commit `51a3d4d` by fast-forward, preserving this session's uncommitted design notes. Subsequent implementation should build on this baseline.
- The operator confirmed personal use with their own accounts and home connection, and preferred home egress for supported sessions while preserving provider limits and access rules. Native Claude/Codex sign-ins are retained; CLIProxyAPI adoption is deferred. Routing covers provider traffic, including applicable host-side login, refresh, and quota calls, rather than Git, package downloads, or deployments.
- Availability takes priority over maintaining a residential source address: the accepted fallback preference for sandbox provider connections is **home → Factory Host/VPS egress → default Modal networking**. The operator explicitly accepts non-home egress during outages. The third tier must remain available independently of the Factory Host, not depend on a proxy hosted there.
- The operator accepted keeping sandbox management/access independent of provider routing, and using connectivity failures rather than authentication/quota responses as fallback triggers. They use the T3 Code Android app through the factory's existing T3 Connect integration; preserve that access path.
- The operator accepted automatic fallback with manual return to the preferred gateway (Q8). Retain the working fallback route until explicitly changed, rather than automatically moving provider traffic back to home after recovery.
- The operator accepted per-sandbox dashboard controls for Prefer home, Use VPS, and Use Modal directly (Q10), normally affecting new connections, with an explicit option to interrupt existing ones. Keep these separate from Tailscale enrollment and T3 Connect access. Labels may need to change if the preferred gateway is a travelling Android phone.
- The operator accepted Android as the Preferred Egress Gateway (Q11), subject to device-specific feasibility verification. The computer is powered off at night; the phone stays on and accompanies the operator outside. Changing between home Wi-Fi and carrier egress is explicitly accepted. The general fallback order is therefore **preferred phone → Factory Host/VPS → default Modal networking**, rather than requiring a home source address.
- The operator accepted direct sandbox-to-phone Tailscale connectivity, without requiring a Factory Host relay in the preferred path (Q12). The Factory Host remains a separate fallback egress.
- The operator accepted one configured tailnet with backend-managed enrollment (Q13). Reusable enrollment authority stays on Factory Host; each new sandbox receives only a restricted temporary enrollment credential and its own identity.
- After configuration, new sandboxes default to Prefer phone (Q14). Existing running sandboxes change only through an explicit dashboard action.
- On sandbox termination, remove only that sandbox's recorded Tailscale registration, retry failed cleanup, and leave the phone and unrelated devices untouched (Q15). Snapshot restores get fresh identities.
- If Tailscale enrollment fails after bounded retries, finish sandbox creation with Modal direct egress, a visible routing-setup warning, and an explicit retry action (Q16).
- Retain connection-level routing history for **five days**, including route, fallback reason, and timestamps, without prompts, responses, or credentials (Q17). This replaces the older PR's 30-day proposal; connection counts must not be presented as inference-request counts.
- Factory Settings controls host-side provider routing separately from per-sandbox controls (Q18). Prefer phone is the initial default; changing host routing does not silently change running sandboxes.
- Builder Workspaces sharing a Development Sandbox share its configured routing mode. A request for a different mode must select a matching running sandbox or launch a new one instead of changing the shared one (Q19).
- Disconnect Factory by switching managed provider traffic to direct, draining connections, removing its own registrations, and forgetting enrollment credentials; leave the phone, unrelated devices, and T3 Connect intact (Q20). Cleanup failures retain a visible Disconnect pending state and only the authority needed to finish cleanup.
- There is no production Tailscale integration in the factory. The bundled Modal Tailscale example demonstrates Functions joining a tailnet, not a verified Development Sandbox integration.
- Provider traffic originates in both places: T3 Code's Claude/Codex processes run inside Development Sandboxes, while login, quota, and Issue Draft writing can run on the Factory Host. See [ADR 0111](../adr/0111-factory-host-backend-and-sqlite-state.md), [ADR 0204](../adr/0204-provider-sign-ins-share-one-lifecycle-and-storage-contract.md), and [ADR 0115](../adr/0115-unified-writing-model-and-default-repository.md). Covering sandbox requests alone would leave host-originated provider requests on a different egress path.
- Factory Settings currently contain the Writing Model and Default Repository. A Tailscale connection UI would be new functionality, with network enrollment, route selection, and verified egress treated as separate states.
- The operator requested inspection of the abandoned mixed-scope [PR #153](https://github.com/YoungMahesh/software-factory/pull/153). [Recovery findings](home-egress-pr-153.md) preserve its useful sources and integration mechanics. Its executable changes concern T3 runtime/delegation defaults, not Tailscale routing; its automatic return-to-home rule conflicts with this session's manual-return decision. No changes were imported from, or made to, the PR.

## Network facts and candidate design

[Tailscale exit-node selection](https://tailscale.com/docs/features/exit-nodes/use) is explicit per device; joining a tailnet alone does not redirect internet traffic. [Userspace networking](https://tailscale.com/docs/concepts/userspace-networking) exposes application proxies without requiring a TUN interface. [Modal's official example](https://modal.com/docs/examples/modal_tailscale) uses that proxy approach. Its applicability to the factory's Standard and VM Sandbox launchers still needs a focused live verification.

[Claude Code's network documentation](https://code.claude.com/docs/en/network-config) supports HTTP/HTTPS proxy variables and explicitly excludes SOCKS proxies. A shared solution should therefore support HTTP CONNECT rather than rely solely on SOCKS. Validate the factory's pinned Codex version with both streaming HTTP and WebSockets; HTTP success alone does not establish complete transport coverage.

Agreed direction: retain native provider authentication and limit the new routing to provider traffic. A provider-scoped CONNECT proxy over Tailscale, preserving end-to-end provider TLS, is the candidate mechanism. CLIProxyAPI, which also changes authentication ownership and API routing, is deferred; see [the tool research](home-egress-cli-proxy.md). Sandboxes should connect directly to the phone over Tailscale; the Factory Host/VPS is a separate fallback, not an obligatory hop in the preferred path.

Settled access and failure boundaries:

- Keep T3 Code access (including its T3 Connect tunnel), Cloudflare ingress, Factory Backend access, and other sandbox management connections outside the provider-routing dependency. Home egress failure should not itself disconnect sandbox access, even before provider fallback occurs. This preserves management access during a gateway outage; it does not promise access through an actual Modal or ingress outage.
- Fall back on route/connectivity failures, not provider authentication errors, policy denials, or quota responses. Implementation constraint: do not retry a possibly accepted inference request through another route without native-client retry or deduplication guarantees; a failed stream may already have consumed quota.

Agreed routing controls and remaining proposals:

- Automatically fall back when connectivity fails, but retain the working fallback until the operator requests a return to home. Background health checks can report home availability without moving live provider traffic back and forth. Expose the active route, reason, and manual controls in the dashboard.
- A dashboard control should bypass the provider egress path rather than disconnect all sandbox Tailscale networking or unlink T3 Connect. Graceful changes apply to new connections; an immediate change may interrupt streams and requires native-client recovery rather than blind replay.
- Sandbox processes can use Modal's default networking as the final tier. Factory Host processes use the preferred phone then their own VPS egress, with a separate selector confirmed in Q18; a Modal relay for host processes is outside the agreed design.
- Native Codex/Claude OAuth remains on the assigned Modal profile volumes, mounted into the sandbox. A home or Android gateway forwards encrypted provider connections and needs Tailscale credentials, not a copy of provider OAuth. This differs from CLIProxyAPI's credential-owning application gateway. See [the snapshot storage reference](../architecture/snapshots.md) and [profile lifecycle](../guides/ai-tooling.md).

Product questions are complete. Engineering validation remains for route-transition timing, exact enrollment scopes, plan capacity, the independent fallback mechanism, and actual Android/provider transport behavior. [ADR 0122](../adr/0122-provider-egress-through-preferred-android-gateway.md) records the accepted direction; the [consolidated design](tailscale-networking-design.md) defines the behavior to validate. No networking implementation or live configuration has been performed.

## Sources and uncertainty

- [Original YouTube video](https://www.youtube.com/watch?v=D8PikZ1KhUo) — title, creator, publication metadata and description; direct captions were not retrievable.
- [Theo's own setup guide](https://gist.github.com/t3dotgg/59a521d2ee8d70aaf90e280c175072af) — first-party confirmation of his home hub and Tailscale recommendation.
- [Anthropic consumer-terms update](https://www.anthropic.com/news/updates-to-our-consumer-terms) — Claude Code under Free/Pro/Max consumer accounts.
- [Anthropic Supported Regions Policy](https://www.anthropic.com/legal/supported-regions) — geographic availability.
- [OpenAI: Using Codex with your ChatGPT plan](https://help.openai.com/en/articles/11369540-using-codex-with-your-chatgpt-plan) and [Using Codex Cloud](https://help.openai.com/en/articles/20001545-using-codex-cloud) — subscription access and managed cloud execution.

This is a point-in-time review (November 30, 2026). The YouTube transcript was unavailable through the sources reviewed, and provider policies can change.
