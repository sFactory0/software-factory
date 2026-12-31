# Complete Pending Work Batches Live Verification Into One Rollout

**Status**: Accepted (operator decision, 2026-12-21); implemented in the pending-work instructions. Amends [ADR 0199](0199-manual-external-data-refresh-and-direct-bulk-transfers.md) for invocation-scoped deployment/status authorization and [ADR 0228](0228-blocked-issues-carry-a-blocked-label.md) for handled verification issues. Amended by [ADR 0237](0237-pending-work-counts-bound-the-queue-and-labels-are-the-handoff.md) (live tasks are counted only on the selected work items, and agent-runnable live checks stay `ready-for-agent`) and by [ADR 0233](0233-core-factory-stack-acceptance-drives-redeployment-and-rollback.md) for checklist-triggered redeployment and rollback, by [ADR 0242](0242-complete-live-verification-deploys-and-verifies.md), which moves verification to its own skill and removes the threshold, and by [ADR 0252](0252-merge-complete-live-verification-into-complete-pending-work.md), which merges that skill into `complete-pending-work` deploy mode and retires the legacy verification issues and label. Builds on [ADR 0215](0215-one-click-deploys-the-whole-factory-stack.md), [ADR 0220](0220-live-verification-runs-from-factory-repository-sandboxes-through-the-factory-host.md), and [ADR 0222](0222-agent-feedback-api-files-github-issues.md).

## Context

Complete Pending Work skipped live gates without consuming its item count. Merged implementations could therefore remain open indefinitely without live acceptance evidence. Deploying after each fix would consume too much time in one invocation. The operator chose a strict five-task trigger and one coordinated rollout, followed by verification and settled repairs whose live retests wait for a later qualifying invocation.

## Decision

1. **Count tasks across the repository after the normal merge phase.** Read every open issue carrying `needs-live-verification`, including issues outside the invocation's picked items. Count distinct pending Live Verification Tasks from their gate records, not labels, issues, commands, or duplicate references. One issue may contain several tasks, and an original issue and a repair issue may share one task. Blocked tasks count toward the threshold. The phase is independent of the ordinary item count and runs its threshold check even when no item was picked or merged.
2. **Five is the strict minimum.** With fewer than five tasks, report the pending count and perform no live verification phase. There is no override flag. At five or more, classify tasks and attempt runnable work; when no progress is possible, record blockers without deploying. Existing operator decisions, required actions, and access restrictions still apply.
3. **One invocation authorizes at most one coordinated rollout.** When runnable progress is possible, pin the latest remote `main` once after the normal merges; otherwise record no rollout pin. Deploy only the targets required by the batch; the rollout can contain separate stack actions once each in dependency order, including Core Deployment Stack before Core Factory Stack when required. Use existing selective deployment, checkpoints, reservations, compatibility checks, and rollback. Reuse healthy matching deployments and resume known checkpoints instead of submitting duplicates. This rule neither switches deployment channels nor enrolls or deploys unrelated projects.
4. **Provider status checks have an invocation-scoped bound.** The explicit skill invocation authorizes the provider calls needed to complete that one rollout and the selected verification tasks. Declare a finite deadline and request budget before starting; apply them only to the saved run IDs, deployments, and task scopes. Stop on exhaustion and record the waiting checkpoint rather than resubmitting or extending the budget. Dashboard/cache reads, background workers, and other datasets retain ADR 0199's explicit Refresh policy; bulk bytes still bypass Vercel. No timer, scheduler, or automatic GitHub workflow is added.
5. **Verification records actual live evidence.** Run privileged commands on the Factory Host through the existing strict SSH path (ADR 0220). Use the T3 Code shared `preview_*` browser for browser checks; begin with `preview_status` and prefer snapshot locators. An unavailable browser or authenticated session blocks the affected check; it never produces a pass or a silent browser substitution. Host credentials stay on the host. Record each task's outcome, timestamp, target and actual deployed revision or component provenance, expected and observed results, evidence, and retry condition. Unchanged reused artifacts retain their truthful source commits and fingerprints. Failed deployment blocks dependent checks; independent checks may proceed only against their recorded actual live state.
6. **Retry only when progress is possible.** Keep unchanged failures and blockers recorded. A relevant merged repair, a cleared blocker, or an explicit retest request can make the task runnable again, still subject to the five-task threshold and rollout cap. Existing waiting checkpoints survive the invocation. Moving `main` never changes the current batch's pinned revision.
7. **Repair settled bugs in the same invocation, without deploying the repairs.** Use the existing writing-child, check, review, and merge rules for one repair pass. Collect new decisions through the usual pending-question issue instead of guessing. Keep the deployed commit separate from the later repair commit. Repairs, new retest tasks, and a larger backlog cannot start another verification phase or rollout in that invocation.
8. **Publish findings at the end and reconcile their origins.** Create one ordinary bug issue per distinct new bug, or update the matching existing issue, with reproduction/evidence, original links, deployed revision, fix PR and merged commit or remaining repair scope, and the pending live retest. This publication is allowed even if the run merged nothing. Use the target repository's GitHub issue path; do not also submit the same finding through Agent Feedback. Other Agent Feedback retains its existing post-merge contract and is submitted once after the final merge, including repair merges. Verification originals and matching bug issues become handled issues for body, checklist, dependency, and label updates; unrelated issues remain outside that scope.
9. **A fix is not live acceptance.** Tick live checklist entries only from recorded passing evidence. Close an original only when all its requested behavior, decisions, and gates are satisfied or obsolete; otherwise retain its remaining scope and link blocking bug issues. A merged repair leaves an explicit live retest with `needs-live-verification` and `blocked` until that retest passes. Keep the issue bodies as the durable task record, without a new Factory state store or dashboard surface.

