---
name: complete-pending-work
description: Complete and merge pending GitHub PRs, implement settled issues, ask unresolved operator decisions, and record answers as follow-up issues in bounded runs.
disable-model-invocation: true
---

# Complete Pending Work

Act as the orchestrator for a bounded batch of pending GitHub work in one repository. Follow the delegation rules in [`AGENTS.md`](../../../AGENTS.md): keep orchestrator context to item metadata, work ledgers, PR links, check results, and operator decisions; fan independent work out to parallel subagents; give writing children isolated worktrees; name ADRs and an exit criterion in every brief; children start no further subagents. GitHub issues and PRs are the durable slices of the work: a run ends after recording clear answers to pending decisions as a follow-up issue rather than continuing a long conversation.

## Invocation

`$complete-pending-work [count]` accepts one optional positive integer. Default `count` to `1`. On any other argument, print `Usage: complete-pending-work [count]` and change nothing.

Run only one invocation at a time per target GitHub repository, resolved from the checkout with `git remote`/`gh repo view` as described in [`issue-tracker.md`](../../../docs/agents/issue-tracker.md). Different repositories are independent. This skill reads and writes only the target repository's PRs and issues.

## 1. Select work

Build the queue in this order:

1. **Actionable open PRs targeting `main`**, oldest first. Skip drafts and non-`main` PRs.
2. **Skill-created follow-up decision issues**, oldest first, identified by the hidden body marker `<!-- complete-pending-work:follow-up -->`.
3. **Eligible open issues**, newest by `createdAt` first, using [`issue-tracker.md`](../../../docs/agents/issue-tracker.md). Exclude `wontfix` issues and issues referenced by an open PR's title or body as the whole reference `#<n>`.

Take `count` actionable items in total. Inspect candidates as needed to distinguish actionable work from blocked work. A candidate blocked on an operator decision or an external blocker is reported, does not consume a slot, and selection continues until `count` is filled or the queue is exhausted. Name the picked items.

## 2. Classify work in parallel

Dispatch one read-only subagent per picked item in parallel. For a large item, split independent areas across read-only subagents. Each returns a compact work ledger and changes no files:

- **Settled items:** work whose behavior and interface are fixed by accepted ADRs, [`domain.md`](../../../docs/agents/domain.md), [`GLOSSARY.md`](../../../GLOSSARY.md), docs, current code, or a recorded user answer in a follow-up issue. Cite supporting files and affected paths. Recorded answers in a picked follow-up issue are settled and must not be asked again. Convert each recorded answer to its required outcomes: ADR change, implementation change, both, revert/cleanup, or rejection.
- **Operator decisions:** conflicting ADR, missing product or contract choice, required approval, destructive action, or semantic ambiguity that a child cannot settle. For each, return the origin facts: what the agent wants to do, the steps/actions and results that led there with links to the picked item or PR, the rule or gap blocking it with its ADR or file citation, and a recommended answer. The orchestrator shapes the final question.
- **Blockers:** non-decision blockers such as open native blockers (per `issue-tracker.md`), dependency issues, unavailable infrastructure, credentials that cannot be supplied in chat, or an externally required check. Report them; do not turn them into questions.

For a picked PR, classify failing required checks, mergeability and conflicts, unresolved review comments, and PR body evidence, and judge whether repair stays within the PR's settled scope. For a picked normal issue, classify what is already implemented versus what remains. A child that cannot settle an item places it under operator decisions or blockers; it does not choose.

## 3. Complete settled work

Group settled implementation items into independently reviewable, mergeable change sets (PRs). A change set may span picked items, and one item may need several change sets; split when slices are independent.

Dispatch each ready change set to a writing subagent in its own isolated worktree; run independent sets in parallel. Assign one writing subagent as owner for each picked PR that needs repair. A new PR's owner is the child that opened it. The orchestrator owns ADR numbering and decides whether an ADR must be added or amended; the owning writing child makes the ADR edit and its [`docs/adr/index.md`](../../../docs/adr/index.md) entry as part of its settled work. When both an ADR change and implementation work are required, include both in the same PR; when only the ADR changes, open a docs-only PR.

Each writing child must:

