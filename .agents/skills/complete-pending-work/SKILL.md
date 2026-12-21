---
name: complete-pending-work
description: Complete settled GitHub work, merge PRs, batch pending live verification, repair discovered settled bugs, and record remaining gates and decisions in bounded runs.
disable-model-invocation: true
---

# Complete Pending Work

Act as the orchestrator for a bounded batch of pending GitHub work in one repository. Follow the delegation rules in [`AGENTS.md`](../../../AGENTS.md): keep orchestrator context to item metadata, work ledgers, PR links, check results, and operator decisions; fan independent work out to parallel subagents; give writing children isolated worktrees; name ADRs and an exit criterion in every brief; children start no further subagents. GitHub issues and PRs are the durable slices of the work: a run ends after recording any unanswered operator questions as pending-question issues rather than continuing a long conversation. The companion [`create-pending-work`](../create-pending-work/SKILL.md) skill owns all operator questions and records clear answers ahead of a run; this skill handles all PRs, implements settled work in writing worktrees, never asks the operator questions, records newly discovered decisions in one pending-question issue per run, and consumes answered decisions. After normal merges it also scans every open live-verification issue, with a verification phase only at five or more distinct pending tasks, under [ADR 0230](../../../docs/adr/0230-complete-pending-work-batches-live-verification.md). The shared selection, classification, issue-triage, answer-routing, pending-question, live-verification, and merge-gate rules live in [`docs/agents/pending-work.md`](../../../docs/agents/pending-work.md).

## Invocation

`$complete-pending-work [count]` accepts one optional positive integer. Default `count` to `1`. On any other argument, print `Usage: complete-pending-work [count]` and change nothing.

Run only one invocation at a time per target GitHub repository, resolved from the checkout with `git remote`/`gh repo view` as described in [`issue-tracker.md`](../../../docs/agents/issue-tracker.md). Different repositories are independent. This skill reads and writes the target repository's PRs and issues and changes code only through writing-subagent worktrees.

## 1. Select work

