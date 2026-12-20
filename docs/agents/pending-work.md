# Pending Work

Shared queue, classification, and answer-recording contract for the repository skills `create-pending-work` and `complete-pending-work`.

- `create-pending-work` is the intake pass: it finds PRs and issues blocked on unanswered operator decisions, asks their questions, and records clear answers.
- `complete-pending-work` consumes recorded answers, implements settled work, merges PRs, and still asks about decisions discovered during its run.

Resolve the target GitHub repository from the checkout with `git remote`/`gh repo view` as described in [`issue-tracker.md`](issue-tracker.md). Each invocation handles only that repository's PRs and issues, and only one invocation runs at a time per target repository.

## Candidate queue

Order each group newest by `createdAt` first:

- **Open PRs targeting `main`**. Skip drafts and PRs targeting other branches.
- **Eligible open issues**, using [`issue-tracker.md`](issue-tracker.md). Exclude `wontfix` issues and issues referenced by an open PR's title or body as the whole reference `#<n>`.
- **Skill-created follow-up decision issues**, identified by the hidden body marker `<!-- complete-pending-work:follow-up -->`. `complete-pending-work` places these ahead of ordinary eligible issues as its own group; `create-pending-work` includes open follow-up issues where they fall in the open-issue order.

`complete-pending-work` selects actionable items from this queue. `create-pending-work` scans open PRs, then eligible open issues, and takes items whose classification finds at least one unanswered operator decision; an item without one is skipped without consuming the count.

## Recorded-answer index

Before selecting or asking, index every recorded answer in open follow-up decision issues by its explicit `Originating PR` or `Originating issue` field.

- An answer whose `Originating PR` names an open PR belongs to that PR: pass matching recorded answers into that PR's classification as settled items, and do not treat an answered decision as blocking that PR when those answers settle it. Do not select or ask that answer as standalone work while its originating PR is open.
- A follow-up issue may still be selected for answers that name an originating issue or whose `Originating PR` is closed. An issue whose answers are all linked to open PRs is skipped without consuming a slot until those PRs resolve.

## Classification brief

Dispatch one read-only subagent per item, splitting a large item across read-only children when useful. Each returns a compact work ledger and changes no files:

- **Settled items:** work whose behavior and interface are fixed by accepted ADRs, [`domain.md`](domain.md), [`GLOSSARY.md`](../reference/glossary.md), docs, current code, or a recorded answer in a follow-up issue. Cite supporting files and affected paths. Recorded answers in the item and matching recorded answers routed to an open PR are settled and must not be asked again. Convert each recorded answer to its required outcomes: ADR change, implementation change, both, revert/cleanup, or rejection.
- **Operator decisions:** conflicting ADR, missing product or contract choice, required approval, destructive action, or semantic ambiguity a child cannot settle. For each, return the origin facts: what the agent wants to do, the steps or actions and results that led there with links to the item or PR, the rule or gap blocking it with its ADR or file citation, and a recommended answer.
- **Blockers:** non-decision blockers such as open native blockers (per [`issue-tracker.md`](issue-tracker.md)), dependency issues, unavailable infrastructure, credentials that cannot be supplied in chat, or an externally required check. Report them; never turn them into questions.

For a PR, classify failing required checks, mergeability and conflicts, unresolved review comments, PR body evidence, and recorded answers routed to it, and judge whether repair stays within the PR's settled scope. For an ordinary issue, classify what is already implemented versus what remains. For a follow-up issue, convert only its answers not linked to an open PR. A child that cannot settle an item places it under operator decisions or blockers; it does not choose.

An item is blocked for `create-pending-work` when its ledger contains at least one operator decision. A ledger with only settled work, recorded answers, or non-decision blockers yields no question; its blockers are still reported.

## Asking operator questions

Ask each answerable operator decision in the `detailed-questions` skill format: origin and Mermaid diagram before the numbered, titled question, then the recommended answer and the consequences of accepting it and of the alternative. Ask the current frontier in one round, deferring decisions whose prerequisites are still open as `detailed-questions` requires.

Only decisions go to the operator; look up every fact the environment or codebase can answer. A `Yes` or `Qn, yes` accepts the recommended answer exactly as worded; `Yes, but …` accepts it with the stated change and confirms the new wording; partial or ambiguous replies leave those questions open. Record only unambiguous answers. Never turn external blockers or credentials that cannot be supplied in chat into questions.

## Follow-up decision issue

When the user gives at least one unambiguous answer in a run, create one follow-up decision issue in the target repository. If no answer is clear, create no issue. The issue is the durable record; do not write answers to repository files or the Factory State Store. Give it a concise title naming the decisions.

Include in the issue body:

- the hidden body marker `<!-- complete-pending-work:follow-up -->`, used by both skills;
- each answer with its complete numbered question (including recommended answer and consequences), origin, and Mermaid diagram, its required outcomes (ADR change, implementation change, both, revert/cleanup, or rejection), and an explicit `Originating PR: #<n>` field when the answer came from an open PR or an explicit `Originating issue: #<n>` field when it came from an issue, with links to the originating PR or issue;
- no secrets or private project details; if an answer contains sensitive material, omit it and report that omission.

Separate consecutive recorded question-and-answer blocks with a Markdown horizontal rule (`---`), matching the question layout.

Then stop the run. Do not implement the answers in the same conversation. A later `complete-pending-work` run passes an answer whose `Originating PR` is still open into that PR's repair, or picks the follow-up issue and applies its remaining recorded answers.
