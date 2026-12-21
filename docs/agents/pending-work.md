# Pending Work

Shared queue, classification, issue-triage, question-recording, answer-routing, and merge contract for the repository skills `create-pending-work` and `complete-pending-work`.

- `create-pending-work` is the question and issue-triage pass: it reads open PRs, eligible issues, and decision issues; asks every answerable operator decision; records clear answers; reconciles the blocking labels across every open issue; and closes or rewrites issues verified fully or partly fixed or outdated. It never comments on, edits, closes, or merges a PR and changes no repository files or branches.
- `complete-pending-work` is the code-changing completion pass: it handles all PRs, implements settled issues and recorded answers, repairs PRs, merges through the shared gate, updates or closes handled issues, and records newly discovered unanswered decisions in one pending-question issue per run. It never asks the operator questions.

Resolve the target GitHub repository from the checkout with `git remote`/`gh repo view` as described in [`issue-tracker.md`](issue-tracker.md). Each invocation touches only that repository's PRs and issues, and only one invocation runs at a time per target repository. `create-pending-work` reads PRs and writes only issues; `complete-pending-work` reads and writes both PRs and issues and changes code only through writing-subagent worktrees.

## Candidate queue

Order each group newest by `createdAt` first:

- **Open PRs targeting `main`**. Skip drafts and PRs targeting other branches. `create-pending-work` classifies them only to find operator decisions; `complete-pending-work` handles code work and merges.
- **Eligible open issues**, using [`issue-tracker.md`](issue-tracker.md). Exclude issues referenced by an open PR's title or body as the whole reference `#<n>`.
- **Skill-created decision issues**, identified by the hidden body marker `<!-- complete-pending-work:follow-up -->`. They carry pending questions and recorded answers. `complete-pending-work` places these ahead of ordinary eligible issues as its own group; `create-pending-work` includes open decision issues where they fall in the open-issue order.

`complete-pending-work` selects actionable PRs and issues from this queue. A PR or issue blocked by an unanswered operator decision is skipped without consuming a slot; if no open decision issue already records that decision, complete collects the question for the run's pending-question issue, as described under [Pending-question issues](#pending-question-issues). A candidate blocked only by an external or non-decision blocker is reported without consuming a slot.

