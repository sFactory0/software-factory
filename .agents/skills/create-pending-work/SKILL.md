---
name: create-pending-work
description: Find pending GitHub PRs and issues blocked on unanswered operator decisions, ask the questions, and record clear answers in a follow-up issue for complete-pending-work.
disable-model-invocation: true
---

# Create Pending Work

Gather blocking operator decisions for pending GitHub work in one repository without implementing or merging anything. Follow the delegation rules in [`AGENTS.md`](../../../AGENTS.md): keep orchestrator context to item metadata, work ledgers, questions, and recorded answers; fan classification out to read-only subagents; name ADRs and an exit criterion in every brief; children start no further subagents. Use the shared pending-work contract in [`docs/agents/pending-work.md`](../../../docs/agents/pending-work.md). The companion [`complete-pending-work`](../complete-pending-work/SKILL.md) skill consumes the recorded answers on a later run.

## Invocation

`$create-pending-work [count]` accepts one optional positive integer. Default `count` to `1`. On any other argument, print `Usage: create-pending-work [count]` and change nothing.

Run only one invocation at a time per target GitHub repository, resolved from the checkout with `git remote`/`gh repo view` as described in [`issue-tracker.md`](../../../docs/agents/issue-tracker.md). Different repositories are independent. This skill reads only the target repository's PRs and issues and creates at most one follow-up decision issue; it changes no repository files, source PRs, source issues, or deployments.

## 1. Select blocked work

Build the candidate order from the shared [pending-work contract](../../../docs/agents/pending-work.md):

1. Open non-draft PRs targeting `main`, newest by `createdAt` first.
2. Eligible open issues using [`issue-tracker.md`](../../../docs/agents/issue-tracker.md), newest by `createdAt` first. Exclude `wontfix` issues and issues referenced by an open PR's title or body as the whole reference `#<n>`.

Apply the shared recorded-answer index before selecting so decisions already answered in a follow-up issue are settled and are never asked again.

Inspect candidates in queue order with read-only subagents per the shared classification brief. Take the first `count` items whose ledgers contain at least one unanswered operator decision. Skip items without one — including settled or actionable items, fully answered items, and items whose only blockers are external or non-decision blockers — without consuming a slot; report any external blockers. Stop when `count` blocked items are picked or the queue is exhausted. If none are selected, report that and stop. Name the picked items.

## 2. Ask blocking questions

Collect every unanswered operator decision from the picked items' ledgers. Ask all currently answerable decisions in one [`detailed-questions`](../detailed-questions/SKILL.md) round, placing a horizontal rule (`---`) between consecutive questions. Include each question's origin, Mermaid diagram, numbered title, recommended answer, and the consequences of each choice. Keep dependent decisions for a later round when their prerequisites are still open.

Never turn an external blocker or a credential that cannot be supplied in chat into a question. Partial or ambiguous replies leave those questions open and reported; read and record only unambiguous answers.

## 3. Record clear answers

When the user gives at least one unambiguous answer, create one follow-up decision issue in the target repository per the shared [follow-up decision issue](../../../docs/agents/pending-work.md#follow-up-decision-issue) contract, containing all clear answers from this run with their required outcomes, `Originating PR` or `Originating issue` fields, and links. If no answer is clear, create no issue.

Report the picked items, questions asked and left open, skipped candidates and blockers, and the created issue URL or none. Then stop: never implement the answers, merge PRs, change repository files, or comment on or close source PRs or issues in this skill. A later `$complete-pending-work` run applies the recorded answers.
