# Approvals Are Decisions, and Operator Steps Are the Only Operator Actions

**Status**: Accepted (operator design confirmation through Align Design, 2026-12-29: Q1 capability-only test, Q1b approvals may cover sandbox termination, Q2 approvals asked and recorded by `create-pending-work`, Q3 `approved-action-pending` label, Q4 one relabeling run, Q5 one ADR); implemented in the pending-work contract, the skills, the claim helper and AGENTS.md. Amends [ADR 0228](0228-blocked-issues-carry-a-blocked-label.md), [ADR 0237](0237-pending-work-counts-bound-the-queue-and-labels-are-the-handoff.md), [ADR 0238](0238-agents-never-terminate-sandboxes-they-did-not-create.md), [ADR 0242](0242-complete-live-verification-deploys-and-verifies.md) and [ADR 0244](0244-operator-actions-are-approved-once-and-blocked-means-nothing-can-start.md). **Amended by** [ADR 0252](0252-merge-complete-live-verification-into-complete-pending-work.md): the separate verification skill merges into `complete-pending-work` deploy mode, and `create-pending-work` owns verifying reported-done operator steps and clearing both `needs-operator-*` labels. **Amended by** [ADR 0254](0254-merge-create-pending-work-into-complete-pending-work.md): `list-operator-decisions` asks and records approvals in item bodies; `complete-pending-work` records requests, verifies reported-done operator steps read-only from bodies, and owns every label. **Amended 2027-01-01** (`Q3`, `Q6`): both `list-operator-decisions` and `complete-pending-work` read and follow `reconcile-work-items` to verify reported-done operator steps read-only, retire outdated/waived requests (`Status: obsolete` / `Action state: obsolete`), apply `approved-action-pending` when `Result: approved` has no open follow-up gating its scope, and clear `needs-operator-action` only after verified read-only evidence leaves no pending step.

## Context

[ADR 0244](0244-operator-actions-are-approved-once-and-blocked-means-nothing-can-start.md) treated an approval as an operator action carrying `needs-operator-action`, asked by the former separate verification skill in one approval session. That label then covered two different things: a choice the operator makes (approve or decline a settled step) and a step only the operator can perform by hand, such as a sign-in or saving a credential. Its label also could not find an approved action that had not run yet, because the operator's answer cleared the gate.

## Decision

