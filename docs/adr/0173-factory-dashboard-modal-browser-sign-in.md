# Factory Dashboard Modal Browser Sign-In

**Status**: Accepted and implemented on 2026-12-08. Extends decision 15 of [ADR 0130](0130-host-configuration-in-the-factory-dashboard.md) and keeps its storage, import-once, masking, default, and removal rules. The Token Flow API behind the pinned SDK's `modal token new` was exercised against Modal; a real operator login has not been completed in automated tests.

The operator wants to connect a Modal Workspace from **Factory Settings → Connections → Modal Profiles** without copying a token from the Modal dashboard or editing `.env`. Modal already supports that through the authenticated web session behind `modal token new`: an anonymous client creates a Token Flow, the operator authorizes it at modal.com, and the waiting side receives a token pair. The existing Modal Profile workflow only accepted a pasted token, so the browser path had to be added without creating a second credential store.

## Decisions

1. **Connect Modal is the primary path.** A Modal Profile is added with a name and an optional environment, then **Connect Modal** opens modal.com. An existing profile gains **Reconnect**. Both complete through the Modal Token Flow and store the returned pair with the existing verified Modal Profile write path.
2. **The backend owns the flow, the browser only authorizes it.** The Factory Backend creates the flow with an anonymous Modal client, returns its web URL, and polls `TokenFlowWait` in a background worker. No inbound callback is needed, so the flow works when the Factory Backend runs on a Factory Host and the browser runs on the operator's machine. The browser never receives the token pair.
3. **One attempt at a time, in memory, for 15 minutes.** An attempt survives dashboard section navigation, exposes its URL and a fixed status, and can be cancelled. A backend restart interrupts it; the operator starts again. A new attempt is refused while one waits.
4. **A failed, cancelled, or expired attempt changes nothing.** The previous profile remains in place. Cancellation fences a late Token Flow result: the worker checks the attempt under its lock before, and holds the lock through, the store write, so a cancelled attempt cannot leave hidden credentials behind.
5. **Reconnect replaces only the token.** The profile name, environment, default flag, and import provenance stay as they are. Adding still refuses a duplicate name; reconnect still refuses an unknown profile.
6. **Manual token entry remains under Advanced.** Pasting a token ID and secret still works for recovery, service credentials, and an SDK whose Token Flow is unavailable. The existing `MODAL_TOKENS` import and `.env` fallback are unchanged.
7. **No response or log carries a token.** The attempt response has the flow URL, status, fixed error text, and (on success) the workspace username. *Clarification (2026-12-25):* it also has `user_code`, the short confirmation code that Modal's CLI prints for the same confirmation step. The code is not a credential, and the token pair stays excluded. The token pair exists only in the worker's local variables until the verified store write.

## Rejected

- **Spawn `modal token new` and parse its output or `~/.modal.toml`.** The CLI writes a user configuration file outside the Host Configuration store, and parsing interactive output is more fragile than calling the same Token Flow API.
- **Use the Token Flow's loopback callback.** Its HTTP server binds to the backend's loopback, which an operator's browser on another machine cannot reach. The Token Flow URL already identifies the flow, and the polled wait is the completion signal.
- **Delete the previous Modal token on reconnect.** `modal token rotate` deletes it, but token deletion is not needed to replace the stored pair, can break another consumer still using that token, and turns a recoverable validation failure into a revoked credential.
- **Keep pasted tokens as the only path.** It contradicts the reason Modal Profiles moved into Factory Settings: the operator should not have to copy credentials from another dashboard.

## Consequences

- The browser flow depends on Modal's Token Flow gRPC calls, which are the implementation behind the pinned SDK's `modal token new`; the Advanced path remains the fallback if a future SDK changes them.
- The flow requests the workspace's default token lifetime because the dashboard does not expose a duration choice. Reconnect does not revoke the replaced token at Modal.
- The flow authorizes whatever Modal Workspace the operator approves. The stored environment name is not checked against that workspace, so a reconnect to another workspace can leave a profile whose environment is missing; the launch error and the Advanced path remain the recovery.
- Automated tests use a scripted flow adapter for start, wait, success, rejection, cancellation, expiry, fencing, and routes, plus an adapter test with a scripted anonymous client. Real modal.com authorization and the resulting token's launch against Modal remain manual verification.
