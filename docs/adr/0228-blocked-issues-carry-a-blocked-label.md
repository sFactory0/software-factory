# Blocked Issues Carry a Blocked Label

**Status**: Accepted (operator decision, 2026-12-21); implemented in the repository on 2026-12-21. Applies principles 8 and 12 of `VISION.md`. Does not reopen the retired dashboard issue workflows of [ADR 0160](0160-manually-selected-github-issues-drive-automation-runs.md) and [ADR 0164](0164-manually-refreshed-issue-dependency-graph.md); those remain retired under [ADR 0225](0225-retire-automations-and-testing-from-the-core-factory-stack.md). Amended by [ADR 0242](0242-complete-live-verification-deploys-and-verifies.md), which retires the `needs-live-verification` label. Amended by [ADR 0244](0244-operator-actions-are-approved-once-and-blocked-means-nothing-can-start.md): `blocked` means no agent can start any part of the item. Amended 2026-12-27: cause labels are `needs-operator-decision`, `needs-operator-action` and `waiting-on-issue` (ADR 0244 amendment). Amended by [ADR 0249](0249-post-merge-checks-stay-on-their-issues-and-labels-have-categories.md): a blocked item carries at least one cause label, `waiting-for-deployment` joins the cause labels, and `only-live-verification` marked legacy issues only. **Amended by** [ADR 0252](0252-merge-complete-live-verification-into-complete-pending-work.md): legacy verification issues and their label retire, and `create-pending-work` owns and clears `needs-operator-decision` and `needs-operator-action`. **Amended by** [ADR 0254](0254-merge-create-pending-work-into-complete-pending-work.md): `complete-pending-work` owns every label lifecycle and records operator requests in item bodies.

**Amended by**: [ADR 0237](0237-pending-work-counts-bound-the-queue-and-labels-are-the-handoff.md) applies the labels to PRs, makes `ready-for-agent` the exclusive opposite of `blocked` on every open work item, and replaces the repository-wide label sweep with reconciliation of the selected work items. [ADR 0230](0230-complete-pending-work-batches-live-verification.md) adds qualifying live verification tasks, their original issues, and matching bug issues to Complete Pending Work's handled scope; issue bodies remain the source of truth.

## Context

The pending-work skills use GitHub issues as the durable queue. [`triage-labels.md`](../agents/triage-labels.md) names the gate labels `needs-decision` and `needs-live-verification`, and [`pending-work.md`](../agents/pending-work.md) says to apply them from a ledger, but it did not guarantee that every blocked open issue carried a label. The open issues #714, #708, #681 and #305 were blocked or waiting on external gates with no label. #714 was a decision issue with two pending blocks that never received `needs-decision`; #622 and #584 had pending questions routed from #714 but carried only `needs-live-verification`. Other open issues carried a cause label without an umbrella status. The operator could not tell from the issue list which issues were blocked and had to open each issue to find out.

## Decision

1. **Every blocked open issue carries `blocked`.** An open GitHub issue is blocked when its remaining work or acceptance needs an external change:
   - an unanswered operator decision or pending decision block, including the open originating issue of a pending block;
   - a live verification gate;
   - an open native blocking issue (`blocked_by`, or the `Blocked by: #<n>` fallback) or remaining scope routed to an open issue;
   - a required operator action or checklist item.

   Settled implementable work and ordinary open requests are not blocked. `blocked` applies to issues only; PRs remain governed by checks, review, and the merge gate.

2. **Keep the cause labels alongside it, and never with `ready-for-agent`.** `needs-decision` and `needs-live-verification` keep their meanings. An originating issue with a routed pending block carries `blocked` and `needs-decision` and links to the decision issue holding the question. `ready-for-agent` remains for fully specified settled work; `blocked` never appears on the same issue.

3. **The issue body is the source of truth.** Pending questions, the recorded gate, blocker links, and the operator checklist explain why the issue is blocked. `blocked` and the cause labels mirror those recorded facts; they are not a separate state store. Record each label change in an issue comment with its evidence.

4. **The pending-work skills own reconciliation.** On each run, `create-pending-work` reconciles `blocked` and the cause labels for every open issue in the target repository, not only candidates reached before stopping. It derives blocked state from recorded pending blocks, routed origins, live-gate records, native blockers, and required operator actions or checklists; an unclear gate is classified by a read-only child rather than guessed. It applies or clears labels and comments the evidence. `complete-pending-work` applies `blocked` and `needs-decision` when it creates a pending-question issue or confirms a pending block on an open origin, clears resolved labels on items it updates or closes, and handles the verification originals and matching bug issues selected by ADR 0230's qualifying phase. It does not sweep unrelated issues; `create-pending-work` owns the full label reconciliation.

5. **No new automation or state store.** GitHub keeps the labels. No automatic GitHub Actions workflow is added ([ADR 0179](0179-github-workflows-run-only-by-manual-dispatch.md)), no Factory Dashboard surface or Factory state field is added, and no runtime code changes.

## Amendment: PRs, readiness and bounded reconciliation (ADR 0237)

[ADR 0237](0237-pending-work-counts-bound-the-queue-and-labels-are-the-handoff.md) amends decisions 1, 2 and 4: `blocked` and `ready-for-agent` apply to PRs as well as issues; every open work item carries exactly one of them; and `create-pending-work` reconciles labels only on its selected work items instead of every open issue.

