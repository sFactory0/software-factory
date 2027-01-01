# Operator Actions Are Approved Once, and Blocked Means Nothing Can Start

**Status**: Accepted (operator design confirmation through Align Design, 2026-12-26); implemented in the pending-work skills, the shared contract, the triage labels and the claim helper. Amends [ADR 0237](0237-pending-work-counts-bound-the-queue-and-labels-are-the-handoff.md), [ADR 0242](0242-complete-live-verification-deploys-and-verifies.md), [ADR 0233](0233-core-factory-stack-acceptance-drives-redeployment-and-rollback.md) and [ADR 0199](0199-manual-external-data-refresh-and-direct-bulk-transfers.md), and the meaning of `blocked` in [ADR 0228](0228-blocked-issues-carry-a-blocked-label.md). [ADR 0238](0238-agents-never-terminate-sandboxes-they-did-not-create.md) is unchanged. **Amended by** [ADR 0247](0247-remove-the-core-deployment-stack.md) (Core Deployment Stack removal). **Amended 2026-12-27**: cause labels are `needs-operator-decision`, `needs-operator-action` and `waiting-on-issue`; state labels and selection are unchanged. Amended by [ADR 0249](0249-post-merge-checks-stay-on-their-issues-and-labels-have-categories.md): `waiting-for-deployment` is a fourth cause label that `complete-pending-work` deploy mode claims and clears. **Amended by** [ADR 0252](0252-merge-complete-live-verification-into-complete-pending-work.md): the separate verification skill merges into `complete-pending-work` deploy mode, which claims only `waiting-for-deployment` issues and `approved-action-pending` PRs/issues and never claims `needs-operator-action` items; `create-pending-work` owns verifying and clearing `needs-operator-decision` and `needs-operator-action`. **Amended by** [ADR 0254](0254-merge-create-pending-work-into-complete-pending-work.md): `complete-pending-work` owns operator request records, read-only verification and every label; `list-operator-decisions` asks and records answers.

## Context

Items piled up as `blocked` because one label covered every gate, so work an agent could start was hidden, and a PR waiting on a prerequisite blocked the linked issue that held the prerequisite. Nothing collected the steps that only the operator can authorize or perform, so they waited inside issue bodies.

## Decision

1. **`blocked` means no agent can start any part of the item.** An item with a startable part is `ready-for-agent`, and its gates stay recorded in the body. A linked PR and issue are blocked only when no agent can start any part of either. A live check that a PR needs before it is safe to merge still gates that merge.
2. **Operator action** is a step that needs the operator's approval or own hands before agent work or acceptance can proceed. It is distinct from an operator decision, which chooses between outcomes. Items and checks waiting on one carry the cause label `needs-operator`, beside either state label, and record the action. `needs-decision` likewise sits beside either state label.
3. **The queue skills record, and never run, actions.** `create-pending-work` applies these rules and records each action. `complete-pending-work` moves every post-merge check, including blocked ones and ones that need an action, to the Live Verification Issue and closes the original once everything else is done; operations that change live state stay on ordinary items. It relabels the open items its merges directly unblock, and labels a handled item `blocked` when nothing is left that an agent can start.
4. **`complete-pending-work` deploy mode handles actions first.** Historically the separate verification skill also claimed the items labeled `needs-operator`, classified every check and action, and asked every approval in one session at the start; [ADR 0250](0250-approvals-are-decisions-and-operator-steps-are-the-only-operator-actions.md) and [ADR 0252](0252-merge-complete-live-verification-into-complete-pending-work.md) replace that approval session and make `create-pending-work` the only asking skill. The deploy mode runs the approved actions, then deploys and verifies, within at most one coordinated rollout.
5. **The approval at the start of the run replaces confirmation at deletion time.** There is no second confirmation. This replaces the rule in ADR 0237's deploy-only amendment that destructive steps keep confirmation at deletion time, and the deletion-time confirmation recorded for the purge on [#788](https://github.com/sFactory0/software-factory/issues/788). Just before an irreversible action the run rechecks the target and preconditions read-only and skips the action on a mismatch.
6. **Deployment bugs are fixed and redeployed in the run, and transient failures are resubmitted.** A defect that makes an approved deployment or its acceptance checklist fail is fixed through `implement-work` and redeployed within ADR 0233's attempt and time budgets, even when it produced no checklist result. Every other failed check still becomes a bug issue.
    - A deployment that failed for a transient cause may also be resubmitted unchanged, without new approval, within ADR 0233's attempt, deadline and request budgets. Never when the cause is unknown, a deployment is still running or its outcome is uncertain, or an operator action or credential is required; reservation, lock and checkpoint rules still apply. A direct invocation of the deployment skill is unchanged.
    - An approved action's deployment uses the commit its approval showed, which may differ from the run's pin. A repair redeployment pins latest `main` with the fix.
    - All of these belong to the run's one coordinated rollout.