## Amendment: checklist-triggered redeployment (ADR 0233)

[ADR 0233](0233-core-factory-stack-acceptance-drives-redeployment-and-rollback.md) amends decisions 3, 6, and 7 for the `deploy-core-factory-stack` run only:

- A Core Factory Stack Acceptance Checklist failure may redeploy the Core Factory Stack after one repair pass, up to four repair-driven redeployments per run. No Pending Work Verification Batch failure, retest, or backlog count does.
- Each such redeployment pins the repaired latest `main`, and every task records the revision it actually ran against.
- A rollback to the Accepted Core Factory Stack Deployment after a release regression is a separate bounded recovery, not a rollout.

## Amendment: selected work items only (ADR 0237)

[ADR 0237](0237-pending-work-counts-bound-the-queue-and-labels-are-the-handoff.md) amends decisions 1, 8 and 9:

- Count pending tasks only on the selected work items, not every open `needs-live-verification` issue. A larger `count` reaches more tasks.
- A live check an agent can run leaves its work item `ready-for-agent` with `needs-live-verification` as a tag; a pending retest is `blocked` only when a prerequisite is missing.

The five-task threshold, the batch scope, the repair-pass rules, and the evidence rules otherwise stand.

The detailed procedure lives in [the pending-work contract](../agents/pending-work.md), [Complete Pending Work](https://github.com/YoungMahesh/software-factory/blob/main/.agents/skills/complete-pending-work/SKILL.md), and [deploy-core-factory-stack](https://github.com/YoungMahesh/software-factory/blob/main/.agents/skills/deploy-core-factory-stack/SKILL.md).

```mermaid
flowchart TD
    A[Complete Pending Work] --> B[Normal work and merges]
    B --> C[Count distinct pending live tasks]
    C -->|Fewer than five| D[Report pending count]
    C -->|At least five| E[Classify tasks and prior attempts]
    E -->|No progress possible| F[Record blockers]
    E -->|Runnable work| G[Pin latest main; one coordinated rollout]
    G -->|Ready| H[Verify live; UI checks use T3 Code]
    G -->|Waiting or failed| M[Record checkpoint and dependent blockers]
    H -->|Bug found| I[Check and merge settled repairs]
    I --> N[Publish bugs and pending live retests]
    H --> J[Reconcile original issues]
    N --> J
    M --> J
    J --> K[End invocation without another rollout]
```

## Trade-offs

- One to four tasks can wait indefinitely. A below-threshold flag was explicitly rejected.
- One coordinated rollout can require several stack jobs; a literal one-job cap was rejected because dependent stack upgrades may be necessary for the selected revision.
- Failed acceptance remains open after a repair merges. Repeated deployment-and-repair loops were rejected in favor of a later qualifying invocation.
- These are agent workflow instructions, not a new deployment service. Documentation checks and scenario review validate the contract; they do not establish live deployment or verification evidence.

## Amendment: separate verification skill (ADR 0242)

[ADR 0242](0242-complete-live-verification-deploys-and-verifies.md) removes this phase from Complete Pending Work. The five-task threshold (decisions 1 and 2), keeping an original open until its live check passes (decision 9) and the repair pass for batch findings (decision 7) no longer apply. Post-merge checks moved to a separate record under ADR 0242, then to their origin issue's `## Live checks` section under [ADR 0249](0249-post-merge-checks-stay-on-their-issues-and-labels-have-categories.md); [ADR 0252](0252-merge-complete-live-verification-into-complete-pending-work.md) retires the separate legacy issue and its label. The rollout bounds, evidence rules and retry rules (decisions 3 to 6) now apply to `complete-pending-work` deploy mode, which only an operator invocation with `deploy` runs. The `needs-live-verification` label is retired.

## Amendment: provider-request budget retired (2026-12-31)

Per the 2026-12-31 amendment to [ADR 0233](0233-core-factory-stack-acceptance-drives-redeployment-and-rollback.md), the manual provider-request budget cited in decision 4 is retired. Rollout runs remain bounded by the declared elapsed-time deadline (4 hours by default) and attempt limit, with no background polling or unrelated refresh.
