# Pending-Work Counts Bound the Queue and Labels Are the Handoff

**Status**: Accepted (operator design decisions, 2026-12-22); implemented in the pending-work skills, shared contract, triage labels and VISION principle 13. Amends [ADR 0228](0228-blocked-issues-carry-a-blocked-label.md) (labels apply to PRs, `ready-for-agent` is the opposite of `blocked`, no repository-wide label sweep) and [ADR 0230](0230-complete-pending-work-batches-live-verification.md) (live tasks are counted only on the selected work items). Builds on [ADR 0236](0236-routine-engineering-decisions-belong-to-agents.md). Amended by [ADR 0242](0242-complete-live-verification-deploys-and-verifies.md): live verification is a separate skill. Amended 2026-12-26: Complete Pending Work selects the oldest ready items first, a scoped individual bug-filing gate replaces filing every bug, and its report includes run progress. Amended by [ADR 0244](0244-operator-actions-are-approved-once-and-blocked-means-nothing-can-start.md): `blocked` means no agent can start any part, `needs-operator-action` marks operator actions, and one approval session replaces confirmation at deletion time. Amended 2026-12-27: review allows one independent round and at most two consolidated blocking-only repair and focused re-review rounds per PR in the same run, final verification is affected `pnpm check`, and nested delegation is opt-in. Amended 2026-12-27: cause labels are `needs-operator-decision`, `needs-operator-action` and `waiting-on-issue` ([ADR 0244](0244-operator-actions-are-approved-once-and-blocked-means-nothing-can-start.md) amendment). Amended by [ADR 0249](0249-post-merge-checks-stay-on-their-issues-and-labels-have-categories.md): checks stay on their origin issues, and `waiting-for-deployment` joins the cause labels. Amended 2026-12-27: Complete Pending Work uses finite bounded claim rounds under one run-wide hard `count`, with per-round fixed selection, direct-unblocked relabeling and relabel-only claim release before refilling unclaimed capacity, and singular run-level outputs. Amended 2026-12-29: `count` is an optional run-wide hard cap; omitting it selects every currently free eligible work item.

## Context

`create-pending-work 2` swept every open issue for labels and classified the whole queue, and `complete-pending-work` scanned every open live-verification issue, so a small `count` still cost a repository-wide pass. Blocked work was found by investigation rather than by label, PRs could not be labeled `blocked`, and nothing marked work ready for an agent. The operator wants the two skills to be a hand-off: one records decisions, the other implements them.

## Decision

1. **`count` is a hard limit on the newest work items.** A work item is an open PR or issue. Both skills build one list of open non-draft PRs targeting `main` and open issues, newest `createdAt` first with no group priority, filter it by label, and take the first `count`. The selection is fixed: every selected item counts toward `count`, and no older item replaces one that proves fixed, duplicate or newly blocked. Reconciliation, classification, label changes and live-task discovery stay inside the selection. An older item directly linked from a selected one may be read for context only, and a block answered in a selected decision issue may relabel its direct origin.
2. **Every open PR and issue is `blocked` or `ready-for-agent`, never both.** `blocked` means something external prevents progress. `ready-for-agent` means an agent can safely proceed now; on a PR it does not mean ready to merge. Both labels apply to PRs as well as issues. Whoever opens a work item applies one; an unlabeled item is new and awaiting triage. A PR and an issue it references share one state.
3. **`create-pending-work` handles `blocked` and unlabeled items and records decisions.** It settles routine choices itself, asks reserved questions, records answers, and flips an item to `ready-for-agent` when no unanswered decision and no external prerequisite remains. It writes issues, and only labels and one evidence comment on PRs.
4. **`complete-pending-work` handles `ready-for-agent` items and implements them.** It implements, repairs, merges and verifies. It flips an item to `blocked` when it finds a reserved decision or external prerequisite, while independently safe slices still proceed, and records new reserved decisions in one pending-question issue.
5. **Agent-runnable live checks do not block.** An item whose remaining work is a live check that an agent, the Factory Host or a factory-repository Development Sandbox can run stays `ready-for-agent` with `needs-live-verification` as a tag. It is `blocked` only when access or another prerequisite is missing. The five-task threshold of ADR 0230 counts distinct tasks on the selected items only, so a small `count` rarely starts a rollout; a larger `count` is how the operator asks for one.
6. **Complete files an issue for every bug it finds** while implementing, testing or verifying, not only live findings, labeled `ready-for-agent` or `blocked` with its cause.
7. **Routine engineering questions are never surfaced.** ADR 0236 continues to bind both skills.
8. **Skills use standard industry terms** (work item, triage, backlog, blocker, acceptance); see VISION principle 13.

