# Live Verification Is a Separate Operator-Invoked Skill

**Status**: Accepted (operator design confirmation through Align Design, 2026-12-25); implemented in the skills, the shared contract and the claim helper. Amends [ADR 0230](0230-complete-pending-work-batches-live-verification.md), [ADR 0233](0233-core-factory-stack-acceptance-drives-redeployment-and-rollback.md), [ADR 0237](0237-pending-work-counts-bound-the-queue-and-labels-are-the-handoff.md), [ADR 0199](0199-manual-external-data-refresh-and-direct-bulk-transfers.md), [ADR 0228](0228-blocked-issues-carry-a-blocked-label.md) and [ADR 0222](0222-agent-feedback-api-files-github-issues.md). Amended by [ADR 0244](0244-operator-actions-are-approved-once-and-blocked-means-nothing-can-start.md): the skill runs approved operator actions first, fixes deployment bugs, and moved checks include blocked ones. **Amended by** [ADR 0247](0247-remove-the-core-deployment-stack.md) (Core Deployment Stack removal) and [ADR 0249](0249-post-merge-checks-stay-on-their-issues-and-labels-have-categories.md): post-merge checks stay on their origin issues, and `complete-pending-work` runs the checks it can. **Amended 2026-12-27**: cause labels are `needs-operator-decision`, `needs-operator-action` and `waiting-on-issue` (ADR 0244 amendment). Amended 2026-12-29: `complete-live-verification` stays argument-free and every invocation repeats its own procedure within one coordinated rollout and its budgets while another free item in its four claim sets can make progress now, without cross-skill handoff.

## Context

`complete-pending-work` deployed and verified only when its selected items held five or more pending live tasks, so merged work waited open and unverified, and a delivery run could turn into a long deployment run the operator had not asked for. Items whose only remaining work was a live check were reselected and took `count` slots.

## Decision

1. **Delivery and verification are two skills.** `complete-pending-work` implements, checks and merges. It never deploys or verifies live. `complete-live-verification` deploys and verifies, takes no arguments, and runs only when the operator invokes it.
2. **Pending checks move to a Live Verification Issue.** It carries `only-live-verification` beside its state label and holds one record per task for post-merge checks of merged code. Only `complete-pending-work` creates one, at most one per run. An item moves its checks only when nothing else is left; the run then closes it, after re-pointing any dependency on it to the verification issue. Destructive or operator operations, unmerged work and pre-merge gates stay on ordinary work items. A merge alone never passes a check.
3. **The `needs-live-verification` label is retired.** A live gate is a record in a body. Older ADRs keep the label as history.
4. **No task minimum.** One runnable check is enough to deploy. The run claims every free Live Verification Issue, ready or blocked.
5. **The verification run writes no fix.** It files a `ready-for-agent` bug issue for a failed check and marks the task blocked by it; `complete-pending-work` fixes it. The one exception is unchanged: `deploy-core-factory-stack` may repair a Core Factory Stack Acceptance Checklist failure and redeploy within ADR 0233's budgets and attempt limits.
6. **The queue skills ignore Live Verification Issues.** They never select, claim, conflict-check or implement one, and a PR naming one does not link it. A decision issue that originates from one is a work item of its own.

ADR 0230's bounds now apply to `complete-live-verification`: one pinned rollout per invocation of only the required targets, reused healthy deployments, a declared deadline and request budget, no retry of an unchanged failure, truthful component provenance and the T3 Code shared browser.

