---
name: complete-pending-work
description: Implement settled pending GitHub issues and recorded operator answers, handle and merge all PRs, triage fixed or outdated issues, and record new operator decisions as pending-question issues in bounded runs.
disable-model-invocation: true
---

# Complete Pending Work

Act as the orchestrator for a bounded batch of pending GitHub work in one repository. Follow the delegation rules in [`AGENTS.md`](../../../AGENTS.md): keep orchestrator context to item metadata, work ledgers, PR links, check results, and operator decisions; fan independent work out to parallel subagents; give writing children isolated worktrees; name ADRs and an exit criterion in every brief; children start no further subagents. GitHub issues and PRs are the durable slices of the work: a run ends after recording any unanswered operator questions as pending-question issues rather than continuing a long conversation. The companion [`create-pending-work`](../create-pending-work/SKILL.md) skill owns all operator questions and records clear answers ahead of a run; this skill handles all PRs, implements settled work in writing worktrees, never asks the operator questions, records newly discovered decisions in one pending-question issue per run, and consumes answered decisions. The shared selection, classification, issue-triage, answer-routing, pending-question, and merge-gate rules live in [`docs/agents/pending-work.md`](../../../docs/agents/pending-work.md).

## Invocation

`$complete-pending-work [count]` accepts one optional positive integer. Default `count` to `1`. On any other argument, print `Usage: complete-pending-work [count]` and change nothing.

Run only one invocation at a time per target GitHub repository, resolved from the checkout with `git remote`/`gh repo view` as described in [`issue-tracker.md`](../../../docs/agents/issue-tracker.md). Different repositories are independent. This skill reads and writes the target repository's PRs and issues and changes code only through writing-subagent worktrees.

## 1. Select work