```mermaid
flowchart TD
    N[New PR or issue] --> L{Labeled at creation?}
    L -->|No| C
    L -->|Blocked| C[create-pending-work: newest count blocked or unlabeled]
    C -->|Decisions recorded, nothing external blocks| R[ready-for-agent]
    C -->|Decision or prerequisite remains| B[blocked]
    L -->|Ready| R
    R --> P[complete-pending-work: newest count ready-for-agent]
    P -->|Implemented, merged, verified| D[Closed]
    P -->|New decision or prerequisite found| B
    P -->|Bug found| I[New issue labeled ready-for-agent or blocked]
```

## Amendment: shared design-to-delivery skills (2026-12-23)

Accepted by the operator through the Align Design discussion: the shared implementation includes merging; `implement-work` and `create-issue` are the two new skills; the existing three entry points and their direct helpers are aligned together. The operator also accepted explicit action choice, coordinator-owned sequential merges and once-per-run feedback, caller-specific blocker routing, and repeatable handoffs that preserve acceptance evidence.

1. **Align Design offers a handoff after explicit design agreement.** The operator chooses Create GitHub issue or Implement now, or ends at agreement. Honor an existing explicit action request without asking again. Agreement alone authorizes neither publication nor implementation.
2. **`create-issue` owns publication.** It deduplicates ordinary design/bug issues and pending/answered decision issues, preserves the existing schemas and decision markers, and applies the canonical labels. Callers supply scope, evidence and publication authority and retain existing-record maintenance. A ready design issue enters Complete Pending Work directly through `ready-for-agent`; no separate triage approval is needed. An unresolved decision or prerequisite still makes it `blocked`.
3. **`implement-work` owns settled delivery through merging.** Both Align Design and Complete Pending Work use the same implementation, repair, check, review and merge procedure. Writing children prepare independent changes in isolated worktrees and never merge or edit issues. The coordinator reviews the actual changes and merges sequentially, with feedback once after the final merge including bounded repairs. Existing PRs are repaired on their own branches.
4. **The caller retains orchestration and authority.** Complete Pending Work retains its fixed selection, classification, repair limits, live-verification threshold/budgets and final issue updates. Align Design can deliver directly from the agreed design without first filing an issue. Its implementation choice grants no deployment or unrelated issue-publication authority. Shared calls never reset limits or start another invocation.
5. **Dependencies own their procedures.** `detailed-questions` owns decision-question format and answer interpretation; `pr` owns PR evidence; `save-changes` owns landing mechanics; `deploy-core-factory-stack` retains deployment acceptance and budgets. The [pending-work contract](../agents/pending-work.md#skill-handoffs) owns shared handoff and policy rules. Each skill references those owners instead of maintaining a parallel procedure.
6. **Failures return to the caller.** Complete Pending Work records newly reserved decisions without asking in chat. Align Design resumes discussion for a new design decision. External prerequisites and failed gates are reported as blockers; independently safe work proceeds within the authorized scope. Reuse matching artifacts and preserve actual answers; a merge does not satisfy a required live gate.

This amendment extends decision 4's implementation entry points and clarifies the shared procedure behind decisions 3 and 6. It changes no queue count, label meaning, deployment authorization, operational limit or live-evidence requirement. ADR 0236's decision-authority boundary continues to apply.

## Trade-offs

- A `blocked` item older than the newest `count` stays blocked until a larger `count` reaches it, and a ready item outside the window waits the same way. The operator controls the cost of a run instead of every run sweeping the repository.
- A selected item that proves fixed or blocked still uses its place in `count`; the operator reruns with a larger `count` for more work.
- An item with an open question stays `blocked` as a whole and waits for the decision, except for slices a run discovers and handles independently.
- A below-threshold live task keeps its item `ready-for-agent`, so it can be reselected while it remains among the newest items.
- Existing open items are unlabeled and need one `create-pending-work` triage before `complete-pending-work` can take them.

## Consequences

- The skills shrink to select, classify, decide or implement, label and report; details live in [the pending-work contract](../agents/pending-work.md) and [triage labels](../agents/triage-labels.md).
- `save-changes` opens PRs with `ready-for-agent`; `issue-tracker.md` documents labels at creation. No runtime behavior, Factory state field, dashboard surface or automatic workflow changes ([ADR 0179](0179-github-workflows-run-only-by-manual-dispatch.md)).

## Amendment: deploy-only waits do not block (2026-12-24)

Operator decisions (2026-12-24): a wait for a Core Factory Stack deployment is not an external blocker when the Factory Host is reachable from a factory-repository Development Sandbox ([ADR 0220](0220-live-verification-runs-from-factory-repository-sandboxes-through-the-factory-host.md)). `create-pending-work` labels such an item `ready-for-agent` with `needs-live-verification`, and the label is the permission for the rollout `complete-pending-work` runs through `deploy-core-factory-stack`. The five-task threshold of ADR 0230 and ADR 0233 (checklist failures alone authorize redeploys, attempt limits, budgets, rollback) are unchanged, so a larger `count` is still how the operator asks for a rollout. Triage never deploys. Missing Host access, credentials, or an open operator decision still keep the item `blocked`, and destructive steps keep confirmation at deletion time.

## Amendment: work claims (2026-12-25)

Operator decisions (2026-12-25, Align Design): invocations may overlap in one sandbox, and each takes disjoint work through claims. This withdraws the "one invocation at a time per target repository" rule and amends decision 1 for claim-time selection only.

1. **Claim-time selection.** A run takes the newest `count` free work items. A claimed item is excluded before the first `count` is taken and takes no slot. Once claimed, the selection is fixed: an item that later proves fixed, duplicate or blocked still counts, and no older item replaces it.
2. **Claim record.** A claim is the `claimed` label plus a claim comment that names the holding thread. The label is the held state. It never changes `blocked` or `ready-for-agent`, so every open item keeps exactly one of those states.
3. **Only the holder or the operator releases.** The owning thread releases its own claim. An explicit operator request releases named items or every claim. No agent scans for or checks another thread's claim.
4. **Atomic check inside one sandbox.** An exclusive file lock around each claim and release makes check-and-claim atomic. The lock files hold no data.

Details live in [work claims](../agents/pending-work.md#work-claims) and [`release-claims`](https://github.com/YoungMahesh/software-factory/blob/main/.agents/skills/release-claims/SKILL.md).

## Amendment: conflict check (2026-12-25)

Operator decisions (2026-12-25, Align Design): a ready item can conflict with another ready item, and many are labeled ready at creation without any triage. This amends decisions 1, 3 and 4.

1. **Create Pending Work selects every state.** `count` takes the newest free `blocked`, unlabeled and `ready-for-agent` items, and the run compares the selected items with each other. The operator chose this over a separate scan of all ready items, accepting that ready items use `count` slots and that a small `count` can reselect them without reaching older blocked ones.
2. **Complete Pending Work checks against every open ready item** before implementing its claimed items. It may claim and maintain a conflicting item outside the selection, without implementing it.
3. **Conflicts never stop a run.** Routine ones are settled under ADR 0236. Each one that needs the operator gets its own decision issue, its affected items become `blocked`, and unaffected work continues.

The [conflict check](../agents/pending-work.md#conflict-check) owns the definition and procedure.

## Amendment: live verification is separate (ADR 0242)

[ADR 0242](0242-complete-live-verification-deploys-and-verifies.md) amends decision 4 (`complete-pending-work` no longer verifies), decision 5 (there is no `needs-live-verification` label or threshold) and the deploy-only amendment (the operator's `complete-live-verification` invocation permits the rollout). Pending post-merge checks move to a Live Verification Issue, which `count` never selects. A pending post-merge check still does not block.

## Amendment: oldest-ready selection, scoped bug filing and run progress (2026-12-26)

Operator decisions (2026-12-26, Align Design):

1. **Complete Pending Work claims oldest ready items first.** `create-pending-work` keeps newest-first triage. `complete-pending-work` passes `--order oldest` to the claim helper so the oldest free `ready-for-agent` work items are selected first (FIFO), and newly filed issues cannot preempt older ready backlog. `walk --order newest|oldest` defaults to `newest` for compatibility. The merge gate still merges newest `createdAt` first unless a resolved conflict orders otherwise. `count`, claims, linked-pair group behavior, labels and locks are unchanged.
2. **Bug filing is gated and individual.** This replaces decision 6's file-an-issue-for-every-bug rule. A settled, small defect within a selected item's scope is fixed in the current PR or the existing one bounded repair pass; no new issue is opened for it. An evidenced, actionable defect outside that repair scope becomes one ordinary individual bug issue through `create-issue`, with expected and observed behavior, reproduction or evidence, origin, fix status, and a `ready-for-agent` or `blocked` label. Bugs are never batched into one issue like a Live Verification Issue. Incidental, unconfirmed, not-reproduced, one-off flake or cleanup observations create no issue and are recorded on the origin issue or PR comment or in the run report. Failed `complete-live-verification` checks keep individual `ready-for-agent` bug issues because the task records `Blocker: #<bug>`. Decision issues and Live Verification Issues remain at most one batch per run. No label, task schema, state store or dashboard surface is added.
3. **Complete Pending Work reports run progress.** Its final report states pre-existing work items closed; follow-up issues filed by kind (bug, decision, Live Verification); net issue change attributable to the run (closed minus opened); and current open counts by state (ready, blocked, needs-decision, live verification), from read-only label counts only and without inspecting or updating work items outside the handled scope.

Details live in [the pending-work contract](../agents/pending-work.md#selection), [bugs found during the run](../agents/pending-work.md#bugs-found-during-the-run) and [progress report](../agents/pending-work.md#progress-report). Decision 1's newest-first ordering for Complete Pending Work and decision 6 are amended accordingly.

## Amendment: startable work and operator actions (ADR 0244)

[ADR 0244](0244-operator-actions-are-approved-once-and-blocked-means-nothing-can-start.md) amends decision 2: `blocked` means no agent can start any part of the item, and a linked pair is blocked only when neither member has a startable part. It amends decision 3: `create-pending-work` also records operator actions, in PR bodies too. It amends decision 4: `complete-pending-work` labels a handled item `blocked` only when nothing is left to start, and relabels the items its merges unblock. In the deploy-only amendment, destructive steps no longer keep confirmation at deletion time: approval at the start of a `complete-live-verification` run replaces it.

## Amendment: bounded review, scoped verification, and nested delegation (2026-12-27)

**Status**: Accepted (operator decisions, 2026-12-27); implemented in the pending-work contract, skills and `AGENTS.md`. Operator decisions (2026-12-27, Align Design):

1. **Review is bounded per PR and only blocking findings repair.** Independent review stays required: one independent review round per PR (parallel slice reviewers count as one round), then at most two consolidated repair + focused re-review rounds per PR within the same Complete Pending Work or implementation run. Do not routinely defer work to another run. Only blocking findings require repair or re-review: issues affecting correctness, security or privacy, data loss, an accepted ADR or recorded operator decision, or a required check or evidence gate. Non-blocking findings (wording, style, optional test coverage, incidental cleanup) are recorded on the PR or issue and never block merge or trigger another round. After the second repair/re-review round, remaining blocking findings leave the PR open as a rare exception with a concrete blocker; normal work finishes in the same run. This replaces the 2026-12-26 amendment's "one bounded repair pass" wording: in-scope defect repairs use the same at-most-two-round budget and add no extra rounds. The coordinator still reviews the actual diff and owns merges. When `main` moved, a clean sync does not restart full review; a conflicting resolution that changes code gets a focused delta review, not a new full review round, and final required verification runs on the new head.
2. **Verification follows affected checks.** During implementation and repairs, use focused tests or affected `pnpm check` ([ADR 0187](0187-developer-checks-and-prepared-test-run-builds.md)). Final required verification on each PR's final reviewed and synced head before merge is affected `pnpm check`; `pnpm check --all` only when the change is broad or uncertain, shared configuration changes, or the check runner changes. Do not run `--all` after every repair or clean sync. Reuse a passing verification result when a later follow-up changes only docs or screenshots and invalidates no code; run the affected docs check when a docs-only follow-up needs verification. ADR 0187 and the check runner are unchanged.
3. **Nested delegation is opt-in and replaces the blanket prohibition.** T3 Code supports nested delegation, allowed only when the brief explicitly authorizes it for a major task. Maximum depth is coordinator -> child -> grandchild; grandchildren cannot delegate further. Grandchildren default to read-only research, review or tests; writing grandchildren work only in separate isolated worktrees and the first-level child integrates their commits into its branch. Keep one PR owner per branch; grandchildren never merge, edit issues, open PRs or submit feedback. Cap at 3 active grandchildren per parent (routine default). The parent verifies grandchild results before using them. This replaces the blanket prohibition in `AGENTS.md`, skills and the pending-work contract; no runtime enforcement or Orchestration Spec changes are added.

Details live in [the pending-work contract](../agents/pending-work.md#skill-handoffs), the [merge gate](../agents/pending-work.md#merge-gate) and `AGENTS.md`.

## Amendment: cause-label names and waiting-on-issue (2026-12-27)

The 2026-12-27 [ADR 0244 amendment](0244-operator-actions-are-approved-once-and-blocked-means-nothing-can-start.md) renames the operator-decision cause label `needs-decision` to `needs-operator-decision`, renames the operator-action cause label `needs-operator` to `needs-operator-action`, and adds `waiting-on-issue` beside either state label for an open native blocker (`blocked_by` or `Blocked by: #<n>`) or remaining scope routed to an open origin issue that gates any required part. The issue body names the blocking issue(s); the skills apply the label when the gate exists, including when a conflict check adds a native blocker or `Blocked by:` line, and clear it when no dependency or routed-scope gate remains. State labels, selection and claim semantics are unchanged.

## Amendment: bounded claim rounds (2026-12-27)

Operator decisions (2026-12-27, Align Design): Complete Pending Work may use its full `count` capacity through bounded claim rounds while keeping `count` a run-wide hard cap on total selected work items. This amends decision 1 and the work-claims, conflict-check and oldest-ready amendments for Complete Pending Work only; `create-pending-work` keeps one fixed newest-first selection.

1. **Bounded claim rounds.** With `count` N, each claim round calls `pending_work_claims walk --repo <owner/name> --select ready-for-agent --count <remaining> --order oldest`, where `remaining` is `count` minus the selected work items already claimed in earlier rounds. A round's selection is fixed once claimed, before inspection. Selected items that prove fixed, outdated, duplicate or newly blocked still consume their count slots and are never replaced. Held or failed items take no count slot and are not inspected; report them.
2. **Unblocked relabeling before refill.** After a round's merges and closures, Complete Pending Work applies direct-unblocked label updates for open items whose recorded blocker (native `blocked_by`, `Blocked by: #<n>`, or a body gate) names a PR merged or an item closed in that round. It claims each item first, clears `waiting-on-issue` when no dependency or routed-scope gate remains, applies `ready-for-agent` only when nothing else gates the item, otherwise keeps or applies `blocked` with remaining cause labels, and records an evidence comment. It releases claims made only to relabel those items after relabeling and before the next walk, so the same run can claim newly ready items as work and other runs are not blocked.
3. **Refill and stop.** After that relabeling and release, if total claimed is below N and free `ready-for-agent` items exist, the run starts another claim round for the remaining capacity. It stops at N total claimed items or when a walk claims nothing. Each claiming round adds at least one claimed item, so rounds are finite. It never waits, sleeps or polls for future ready items.
4. **Per-round checks and singular run-level outputs.** Conflict checks run per round: newly claimed items against each other and every other open ready item. Run-level outcomes stay singular across all rounds: one final work-item update/report phase, at most one new pending decision issue batch, at most one Live Verification Issue, one Agent Feedback submission after the final merge, and one final claim release covering every claim not already released, including selected-item and conflict-check claims. Claims from earlier rounds stay held while the run continues, except relabel-only claims released before refill.

Label meanings, the claim helper's algorithm, and repository state, dashboard and workflow arrangements are unchanged. Details live in [the pending-work contract](../agents/pending-work.md#selection), [work claims](../agents/pending-work.md#work-claims), and [Complete Pending Work](https://github.com/YoungMahesh/software-factory/blob/main/.agents/skills/complete-pending-work/SKILL.md).

## Amendment: approvals are decisions (2026-12-29)

The [ADR 0250](0250-approvals-are-decisions-and-operator-steps-are-the-only-operator-actions.md) amendment moves approvals to `needs-operator-decision`, answered in `create-pending-work`, adds the cause label `approved-action-pending`, and limits `needs-operator-action` to steps no agent can perform. Queue selection and `count` are unchanged.

## Amendment: omitted count selects every free item (2026-12-29)

Operator decision (2026-12-29, Align Design): `count` is no longer required as a cost-control default. Both backlog entry points keep accepting an optional positive integer `count` as a run-wide hard cap, and when `count` is omitted they select every currently free eligible work item.

1. **Create Pending Work without a count.** One newest-first walk claims every free open work item, including `blocked`, unlabeled and `ready-for-agent` items. Held items and legacy Live Verification Issues stay excluded, and PRs still must be open, non-draft and targeting `main`. An explicit `count` N still claims at most the newest N.
2. **Complete Pending Work without a count.** The existing bounded claim rounds stay: each round claims every currently free `ready-for-agent` item. After the round's merges, closures, direct-unblocked relabeling and release of relabel-only claims, the run starts another round when a walk claims at least one item, and stops when a walk claims nothing. It never waits, sleeps or polls. An explicit `count` N keeps the current bounded hard-cap behavior: each round claims at most `remaining = N - total claimed`, and the run stops at N or when a walk claims nothing.
3. **Claim helper.** `walk --select open` and `walk --select ready-for-agent` claim every free match when `--count` is omitted, and cap at the newest or oldest `--count` matches when it is given; an explicit `--count` must be a positive integer. The four existing claim-all selections (`only-live-verification`, `waiting-for-deployment`, `needs-operator-action` and `approved-action-pending`) keep refusing any `--count`. The walk JSON `count` is `null` when omitted.
4. **Skills and invalid arguments.** Invalid arguments still print each skill's usage line and change nothing.

This changes decision 1's default and the count-as-cost-control trade-off: an omitted `count` sweeps every currently free eligible item, while an explicit `count` remains a hard limit on selected work items. Queue labels, claims, linked groups, conflict checks, per-round fixed selection, singular run-level outputs and the claim helper's claim-all selections are otherwise unchanged.

Acceptance example: with four free `ready-for-agent` items, `complete-pending-work` with no count claims all four in round 1; if its merges unblock one more, round 2 claims it; round 3 claims nothing and stops. With explicit count `2`, the run claims at most two.
