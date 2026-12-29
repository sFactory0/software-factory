---
name: complete-pending-work
description: Implement, repair and merge ready-for-agent PRs and issues in bounded claim rounds under an optional run-wide count cap, handle bugs under the shared gate, run the post-merge checks it can and keep the rest on their issues, relabel directly unblocked items before refilling, and record new operator decisions and actions.
disable-model-invocation: true
---

# Complete Pending Work

Implement free `ready-for-agent` work items (PRs and issues) in FIFO order in one repository through bounded claim rounds, including the decisions [`create-pending-work`](../create-pending-work/SKILL.md) recorded. `count` is an optional run-wide hard cap on total selected work items; when omitted, each round claims every currently free ready item and rounds repeat until a walk claims nothing. It implements, checks and merges, and runs the post-merge checks it can run without a deployment or an operator action; it never deploys or runs an [operator action](../../../docs/agents/pending-work.md#operator-actions).

The shared [pending-work contract](../../../docs/agents/pending-work.md) holds the rules; this file holds the invocation, the steps and this skill's own limits.

## Limits

- Follow the delegation rules in [`AGENTS.md`](../../../AGENTS.md):
  - Keep coordinator context to metadata, triage reports, PR links, check results and decisions.
  - Run independent work in parallel.
  - Give writing subagents isolated worktrees.
  - Name ADRs and an exit criterion in every brief.
  - Allow nested delegation only when the brief explicitly authorizes it for a major task, under `AGENTS.md`: depth is at most coordinator -> child -> grandchild, with one PR owner per branch and at most 3 active grandchildren per parent. Grandchildren never delegate, merge, edit issues, open PRs or submit feedback; they default to read-only research, review or tests, write only in separate isolated worktrees that their parent integrates, and the parent verifies their results.
- Settle routine engineering choices yourself under [decision authority](../../../docs/agents/pending-work.md#decision-authority) and implement them in this run.
- Never ask the operator a question, in chat or with the AskUserQuestion tool or any other question tool; record new operator decisions and actions, in step 7.
- Run-level outcomes remain singular across all claim rounds: one final work-item update/report phase, at most one new pending decision issue batch, one Agent Feedback submission after the final merge, and one final claim release.

## Invocation

- `$complete-pending-work [count]` takes one optional positive integer. When `count` is omitted, each claim round claims every currently free ready item and rounds repeat until a walk claims nothing.
- On any other argument print `Usage: complete-pending-work [count]` and change nothing.
- `count` is a hard cap on all selected work items claimed across the run's claim rounds. Each round claims at most the remaining capacity (`count` minus selected work items already claimed); a run stops at `count` or when a walk claims nothing. With `count` omitted, each round claims every currently free ready item and a run stops when a walk claims nothing. Rounds are finite and never wait, sleep or poll for future ready items.
- Runs may overlap in one sandbox: each claims its work items before doing anything else, so no two runs take the same item ([work claims](../../../docs/agents/pending-work.md#work-claims)).
- Code changes only through writing-subagent worktrees.

## Flow

```mermaid
flowchart TD
    A{"Valid argument?"} -->|No| U["Print usage, change nothing"]
    A -->|Yes| B["1. Claim a round"]
    B -->|"Walk claims nothing"| I["7. Update, record, report once"]
    B -->|"Claimed at least one"| C["2. Classify and check conflicts per round"]
    C -->|"Conflict needs the operator"| E["Own decision issue for the conflict"]
    C -->|"Settled, unaffected work"| D["3. Implement"]
    C -->|"Nothing to implement"| H["6. Finish round: post-merge checks, unblocked relabel, release relabel-only claims"]
    D -->|"Operator decision or blocker"| H
    D --> F["4. Review and merge"]
    F --> G["5. Handle bugs"]
    G -->|"Settled in-scope defect: within repair budget"| D
    G -->|"Round work complete"| H
    H -->|"Below count (or count omitted) and free ready items exist"| B
    H -->|"Count reached or no free ready items"| I
    E --> H
```

## 1. Claim a round

1. Claim with the helper, never by listing items yourself.
2. Resolve the repository with `gh repo view --json nameWithOwner --jq .nameWithOwner`.
3. Start a claim round with `python3 sandboxes/scripts/pending_work_claims walk --repo <owner/name> --select ready-for-agent --count <remaining> --order oldest` when `count` was given; with `count` omitted, omit `--count` and the walk claims every currently free ready item. On the first round `<remaining>` is `count`; later it is `count` minus the selected work items claimed in earlier rounds. It claims the oldest free ready work items first (FIFO) and prints JSON with `claimed`, `held`, `failed` and `count` (`null` when omitted).
4. Fix the round's selection once claimed, before any inspection. Its selected items consume their count slots when `count` was given even if fixed, outdated, duplicate or newly blocked; never replace a selected item. Held or failed items take no count slot and are never inspected; report their numbers across all rounds.
5. If the walk claims nothing, continue to step 7. Otherwise continue this round.

What the helper claims and why each round's selection is fixed: [Selection](../../../docs/agents/pending-work.md#selection) and [work claims](../../../docs/agents/pending-work.md#work-claims).

## 2. Classify and check conflicts (per round)

1. A read-only subagent per newly claimed work item applies the shared [classification brief](../../../docs/agents/pending-work.md#classification-brief) against `main`. It returns a triage report: the parts an agent can start, settled work with evidence, routine choices, operator decisions and actions, defects classified for the [bug-filing gate](../../../docs/agents/pending-work.md#bugs-found-during-the-run), and external blockers. Never ask a [settled decision](../../../docs/agents/pending-work.md#recorded-answers-pending-questions-and-routing) again.
2. Run the [conflict check](../../../docs/agents/pending-work.md#conflict-check) for this round: the round's newly claimed items against each other and every other open `ready-for-agent` item.
3. Settle routine conflicts; when one makes an item wait for work this run does not deliver, add the native blocker or `Blocked by:` line and the `waiting-on-issue` cause label.
4. For each conflict that needs the operator, do not ask: publish its own decision issue with `create-issue`, label the affected items per the [conflict check](../../../docs/agents/pending-work.md#conflict-check) (`needs-operator-decision` and links to the question; state label `blocked` unless an agent can start an untouched part), and leave the conflicting work out of steps 3–4. Continue with every unaffected item.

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
6. Require its delivery result: branch and PR URL, check evidence and missing evidence, routine choices with rationale, classified defect findings, and any operator decision or blocker.
7. Continue independently safe settled work; return dependent work to this caller for step 7 without asking the operator.

## 4. Review and merge

1. Run `implement-work`'s **REVIEW/MERGE** portion as the coordinator: obtain independent review and merge through the shared [merge gate](../../../docs/agents/pending-work.md#merge-gate).
2. Keep one independent review round per PR (parallel slice reviewers count as that one round), then allow at most two consolidated repair + focused re-review rounds per PR in this run. Only blocking findings require repair or re-review: issues affecting correctness, security or privacy, data loss, an accepted ADR or recorded operator decision, or a required check or evidence gate. Record non-blocking findings on the PR or issue; they never block merge or trigger another round. Do not routinely defer work to another run; after the second repair/re-review round, remaining blocking findings leave the PR open as a rare exception with a concrete blocker, while normal work finishes in the same run.
3. When `main` moved, a clean sync does not restart full review; a conflicting resolution that changes code gets a focused delta review from the coordinator, not a new full review round. Run final required verification on each PR's final reviewed and synced head before merge as affected `pnpm check` per [ADR 0187](../../../docs/adr/0187-developer-checks-and-prepared-test-run-builds.md); run `--all` only for a broad or uncertain change, shared configuration changes, or check-runner changes. Do not run `--all` after every repair or clean sync.
4. [`save-changes`](../save-changes/SKILL.md) step 5 takes the [merge lock](../../../docs/agents/pending-work.md#work-claims) for each merge; do not wrap it in another lock.
5. Defer feedback until the final merge of the invocation across all rounds, including repairs, in step 7.

## 5. Handle bugs

Apply the shared [bug-filing gate](../../../docs/agents/pending-work.md#bugs-found-during-the-run) to defects found while classifying, implementing or testing:

1. Fix settled, small defects within the selected item's scope in the current PR or within the run's bounded repair budget through `implement-work` in steps 3–4; open no new issue for them. This uses the same at most two consolidated repair + focused re-review rounds per PR and adds no extra rounds.
2. Publish accepted evidenced, actionable out-of-scope defects individually through [`create-issue`](../create-issue/SKILL.md), one ordinary bug issue per defect; never batch bugs or publish incidental observations, and record non-issue observations on the origin or in the report.

## 6. Finish round, relabel, and refill

1. Never deploy. Run each post-merge check of this round's items that the run can run, following [post-merge checks](../../../docs/agents/pending-work.md#post-merge-checks): it needs no deployment, no operator action, no approval and no destructive or live-state change. Keep every other check on its item with the cause that gates it; `waiting-for-deployment` marks a deployment that [`complete-live-verification`](../complete-live-verification/SKILL.md) performs, which only the operator invokes. Create no separate check issue.
2. Close each item from this round whose requirements are satisfied, including items whose checks have all passed, per [issue maintenance](../../../docs/agents/pending-work.md#issue-maintenance); keep an item with remaining requirements, decisions, checks or blockers open with its remaining scope.
3. After the round's merges and closures, apply direct-unblocked label updates for open items whose recorded blocker (native `blocked_by`, `Blocked by: #<n>`, or a body gate) names a PR merged or an item closed in that round:
   - Claim each one first, leaving an item held by another run unchanged.
   - Clear `waiting-on-issue` when no dependency or routed-scope gate remains. Apply `ready-for-agent` only when nothing else gates the item; otherwise keep or apply `blocked` with the remaining cause labels. Record an evidence comment.
   - Release each claim made only to relabel the item after relabeling and before the next walk (or the final phase when no next walk starts), so this run can claim a newly ready item as work and other runs are not blocked. An item already claimed as selected work stays held until the final release.
4. If `count` was given and total claimed is below `count`, start another claim round in step 1 with `remaining = count - total claimed`; when `count` was omitted, start another claim round with no `--count` after each round while a walk claims at least one free ready item. The walk claims nothing when no free ready item exists. Stop and continue to step 7 when `count` was given and total claimed reaches `count`, or when a walk claims nothing. Each claiming round adds at least one item; never wait, sleep or poll for future ready items. Do not start the final work-item update/report phase, run-level pending decision issue batch, feedback or final claim release until all rounds are done.

## 7. Update, record, report (once after all rounds)

- **Work items.** In this single final pass across all rounds, comment completed work, close any satisfied work item not already closed or keep it open, and tick or annotate checklists, per [issue maintenance](../../../docs/agents/pending-work.md#issue-maintenance).
- **Labels.** Label each handled work item from every round, and the issue or PR paired with it, per [Labels](../../../docs/agents/pending-work.md#labels-and-live-gates): `ready-for-agent` or `blocked`, never both, plus its cause labels (`needs-operator-decision`, `needs-operator-action`, `waiting-on-issue`, `waiting-for-deployment`). Apply `waiting-on-issue` when an open native blocker or remaining scope routed to an open origin issue gates any required part, naming the blocking issue(s) in the body, and clear it when no dependency or routed-scope gate remains. An item with nothing left that an agent can start becomes `blocked`.
- **Unblocked items.** If this final pass closes an item, apply the step 6 direct-unblocked relabeling to the open items it unblocks; no further claim round starts.
- **Actions.** Record each new [operator action](../../../docs/agents/pending-work.md#operator-actions) on its item. An approval it finds is an operator decision (`needs-operator-decision`), never an approved action; `create-pending-work` asks it.
- **Decisions.** Apart from the per-conflict issues of step 2, use `create-issue` to publish at most one new [pending decision issue](../../../docs/agents/pending-work.md#pending-question-issues) for the entire run across all rounds, holding every other new operator decision as `Status: pending` blocks, and apply `needs-operator-decision` and the correct state label (`blocked` unless an agent can start a part) to each open origin yourself.
- **Feedback.** After the final merge of the invocation across all rounds, including repairs, follow [`save-changes`](../save-changes/SKILL.md) step 6 once for the coordinated run. No subagent or individual PR submits a separate batch; submit no empty batch and do not duplicate bug issues.
- **Claims.** After the final work-item updates, release every claim this run still holds in one final release, including selected-item and conflict-check claims from every round, complete or not:
  - `python3 sandboxes/scripts/pending_work_claims release-own --repo <owner/name> --issues <n,...> --prs <n,...>`, passing each claimed item's number under `--issues` or `--prs` by its `kind`, plus its `linked_issues` under `--issues` and its `linked_prs` under `--prs` from the walk outputs.
  - Relabel-only claims were released after relabeling and before refill; release any still held here too.
  - Report any item the helper keeps or fails to release. Ownership and crash rules: [work claims](../../../docs/agents/pending-work.md#work-claims).

**Report:**

- claimed work items and held or failed items across all rounds;
- merged PRs, and open items with reasons;
- updated items;
- agent choices;
- recorded operator actions and relabeled unblocked items;
- the [progress report](../../../docs/agents/pending-work.md#progress-report): pre-existing work items closed; follow-up issues filed by kind (bug, decision) with URLs or none; net issue change attributable to the run (closed minus opened); current open counts by label (ready, blocked, operator decision, legacy Live Verification Issues) from read-only label counts only;
- post-merge checks run, passed and left on their items, with the cause that gates each left check;
- blockers and released claims.

Then stop; a run never starts another.
