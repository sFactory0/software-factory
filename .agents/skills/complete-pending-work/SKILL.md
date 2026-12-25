---
name: complete-pending-work
description: Implement, repair and merge the newest ready-for-agent PRs and issues, file bugs found along the way, move pending live checks into one verification issue, and record new operator decisions.
disable-model-invocation: true
---

# Complete Pending Work

Implement the newest `count` `ready-for-agent` work items (PRs and issues) in one repository, including the decisions [`create-pending-work`](../create-pending-work/SKILL.md) recorded. It implements, checks and merges; it never deploys or verifies live.

The shared [pending-work contract](../../../docs/agents/pending-work.md) holds the rules; this file holds the invocation, the steps and this skill's own limits.

## Limits

- Follow the delegation rules in [`AGENTS.md`](../../../AGENTS.md):
  - Keep coordinator context to metadata, triage reports, PR links, check results and decisions.
  - Run independent work in parallel.
  - Give writing subagents isolated worktrees.
  - Name ADRs and an exit criterion in every brief.
  - Subagents start no nested subagents.
- Settle routine engineering choices yourself under [decision authority](../../../docs/agents/pending-work.md#decision-authority) and implement them in this run.
- Never ask the operator a question, in chat or with the AskUserQuestion tool or any other question tool; record only operator decisions, in step 7.

## Invocation

- `$complete-pending-work [count]` takes one optional positive integer, default `1`.
- On any other argument print `Usage: complete-pending-work [count]` and change nothing.
- Runs may overlap in one sandbox: each claims its work items before doing anything else, so no two runs take the same item ([work claims](../../../docs/agents/pending-work.md#work-claims)).
- Code changes only through writing-subagent worktrees.

## Flow

```mermaid
flowchart TD
    A{"Valid argument?"} -->|No| U["Print usage, change nothing"]
    A -->|Yes| B["1. Select and claim"]
    B --> C["2. Classify and check conflicts"]
    C -->|"Conflict needs the operator"| E["Own decision issue for the conflict"]
    C -->|"Settled, unaffected work"| D["3. Implement"]
    C -->|"Nothing to implement"| H["6. Move live checks"]
    D -->|"Operator decision or blocker"| I["7. Update, record, report"]
    D --> F["4. Review and merge"]
    F --> G["5. File bugs"]
    G -->|"Settled bugs: one repair pass"| D
    G --> H
    H --> I
    E --> I
```

## 1. Select and claim

1. Claim with the helper, never by listing items yourself.
2. Resolve the repository with `gh repo view --json nameWithOwner --jq .nameWithOwner`.
3. Run `python3 sandboxes/scripts/pending_work_claims walk --repo <owner/name> --select ready-for-agent --count <count>`. It prints JSON with `claimed`, `held` and `failed`.
4. Do not inspect held items; report their numbers.

What the helper claims and why the selection is then fixed: [Selection](../../../docs/agents/pending-work.md#selection) and [work claims](../../../docs/agents/pending-work.md#work-claims).

## 2. Classify

1. A read-only subagent per selected work item applies the shared [classification brief](../../../docs/agents/pending-work.md#classification-brief) against `main`. It returns a triage report: settled work with evidence, routine choices, operator decisions, bugs found, and external blockers. Never ask a [settled decision](../../../docs/agents/pending-work.md#recorded-answers-pending-questions-and-routing) again.
2. Run the [conflict check](../../../docs/agents/pending-work.md#conflict-check): claimed items against each other and every other open `ready-for-agent` item.
3. Settle routine conflicts.
4. For each conflict that needs the operator, do not ask: publish its own decision issue with `create-issue`, label the affected items `blocked` and `needs-decision`, and leave them out of steps 3–4. Continue with every unaffected item.

## 3. Implement

1. Group settled work into independently reviewable change sets.
2. Invoke [`implement-work`](../implement-work/SKILL.md) using the shared [skill handoffs](../../../docs/agents/pending-work.md#skill-handoffs). Supply:
   - assigned settled scope, evidence and recorded decisions;
   - relevant ADRs and coordinator-assigned ADR numbers;
   - acceptance criteria and live checks;
   - the existing PR branch when repairing one;
   - this run's limits.
3. Require the PR evidence policy and issue references `Refs #<n>`, never `Closes`, so acceptance and issue closure remain with this caller.
4. A selected PR is repaired on [its own branch](../../../docs/agents/pending-work.md#skill-handoffs), and a [recorded rejection](../../../docs/agents/pending-work.md#recorded-answers-pending-questions-and-routing) produces no PR.
5. Dispatch only the helper's **PREPARE** portion to each writing subagent in an isolated worktree. The helper owns implementation, repairs, `pnpm check`, and PR preparation; its subagents keep to the [execution roles](../../../docs/agents/pending-work.md#skill-handoffs) and ask no questions.
6. Require its delivery result: branch and PR URL, check evidence and missing evidence, routine choices with rationale, and any operator decision or blocker.
7. Continue independently safe settled work; return dependent work to this caller for step 7 without asking the operator.

## 4. Review and merge

1. Run `implement-work`'s **REVIEW/MERGE** portion as the coordinator: obtain independent review and merge through the shared [merge gate](../../../docs/agents/pending-work.md#merge-gate).
2. [`save-changes`](../save-changes/SKILL.md) step 5 takes the [merge lock](../../../docs/agents/pending-work.md#work-claims) for each merge; do not wrap it in another lock.
3. Defer feedback until the final merge of the invocation, including repairs, in step 7.

## 5. File bugs

1. File every distinct bug found while implementing or testing, as [Bugs](../../../docs/agents/pending-work.md#bugs-found-during-the-run) states: use [`create-issue`](../create-issue/SKILL.md) for a new ordinary issue after relevant deduplication, or update the matching issue yourself.
2. Fix settled bugs in one bounded repair pass through `implement-work` in steps 3–4.

## 6. Move live checks

Never deploy or verify live: that is [`complete-live-verification`](../complete-live-verification/SKILL.md), which only the operator invokes. Move the pending post-merge live checks of merged code from every selected item, and every bug fixed in this run, with nothing else left, following [Live Verification Issues](../../../docs/agents/pending-work.md#live-verification-issues) and [moving checks](../../../docs/agents/pending-work.md#moving-checks).

## 7. Update, record, report

- **Work items.** Comment completed work. Close a work item or keep it open, and tick checklists, per [issue maintenance](../../../docs/agents/pending-work.md#issue-maintenance).
- **Labels.** Label each handled work item, and the issue or PR paired with it, per [Labels](../../../docs/agents/pending-work.md#labels-and-live-gates): `ready-for-agent` or `blocked`, never both.
- **Decisions.** Apart from the per-conflict issues of step 2, use `create-issue` to publish at most one new [pending decision issue](../../../docs/agents/pending-work.md#pending-question-issues) for the run, holding every other new operator decision as `Status: pending` blocks, and apply `blocked` and `needs-decision` to each open origin yourself.
- **Feedback.** After the final merge, including repairs, follow [`save-changes`](../save-changes/SKILL.md) step 6 once for the coordinated run. No subagent or individual PR submits a separate batch; submit no empty batch and do not duplicate bug issues.
- **Claims.** After the final work-item updates, release every claim this run made, including conflict-check claims, complete or not:
  - `python3 sandboxes/scripts/pending_work_claims release-own --repo <owner/name> --issues <n,...> --prs <n,...>`, passing each claimed item and its `linked_issues` from the walk output.
  - Report any item the helper keeps or fails to release. Ownership and crash rules: [work claims](../../../docs/agents/pending-work.md#work-claims).

**Report:**

- claimed work items and held items;
- merged PRs, and open items with reasons;
- closed and updated items;
- agent choices;
- the Live Verification Issue URL or none, with the tasks moved or linked;
- bug issue URLs;
- blockers and released claims;
- the pending decision issue URL or none.

Then stop; a run never starts another.
