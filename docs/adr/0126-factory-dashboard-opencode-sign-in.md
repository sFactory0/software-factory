# Factory Dashboard OpenCode Sign-in

**Status**: Accepted and implemented in this branch, including the amendments on quota observation and pings, and on snapshot credentials, below. Extends [ADR 0020](0020-opencode-go-provider-and-target-project-prerequisite.md), follows the host-held precedent of [ADR 0204](0204-provider-sign-ins-share-one-lifecycle-and-storage-contract.md), adds an OpenCode tab to the Providers section of [ADR 0125](0125-merge-provider-sign-ins-into-providers.md), and gives the OpenCode Ping Setting of [ADR 0127](0127-configurable-quota-refresher-settings.md) an effect. The bodies of those ADRs are unchanged.

The Factory Dashboard will manage one host-wide **OpenCode Sign-in**: a single OpenCode Go API key, stored privately on the Factory Host, that the OpenCode Provider uses. The operator pastes the key into the Providers page. Factory verifies it through OpenCode's usage endpoint without sending a model request, and saves it only after verification succeeds. Fresh Dashboard, Builder, and CLI `--remote` T3 launches read the key from this store. The environment variable `OPENCODE_GO_API_KEY` is imported once as a seed; after that, the host store is authoritative. The Quota Refresher also uses the saved key to observe OpenCode's allowance and, only when the OpenCode Ping Setting is on, to send a Quota Ping (see the amendment below).

## Decisions

- **One host-wide Sign-in.** The Factory Host holds at most one OpenCode Sign-in. It has no Modal Profile selector, no A/B/C slots, and no Sandbox Claims. A static API key can serve concurrent Development Sandboxes without exclusive claims.
- **Verify without model spend.** Saving or re-checking calls OpenCode's documented usage endpoint with the key as a Bearer token. A successful response confirms the key. A rejected key and a key without an active OpenCode Go subscription are reported as distinct sign-in failures. Network failures, timeouts, and server errors are reported as temporarily unavailable and never mark a saved key bad. A save replaces the previous key only after verification succeeds, so a failed save leaves the stored Sign-in unchanged.
- **One-time import.** The first time the host store is read with no OpenCode record, a non-empty `OPENCODE_GO_API_KEY` is imported as an unchecked Sign-in, without any network call. From then on the host store is authoritative: removing the Sign-in is not undone by a restart while the environment variable is still set.
- **Host launches read the store.** On the Factory Host, fresh Dashboard, Builder, and CLI `--remote` T3 launches (not snapshot restores) receive the key from the store in place of dotenv or process environment values. When the store is empty, the key is removed from the launch, a one-line warning records that OpenCode sign-in is required, and creation continues. The T3 `opencode` provider instance gate, the Builder model choice gate, and the Writing Model's OpenCode gate read the same store. Ordinary local CLI launches keep using the environment variable.
- **Existing sandboxes and snapshots are unchanged.** Running sandboxes and snapshot restores keep the key they already have.
- **The key is never returned.** No API response or log contains the key. Responses show only a masked hint made of the last four characters.

## Context

OpenCode Go authenticates with a static API key from the OpenCode console. It has no OAuth or device-code flow, so the browser login used for Codex, Claude, and Antigravity does not apply. Today one factory-wide environment variable is copied into every T3 sandbox and gates the T3 provider instance, the Builder model choice, and the Writing Model option. The dashboard cannot show whether that key is present or valid, and changing it requires changing the environment. The public documentation disagrees about where OpenCode itself stores keys, so this decision keeps injecting the key through the environment instead of writing OpenCode's own credential store.

## Considered Options

- **A named list of keys, like Antigravity.** Rejected. The runtime uses one process-wide key and one T3 OpenCode instance. Per-instance key isolation in T3 is not established, so several named keys would look selectable without changing what actually runs.
- **An A/B/C pool with Sandbox Claims.** Rejected. A static key has no refresh rotation, so exclusive claims would protect nothing.
- **Keep the environment variable only.** Rejected. The dashboard would have no way to show or change the key.

## Consequences

- The OpenCode Sign-in is a saved API key rather than a browser login, so it has no Login Attempt and no pending state.
- After the one-time import, changing `OPENCODE_GO_API_KEY` on the Factory Host does not affect fresh hosted launches. The dashboard is the place to change the key.
- Local CLI launches still read the environment variable, so the host and local sources can differ by design.
- Removing the Sign-in forgets the key locally. It does not revoke the key at OpenCode.
- `factory.db` now holds an OpenCode credential and needs the same backup care as other host-held credentials.

## Amendment: quota observation and pings