7. **A live check that can never run becomes a pending operator decision:** waive it or build a way to run it.
8. **Approval in chat is a stopgap.** [VISION](https://github.com/YoungMahesh/software-factory/blob/main/VISION.md) principle 11 puts operator approvals in the Factory Dashboard or a guided skill. The session moves to the Dashboard once it can take approvals.

The [pending-work contract](../agents/pending-work.md#operator-actions) owns the action record, the [labels](../agents/pending-work.md#labels-and-live-gates) and the [approval and execution rules](../agents/pending-work.md#approvals-and-action-execution).

```mermaid
flowchart TD
    I[Work item] --> S{Can an agent start any part?}
    S -->|Yes| R[ready-for-agent]
    S -->|No| B[blocked]
    R --> G[needs-operator when a step waits on the operator]
    B --> G
    G --> V[Operator runs complete-pending-work with deploy]
    V --> Q[One approval session]
    Q -->|Approved| X[Recheck if irreversible, run, verify]
    Q -->|Declined or unanswered| K[Stays recorded, other work continues]
    X --> D[Deploy once and run checks]
    D -->|Transient failure| D
    D -->|Deployment bug| F[Fix, merge, redeploy]
    F --> D
    D -->|Other failure| BUG[Bug issue for complete-pending-work]
```

## Routine choices

Recorded under [ADR 0236](0236-routine-engineering-decisions-belong-to-agents.md):

- `walk --select needs-operator` claims every free match and refuses `--count`, like the Live Verification selection. It takes PRs before issues so a labeled linked issue is claimed in its PR's group.
- The action record names its status `Action state`, so it cannot be read as a decision block's `Status`. A declined or failed action stays `pending`, so its label stays and a later run asks again.
- The invocation still authorizes the run's own rollout, as under ADR 0242; approvals cover recorded actions.
- An action that depends on the rollout runs after it.

## Trade-offs

- One session keeps the run unattended after the start, but the operator approves before the run reaches the action. The read-only recheck, not a second confirmation, guards irreversible steps.
- A `ready-for-agent` item can carry open gates, so its labels alone no longer say it can be completed; the body and cause labels do.
- The deployed commit can move during a run to include deployment bug fixes, which may bring in other merged changes.

## Amendment: cause-label names and issue dependencies (2026-12-27)

Operator decision (2026-12-27, Align Design): keep the state labels and selection rules unchanged, rename the cause labels to name the gate they record, and add a cause label for open issue dependencies. All three cause labels may sit beside either state label.

1. **State labels stay.** Every open PR and issue still carries exactly one of `blocked` or `ready-for-agent`. `blocked` still means no agent can start any part of an item; `ready-for-agent` still means an agent can start at least one part. Selection and claim semantics are unchanged.
2. **Cause labels are renamed.** `needs-operator-decision` replaces `needs-decision`, and `needs-operator-action` replaces `needs-operator`. The canonical terms "operator decision" and "Operator Action" are unchanged. [ADR 0252](0252-merge-complete-live-verification-into-complete-pending-work.md) later removes the former `needs-operator-action` claim selection: `complete-pending-work` deploy mode claims `waiting-for-deployment` issues and `approved-action-pending` PRs and issues, and `create-pending-work` owns clearing the operator labels.
3. **`waiting-on-issue` labels open issue dependencies.** It applies beside either state label whenever an open native blocker (`blocked_by` or `Blocked by: #<n>`) or remaining scope routed to an open origin issue gates any required part of the item. The issue body names the blocking issue(s). `create-pending-work` and `complete-pending-work` apply it in label reconciliation, including whenever a conflict check adds a native blocker or `Blocked by:` line, and clear it once no dependency or routed-scope gate remains.
4. **Other labels and surfaces are unchanged.** `claimed` remains the process marker; [ADR 0252](0252-merge-complete-live-verification-into-complete-pending-work.md) retires the legacy `only-live-verification` kind label and its issues. No new state store, workflow, dashboard surface or runtime behavior is added.

Details live in [triage labels](../agents/triage-labels.md) and the [pending-work contract](../agents/pending-work.md#labels-and-live-gates).

## Amendment: approvals are decisions (2026-12-29)

The [ADR 0250](0250-approvals-are-decisions-and-operator-steps-are-the-only-operator-actions.md) amendment reverses decisions 2 and 4 of this ADR. An approval is an operator decision carrying `needs-operator-decision`, asked by `create-pending-work`. `needs-operator-action` marks only steps no agent can perform. An approved action that has not run carries `approved-action-pending`. `complete-pending-work` deploy mode asks nothing and runs the approved actions it claims; [ADR 0252](0252-merge-complete-live-verification-into-complete-pending-work.md) merges that mode and gives `create-pending-work` sole ownership of verifying and clearing the operator-step labels. Decisions 1, 3, 5–8 stand, except as they name the labels above.

## Amendment: provider-request budget retired (2026-12-31)

Per the 2026-12-31 amendment to [ADR 0233](0233-core-factory-stack-acceptance-drives-redeployment-and-rollback.md), the manual provider-request budget cited in decision 6 is retired. Transient resubmissions and deployment-bug redeployments remain bounded by ADR 0233's attempt limit and elapsed-time deadline (4 hours by default).

## Amendment: simplify workflow labels to six positive labels (2027-01-01)

Operator confirmation through Align Design (`Q1`–`Q6`, 2027-01-01) retires `blocked`, merges `needs-operator-decision` and `needs-operator-action` into `needs-operator`, and keeps `waiting-on-issue`. Presence of `ready-for-agent` still marks startable work (even alongside cause labels); its absence beside cause label(s) means nothing can start. `waiting-for-deployment`, `approved-action-pending`, and `claimed` are unchanged. Earlier text stays as history.
