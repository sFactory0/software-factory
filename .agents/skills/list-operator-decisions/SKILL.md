---
name: list-operator-decisions
description: List pending operator questions, approvals, and operator steps from open work items, collect the operator's answers in chat, and save them in the item bodies without implementing, verifying, or changing labels.
disable-model-invocation: true
---

# List Operator Decisions

Scan the open work items in one repository, present every pending operator question, approval request, and operator step to the operator in one chat round, and save the operator's answers in the item bodies. The next [`complete-pending-work`](https://github.com/YoungMahesh/software-factory/blob/main/.agents/skills/complete-pending-work/SKILL.md) run verifies reported-done operator steps, updates labels, and continues the work.

The shared [pending-work contract](../../../docs/agents/pending-work.md) owns request records, routing, labels, and decision authority; this file holds the invocation, the steps, and this skill's own limits.

## Limits

- This skill is the only operator-facing pending-work skill for answering requests. It asks in one [`detailed-questions`](../detailed-questions/SKILL.md) chat round and records clear answers and reports in the item bodies.
- It changes no labels, verifies nothing, implements nothing, runs no action, creates or closes nothing, ticks no checklists, opens no pull requests, changes no repository files or branches, and never merges or deploys.
- It records only clear operator answers or reports from the current run. Ambiguous or partial replies leave the affected request pending and unchanged; never invent or infer an answer.
- Routine questions are not operator requests. Report any routine pending question for `complete-pending-work` to resolve; do not ask it.
- Follow the delegation rules in [`AGENTS.md`](../../../AGENTS.md). Read open items and bodies; do not change code or labels.

## Invocation

- `$list-operator-decisions` takes no arguments. On any argument print exactly `Usage: list-operator-decisions` and change nothing.
- It resolves the target repository from the checkout with `git remote`/`gh repo view` as described in [`issue-tracker.md`](../../../docs/agents/issue-tracker.md) and scans only that repository.
- Every invocation is one bounded pass over open issues and open non-draft pull requests targeting `main`. It never repeats automatically, waits, sleeps, or polls.

## Flow

```mermaid
flowchart TD
    A{"No arguments?"} -->|No| U["Print Usage: list-operator-decisions, change nothing"]
    A -->|Yes| B["1. Read all open work items and extract pending operator requests"]
    B --> C["2. Present questions, approvals, and operator steps in one detailed-questions round"]
    C --> D["3. Record clear answers and reports in each item body"]
    D --> E["4. Report recorded, pending, and routine items; stop"]
```

## 1. Collect pending operator requests

1. Resolve the repository with `gh repo view --json nameWithOwner --jq .nameWithOwner`.
2. Read every open issue and open non-draft pull request targeting `main`, including its body and labels. Include existing open decision issues that still hold pending blocks.
3. Extract only the pending [operator requests](../../../docs/agents/pending-work.md#operator-requests-and-list-operator-decisions):
   - **Operator questions:** decision blocks with `Status: pending` that are reserved to the operator under [decision authority](../../../docs/agents/pending-work.md#decision-authority). Leave questions settled as `answered` or `resolved-by-agent` alone.
   - **Approval requests:** pending [operator actions](../../../docs/agents/pending-work.md#operator-actions) that an agent carries out only after the operator approves, where no clear `approved` result is recorded. Show the target, exact commands, effect, and how to undo it; mark an irreversible action "Irreversible: cannot be undone". A declined approval stays pending so it is shown again on the next run.
   - **Operator steps:** pending actions only the operator can perform by hand, such as a sign-in or saving a credential. Include the exact instructions and preconditions.
4. Skip routine choices, already answered decisions, approved actions waiting for `complete-pending-work`, and completed or obsolete actions. If a pending question is actually routine, do not ask it; list it in the final report for `complete-pending-work`.
5. Deduplicate questions shared by several items: present the canonical block once and name the linked items.

## 2. Ask the operator

- Present every answerable question and approval request in one [`detailed-questions`](../detailed-questions/SKILL.md) chat round (plain chat text, never a multiple-choice question tool).
- Use the detailed-questions order for each question: origin, compact Mermaid diagram, numbered question with recommended answer, and consequences of the recommendation and the main alternative. Question and approval blocks are separated by `---`.
- Present operator steps in the same round as a short numbered list naming the item, exact step, target, and what evidence completes it.
- Include no secret value or private project detail. Use a placeholder or configuration name instead; omit sensitive material and report the omission.
- Wait for the operator's reply. Ask no follow-up round for unanswered requests; the operator can invoke the skill again later.

## 3. Record answers and reports

1. For each clear operator answer to an operator question, update its canonical decision block in place in the item body (or existing decision issue):
   - Change `Status: pending` to `Status: answered`.
   - Preserve the numbered question, origin, Mermaid diagram, recommended answer, consequences, and links.
   - Record the unambiguous answer, the date, and its required outcomes: ADR change, implementation change, both, revert/cleanup, or rejection.
   - Never create a second record or a separate answer issue.
2. For each clear approval or rejection of an approval request, update its action record in the item body:
   - Add `Result: approved` or `Result: declined`, with the date and the operator's exact scope (target and effect).
   - Keep `Action state: pending`; only the next `complete-pending-work` run sets `approved-action-pending` or executes the action.
   - Approval covers only the named target and effect.
3. For each operator report that a step is done, add the operator's report, date, and observed evidence to the action record in the item body. Do not mark `Action state` done; `complete-pending-work` verifies the report read-only and records completion.
4. For ambiguous, partial, or missing answers, leave the relevant block or action unchanged. Record nothing inferred.
5. Change no labels, comments (other than the updated body block), checklist items, or other text.

## 4. Report

Report:
- the repository and number of open items scanned;
- requests presented: questions, approvals, and operator steps, with item links;
- answers and reports saved, and requests left pending or ambiguous;
- routine pending questions returned for `complete-pending-work`;
- no labels, code, actions, or verification changed.

Then stop. The operator's next `complete-pending-work` run consumes the recorded answers, verifies reported-done operator steps read-only, recomputes labels, and continues the work.