The [pending-work contract](../agents/pending-work.md#live-verification) owns the task schema and procedure.

```mermaid
flowchart TD
    A[complete-pending-work] --> B[Implement, check, merge]
    B --> C[Create one only-live-verification issue]
    C --> D[Close originals with nothing else left]
    C --> E[Operator runs complete-live-verification]
    E --> F[Deploy pinned main and run pending checks]
    F -->|All pass| G[Close verification issue]
    F -->|Blocked| H[Task stays in the issue with its blocker]
    F -->|Fail| I[File ready bug issue and block the task on it]
    I --> A
```

## What this replaces

- **ADR 0230:** the phase inside Complete Pending Work, the five-task threshold, keeping an original open until its live check passes, and the repair pass for batch findings.
- **ADR 0233:** the caller of the deployment skill is `complete-live-verification`; decision 5's repair pass is limited to checklist repairs.
- **ADR 0237:** decision 4's "verifies", decision 5 and the deploy-only amendment. A pending post-merge check does not block, and invoking the verification skill, not a label, permits the rollout.
- **ADR 0199:** `complete-live-verification` and `deploy-core-factory-stack` hold the invocation-scoped status-call exception; `complete-pending-work` no longer does.

## Routine choices

Recorded under [ADR 0236](0236-routine-engineering-decisions-belong-to-agents.md):

- A separate `walk --select only-live-verification` claims every free issue and refuses `--count`; the other selections skip the label, so the helper, not each skill, enforces the exclusion.
- A task is identified by check, environment and expected result. A task already pending in an open issue is linked, so a fixed bug's retest runs where the task already is and older issues are never edited by the delivery run. The verification run keeps a task pending when a linked issue ties it to a merge outside its pin.
- A failed task's bug is named in the record, not as a native dependency, which would block the whole issue while other tasks can run.
- Finished tasks move to `Completed / outdated`; task numbers never change.
- A checklist failure that was repaired and then passed needs no bug issue; the deployment ledger and PR record it.

## Trade-offs

- Merged work is unverified until the operator runs the skill. The open Live Verification Issues show what is waiting.
- A closed original no longer shows its acceptance state; its closing comment links the issue that does.

## Amendment: operator actions and deployment bugs (ADR 0244)

[ADR 0244](0244-operator-actions-are-approved-once-and-blocked-means-nothing-can-start.md) amends decision 2 (every post-merge check moves, including blocked ones and ones that need an operator action; operations that change live state stay on ordinary items), decision 4 (the run also claims items labeled `needs-operator`, and an approved action alone is enough to proceed) and decision 5 (the run fixes and redeploys deployment bugs, with or without a checklist result). It also excepts transient deployment resubmissions from the "no retry of an unchanged failure" bound carried over from ADR 0230. The skill also asks for action approvals in one session at its start.

## Amendment: cause-label names and waiting-on-issue (2026-12-27)

The 2026-12-27 [ADR 0244 amendment](0244-operator-actions-are-approved-once-and-blocked-means-nothing-can-start.md) renames the cause labels `needs-decision` and `needs-operator` to `needs-operator-decision` and `needs-operator-action`, and adds `waiting-on-issue` beside either state label whenever an open native blocker (`blocked_by` or `Blocked by: #<n>`) or remaining scope routed to an open origin issue gates any required part. The issue body names the blocking issue(s), and the skills apply the label when the gate exists and clear it when no dependency or routed-scope gate remains. In the 2026-12-26 amendment above, the verification run claims items labeled `needs-operator-action`; the rest of decision 4 is unchanged.

## Amendment: approvals are decisions (2026-12-29)

The [ADR 0250](0250-approvals-are-decisions-and-operator-steps-are-the-only-operator-actions.md) amendment removes the one approval session: `create-pending-work` asks and records approvals, and `complete-live-verification` runs the approved actions it claims through `approved-action-pending`. Its deployment and verification rules are unchanged.

## Amendment: every invocation repeats its own procedure (2026-12-29)

Operator decision (2026-12-29, Align Design): `complete-live-verification` stays argument-free, so every operator invocation uses its no-count behavior and repeats only its own procedure while another free item in its four claim sets can make progress now. A pass whose remaining items only wait on operator steps, open bug fixes, missing prerequisites or exhausted budgets stops and reports them. It asks nothing on any repeat pass, fixes only deployment bugs, and its one coordinated rollout with its declared deadline, request and retry budgets covers the whole invocation across repeat passes; selected claims stay held across passes and release once at the end. A failed check's ready bug issue waits for a later `complete-pending-work` run, not the same invocation; no repeat pass starts another skill's procedure. Never wait, sleep or poll for future work.

Details live in [repeat rules](../agents/pending-work.md#repeat-rules) and [the skill](https://github.com/YoungMahesh/software-factory/blob/main/.agents/skills/complete-live-verification/SKILL.md).