ADR 0127 added an OpenCode Ping Setting before OpenCode had any quota rows, so it had no effect. This amendment gives it one: the Quota Refresher now observes the OpenCode Sign-in and, when the Ping Setting is on, pings it.

- **Observation sends no model request.** Each run reads OpenCode's documented usage endpoint with the saved key and shows three windows on one row, `provider: "opencode"` and `profile: "Sign-in"`: the `rolling` window as the five-hour window, `weekly`, and a new optional `monthly` window that only OpenCode reports. A run includes the OpenCode row only when an OpenCode Sign-in is saved. All three windows must be present and valid, because a window that is missing cannot be guarded. Errors are short credential-safe strings on the row; they never carry the key or a response body.
- **The Quota Ping is a paid-model request.** When the five-hour window is unused, the Quota Refresher sends one tiny non-streaming chat completion to the paid Go model `mimo-v2.6-flash`. Free models are not used: they are not usable outside OpenCode and are not known to start the allowance. A successful request is not itself proof that the window started; the next observation shows whether it did.
- **Guards.** A ping is sent only when the OpenCode Ping Setting is on, the five-hour window is unused, and at least 3% of both the weekly and the monthly window remains. The existing row actions apply (`pinged`, `check_only`, `ping_disabled`, `no_ping_period`, `window_already_started`, `weekly_below_3_percent`), plus `monthly_below_3_percent`. Manual runs bypass only the No-ping Period, as for the other Providers. The durable five-hour reservation that fences duplicate pings applies to OpenCode too, so an uncertain or failed attempt is not repeated within five hours.
- **The allowance is shared with live sandboxes.** There is one key, so live Development Sandboxes draw on the same allowance that the observation reports and the ping spends from. There is no reserved slot like Codex or Claude Sign-in B, and no Sandbox Claim to hold one.
- **A ping spends real allowance.** Unlike an observation, a ping consumes Go allowance, which the sandboxes could otherwise have used. The Settings section says so next to the switch.

### Considered Options (amendment)

- **Ping a free model.** Rejected. Free models are not usable outside OpenCode and are not known to start the allowance, so the ping would spend nothing and prove nothing.
- **Observe only, with no ping.** Rejected as the sole behaviour. Starting an unused five-hour window early is the purpose of the Quota Refresher, and the operator already has a per-Provider switch to turn pings off while keeping observation.
- **Reserve part of the allowance for the refresher.** Not possible. One shared key has no slots to reserve.

### Consequences (amendment)

- ADR 0127 defaults every Ping Setting to on and migrates stored state with all four on, so a Factory Host with default settings pings OpenCode as soon as an OpenCode Sign-in is saved and the five-hour window is unused. Turn the OpenCode Ping Setting off to observe only.
- A ping and the live sandboxes compete for the same allowance, and a sandbox can use allowance between an observation and a ping, so the guard percentages are a snapshot, not a reservation.
- The Quotas page gains an optional third window and one action label; rows without `monthly` still render.

## Unverified

We have no live OpenCode Go subscription, so verification is synthetic only. The following are not established:

- The exact response bodies of OpenCode's 401 and 403 answers from the usage endpoint. The status codes are relied on; the body text is not.
- Whether service-account keys behave the same way on the usage endpoint.
- That key import and verification against the real service have been exercised.
- Whether `percent` in the usage response is the share used or the share remaining. We assume used. The wrong guess fails safe for pings of the five-hour window, because a window read as nearly full would look already started and no ping would be sent. It could, however, allow a tiny ping when the weekly or monthly window is nearly exhausted.
- What the `rolling` window looks like before first use: whether it is reported at 0% used, omitted, or carries a reset time.
- Whether the ping actually starts the five-hour window, and how soon the usage endpoint shows it.
- The exact model id `mimo-v2.6-flash` and the chat-completions path the ping uses, neither confirmed by a live request.
- The status and body of a request made against an exhausted allowance. We treat HTTP 429 as exhausted and report it as a credential-safe error; the real answer may differ.

The OpenCode quota rows and pings have been exercised only with synthetic responses.

## Amendment: current OpenCode credentials on snapshot restores

**Status**: Accepted. Supersedes the "Existing sandboxes and snapshots are unchanged" decision above.

A launch from a Filesystem Snapshot receives the OpenCode Go key currently saved in Settings, not the key captured in the snapshot. When the key is removed in Settings, the launch proceeds without it and logs the existing sign-in warning. The Exa and Context7 keys follow the same rule through Host Configuration. The launcher injects the current values, and the pre-start installer rewrites `/root/.config/opencode/opencode.env` from the launch environment before any service starts, removing the file when none of the three keys is set. This also covers a snapshot whose baked startup script predates the reconciliation. A running sandbox keeps the credentials it started with; a relaunch or restore receives the new ones.