Build the queue and apply the [recorded-answer and pending-question routing](../../../docs/agents/pending-work.md#recorded-answers-pending-questions-and-routing) from the [pending-work contract](../../../docs/agents/pending-work.md). Sort each group newest by `createdAt` first in this order:

1. **Actionable open PRs targeting `main`**. Skip drafts and non-`main` PRs.
2. **Skill-created decision issues**, identified by the hidden body marker `<!-- complete-pending-work:follow-up -->`, including pending-question issues and open follow-up decision issues.
3. **Eligible open issues**, using [`issue-tracker.md`](../../../docs/agents/issue-tracker.md). Exclude issues referenced by an open PR's title or body as the whole reference `#<n>`.

Take `count` picked items in total. Inspect candidates as needed to distinguish actionable work from blocked work. A PR or issue blocked by an unanswered operator decision is skipped and reported without consuming a slot; if no open decision issue already records that decision, collect the question for step 6 instead of picking the item. A candidate blocked only by an external or non-decision blocker is reported without consuming a slot. A live gate is one such blocker: an issue whose remaining work is gated is reported without consuming a slot, while its settled implementation work still counts as picked work. Selection continues until `count` is filled or the queue is exhausted. Name the picked items.

## 2. Classify work in parallel

Dispatch one read-only subagent per picked item in parallel. For a large item, split independent areas across read-only subagents. Give each the shared [classification brief](../../../docs/agents/pending-work.md#classification-brief) and have it return a compact work ledger without changing files: settled items with supporting files and required outcomes, operator decisions with origin facts and recommended answers, and non-decision blockers. Never ask a recorded answer again. A child that cannot settle an item places it under operator decisions or blockers; it does not choose. Never ask the operator in chat; collect every unresolved operator decision for step 6.

## 3. Complete settled work

Group settled implementation items into independently reviewable, mergeable change sets (PRs). A change set may span picked items, and one item may need several change sets; split when slices are independent. A picked item with an unresolved operator decision enters step 6 without a writing subagent or change set; leave its PR open.

Dispatch each ready change set to a writing subagent in its own isolated worktree; run independent sets in parallel. Assign one writing subagent as owner for each picked PR that needs repair. A new PR's owner is the child that opened it. The orchestrator owns ADR numbering and decides whether an ADR must be added or amended; the owning writing child makes the ADR edit and its [`docs/adr/index.md`](../../../docs/adr/index.md) entry as part of its settled work. When both an ADR change and implementation work are required, include both in the same PR; when only the ADR changes, open a docs-only PR.

Each writing child must:

1. Implement only its assigned settled items and required ADR updates. For a picked PR, repair its existing branch applying the recorded answers routed to it; never open a replacement PR. For a picked decision issue, apply only its answered blocks whose originating PR or issue is closed or absent. For a picked ordinary issue, implement its recorded operator decisions and remaining settled work.
2. Run `pnpm check` as [`save-changes`](../save-changes/SKILL.md) step 3 requires. Commit only the change set's files, sync with `origin/main` per `save-changes` steps 2–3, and push the branch. For a picked PR, update its PR body evidence with `gh pr edit <number> --body-file <file>` per [`pr`](../pr/SKILL.md). For a new change set, open a PR against `main` per [`pr`](../pr/SKILL.md) and [`save-changes`](../save-changes/SKILL.md) step 4, referencing each affected picked issue with `Refs #<n>`, never `Closes #<n>`.
3. Stop and return an operator decision, semantic conflict, blocker, or no-progress loop instead of deciding it. For an operator decision, include the same origin facts as step 2. Never ask the user, merge, create, comment on, or edit issues, close PRs or issues, or start subagents.
4. Return a compact result: branch, PR URL, touched files, check verdict, and any blocked item.

A recorded rejection produces no implementation PR. If an open PR implements only rejected work, the orchestrator comments the rejection and closes that PR. If the rejection still needs an ADR change, cleanup, or revert, handle that as settled work before closing the originating item.

## 4. Merge sequentially

Merge PRs one at a time, newest by `createdAt` first, through the shared [merge gate](../../../docs/agents/pending-work.md#merge-gate). Never ask the user once that gate passes. Leave a PR open and report the gap when a check fails, an ADR conflict or semantic conflict needs an operator answer, an external blocker remains, or an unanswered decision still needs a pending-question issue; record any new question in step 6. After the run's final merge, complete `save-changes` step 6 once.

## 5. Update items and close

After all merges, make one update pass over the picked items, any originating issue recorded in a picked decision issue, and any linked decision issue whose recorded answers were applied by a picked PR. Apply the shared [issue-maintenance rules](../../../docs/agents/pending-work.md#issue-maintenance) and comment on each item in that pass with its completed settled items and PR links, any other picked item's work that the same merged PR settled, and its remaining operator decisions, which step 6 records as pending questions. Before any body rewrite, reconcile checklists on each picked ordinary issue: tick a `- [ ]` item to `- [x]` or append its cited `(merged #<PR>, <sha>)` annotation, only after `origin/main` verifies that item, and preserve all other author text. Checklist reconciliation never edits a follow-up decision body or an unpicked issue. Then, when part of an issue is completed or outdated, rewrite only the scope a checklist cannot express in its active body, with a `Completed / outdated` evidence section, and preserve recorded-decision blocks. When every requested behavior is verified as merged or already present on `main`, close it under these rules:

- **Close** a picked issue, or an originating issue recorded in a picked decision issue, only when every requested behavior is verified as merged or already present on `main`, with no open decision, live gate, or blocker, or when the user recorded a rejection of its implementation. Comment the evidence or rejection reason, then close it. For rejection, leave any accepted remainder open. If verification is uncertain, leave it open and comment the remaining gap.
- **Close** a picked decision issue, or a linked decision issue whose recorded answers were applied by a picked PR, once every block is answered and every recorded outcome has merged or verified, or once a rejection has nothing left to change. If pending blocks remain or only some answers are settled, rewrite the remaining scope, comment on the completed outcomes, and leave the issue open. Already-merged work is never reverted automatically.
- **Never comment on, edit, or close** unrelated unpicked issues. The exceptions are an originating issue recorded in a picked decision issue, and a linked decision issue whose recorded answers were applied by a picked PR, handled as above.

A picked item that is already fixed or rejected with nothing left to change is commented and closed here without opening a PR. Apply the shared [labels and live gates](../../../docs/agents/pending-work.md#labels-and-live-gates) rules in this pass: keep `blocked` and the cause labels in step on each item in this pass; clear `needs-live-verification` only when recorded evidence satisfies the gate; clear `needs-decision` when no unanswered decision remains; clear `blocked` only when no gate remains; apply `blocked` and any newly recorded cause label; never combine `blocked` with `ready-for-agent`; and comment each change with its evidence.

## 6. Record pending questions

At the end of the run, report: picked items, merged PRs, open PRs and issues with reasons, closed and updated items, blockers, pending-question issue URL or none, and unanswered operator decisions.

**Pending questions.** Never ask the user in this skill. Collect every unanswered operator decision discovered during candidate inspection, classification, implementation, or merge that no open decision issue already records, completing the origin facts from the run history and drawing the Mermaid diagram. Per the shared [pending-question issue contract](../../../docs/agents/pending-work.md#pending-question-issues), create at most one pending-question issue for the run containing all newly collected questions as `Status: pending` blocks with full questions, origins, diagrams, recommendations, consequences, and `Originating PR` or `Originating issue` fields. If no new unanswered question exists, create no issue; if an existing pending block already records a question, report it instead of duplicating it. Apply the shared [labels and live gates](../../../docs/agents/pending-work.md#labels-and-live-gates) rules to the pending-question issue and every open originating issue of a new or confirmed pending block: ensure `blocked` and `needs-decision` are present, with an evidence comment, and never combine `blocked` with `ready-for-agent`. Leave affected PRs and issues open and do not implement or merge around an unanswered decision.

Then stop the run. Do not apply unanswered decisions or implement answers in the same conversation; a later `$create-pending-work` run asks and records the answers, and a later `$complete-pending-work` run consumes the answered decision issues or issue-body decisions. A run terminates after reporting, whether or not it created a pending-question issue; it never starts another run automatically.