`create-pending-work` scans open PRs, eligible open issues, and decision issues. Along that scan, before stopping, it applies [issue maintenance](#issue-maintenance) to every qualifying issue it reaches: close fully fixed or outdated issues and rewrite partly fixed or outdated bodies. It then takes the first `count` items, PRs or issues, whose ledgers contain at least one unanswered operator decision. Skipped items — including fixed or outdated issues, issues needing only implementation, PRs needing only code work or merge, and items whose only blocker is external or a live gate — do not consume a slot. If no decision-blocked item is selected, report the cleanup and stop.

## Recorded answers, pending questions, and routing

Read decision state before selecting or asking:

- the `Recorded operator decisions` section marked by `<!-- complete-pending-work:recorded-answer -->` in an issue body; those answers apply to that issue;
- open decision issues, whose blocks each state `Status: pending` or `Status: answered`. A legacy block without a status is treated as answered.

Each decision-issue block has explicit `Originating PR: #<n>` or `Originating issue: #<n>` field with links. An answered block contains the complete numbered question (with recommended answer, consequences, and Mermaid diagram), origin, unambiguous answer, and required outcomes: ADR change, implementation change, both, revert/cleanup, or rejection. A pending block contains the same question material and origin without an answer; `create-pending-work` asks it, and `complete-pending-work` never asks it in chat or creates a duplicate.

A recorded answer is a settled item and is never asked again. Convert it to its required outcomes. Leave recorded-decision blocks intact when rewriting an issue body; an accepted decision remains pending implementation until `complete-pending-work` verifies its outcome on `main`.

Routing:

- An answer or pending block whose `Originating PR` names an open PR belongs to that PR. Pass answered blocks into its classification as settled items; a pending block keeps the PR decision-blocked. Do not select the decision issue separately or ask that decision as standalone work while the originating PR is open.
- The same routing applies to `Originating issue` naming an open issue: pass its answered blocks into that issue's classification, and leave a pending block to be asked from its decision issue. Do not select the decision issue separately while its originating issue is open.
- A decision issue may still be selected for blocks whose originating PR or issue is closed, or for legacy blocks with no open origin link. A decision issue whose blocks are all linked to open items is skipped without consuming a slot until those items resolve.
- Existing open follow-up decision issues created under earlier routing remain valid and follow these rules.

`complete-pending-work` skips an originating item while any linked decision block is pending. `create-pending-work` asks pending blocks from their decision issue, not again from the originating item.

## Classification brief

Dispatch one read-only subagent per item, splitting a large item across read-only children when useful. Each returns a compact work ledger and changes no files:

- **Settled items:** work whose behavior and interface are fixed by accepted ADRs, [`domain.md`](domain.md), [`GLOSSARY.md`](../reference/glossary.md), docs, current code, or a recorded answer. Cite supporting files and affected paths. Convert each recorded answer to its required outcomes.
- **Operator decisions:** conflicting ADR, missing product or contract choice, required approval, destructive action, or semantic ambiguity a child cannot settle. For each, return the origin facts: what the agent wants to do, the steps or actions and results that led there with links to the item or PR, the rule or gap blocking it with its ADR or file citation, and a recommended answer.
- **Blockers:** non-decision blockers such as open native blockers (per [`issue-tracker.md`](issue-tracker.md)), dependency issues, unavailable infrastructure, credentials that cannot be supplied in chat, or an externally required check. A live gate (see [Labels and live gates](#labels-and-live-gates)) is one of these: report its gate record, and never turn it into a question. Report them; never turn them into questions.

For a PR, classify failing required checks, mergeability and conflicts, unresolved review comments, PR body evidence, and recorded answers routed to it, and judge whether repair stays within the PR's settled scope. For an ordinary issue, classify each requested behavior against current `main` and accepted ADR amendments as already fixed, outdated, remaining and needing implementation, remaining and needing an operator decision, or blocked by a non-decision blocker. Cite evidence for completed and outdated parts and state the remaining scope for a partial body rewrite. For a decision issue, classify each pending block as an unanswered operator decision and each answered block only when its origin is closed or absent. A child that cannot settle an item places it under operator decisions or blockers; it does not choose.

An item is blocked for `create-pending-work` when its ledger contains at least one unanswered operator decision. A ledger with only settled work, recorded answers, or non-decision blockers yields no question; fixed or outdated issues still receive issue maintenance, items needing only implementation or merge are left for `complete-pending-work`, and blockers are reported.

## Issue maintenance

Apply these rules in both skills, using current `main`, accepted ADR amendments, and recorded answers as evidence. Classification verifies against `main` only: never scan merged PRs. Never close or rewrite from an uncertain verdict.

- **Fully fixed or outdated:** post one comment citing the evidence (merged PR, current code or docs, or accepted ADR amendment), then close the issue per [`issue-tracker.md`](issue-tracker.md). Do not rewrite the body first. An issue with an open live gate is not fully fixed: leave it open with the gate recorded, even when the merged code is complete.
- **Partly fixed or outdated:** rewrite the active body to the remaining requested behavior, with a short `Completed / outdated` section listing each finished or obsolete part and its evidence or link. Preserve still-relevant rationale and every recorded-decision block. Leave the issue open for the remainder.
- **Checklist reconciliation:** only the `complete-pending-work` orchestrator, in its single post-merge update pass (step 5), may reconcile the checklist of a picked ordinary issue. It may tick a `- [ ]` item to `- [x]` or append a `(merged #<PR>, <sha>)` annotation to a checklist item, and only when `origin/main` verifies that item and the orchestrator can cite the merged PR and the `origin/main` commit that delivered it. It changes no other author text. The rule reaches only picked ordinary issues, so a linked issue is excluded unless the run picked it as an ordinary issue. It never edits a follow-up decision body, a PR body, or an unpicked or unrelated issue. In that pass, a body rewrite covers only the scope a checklist cannot express. `create-pending-work` never ticks or annotates, and writing children stay forbidden from editing issues.
- **Scope and reversions:** apply these rules only to issues reached by the current candidate scan in `create-pending-work`, or to the picked and linked issues named in `complete-pending-work` step 5. Already-merged work is never reverted automatically.

## Asking operator questions

`create-pending-work` is the only skill that asks the operator. Ask each answerable operator decision in the `detailed-questions` skill format: origin and Mermaid diagram before the numbered, titled question, then the recommended answer and the consequences of accepting it and of the alternative. Ask the current frontier in one round, deferring decisions whose prerequisites are still open as `detailed-questions` requires. `complete-pending-work` never asks; it records unanswered decisions through pending-question issues and skips the affected work.

Only decisions go to the operator; look up every fact the environment or codebase can answer. A `Yes` or `Qn, yes` accepts the recommended answer exactly as worded; `Yes, but …` accepts it with the stated change and confirms the new wording; partial or ambiguous replies leave those questions open. Record only unambiguous answers. Never turn external blockers or credentials that cannot be supplied in chat into questions.

## Pending-question issues

When `complete-pending-work` encounters an unanswered operator decision — during candidate inspection, item classification, implementation, or merge — and no open decision issue already has a pending block for it, it collects the question for the run. At the end of the run it creates **one pending-question issue** in the target repository containing all newly collected questions, or creates no issue when there are none. Never duplicate a question already recorded in an open decision issue; report that block instead.

Create the issue with a concise title naming the questions, the hidden marker `<!-- complete-pending-work:follow-up -->`, and one block per question separated by a horizontal rule (`---`). Each block has `Status: pending`, the complete numbered question with origin, Mermaid diagram, recommended answer, consequences, and links, and its explicit `Originating PR: #<n>` or `Originating issue: #<n>` field. Include no secrets or private project details; omit sensitive material and report the omission. Apply `blocked` and `needs-decision` to the new pending-question issue and to each open originating issue of a pending block, per [Labels and live gates](#labels-and-live-gates).

Leave the affected PR or issue open and stop that work item; complete never asks the operator. A later `create-pending-work` run asks each pending block and updates that same block to `Status: answered`, adding the unambiguous answer, required outcomes, and links. Leave unanswered or ambiguous blocks `Status: pending` for a later run. A later `complete-pending-work` run consumes answered blocks; close a decision issue once every block is answered and every outcome has merged, verified, or is rejected with nothing left.

## Answer recording

`create-pending-work` records only clear answers from the current run; if no answer is clear, change no decision block and create no decision issue.

- **Existing pending block:** update the block in the decision issue in place to `Status: answered`, adding the complete question if needed, unambiguous answer, required outcomes, and links. Never create a second decision issue for an answer recorded in an existing one.
- **New issue-origin answer:** update the originating issue body directly. Add or extend a `Recorded operator decisions` section introduced by the hidden marker `<!-- complete-pending-work:recorded-answer -->`, with each complete numbered question (including recommended answer, consequences, and Mermaid diagram), origin, unambiguous answer, required outcomes, and links. Separate blocks with `---`. Do not create a decision issue when no pending block already exists.
- **New PR-origin answer:** create one decision issue in the target repository containing all clear new PR-origin answers from the run. Give it a concise title, the hidden marker `<!-- complete-pending-work:follow-up -->`, and for each answer a `Status: answered` block with the complete numbered question (including recommended answer, consequences, and Mermaid diagram), origin, unambiguous answer, required outcomes, and explicit `Originating PR: #<n>` field with links. Separate blocks with `---`. Create no issue when there are no clear new PR-origin answers.

A mixed run updates existing pending blocks in place, writes new issue-origin answers in their issue bodies, and batches only new PR-origin answers in one decision issue. The issue body or decision issue is the durable record; do not write answers to repository files or the Factory State Store, and create no duplicates. Do not implement the answers in the same conversation. A later `complete-pending-work` run applies recorded answers. After recording, update labels per [Labels and live gates](#labels-and-live-gates): clear `needs-decision` where no unanswered decision remains, and clear `blocked` only when no gate remains.

## Labels and live gates

The labels and gates come from [`triage-labels.md`](triage-labels.md), and [ADR 0228](../adr/0228-blocked-issues-carry-a-blocked-label.md) records the contract. Keep labels in step with each issue's recorded state, and record each change in an issue comment with its evidence. The issue body is the source of truth: pending questions, the gate record, blocker links, and the checklist explain why an issue is blocked; labels mirror them.

- **`blocked`** is the umbrella label on every blocked open issue. An open issue is blocked when its remaining work or acceptance needs an external change: an unanswered operator decision or pending block (including its open originating issue), a live gate, an open native blocker (per [`issue-tracker.md`](issue-tracker.md), including the `Blocked by:` fallback) or remaining scope routed to an open issue, or a required operator action or checklist item. Settled implementable work and ordinary open requests are not blocked. `blocked` applies to issues only, not PRs, and never appears together with `ready-for-agent`.
- **`needs-decision`** marks an issue or decision issue with at least one unanswered operator decision, including a pending block or an open originating issue of a pending block (its body links to the decision issue holding the question). Apply it when such a decision is collected. Clear it once every decision on the issue is recorded as answered, or is obsolete.
- **`needs-live-verification`** marks an issue with a live gate: a check or confirmation that must run against a live environment before a requirement is accepted, or before a change is safe to implement. Apply it when a ledger records a live gate the issue does not carry. Each gate is recorded in the issue: the remaining check, the target environment and revision, the blocker, any required operator action or none, and the evidence that clears it.
- **Reconciling labels.** On each run, `create-pending-work` reconciles `blocked` and the cause labels for **every open issue** in the target repository, not only candidates reached before stopping. It derives each issue's blocked state from recorded pending blocks, routed origins, live-gate records, native blockers, and required operator actions or checklists; an unclear gate is classified by a read-only child rather than guessed. It applies `blocked` and the applicable cause labels to every blocked issue, clears `blocked` when no gate remains and any cause label that no longer applies, and comments each change with its evidence. `complete-pending-work` keeps labels current on the pending-question issues, open origins, and handled items it creates or updates: when it creates or confirms a pending block it applies `blocked` and `needs-decision` to the pending-question or decision issue and each open originating issue; in its update pass it clears resolved labels and applies newly recorded gates. It does not sweep unrelated issues; the next `create-pending-work` run owns the full reconciliation.
- **Clearing a live gate** needs recorded evidence that satisfies it, or a finding that the requirement is obsolete. Merged code and offline tests never clear an explicitly required live check. A failed live check becomes repair work, and the gate stays open with the new evidence.
- **Gate-blocked work** is a non-decision blocker: it is reported without consuming a slot. Settled implementation work on the same issue still proceeds, and only the gated part waits. A live gate is never an operator decision, so it never produces a pending block or a question.
- **Merge:** a live gate blocks a PR only when the PR's own change needs that check before it is safe to merge. A gate that covers only post-merge acceptance leaves the linked issue open and does not block the PR.
- **Checklists:** merge alone never ticks or annotates a live acceptance item. It is ticked only when recorded live evidence verifies it.

## Merge gate

Only `complete-pending-work` merges PRs. Merge one at a time, newest by `createdAt` first, following `save-changes` step 5 (`gh pr merge --merge`) once required checks pass, ADRs align, and no open operator decision remains, including repeating the sync-and-retry rule once when `main` moved. Never ask the user once that gate passes. Leave a PR open and report the gap when a check fails, an ADR conflict or semantic conflict needs an operator answer, an external blocker remains, or an unanswered decision still needs a pending-question issue; record any new question per [Pending-question issues](#pending-question-issues). A live gate blocks the merge only as [Labels and live gates](#labels-and-live-gates) states. After the run's final merge, complete `save-changes` step 6 once.
