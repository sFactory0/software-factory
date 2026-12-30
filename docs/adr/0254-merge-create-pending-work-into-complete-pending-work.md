# Merge Create Pending Work Into Complete Pending Work

**Status**: Accepted (operator confirmation through Align Design, Q1–Q3 answered yes, 2026-12-30; implemented in the pending-work skills, shared contract, triage labels, claim helper, documentation and tests). Amends [ADR 0228](0228-blocked-issues-carry-a-blocked-label.md), [ADR 0236](0236-routine-engineering-decisions-belong-to-agents.md), [ADR 0237](0237-pending-work-counts-bound-the-queue-and-labels-are-the-handoff.md), [ADR 0243](0243-one-owner-per-agent-skill-rule-and-mechanical-skill-checks.md), [ADR 0244](0244-operator-actions-are-approved-once-and-blocked-means-nothing-can-start.md), [ADR 0250](0250-approvals-are-decisions-and-operator-steps-are-the-only-operator-actions.md) and [ADR 0252](0252-merge-complete-live-verification-into-complete-pending-work.md).

## Context

`create-pending-work` and `complete-pending-work` split triage from delivery. Triage selected every state, settled routine choices, asked operator questions and approvals in chat, recorded answers, owned the operator labels, and built one pending-decision issue batch per run. Delivery selected only ready items, implemented them, and left new operator decisions for a later triage run. Moving work forward therefore took at least two skill invocations, labels were owned by two skills, and operator requests lived partly in separate decision issues instead of on the item they gate.

The operator accepted merging triage into `complete-pending-work` as one recursive loop and adding an operator-invoked skill that lists pending operator questions, approvals, and operator steps and saves answers in item bodies.

## Decision

