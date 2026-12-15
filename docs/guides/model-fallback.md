# Model Fallback

Model Fallback continues an enrolled T3 conversation after a confirmed provider quota limit. It runs inside the Development Sandbox, so recovery does not depend on an open dashboard tab or a running Factory Backend. The Writing Model and Quota Refresher keep their existing responsibilities.

## Configure defaults

Open **Factory Settings → Model Fallback**. Select a running T3 sandbox to load its actual model and Sign-in choices, enable Factory defaults, and add an ordered sequence for each starting Provider/model. Each choice names its Sign-in, model, and supported thinking level. Move choices up or down to set their order, then save.

A sequence belongs to its starting Provider/model: the first choice advances to the second, and then to the third, when the earlier choice exhausts its quota. It follows no separate rule for any choice. Availability is checked in the sandbox that hosts the conversation. Missing models, disabled Providers, and Sign-ins needing authentication are shown as unavailable and skipped. The factory never borrows a Sign-in that another sandbox, run, or the Quota Refresher holds; a Sign-in in use is skipped.

Saving defaults affects new enrollments. **Manage fallback → Apply to this conversation** explicitly updates an existing enrollment. Settings Export includes fallback defaults and Sign-in references, never credentials or running enrollments; importing defaults leaves active enrollments untouched.

## Enroll a new conversation

In **Builder**, choose the starting model and **Automatic fallback**:

- **Use Factory default** copies the saved sequence for that starting Provider/model. With defaults disabled or no matching rule, fallback is off.
- **Off** leaves the conversation without automatic fallback.
- **Custom** lets you select an ordered sequence using model choices from the selected existing sandbox.

The form previews the sequence before launch. Enrollment installs a small recovery runtime in the sandbox without replacing T3 Code or changing its permission mode.

## Register an existing conversation

1. Select an existing running sandbox in **Builder**.
2. Choose **Open T3 threads** and select a conversation.
3. Review **Automatic fallback** and its sequence, then choose **Add as Factory App**.

Running, idle, and quota-limited top-level conversations are eligible. Settled, archived, delegated, and conversations waiting for input, approval, or other work are hidden. The server checks eligibility again when registering, so a stale dropdown cannot enroll a newly waiting conversation.

Registration keeps the existing thread, project, worktree, and history. It creates no Launch Request, new thread, or initial task prompt. A conversation already registered opens its existing Factory App instead of creating a second record. If fallback is enabled for an already quota-limited conversation, recovery can begin immediately.

Imported conversations do not acquire ownership of existing processes. Removing their Factory App pauses fallback and settles their T3 thread, retaining workspace files and other conversations. They do not use the scaffolding/relaunch pipeline.

## Recovery and intervention

Factory App cards show the live conversation state separately from sandbox availability, the current model, fallback status, provider reset time, and a bounded recovery history. **Pause automatic fallback** stops future Factory recovery without interrupting work already accepted by T3.

Only a typed quota failure triggers a switch. A configured, signed-in choice without reliable quota observations may receive one attempt. Confirmed quota failures advance the saved sequence. Shared-account quota observations are treated conservatively; multiple Sign-ins of one Provider Account do not create independent allowance. Authentication failures and ordinary errors pause recovery.

When choices are exhausted, recovery waits for a provider-reported reset. Missing reset times leave it paused with an explanation. It never invents a reset time or switches a healthy conversation back to the original model. Changing Provider or model directly in T3 pauses enrollment until explicitly applied again. Manual stops and pending user questions or approvals do not trigger fallback.

The worker journals an attempt before dispatch and uses deterministic command/message identities with T3's failed-run continuation guard. It coordinates per-conversation native reset recovery; unenrolled conversations retain T3's own behavior. Uncertain outcomes pause for review rather than replaying a task. A final state check detects intervening manual work before dispatch; T3 also rejects continuations whose source run is no longer current. Its protocol does not expose a compare-and-swap guard for a simultaneous model-only edit, so operators should pause fallback before deliberately changing a model during recovery.

## Lifetime and verification

Enrollment survives T3 and recovery-worker restarts in the same sandbox. It ends with that sandbox; a snapshot launched as a new sandbox requires explicit re-enrollment. Recovery never launches replacement sandboxes, and a reset beyond the sandbox's recorded lifetime is shown as paused.

The integration suite starts an isolated T3 server with provider executables fixed to `/bin/false`. It verifies a synthetic typed quota failure, native reset cancellation, cross-provider context handoff, preserved permissions, duplicate-command idempotency, and rejection of a stale source run without sending a model request. Read-only integration has also checked live T3 thread and provider metadata. Real subscription exhaustion is not forced by the test suite.

See [ADR 0146](../adr/0146-explicit-conversation-model-fallback.md) for the agreed design.