1. **Approval is an operator decision.** A step an agent may perform after approval is recorded in its item's body as an action and carries `needs-operator-decision` until the operator answers. `create-pending-work` asks and records each approval answer. `complete-pending-work` in either mode asks nothing.
2. **`needs-operator-action` marks operator steps only**: steps no agent can perform even when asked, such as a sign-in or saving a credential. The item records each step. After the operator reports it done, `create-pending-work` verifies it read-only and clears the label when no operator step remains; `complete-pending-work` modes never verify, perform or clear operator steps.
3. **Capability decides the label.** A step is an operator step only when no agent can perform it, whatever the operator asks. Steps an agent could perform, including terminations under decision 4, need an approval.
4. **An approval may cover terminating a sandbox the run did not launch.** [ADR 0238](0238-agents-never-terminate-sandboxes-they-did-not-create.md) is amended: an agent does not terminate such a sandbox unless an approval names that exact sandbox. The run re-checks the named target immediately before terminating it, as it does before every irreversible action.
5. **`approved-action-pending` marks an approved action that has not run.** `create-pending-work` applies it when an approval is answered yes. The item is `blocked` while it holds the label, because only `complete-pending-work` deploy mode runs the action and clears the label when the action is `done` or `obsolete`. A failed approved action keeps the label, so a later run retries it under the existing retry rules; neither `complete-pending-work` mode applies the label itself.
6. **A declined or unanswered approval keeps `needs-operator-decision`.** A later `create-pending-work` run asks again, as [ADR 0244](0244-operator-actions-are-approved-once-and-blocked-means-nothing-can-start.md) already required for a declined action.
7. **Relabeling existing items.** One `create-pending-work` run reclassifies every open item labeled `needs-operator-action` under decisions 1–3 and records an evidence comment on each change. Operator steps keep the label; approval-only steps move to `needs-operator-decision`; an approval already answered yes gains `approved-action-pending`.
8. Everything else in ADRs 0237, 0242 and 0244 stays: one `count` for the queue, the shared rollout and its budgets, and the recheck before irreversible actions. Approval in chat remains a stopgap until the Factory Dashboard takes approvals ([VISION](https://github.com/YoungMahesh/software-factory/blob/main/VISION.md) principle 11).

```mermaid
flowchart TD
    W["Work item with a pending step"] --> Q{"Can an agent perform it, even if asked?"}
    Q -->|"No: sign-in or credential entry"| A["needs-operator-action"]
    Q -->|"Yes: approval needed"| D["needs-operator-decision"]
    D --> C["create-pending-work asks and records the answer"]
    C -->|"Yes"| P["approved-action-pending: item blocked"]
    C -->|"No or unanswered"| K["needs-operator-decision stays; asked again"]
    P --> R["complete-pending-work deploy mode re-checks the target and runs the action"]
    R -->|"done or obsolete"| X["Label cleared"]
    A --> O["Operator performs the step; agent verifies read-only"]
```

## Consequences

- Approvals reach `complete-pending-work` deploy mode through `create-pending-work`, so an approved step waits for at least one more run. The one approval session of ADR 0244 is removed.
- An agent can terminate a named sandbox it did not launch after approval. The named target and the immediate recheck are the only guards, so the approval text must name the exact sandbox.
- A declined approval is asked again on each `create-pending-work` run until answered.
- `needs-operator-action` now means a step no agent can perform. The items labeled with it before this ADR are reclassified by the run that decision 7 names; until that run, some still carry the old meaning.

## Trade-offs

- Splitting approval from execution costs one extra run for each approved action, in exchange for one meaning per label and a visible queue of approved work.
- Allowing approved terminations of sandboxes the run did not launch relaxes ADR 0238 for named targets only. The approval, the named target and the recheck are the controls.

## Amendment: shared read-only verification via reconcile-work-items (2027-01-01)

Operator confirmation through Align Design (`Q3`, `Q6`, 2027-01-01) shares read-only operator-step verification and operator-label reconciliation across both pending-work entry points via [`reconcile-work-items`](https://github.com/YoungMahesh/software-factory/blob/main/.agents/skills/reconcile-work-items/SKILL.md) while keeping earlier text as history:

- **Shared read-only verification (`Q6`).** Both `list-operator-decisions` (before presenting Round N and after saving replies) and `complete-pending-work` read and follow `reconcile-work-items` to verify reported-done operator steps read-only. `Action state: done` is written only when read-only evidence confirms completion; when no automated check exists or evidence is missing/inconclusive, `Action state: pending` and `needs-operator-action` stay with the gap recorded. Neither caller ever performs an operator step.
- **Obsolescence and approval label (`Q1`, `Q3`).** `reconcile-work-items` marks outdated or waived actions/steps `Action state: obsolete` with date, attribution, and verified evidence (or a recorded operator waiver), applies `approved-action-pending` when `Result: approved` has no open follow-up gating its scope, and clears `approved-action-pending` when the action is `done` or `obsolete`. Only `complete-pending-work` with `deploy` (Phase 2) executes approved actions.

## Amendment: merge operator labels into needs-operator (2027-01-01)

Operator confirmation through Align Design (`Q1`–`Q6`, 2027-01-01) merges `needs-operator-decision` and `needs-operator-action` into one `needs-operator` label and retires `blocked`. The distinction between decisions/approvals (asked by `list-operator-decisions`) and operator-only steps (verified read-only via `reconcile-work-items`) stays in the item body; `needs-operator` clears only once no operator decision, unanswered/declined approval, or pending operator step remains. `approved-action-pending` is unchanged. Earlier text stays as history.
