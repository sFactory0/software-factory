---
name: create-pending-work
description: Find pending GitHub PRs and issues blocked on unanswered operator decisions, triage fixed or outdated issues, ask the questions, and record clear answers for complete-pending-work.
disable-model-invocation: true
---

# Create Pending Work

Find pending GitHub work blocked on unanswered operator decisions and triage fixed or outdated issues in one repository, without implementing code, changing repository files, or writing to PRs. Follow the delegation rules in [`AGENTS.md`](../../../AGENTS.md): keep orchestrator context to item metadata, work ledgers, questions, and recorded answers; fan classification out to read-only subagents; name ADRs and an exit criterion in every brief; children start no further subagents. Use the shared pending-work contract in [`docs/agents/pending-work.md`](../../../docs/agents/pending-work.md). This skill owns all operator questions; the companion [`complete-pending-work`](../complete-pending-work/SKILL.md) skill handles all PRs and code changes and consumes the recorded answers on a later run.

## Invocation

`$create-pending-work [count]` accepts one optional positive integer. Default `count` to `1`. On any other argument, print `Usage: create-pending-work [count]` and change nothing.

Run only one invocation at a time per target GitHub repository, resolved from the checkout with `git remote`/`gh repo view` as described in [`issue-tracker.md`](../../../docs/agents/issue-tracker.md). Different repositories are independent. This skill reads the target repository's PRs and issues but writes only issues: it may update an issue body, comment on an issue, add or remove blocking and cause labels, close an issue, or create or update a decision issue. It never comments on, edits, closes, or merges a PR, changes no repository files or branches, and performs no deployments.

## 1. Select and triage work

Build the queue from the shared [pending-work contract](../../../docs/agents/pending-work.md#candidate-queue):

1. Open non-draft PRs targeting `main`, newest by `createdAt` first.
2. Eligible open issues using [`issue-tracker.md`](../../../docs/agents/issue-tracker.md), newest by `createdAt` first. Exclude issues referenced by an open PR's title or body as the whole reference `#<n>`.
3. Open decision issues where they fall in the open-issue order.

Apply the shared [recorded-answer and pending-question routing](../../../docs/agents/pending-work.md#recorded-answers-pending-questions-and-routing) before selecting so recorded answers are settled and never asked again, pending blocks are asked only once from their decision issue, and an origin item with a pending block is left to that issue.

Reconcile the blocking labels for **every open issue** in the target repository before selecting, per the shared [labels and live gates](../../../docs/agents/pending-work.md#labels-and-live-gates) contract, not only candidates reached before stopping. Derive each issue's blocked state and cause labels from recorded pending blocks, routed origins, live-gate records, native blockers, and required operator actions or checklists; use a read-only child to classify any unclear gate instead of guessing; apply or clear `blocked` and cause labels, never combine `blocked` with `ready-for-agent`, and comment each change with its evidence.

Inspect candidates in queue order with read-only subagents per the shared [classification brief](../../../docs/agents/pending-work.md#classification-brief). Along the scan, before stopping, apply the shared [issue maintenance](../../../docs/agents/pending-work.md#issue-maintenance) rules to every qualifying issue reached: comment with evidence and close fully fixed or outdated issues, and rewrite partly fixed or outdated issue bodies to the remaining scope. Preserve recorded-decision blocks. Apply the shared [labels and live gates](../../../docs/agents/pending-work.md#labels-and-live-gates) rules too: keep `blocked` and the cause labels in step with each ledger, record each gate's evidence in a comment, and never close an issue with an open live gate.

Take the first `count` items, PRs or issues, whose ledgers contain at least one unanswered operator decision. Skip items without one — including cleaned-up issues, issues needing only implementation, PRs needing only code work or merge, fully answered items, pending blocks already recorded elsewhere, and items whose only blockers are external or non-decision blockers — without consuming a slot; report any external blockers and live gates with their gate records. Stop when `count` decision-blocked items are picked or the queue is exhausted. If none are selected, report the cleanup and stop. Name the picked items and the issues updated or closed.

## 2. Ask blocking questions

Collect every unanswered operator decision from the picked items' ledgers, including pending blocks in decision issues. Ask all currently answerable decisions in one [`detailed-questions`](../detailed-questions/SKILL.md) round, placing a horizontal rule (`---`) between consecutive questions. Include each question's origin, Mermaid diagram, numbered title, recommended answer, and the consequences of each choice. Keep dependent decisions for a later round when their prerequisites are still open.

Never turn an external blocker or a credential that cannot be supplied in chat into a question. Partial or ambiguous replies leave those questions open and reported; read and record only unambiguous answers.

## 3. Record clear answers

When the user gives at least one unambiguous answer, record each clear answer per the shared [answer-recording contract](../../../docs/agents/pending-work.md#answer-recording):

- update an existing pending block in its decision issue to `Status: answered` in place;
- update the originating issue body's marked `Recorded operator decisions` section for a new issue-origin answer with no pending block;
- create one decision issue for all new clear PR-origin answers from this run, using `Status: answered` blocks and `Originating PR` fields.

If no answer is clear, change no decision block, create no decision issue, and change no label. After recording, update labels on the answered decision issue and each affected open origin per the [labels and live gates](../../../docs/agents/pending-work.md#labels-and-live-gates) rules: clear `needs-decision` where no unanswered decision remains, and clear `blocked` only when no gate remains.

Report the picked items, issues updated or closed, label changes, decision issues updated, the created decision issue URL or none, questions asked and left open, skipped candidates, and blockers. Then stop: never implement the answers, comment on or edit, close, or merge PRs, change repository files or branches, or implement answers in source code. A later `$complete-pending-work` run consumes the recorded answers and handles all PRs and implementation.
