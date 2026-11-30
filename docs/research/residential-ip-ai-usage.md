# Residential IPs and coding-subscription usage

Researched **2026-11-30**. Scope: Theo Browne's claim and public evidence for Claude Code/Codex **subscription** traffic from home versus VPS/datacenter networks. Documentation review and first-person reports; no account or network experiment was performed.

## Finding

**Theo does recommend a home/residential egress, primarily to avoid suspicious sign-ins, auth trouble, and bans. I could not verify that he demonstrated a larger subscription allowance for residential IPs.** Public reports show that changing routes can restore access in some cases, including a recent Codex quota-state discrepancy. They also show failures that persist on residential IPs and a Claude feature that worked from a datacenter but failed from home. These observations do not establish a general quota multiplier, guaranteed benefit, or provider policy favoring residential IPs. Sources and distinctions follow.

## Theo's original sources

- **Primary written source:** [Theo's CLIProxyAPI hub guide](https://gist.github.com/t3dotgg/59a521d2ee8d70aaf90e280c175072af), especially “First: you need an always-online machine.” He recommends concentrating traffic on one home computer, “ideally one residential IP address,” and advises against signing into Claude Code or Codex on VPSs, particularly Claude Code. His explanation concerns datacenter sign-in scrutiny and apparent account sharing/resale. He explicitly presents this as personal experience and acknowledges ban risk. The guide provides no controlled home-versus-VPS allowance measurement.
- **Original video located:** [“If you have a Claude sub, watch this” — Theo, published October 1, 2026](https://www.youtube.com/watch?v=D8PikZ1KhUo), linked by the guide itself. The relevant segment begins around [13:35](https://www.youtube.com/watch?v=D8PikZ1KhUo&t=815s). A [third-party transcript mirror](https://youtube-distilled.com/watch/D8PikZ1KhUo) places his VPS warning there and describes concern about sign-ins and requests from known server IPs. **Limitation:** YouTube's accessible page did not expose captions; this timestamp/wording was cross-checked against the written guide, not independently verified by listening. The transcript mirror is a discovery aid, not independent corroboration.

## How widely does this advice circulate?

It is recognizable advice in the coding-agent/self-hosting community, but public search results are not a representative survey. Theo's guide has visible community stars and forks, and the separate [t3code-proxy project](https://github.com/rune-gh/t3code-proxy) explicitly implements his home-hub approach. Those demonstrate circulation and adoption, not independent proof. The firsthand reports below provide independent observations, including both supporting and conflicting cases. There is no basis here for calling the stronger claim of systematically larger residential quotas an industry consensus.

## Independent first-person evidence

These are reports by users, not provider-confirmed explanations. Dates are the reports' dates. Multiple comments by one person are one observation, not independent replication.

| Evidence | Reported observation | What it establishes and does not establish |
| --- | --- | --- |
| **Supports residential access benefit:** realmehmetali, July 19, [Codex #11735, reproduction](https://github.com/openai/codex/issues/11735#issuecomment-5013617397) and [follow-up](https://github.com/openai/codex/issues/11735#issuecomment-5013927334) | Same ChatGPT account/model and pinned CLI version succeeded on macOS residential egress but produced zero-token stream disconnects on Linux VPSs in two regions. Direct OpenAI API worked on the VPS. Moving the app-server to the residential host and tunneling its transport restored successful calls. | Stronger than an unsupported claim: versions and account were controlled. Still changes OS/host/path and cannot identify an intentional IP policy. **Streaming/access failure, not an exhausted account allowance.** |
| **Supports route-sensitive quota state:** iemdikey, November 25, [Codex #63977](https://github.com/openai/codex/issues/63977) | One process read the usage endpoint with the same token, workspace, headers and destination IPv4: PC route reported allowance remaining; routing through a VPS reported exhausted allowance; returning to PC restored the first reading. Repeated near-simultaneously. Official VPS CLI also showed exhaustion; an earlier third-party inference call received `usage_limit_reached`. | This goes beyond a generic 403/429: both allowance and reset date differed. **No residential-IP classification was established, no inference was done during that A/B read, and origin IP and serving edge changed together.** Could be routing/accounting inconsistency. No provider explanation found. |
| **Independent replication of that discrepancy:** dorlow, November 26, [#63977 comment](https://github.com/openai/codex/issues/63977#issuecomment-7200839219) | Same physical French server, Codex binary, account and credentials: exhausted directly, quota available and interactive CLI working through the user's Canadian PC. No reset redeemed. | Supports a practically meaningful route effect. Region/edge also changed; does not isolate residential status. Another [commenter on the same issue](https://github.com/openai/codex/issues/63977#issuecomment-7210055708) reported inconsistent quota on browser refresh without intentionally changing route, supporting a possible backend-state bug. |
| **Supports datacenter feature-blocking:** ae13-abcgen, July 17, [Claude Code #78594](https://github.com/anthropics/claude-code/issues/78594) | Max subscriber's VPS received Cloudflare 403 with `cf-mitigated: challenge` on `claude.ai`; normal inference/API-host access reportedly worked, but Remote Control session creation failed. | Concrete edge-challenge evidence. **A feature-specific access problem, not reduced model quota.** Closed by inactivity automation, not a provider finding that all datacenter IPs are prohibited. |
| **Contradicts a universal residential fix:** ZhmAAA, October 12, [Codex #53307](https://github.com/openai/codex/issues/53307) | Pro user had remaining usage but repeated `server_overloaded`. Switching Singapore proxy egress to a static US residential IP, then restarting, did not help. | Residential egress did not cure this capacity error. Does not test quota consumption rates. |
| **Opposite result for a Claude feature:** Shchepotin, November 13, [Claude Code #108679 A/B test](https://github.com/anthropics/claude-code/issues/108679#issuecomment-6851233939) | Same Mac/login repeatedly failed to pair the Chrome bridge from Ukrainian home ISP but paired from a Ukrainian datacenter VPN and a German VPN. | Network-specific filtering can favor a datacenter address over a home address. **Browser-bridge 403, not inference metering.** |
| **Client/proxy bug confounder:** Tentoxa, May 6, [OmniRoute discussion #1995](https://github.com/cheaper-inference/OmniRoute/discussions/1995) | Max accounts showed full allowance but requests returned 429 both from VPS and residential/static/ISP proxies. Project maintainer later attributed false exhausted-account marking to OAuth-refresh handling, fixed in v3.8.0. | Demonstrates that a proxy's “quota exhausted” classification can be its own bug. Residential routing did not fix this case; it is not evidence about official clients' quota policy. |

## Provider documentation: separate the mechanisms

- **Subscription allowance:** Anthropic describes limits as plan/account budgets affected by conversation length/complexity, model, features and effort; Claude product surfaces share the budget. Its published factors do not promise extra allowance for home IPs. [Claude usage/length limits](https://support.claude.com/en/articles/11647753-how-do-usage-and-length-limits-work). OpenAI similarly ties Codex limits to the signed-in plan and exposes the active allowance/reset in the usage dashboard or CLI `/status`; its pricing documentation treats API-key use separately. [Codex with a ChatGPT plan](https://help.openai.com/en/articles/11369540-using-codex-with-your-chatgpt-plan), [pricing](https://learn.chatgpt.com/docs/pricing).
- **Temporary throttling versus exhausted quota:** Claude Code explicitly distinguishes a short-lived server throttle from a plan limit using unified-quota headers, and warns that a stray `ANTHROPIC_API_KEY` can select API billing instead of the subscription. A bare **429 is insufficient to diagnose subscription exhaustion**. [Claude Code error reference](https://code.claude.com/docs/en/errors#server-is-temporarily-limiting-requests).
- **Capacity:** OpenAI contributor etraut-openai states that Codex's “Selected model is at capacity” reflects insufficient model capacity in the region, rather than exhausted usage or account rate limiting. This explanation concerns that error, not every failed request. [Original maintainer comment, May 12](https://github.com/openai/codex/issues/19583#issuecomment-4428341559).
- **IP/access enforcement:** OpenAI documents Cloudflare IP blocks and VPN-related suspicious-activity triggers, separately from plan allowance. This is general access troubleshooting, not a Codex residential-IP quota policy. [OpenAI blocked-error guidance](https://help.openai.com/en/articles/7967834-why-am-i-getting-sorry-you-have-been-blocked-error).
- **API billing/limits:** Anthropic's API limits are organization/workspace limits with usage tiers, requests/tokens per time interval, and spending caps. Claude Code's costs page distinguishes subscription seats from Console/cloud-provider token billing. Calling an endpoint on `api.anthropic.com`, or seeing “API Error” in Claude Code, does not itself identify the billing mode. [API rate limits](https://platform.claude.com/docs/en/api/rate-limits), [Claude Code costs](https://code.claude.com/docs/en/costs). Likewise, the successful direct API control in Codex #11735 is a separate product path, not evidence of subscription allowance on a VPS.

## What remains unverified

No controlled benchmark measuring extra completed work/tokens per subscription allowance solely from changing residential versus datacenter IP; no numerical benefit; no published provider rule allocating larger subscription quotas to residential networks; no proof that IP class caused the recent Codex accounting discrepancy. The original video was located, but the stronger attributed claim (“home IPs get more usage”) was not established in Theo's written explanation. Account history, region/edge, client/auth mode, workload, concurrency, caching, timing and service incidents remain confounders.

For a proposed home-egress setup, the supported expectation is **a possible reliability/access improvement for particular networks**, with an unresolved possibility of route-sensitive quota bugs. It should not be represented as purchasing or unlocking a larger plan allowance. This note does not validate a Modal/Tailscale implementation or recommend account pooling.


## Routing Modal agents through your home connection

The required direction is **Modal sandbox → Tailscale → home exit node → provider**. If the local computer instead uses Modal as its exit node, providers see Modal's datacenter address. Merely connecting devices to a tailnet does not reroute public internet requests. [Tailscale exit-node model](https://tailscale.com/docs/features/exit-nodes).

This is an optional connectivity experiment, not a demonstrated quota increase. No infrastructure was changed or tailnet authenticated during this investigation.

### 1. Make an always-on home computer an exit node

Install Tailscale and join your tailnet. On macOS or Windows, advertise an exit node through the app; macOS calls this **Exit Node → Run Exit Node**. Keep the machine awake and connected to home broadband, without an upstream commercial VPN. [Platform instructions](https://tailscale.com/docs/features/exit-nodes?tab=macos), [availability caveats](https://tailscale.com/docs/features/exit-nodes/troubleshooting).

On Linux, after installation and login, enable forwarding and advertise the node:

```bash
echo 'net.ipv4.ip_forward = 1' | sudo tee -a /etc/sysctl.d/99-tailscale.conf
echo 'net.ipv6.conf.all.forwarding = 1' | sudo tee -a /etc/sysctl.d/99-tailscale.conf
sudo sysctl -p /etc/sysctl.d/99-tailscale.conf
sudo tailscale set --advertise-exit-node
tailscale ip -4
```

Approve **Use as exit node** in the Tailscale admin console's machine route settings. Note the home's Tailscale address, such as `100.x.y.z`. If your tailnet has a restrictive policy, authorize the sandbox identity to reach internet destinations through exit nodes, for example a grant to `autogroup:internet` on TCP 443; permission to reach the home device itself is different. [Configuration and grants](https://tailscale.com/docs/features/exit-nodes/configure).

### 2. Run a userspace Tailscale daemon in each Modal sandbox

Use a current Tailscale release. Modal publishes an official userspace integration; it avoids requiring a kernel tunnel device or privileged networking. Tailscale's userspace mode exposes explicit SOCKS/HTTP proxies rather than transparently routing every application. [Modal example](https://modal.com/docs/examples/modal_tailscale), [userspace documentation](https://tailscale.com/docs/concepts/userspace-networking).

Install Tailscale in the sandbox image, or for a manual experiment in an existing sandbox:

```bash
curl -fsSL https://tailscale.com/install.sh | sh
```

Create an ephemeral, suitably scoped auth key for the sandbox. A reusable key is useful for many fresh sandboxes; protect it as a credential. Inject it through the existing secret mechanism rather than baking it into an image. The following example assumes it has been securely written to `/run/secrets/tailscale-authkey`. Tailscale supports the `file:` auth-key syntax. [CLI source](https://github.com/tailscale/tailscale/blob/main/cmd/tailscale/cli/up.go).

Run this before launching agents. Replace the exit-node placeholder with your home device's Tailscale IPv4 address. Use a fresh sandbox without a previously started daemon on this socket.

```bash
tailscaled \
  --tun=userspace-networking \
  --state=mem: \
  --socket=/tmp/factory-tailscaled.sock \
  --outbound-http-proxy-listen=127.0.0.1:1055 \
  >/tmp/factory-tailscaled.log 2>&1 &

for attempt in $(seq 1 50); do
  test -S /tmp/factory-tailscaled.sock && break
  sleep 0.1
done
test -S /tmp/factory-tailscaled.sock || {
  echo "Tailscale socket did not become ready" >&2
  exit 1
}

tailscale --socket=/tmp/factory-tailscaled.sock up \
  --auth-key=file:/run/secrets/tailscale-authkey \
  --hostname="factory-$(hostname)" \
  --accept-dns=false \
  --exit-node=100.x.y.z
```

The memory-only state avoids reusing a persisted node identity from a filesystem snapshot. Reauthenticate at each fresh daemon start; supervise the daemon in a permanent integration. A localhost listener keeps the proxy inside the sandbox. [Daemon flags and state behavior](https://tailscale.com/docs/reference/tailscaled). The userspace exit-node proxy path was implemented in Tailscale years ago; selecting an exit node alone still does not capture applications that ignore the proxy. [Maintainer explanation](https://github.com/tailscale/tailscale/issues/1970).

### 3. Give the actual agent process the proxy environment

In the sandbox shell that will launch the agent:

```bash
export HTTP_PROXY=http://127.0.0.1:1055
export HTTPS_PROXY="$HTTP_PROXY"
export http_proxy="$HTTP_PROXY"
export https_proxy="$HTTP_PROXY"
export NO_PROXY=localhost,127.0.0.1,::1
export no_proxy="$NO_PROXY"

claude
# Or run: codex
```

Use an **HTTP CONNECT proxy** for Claude Code: its documentation explicitly says SOCKS proxies are unsupported. HTTPS still uses end-to-end TLS to the provider through the tunnel. [Claude proxy documentation](https://code.claude.com/docs/en/network-config).

Codex's current source supports environment proxy routing for HTTP and secure WebSocket requests. Exact behavior depends on the installed version and effective proxy configuration; verify actual model requests as well as curl. [Codex outbound proxy source](https://github.com/openai/codex/blob/main/codex-rs/http-client/src/outbound_proxy.rs), [transport policy](https://github.com/openai/codex/blob/main/codex-rs/http-client/README.md).

For this repository, the T3 server starts in [startup.sh](../../sandboxes/shared/startup.sh), currently around line 1336. A durable integration must start the daemon, join the tailnet, verify egress, and supply the proxy environment **before that server starts**, so provider children inherit it. Setting variables in an unrelated terminal does not update the environment of an already-running T3 process. Apply the same reasoning separately to any Factory Host quota/login workers whose requests you also want routed. Hosted provider-side tools are outside this local routing.

### 4. Verify egress separately from quota

On the home computer:

```bash
curl --noproxy '*' -fsS https://api.ipify.org
```

Inside the sandbox:

```bash
# Explicit proxy; an empty bypass list ensures NO_PROXY cannot skip it.
curl --noproxy '' --proxy http://127.0.0.1:1055 -fsS https://api.ipify.org

# Direct sandbox egress, for comparison.
curl --noproxy '*' -fsS https://api.ipify.org
```

The proxied IPv4 should match the home connection's public IPv4. Curl checks routing only, not whether a particular installed agent honors the proxy. Confirm an actual Claude/Codex request uses it; when appropriate, briefly making the local proxy unavailable should cause a fresh request configured to use it to fail. Avoid logging authorization headers or content.

To test the quota claim, compare the same account and model with equivalent fresh-context tasks, effort, concurrency, and cache conditions, across repeated windows without a reset between the two halves of a comparison. Record account allowance consumed and exact error bodies/headers. A Cloudflare/IP block disappearing while the account usage meter behaves the same is a connectivity improvement. It is not evidence of a larger allowance.

This setup depends on home power, connectivity, and the home computer staying awake, and adds a network hop. It preserves official client authentication; it does not require Theo's separate subscription-pooling/API-translation hub. No live end-to-end verification has been performed because no home exit node or tailnet credentials were supplied.