## Rejected alternatives

- **Use the existing gate labels alone.** The operator would have to know that both `needs-decision` and `needs-live-verification` mean blocked, while issues waiting on an open issue, native blocker, or operator checklist have no fitting cause label.
- **Synchronize labels with an automatic GitHub Actions workflow.** Repository workflows run only by manual dispatch (ADR 0179); the manual pending-work runs already own the label contract.
- **Store blocked state in Factory state or the dashboard.** That duplicates GitHub issue state and drifts from the pending questions, gate records, and checklists in each issue.
- **Label every non-blocked issue `ready-for-agent`.** Not every open issue is fully specified and settled; an issue without `blocked` may still be an ordinary open request. Only settled, fully specified work is `ready-for-agent`.

## Consequences

- [`triage-labels.md`](../agents/triage-labels.md) lists four canonical labels: `blocked`, `needs-decision`, `needs-live-verification`, and `ready-for-agent`; the Resource Plane copy stays identical.
- The operator can filter GitHub issues by `blocked` and open an issue to see the pending questions, gate record, blocker links, or checklist that say why.
- `create-pending-work` reconciles blocking labels across every open issue on each run; `complete-pending-work` keeps labels current on pending-question issues, their open origins, and handled items. An issue that becomes blocked outside a pending-work run waits for the next reconciliation sweep.
- A one-time cleanup creates the `blocked` label and applies it to every currently blocked open issue, adding missing `needs-decision` labels to #714, #622, and #584.
- The shared contract lives in [`pending-work.md`](../agents/pending-work.md#labels-and-live-gates), `.agents/skills/create-pending-work/SKILL.md`, and `.agents/skills/complete-pending-work/SKILL.md`. No runtime behavior changes.

## Verification

- `sandboxes/tests/test_documentation_contracts.py` checks the canonical label vocabulary, the identical Resource Plane triage-labels copy, and the ADR index and navigation.
- `pnpm check` verifies the documentation build and affected documentation contract tests.

## Amendment: live verification (ADR 0242)

[ADR 0242](0242-complete-live-verification-deploys-and-verifies.md) retired the `needs-live-verification` cause label. A pending post-merge check no longer blocks the item (decision 1). Post-merge checks moved to a separate record under ADR 0242, then to their origin issue's `## Live checks` section under [ADR 0249](0249-post-merge-checks-stay-on-their-issues-and-labels-have-categories.md); [ADR 0252](0252-merge-complete-live-verification-into-complete-pending-work.md) retires the legacy verification issues, their label and the separate verification skill, whose procedure is `complete-pending-work` deploy mode.

## Amendment: startable work is not blocked (ADR 0244)

[ADR 0244](0244-operator-actions-are-approved-once-and-blocked-means-nothing-can-start.md) amends decisions 1 and 2: an item is `blocked` only when no agent can start any part of it, and the cause labels `needs-decision` and `needs-operator` sit beside either state label.

## Amendment: cause-label names and waiting-on-issue (2026-12-27)

The 2026-12-27 [ADR 0244 amendment](0244-operator-actions-are-approved-once-and-blocked-means-nothing-can-start.md) renames the cause labels `needs-decision` and `needs-operator` to `needs-operator-decision` and `needs-operator-action`, and adds `waiting-on-issue` beside either state label whenever an open native blocker (`blocked_by` or `Blocked by: #<n>`) or remaining scope routed to an open origin issue gates any required part. The issue body names the blocking issue(s); the skills apply the label when the gate exists, including when a conflict check adds a native blocker or `Blocked by:` line, and clear it when no dependency or routed-scope gate remains. The original decisions and context above keep the old names as history.

## Amendment: approvals are decisions (2026-12-29)

The [ADR 0250](0250-approvals-are-decisions-and-operator-steps-are-the-only-operator-actions.md) amendment adds the cause label `approved-action-pending` for an approved action that has not run, and limits `needs-operator-action` to steps no agent can perform. Approvals carry `needs-operator-decision`. Its `blocked` rule is unchanged. [ADR 0252](0252-merge-complete-live-verification-into-complete-pending-work.md) makes `create-pending-work` the sole owner that verifies reported-done operator steps and clears `needs-operator-decision` and `needs-operator-action`; both `complete-pending-work` modes may apply them only as handoff.

## Amendment: simplify workflow labels to six positive labels (2027-01-01)

Operator confirmation through Align Design (`Q1`–`Q6`, 2027-01-01) retires the `blocked` label and merges `needs-operator-decision` and `needs-operator-action` into `needs-operator`. Workflow labels are now six positive labels: `ready-for-agent`, `needs-operator`, `waiting-on-issue`, `waiting-for-deployment`, `approved-action-pending`, and `claimed`. Presence of `ready-for-agent` means at least one part is startable; absence beside one or more cause labels means nothing can start; no workflow labels means new/untriaged. `sandboxes/scripts/pending_work_claims/` is unchanged. Earlier text stays as history. Live GitHub label migration and deletion of `blocked`, `needs-operator-decision`, `needs-operator-action`, `only-live-verification`, `bug`, and `enhancement` happen after this change merges.
