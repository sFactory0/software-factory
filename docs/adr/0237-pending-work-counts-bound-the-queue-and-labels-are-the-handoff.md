# Pending-Work Counts Bound the Queue and Labels Are the Handoff

**Status**: Accepted (operator design decisions, 2026-12-22); implemented in the pending-work skills, shared contract, triage labels and VISION principle 13. Amends [ADR 0228](0228-blocked-issues-carry-a-blocked-label.md) (labels apply to PRs, `ready-for-agent` is the opposite of `blocked`, no repository-wide label sweep) and [ADR 0230](0230-complete-pending-work-batches-live-verification.md) (live tasks are counted only on the selected work items). Builds on [ADR 0236](0236-routine-engineering-decisions-belong-to-agents.md).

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

## Trade-offs

- A `blocked` item older than the newest `count` stays blocked until a larger `count` reaches it, and a ready item outside the window waits the same way. The operator controls the cost of a run instead of every run sweeping the repository.
- A selected item that proves fixed or blocked still uses its place in `count`; the operator reruns with a larger `count` for more work.
- An item with an open question stays `blocked` as a whole and waits for the decision, except for slices a run discovers and handles independently.
- A below-threshold live task keeps its item `ready-for-agent`, so it can be reselected while it remains among the newest items.
- Existing open items are unlabeled and need one `create-pending-work` triage before `complete-pending-work` can take them.

## Consequences

- The skills shrink to select, classify, decide or implement, label and report; details live in [the pending-work contract](../agents/pending-work.md) and [triage labels](../agents/triage-labels.md).
- `save-changes` opens PRs with `ready-for-agent`; `issue-tracker.md` documents labels at creation. No runtime behavior, Factory state field, dashboard surface or automatic workflow changes ([ADR 0179](0179-github-workflows-run-only-by-manual-dispatch.md)).