Build the queue and apply the [recorded-answer and pending-question routing](../../../docs/agents/pending-work.md#recorded-answers-pending-questions-and-routing) from the [pending-work contract](../../../docs/agents/pending-work.md). Sort each group newest by `createdAt` first in this order:

1. **Actionable open PRs targeting `main`**. Skip drafts and non-`main` PRs.
2. **Skill-created decision issues**, identified by the hidden body marker `<!-- complete-pending-work:follow-up -->`, including pending-question issues and open follow-up decision issues.
3. **Eligible open issues**, using [`issue-tracker.md`](../../../docs/agents/issue-tracker.md). Exclude issues referenced by an open PR's title or body as the whole reference `#<n>`.

Take `count` picked items in total. Inspect candidates as needed to distinguish actionable work from blocked work. A PR or issue blocked by an unanswered operator decision is skipped and reported without consuming a slot; if no open decision issue already records that decision, collect the question for step 8 instead of picking the item. A candidate blocked only by an external or non-decision blocker is reported without consuming a slot. A live gate is one such blocker: an issue whose remaining work is gated is reported without consuming a slot, while its settled implementation work still counts as picked work. Selection continues until `count` is filled or the queue is exhausted. Name the picked items.

## 2. Classify work in parallel

Dispatch one read-only subagent per picked item in parallel. For a large item, split independent areas across read-only subagents. Give each the shared [classification brief](../../../docs/agents/pending-work.md#classification-brief) and have it return a compact work ledger without changing files: settled items with supporting files and required outcomes, operator decisions with origin facts and recommended answers, and non-decision blockers. Never ask a recorded answer again. A child that cannot settle an item places it under operator decisions or blockers; it does not choose. Never ask the operator in chat; collect every unresolved operator decision for step 8.

## 3. Complete settled work

Group settled implementation items into independently reviewable, mergeable change sets (PRs). A change set may span picked items, and one item may need several change sets; split when slices are independent. A picked item with an unresolved operator decision enters step 8 without a writing subagent or change set; leave its PR open.

Dispatch each ready change set to a writing subagent in its own isolated worktree; run independent sets in parallel. Assign one writing subagent as owner for each picked PR that needs repair. A new PR's owner is the child that opened it. The orchestrator owns ADR numbering and decides whether an ADR must be added or amended; the owning writing child makes the ADR edit and its [`docs/adr/index.md`](../../../docs/adr/index.md) entry as part of its settled work. When both an ADR change and implementation work are required, include both in the same PR; when only the ADR changes, open a docs-only PR.

Each writing child must:

1. Implement only its assigned settled items and required ADR updates. For a picked PR, repair its existing branch applying the recorded answers routed to it; never open a replacement PR. For a picked decision issue, apply only its answered blocks whose originating PR or issue is closed or absent. For a picked ordinary issue, implement its recorded operator decisions and remaining settled work.
2. Run `pnpm check` as [`save-changes`](../save-changes/SKILL.md) step 3 requires. Commit only the change set's files, sync with `origin/main` per `save-changes` steps 2–3, and push the branch. For a picked PR, update its PR body evidence with `gh pr edit <number> --body-file <file>` per [`pr`](../pr/SKILL.md). For a new change set, open a PR against `main` per [`pr`](../pr/SKILL.md) and [`save-changes`](../save-changes/SKILL.md) step 4, referencing each affected picked issue with `Refs #<n>`, never `Closes #<n>`.
3. Stop and return an operator decision, semantic conflict, blocker, or no-progress loop instead of deciding it. For an operator decision, include the same origin facts as step 2. Never ask the user, merge, create, comment on, or edit issues, close PRs or issues, or start subagents.
4. Return a compact result: branch, PR URL, touched files, check verdict, and any blocked item.

A recorded rejection produces no implementation PR. If an open PR implements only rejected work, the orchestrator comments the rejection and closes that PR. If the rejection still needs an ADR change, cleanup, or revert, handle that as settled work before closing the originating item.

## 4. Merge sequentially

Merge PRs one at a time, newest by `createdAt` first, through the shared [merge gate](../../../docs/agents/pending-work.md#merge-gate). Never ask the user once that gate passes. Leave a PR open and report the gap when a check fails, an ADR conflict or semantic conflict needs an operator answer, an external blocker remains, or an unanswered decision still needs a pending-question issue; record any new question in step 8. Defer `save-changes` step 6 until after the last merge, including step 6 repair merges.

## 5. Batch live verification

After normal selected work and merges, follow the shared [batched live-verification procedure](../../../docs/agents/pending-work.md#batched-live-verification). First record newly discovered live gates on handled issues and apply their cause labels so this scan includes them. Paginate **all** open `needs-live-verification` issues in the resolved target repository, even when no ordinary item was picked or merged. Count distinct pending verification tasks from issue bodies, including blocked tasks and deduplicating shared retests; this count is independent of the optional invocation count. Below five, report the pending count without starting a verification phase. There is no override.

At five or more, classify tasks through read-only children and attempt runnable work within existing prerequisites. When runnable progress is possible, pin latest remote `main` once after the normal merges; allow at most one coordinated, scoped rollout with each required stack action once in dependency order. Reuse healthy matching deployments and resume existing waiting checkpoints. Follow the shared limits, strict Factory Host SSH boundary, T3 Code shared `preview_*` browser requirement, truthful component provenance, per-task evidence, and failed-check retry conditions. Record blockers when progress is impossible; do not deploy merely to try again. Never move the pinned revision or start another verification phase in this invocation.

## 6. Repair discovered bugs once

Follow [live findings and the repair pass](../../../docs/agents/pending-work.md#live-findings-and-the-repair-pass). Discovered bugs whose fixes are settled **must** enter the existing writing-child, check, review, and merge process from steps 3–4 in the same invocation, in one bounded repair pass. Collect unanswered bug decisions for step 8. Do not deploy or live-retest repair commits; preserve the exact tested deployment separately from the later fix commit. New pending retests never start another phase or rollout.

## 7. Record bugs, update items, and close

At the end, create one ordinary bug issue per distinct new live finding, or update an existing matching issue, through `gh` in the target repository as [the shared procedure](../../../docs/agents/pending-work.md#live-findings-and-the-repair-pass) requires. This permission also holds when no merge occurred. Include reproduction and live evidence, original links, deployed commit, fix PR and merged commit or repair blocker, and an explicit pending live retest. Do not duplicate these findings through Agent Feedback.

Make one issue-update pass over picked items, origins recorded in picked decision issues, linked decision issues whose answers were applied, and handled verification origins and matching bug issues even when not picked. Apply shared [issue maintenance](../../../docs/agents/pending-work.md#issue-maintenance), [verification reconciliation](../../../docs/agents/pending-work.md#verification-reconciliation), and [labels and live gates](../../../docs/agents/pending-work.md#labels-and-live-gates). Comment completed work and PR links, live outcomes with evidence, and remaining decisions or blockers. Reconcile ordinary implementation checklists only with `origin/main` evidence; reconcile live gates only with live evidence. Preserve recorded decisions and `Completed / outdated` evidence when rewriting remaining scope. Never edit a decision body's recorded answers as a checklist.

Close an issue only when all its own requirements, decisions, live gates, and blockers are satisfied, or a recorded rejection leaves nothing to change. Close a handled decision issue only once every block is answered and every outcome has merged or verified, or a rejection leaves nothing to change; leave pending blocks and accepted remainders open. Comment the evidence before closing, including already-fixed items that needed no PR. Keep partial issues open and link repair dependencies where acceptance depends on them. Leave unrelated unpicked issues untouched. After the last merge, including repairs, complete `save-changes` step 6 once for other Agent Feedback findings; submit no empty or duplicate batch.

## 8. Record pending questions and report

**Pending questions.** Never ask the user in this skill. Collect every unanswered operator decision discovered during candidate inspection, classification, implementation, merge, or live verification that no open decision issue already records, completing the origin facts from the run history and drawing the Mermaid diagram. Per the shared [pending-question issue contract](../../../docs/agents/pending-work.md#pending-question-issues), create at most one pending-question issue for the run containing all newly collected questions as `Status: pending` blocks with full questions, origins, diagrams, recommendations, consequences, and `Originating PR` or `Originating issue` fields. If no new unanswered question exists, create no issue; if an existing pending block already records a question, report it instead of duplicating it. Apply the shared [labels and live gates](../../../docs/agents/pending-work.md#labels-and-live-gates) rules to the pending-question issue and every open originating issue of a new or confirmed pending block: ensure `blocked` and `needs-decision` are present, with an evidence comment, and never combine `blocked` with `ready-for-agent`. Leave affected PRs and issues open and do not implement or merge around an unanswered decision.

Report picked ordinary items, merged PRs, open PRs and issues with reasons, closed and updated items, distinct pending verification task count at scan, attempted/passed/failed/blocked/deferred outcomes and remaining count, pinned rollout or waiting-checkpoint identity (or none), actual live component and later fix commits, bug issue URLs, skipped work and blockers, and the pending-question issue URL or none with unanswered decisions. Then stop the run. Do not apply unanswered decisions or implement answers in the same conversation; a later `$create-pending-work` run asks and records the answers, and a later `$complete-pending-work` run consumes the answered decision issues or issue-body decisions. A run terminates after reporting, whether or not it created a pending-question issue; it never starts another run automatically.