1. Implement only its assigned settled items and required ADR updates. For a picked PR, repair its existing branch; never open a replacement PR.
2. Run `pnpm check` as [`save-changes`](../save-changes/SKILL.md) step 3 requires. Commit only the change set's files, sync with `origin/main` per `save-changes` steps 2–3, and push the branch. For a picked PR, update its PR body evidence with `gh pr edit <number> --body-file <file>` per [`pr`](../pr/SKILL.md). For a new change set, open a PR against `main` per [`pr`](../pr/SKILL.md) and [`save-changes`](../save-changes/SKILL.md) step 4, referencing each affected picked issue with `Refs #<n>`, never `Closes #<n>`.
3. Stop and return an operator decision, semantic conflict, blocker, or no-progress loop instead of deciding it. For an operator decision, include the same origin facts as step 2. Never merge, create, comment on, or edit issues, close PRs or issues, or start subagents.
4. Return a compact result: branch, PR URL, touched files, check verdict, and any blocked item.

A recorded rejection produces no implementation PR. If an open PR implements only rejected work, the orchestrator comments the rejection and closes that PR. If the rejection still needs an ADR change, cleanup, or revert, handle that as settled work before closing the originating item.

## 4. Merge sequentially

Merge PRs one at a time, oldest first, following `save-changes` step 5 (`gh pr merge --merge`) once required checks pass, ADRs align, and no open operator decision remains, including its sync-and-retry rule when `main` moved. Do not ask the user again once that gate passes. Leave a PR open and report the gap when a check fails, an ADR conflict or semantic conflict needs an operator answer, or an external blocker remains; carry any operator decision into step 6 with its origin facts. After the run's final merge, complete `save-changes` step 6 once.

## 5. Update items and close

After all merges, make one update pass over the picked items and any originating issue recorded in a picked follow-up issue. Comment on each picked issue or follow-up issue with its completed settled items and PR links, any other picked item's work that the same merged PR settled, and its remaining operator decisions in the operator-question format from step 6:

- **Close** a picked issue, or an originating issue recorded in a picked follow-up issue, only when every requested behavior is verified as merged or already present on `main`, with no open decision or blocker, or when the user recorded a rejection of its implementation. Comment the evidence or rejection reason, then close it. For rejection, leave any accepted remainder open. If verification is uncertain, leave it open and comment the remaining gap.
- **Close** a picked follow-up issue once every recorded outcome has merged or verified, or once a rejection has nothing left to change. Already-merged work is never reverted automatically.
- **Never comment on or close** unrelated unpicked issues. The sole exception is an originating issue recorded in a picked follow-up issue, handled as above.

A picked item that is already fixed or rejected with nothing left to change is commented and closed here without opening a PR.

## 6. Ask decisions and record answers

At the end of the run, report: picked items, merged PRs, open PRs and issues with reasons, closed items, blockers, and operator decisions.

**Operator questions.** Ask each answerable operator decision taken from the picked items in the [`grill-with-docs`](../grill-with-docs/SKILL.md) format: numbered, titled, with a recommended answer worded so `yes` or `Qn, yes` accepts it exactly, and any other clear reply is a custom answer. Every question also contains:

- **Origin:** one short causal chain — what the agent wants to do, the steps/actions and results that led there with links to the picked item, PR, or issue, and the specific rule or gap blocking it with its ADR or file citation. For example: "We are trying to <action> for <item>. <steps/results>. This stopped at <gate> because <rule or missing choice> (<ADR or file>)."
- **Mermaid diagram:** one compact `flowchart TD` showing the executed flow, the blocked step, and the unresolved options with the recommended option labelled. Use solid edges for what happened and dotted edges for open branches.

The orchestrator completes the origin from the run history and draws the diagram, using the origin facts returned by children. Use this same operator-question format in the step 5 issue comments and in the follow-up issue. Partial or ambiguous replies leave those questions open and reported; record only unambiguous answers. Never turn external blockers or credentials that cannot be supplied in chat into questions.

When the user gives at least one clear answer, create one follow-up issue in the target repository with:

- the hidden body marker `<!-- complete-pending-work:follow-up -->`;
- each answer, its numbered question, origin, and Mermaid diagram, links to the originating PR or issue, and its required outcomes (ADR change, implementation, both, revert/cleanup, or rejection);
- no secrets or private project details; if an answer contains sensitive material, omit it and report that omission.

Then stop the run. If no answer is clear, create no follow-up issue and stop. Do not implement the answers in the same conversation; a later `$complete-pending-work` run picks the follow-up issue and applies its recorded answers. A run terminates after reporting with no follow-up issue or after creating the follow-up issue; it never starts another run automatically.
