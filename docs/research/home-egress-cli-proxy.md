# CLIProxyAPI compared with home egress

## Identification and attribution

The tool Theo describes is **CLIProxyAPI**, the self-hosted service in [`router-for-me/CLIProxyAPI`](https://github.com/router-for-me/CLIProxyAPI). His first-party guide links the exact [video](https://www.youtube.com/watch?v=D8PikZ1KhUo), identifies the upstream project, and describes his own routing customization. This verifies his setup, not authorship of upstream CLIProxyAPI. A maintained public release of his particular fork was not established in this review. Direct YouTube captions remained unavailable. [Theo's setup guide](https://gist.github.com/t3dotgg/59a521d2ee8d70aaf90e280c175072af)

“VibeProxy” is a different project: a client/UI based on CLIProxyAPI, not the underlying proxy Theo's guide installs. The upstream CLIProxyAPI README lists VibeProxy among projects built on CLIProxyAPI. [CLIProxyAPI README](https://github.com/router-for-me/CLIProxyAPI#who-is-with-us)

## What CLIProxyAPI does

CLIProxyAPI is an application-layer model gateway. It performs provider OAuth sign-ins on the hub, stores those account credentials there, and exposes OpenAI-, Claude-, Gemini-, and Codex-compatible API endpoints to clients. Its README lists Claude Code and Codex OAuth, multiple accounts with round-robin load balancing, streaming and non-streaming responses, WebSocket responses where supported, and tool/function calling. Theo's guide sets session affinity on, explains why a conversation should stay tied to an account for cache locality, and enables Codex WebSockets in the client configuration. These are advertised capabilities and configuration instructions, not independent compatibility testing of every feature combination. [CLIProxyAPI README](https://github.com/router-for-me/CLIProxyAPI), [Theo's configuration and session-affinity notes](https://gist.github.com/t3dotgg/59a521d2ee8d70aaf90e280c175072af)

This is materially different from an HTTP CONNECT egress proxy. CONNECT establishes a tunnel and then blindly forwards bytes between client and destination; it does not perform provider OAuth, translate model APIs, choose an account, or pool credentials. [RFC 9110 §9.3.6](https://www.rfc-editor.org/rfc/rfc9110.html#section-9.3.6)

Theo's documented topology binds the service to localhost, puts Tailscale Serve in front of it, and configures clients to use provider-specific API base URLs and a hub API key. The guide says OAuth credentials live in `~/.cli-proxy-api`, and warns never to print, paste, or commit auth files, access keys, or the management key. This centralizes sensitive provider OAuth material on the hub and adds a client API-key and management-key surface. Tailscale Serve makes the service reachable within the tailnet and applies its access controls; the application's own localhost binding and keys still matter. [Theo's security and setup notes](https://gist.github.com/t3dotgg/59a521d2ee8d70aaf90e280c175072af), [Tailscale Serve](https://tailscale.com/docs/features/tailscale-serve)

CLIProxyAPI is MIT licensed. [Upstream license](https://github.com/router-for-me/CLIProxyAPI/blob/main/LICENSE)

## Fit for the proposed home-egress design

| Need | CLIProxyAPI | Native sign-in plus scoped CONNECT egress |
| --- | --- | --- |
| Centralize Claude/Codex OAuth logins across machines | Yes; OAuth accounts are held on the hub and exposed through an API endpoint. | No; each client keeps its normal provider login/profile. |
| Pool or route among accounts | Yes; supports account load balancing and session affinity. | No; CONNECT carries traffic and does not make account decisions. |
| Keep using native provider CLI/profile authentication | No; clients are pointed at the gateway endpoint and authenticate to that endpoint with its key. The provider OAuth is held by the hub. | Yes; provider credentials and profile selection remain with the native CLI, while selected outbound connections use the tunnel. |
| Change only the source network egress | It also replaces the provider-facing network/API path with a model gateway. | Yes; that is the purpose of a network tunnel, with destination scope enforced by the proxy policy. |

**Decision from the design interview:** Keep native provider sign-ins and defer CLIProxyAPI. Scope the routing to provider traffic, with sandbox fallback preference **home → Factory Host/VPS → default Modal networking**. Home egress is preferred rather than mandatory. CLIProxyAPI can be reconsidered if centralized account management becomes a requirement; it would require a separate authentication design. The exact proxy topology and fallback mechanism remain unresolved.

The factory's current [Provider Sign-ins contract](../adr/0204-provider-sign-ins-share-one-lifecycle-and-storage-contract.md) gives separate sandboxes exclusive profile reservations to avoid competing token refreshes. A gateway could centralize refresh ownership, but integrating it would reopen profile allocation, dashboard login, quota reporting, and credential-storage decisions. Running the same rotating credentials in both the gateway and native sandbox profiles would defeat that ownership boundary.

This is an architecture-fit recommendation. Theo acknowledges account-ban risk. [Anthropic's authentication rules](https://code.claude.com/docs/en/legal-and-compliance#authentication-and-credential-use) distinguish an end user signing into unmodified hosted Claude Code from developers intermediating users' subscription credentials. They do not endorse CLIProxyAPI. Personal deployment and commercial multi-user deployment must not be treated as interchangeable, and a residential source address does not itself settle authentication-policy questions.

## Sources

- [Theo Browne, “How I manage 7 Claude and 3 Codex accounts across 12+ computers”](https://gist.github.com/t3dotgg/59a521d2ee8d70aaf90e280c175072af) — first-party setup, video link, topology, account caveats, security notes, session affinity, and client config.
- [T3 Code FAQ](https://github.com/pingdotgg/t3code/blob/main/docs/user/faq.md) — acknowledges external CLIProxyAPI pools and distinguishes them from T3 Code's native account support.
- [CLIProxyAPI README](https://github.com/router-for-me/CLIProxyAPI) and [MIT license](https://github.com/router-for-me/CLIProxyAPI/blob/main/LICENSE) — project description, protocols/features, multi-account support, and license.
- [RFC 9110 §9.3.6](https://www.rfc-editor.org/rfc/rfc9110.html#section-9.3.6) — CONNECT tunnel semantics.
- [Tailscale Serve documentation](https://tailscale.com/docs/features/tailscale-serve) — tailnet reachability and access-control behavior.