1. **Merge and retire `create-pending-work`; add `list-operator-decisions`.** `complete-pending-work` absorbs selection, classification, routine conflict resolution, routine-choice recording, issue maintenance, request recording, operator-step verification, and every state and cause label lifecycle. The `create-pending-work` skill directory is deleted. New user-only skill `list-operator-decisions` takes no arguments (invalid input prints `Usage: list-operator-decisions` and changes nothing), scans open issues, open non-draft `main`-targeting PRs, and existing open decision issues, extracts pending operator questions, approvals, and operator steps, asks them in one [`detailed-questions`](https://github.com/YoungMahesh/software-factory/blob/main/.agents/skills/detailed-questions/SKILL.md) chat round, and records clear answers and step reports in the item bodies. It changes no labels, verifies nothing, implements nothing, runs no action, creates or closes nothing, and never merges or deploys. The eleven **Work-Item Lifecycle Skills** swap `create-pending-work` for `list-operator-decisions`.
2. **One recursive selection.** `$complete-pending-work [count | #<id> ...] [deploy]` keeps its invocation grammar and error line. Targeted `#<id>` runs use `claim-ids --select open` and accept any open state; ineligible-label redirects to `create-pending-work` are removed. Queue Phase 1 uses `walk --select open --order oldest` over every free open work item (`blocked`, unlabeled, `ready-for-agent`) in bounded claim rounds under the single shared run-wide `count` cap across both phases. Omitted `count` repeats Phase 1 only on durable progress (updates, labels, closures or recorded requests that unblock, free or create new ready work, or a walk that claimed at least one item) and free open work; unchanged pending operator requests are not progress. Phase 2 with `deploy` remains additive and deploy-set-only over carried-over Phase 1 items plus `walk --select deploy`; it repeats only Phase 2 and never loops back into Phase 1 for failed-check bug issues. The recursion includes classifying, assigning and replacing labels of open items.
3. **Operator requests live in item bodies; `list-operator-decisions` records answers only.** `complete-pending-work` records new operator questions, approvals, and operator steps in the body of the item they gate using the existing decision-block and action-record schemas; a conflict's canonical question is recorded in one affected item and linked from the others. No new separate decision issues are created. Existing open decision issues remain valid and are maintained in place until their outcomes close. `complete-pending-work` never asks the operator in either phase. `list-operator-decisions` presents pending requests in one chat round and saves clear answers as `Status: answered` and `Result: approved` or `Result: declined`, or the operator's done report on an action; ambiguous or partial replies stay pending, declined approvals stay pending and are shown again, and routine pending questions are reported for `complete-pending-work` instead of asked. Question and approval formatting follows `detailed-questions`.
4. **`complete-pending-work` owns verification and every label.** Its next run consumes recorded answers and reports: decision answers become required outcomes, a recorded approval yes applies `approved-action-pending`, and a reported-done operator step is verified read-only. It performs no operator step and runs an approved action only in Phase 2 with `deploy`. It assigns or replaces `blocked` and `ready-for-agent`, applies and clears `needs-operator-decision` once every decision is answered, resolved-by-agent, or obsolete, clears `needs-operator-action` after read-only verification that no operator step remains, applies `approved-action-pending` on a recorded yes, clears it after Phase 2 marks the action `done` or `obsolete`, and maintains `waiting-on-issue` and `waiting-for-deployment` under the existing rules.
5. **Shared contract and documentation.** The pending-work contract, both skills, triage-label copies, glossary, readme, `create-issue`, `implement-work`, ADR index, `mkdocs.yml` and documentation contract tests describe one backlog skill plus the operator request skill. The claim helper keeps its selection modes, but `complete-pending-work` uses `--select open` for targeted Phase 1 claims and no refusal message directs to the retired skill. No runtime state, dashboard surface, scheduler, automatic workflow or new repository file type is added.

```mermaid
flowchart TD
    W["Free open work item: blocked, unlabeled or ready"] -.-> P1["complete-pending-work Phase 1: oldest-first claim, classify, settle conflicts"]
    P1 -.->|agent can start| D["Implement through implement-work, review, merge"]
    P1 -.->|needs operator| R["Record question, approval or operator step in its item body; apply cause label"]
    P1 -.->|nothing to start| B["Apply state and cause labels"]
    D --> PC["Run runnable post-merge checks; keep remaining checks with cause labels"]
    R -.-> L["list-operator-decisions: scan open items, ask in chat, record answers in item bodies"]
    L -.-> N["Next complete-pending-work: verify reported-done steps read-only, replace labels"]
    N -.-> P1
    PC -.->|deploy passed| P2["Phase 2: run approved actions, pin and deploy once, verify live checks"]
    N -.->|deploy passed and eligible| P2
    P1 -.->|durable progress and free work remains, or count omitted| P1
    classDef proposed stroke-dasharray: 5 5
    class P1,P2,R,L,N,B proposed
```

Legend: solid nodes and arrows retain existing behavior; dotted nodes and arrows are new or changed behavior.

## Routine choices

Recorded under [ADR 0236](0236-routine-engineering-decisions-belong-to-agents.md):

- New operator requests reuse the existing decision-block (`Status`, numbered question, origin, diagram, recommendation, consequences, outcomes) and action-record (`### Action <k>`, `Action state`, `Result`) shapes rather than a new body schema.
- A conflict's canonical question lives in one affected item body with one `Originating PR:` or `Originating issue:` line per affected item; other affected items link to it.
- Existing decision issues and the `<!-- complete-pending-work:follow-up -->` and `<!-- complete-pending-work:recorded-answer -->` markers remain readable and maintained until their outcomes close; no migration closes or rewrites them automatically.
- The claim helper retains `ready-for-agent`, `ready-or-deploy` and `deploy` selections for compatibility while `complete-pending-work` uses `open` for Phase 1 and `deploy` for Phase 2; refusal messages no longer name a retired skill.
- `list-operator-decisions` writes answer and report records only, without claiming items or changing labels; parallel `complete-pending-work` runs reconcile the recorded state on their next pass.

## Consequences

- One recursive `complete-pending-work` invocation handles triage, labels, implementation, recorded answers and optional deployment; the operator has one backlog entry point plus `list-operator-decisions` for answering requests.
- Operator requests and answers stay on the item they gate; existing decision issues can still be answered and closed through their recorded outcomes.
- `complete-pending-work` alone owns every label and read-only verification of reported-done operator steps, and still never performs an operator step.
- `create-pending-work` and its redirect messages disappear from active skills, docs, helper messages and tests.
- No runtime enforcement, scheduler, Dashboard surface or state store is added; all behavior remains instruction text and issue bodies.
