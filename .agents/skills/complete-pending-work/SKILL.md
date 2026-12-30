---
name: complete-pending-work
description: Implement, repair and merge ready-for-agent PRs and issues in bounded claim rounds, or with deploy run approved actions, deploy pinned main once and verify live checks; with no count, repeat the same run's passes while progress is possible within one rollout and its budgets.
disable-model-invocation: true
---

# Complete Pending Work

Run one of two procedures selected by the `deploy` argument in one repository:

- **Default delivery mode (no `deploy`).** Implement free `ready-for-agent` work items (PRs and issues) in FIFO order through bounded claim rounds, including the decisions [`create-pending-work`](../create-pending-work/SKILL.md) recorded. It implements, checks and merges, runs the post-merge checks it can run without a deployment or an operator action, and records newly discovered operator decisions and actions for `create-pending-work`. It never deploys, verifies live, asks the operator, verifies or performs operator steps, and never clears `needs-operator-decision` or `needs-operator-action`.
- **Deploy mode (`deploy`).** Run the steps that wait on a deployment or an approved action: claim the combined deploy set of `waiting-for-deployment` issues and `approved-action-pending` PRs and issues, run approved actions, deploy pinned `main` once when a check or action needs it, run the live checks, and file a bug issue for each failed check. It fixes only deployment bugs through `implement-work`. It never asks the operator, verifies or performs operator steps, or clears `needs-operator-decision` or `needs-operator-action`; it clears `approved-action-pending` when its action is `done` or `obsolete` and `waiting-for-deployment` after its rollout or failed rollout with a blocker. It never applies `approved-action-pending` itself.

`count` is an optional run-wide hard cap on total claimed work items in either mode, mutually exclusive with one or more targeted `#<id>` GitHub IDs. Explicit `#<id> ...` runs one bounded round on only those named items (and their open linked groups), with no backlog refill and no repeat pass. The omitted-count repeat rules live under [repeat rules](../../../docs/agents/pending-work.md#repeat-rules). This skill repeats only its own procedure in the selected mode and never starts another skill's procedure. The shared [pending-work contract](../../../docs/agents/pending-work.md) holds the rules; this file holds the invocation, the steps and this skill's own limits.

## Limits

- Follow the delegation rules in [`AGENTS.md`](../../../AGENTS.md):
  - Keep coordinator context to metadata, triage reports, PR links, check results and decisions.
  - Run independent work in parallel.
  - Give writing subagents isolated worktrees.
  - Name ADRs and an exit criterion in every brief.
  - Allow nested delegation only when the brief explicitly authorizes it for a major task, under `AGENTS.md`: depth is at most coordinator -> child -> grandchild, with one PR owner per branch and at most 3 active grandchildren per parent. Grandchildren never delegate, merge, edit issues, open PRs or submit feedback; they default to read-only research, review or tests, write only in separate isolated worktrees that their parent integrates, and the parent verifies their results.
- Settle routine engineering choices yourself under [decision authority](../../../docs/agents/pending-work.md#decision-authority) and implement them in this run.
- Never ask the operator a question, in chat or with the AskUserQuestion tool or any other question tool. Record new operator decisions, approvals and operator steps for `create-pending-work` to handle in a later run.
 - Both modes may apply `needs-operator-decision` or `needs-operator-action` as a handoff for a newly recorded decision or operator step, but only `create-pending-work` owns their lifecycle: it verifies operator-reported-done steps read-only and clears both labels. In both modes, never verify or perform operator steps, and never clear `needs-operator-decision` or `needs-operator-action`.
- `approved-action-pending` is a handoff from `create-pending-work` for an approved action that has not run. Only deploy mode runs the action and clears the label when it is `done` or `obsolete`; default mode neither clears nor applies it, and deploy mode never applies it itself.
- Deploy mode runs approved actions and asks nothing on every pass; default delivery mode also asks nothing.
- Run-level outcomes remain singular across all claim rounds and repeat passes: one final report, at most one new pending decision issue batch, one Agent Feedback submission after the final merge, and one final claim release. Deploy mode also has one coordinated rollout and its declared deadline, request and retry budgets. Per-PR review and repair rounds and the run's limits never reset across passes.
- With `count` omitted, repeat only this skill's selected procedure under the shared [repeat rules](../../../docs/agents/pending-work.md#repeat-rules). Default mode repeats only on durable progress and free ready work; deploy mode repeats only while another free item in its deploy claim sets can make progress now, within the one coordinated rollout and its budgets. Never wait, sleep or poll for future work.

## Invocation

- `$complete-pending-work [count | #<id> ...] [deploy]` accepts either an optional positive integer `count` OR one or more explicit `#<positive-integer>` GitHub IDs (mutually exclusive), plus the optional flag `deploy`, in either order. `$complete-pending-work 3 deploy` and `$complete-pending-work deploy 3` are equivalent; `$complete-pending-work #42 #57 deploy` and `$complete-pending-work deploy #42 #57` are equivalent; `$complete-pending-work deploy` has an omitted count and `$complete-pending-work 3` runs default delivery mode with count 3.
- On any other argument — including a non-integer or non-positive count, mixed `count` and `#<id>`, duplicate IDs, malformed IDs such as `#0` or `#abc`, or a repeated `count` or `deploy` — print exactly `Usage: complete-pending-work [count | #<id> ...] [deploy]` and change nothing.
- **Targeted `#<id> ...` runs (either mode):** fail-all pre-claim check via `claim-ids`. If any requested item is missing, closed, a draft or non-`main` PR, already claimed, has a claimed linked partner, or lacks its mode's eligibility label, claim nothing and change nothing, report each failing ID and reason, and for any ineligible item instruct the operator to run `$create-pending-work #<id> ...` first. When all requested items pass, run one bounded round on only those named items and their open linked groups with no backlog refill and no repeat pass.
- **Default delivery mode:** `count` is a hard cap on all selected work items claimed across the run's claim rounds. Each round claims at most the remaining capacity (`count` minus selected work items already claimed in earlier rounds); an explicit `count` stops at the cap or when a walk claims nothing and starts no repeat pass beyond it. With `count` omitted and no `#<id>` given, each round claims every currently free ready item and the run repeats only on durable progress; a full pass that makes no durable progress stops even if a failed walk left a free ready item, reporting failed and held items. See [repeat rules](../../../docs/agents/pending-work.md#repeat-rules).
- **Deploy mode:** `count` is a run-wide hard cap on total work items claimed across the combined deploy claim set through bounded claim rounds. Each round claims at most the remaining capacity (`count` minus deploy work items already claimed in earlier rounds); an explicit `count` stops at the cap or when a walk claims nothing and starts no repeat pass beyond the cap. With `count` omitted and no `#<id>` given, each round claims every currently free item in the deploy claim set and repeats only while another free item in those claim sets can make progress now, within the invocation's one coordinated rollout and its declared deadline, request and retry budgets; a pass whose remaining items only wait on operator steps, open bug fixes, missing prerequisites or exhausted budgets stops and reports them. See [repeat rules](../../../docs/agents/pending-work.md#repeat-rules).
- Rounds are finite and never wait, sleep or poll for future items. A repeat pass is part of the same invocation and never resets repair rounds, budgets, the final report, decision batch, feedback or claim release; selected claims stay held across passes and release once at the end.
- Runs may overlap in one sandbox: each claims its work items before doing anything else, so no two runs take the same item ([work claims](../../../docs/agents/pending-work.md#work-claims)).
- Code changes only through writing-subagent worktrees.

## Flow

Default delivery mode:

```mermaid
flowchart TD
    A{"Valid arguments?"} -->|No| U["Print Usage: complete-pending-work [count | #<id> ...] [deploy], change nothing"]
    A -->|"Yes, default mode with #<id> ..."| T["1. Claim exact IDs (--select ready-for-agent, fail-all)"]
    T -->|"Refused (exit 2)"| R["Claim nothing; report reasons; direct operator to $create-pending-work #<id> ... first"]
    T -->|"Claimed"| C["2. Classify and check conflicts per round"]
    A -->|"Yes, default mode (no deploy, no #<id>)"| B["1. Claim a round"]
    B -->|"Walk claims nothing"| G["7. Update work items"]
    B -->|"Claimed at least one"| C
    C -->|"Conflict needs the operator"| E["Own decision issue for the conflict"]
    C -->|"Settled, unaffected work"| D["3. Implement"]
    C -->|"Nothing to implement"| H["6. Finish round: post-merge checks, unblocked relabel, release relabel-only claims"]
    D -->|"Operator decision or blocker"| H
    D --> F["4. Review and merge"]
    F --> G5["5. Handle bugs"]
    G5 -->|"Settled in-scope defect: within repair budget"| D
    G5 -->|"Round work complete"| H
    H -->|"Targeted #<id> (one bounded round)"| G
    H -->|"More capacity (below count when given, or count omitted) and free ready items"| B
    H -->|"Count reached when given, or no free ready items"| G
    G -->|"Omitted count, free ready work and durable progress"| B
    G -->|"Explicit count or #<id> stopped, or no durable progress (even if a failed walk left free ready work)"| I["8. Record run outcomes, report and release once"]
    E --> H
```

Deploy mode:

```mermaid
flowchart TD
    A{"Valid arguments with deploy?"} -->|No| U["Print Usage: complete-pending-work [count | #<id> ...] [deploy], change nothing"]
    A -->|"Yes, deploy with #<id> ..."| T["1. Claim exact IDs (--select deploy, fail-all)"]
    T -->|"Refused (exit 2)"| R["Claim nothing; report reasons; direct operator to $create-pending-work #<id> ... first"]
    T -->|"Claimed"| C["2. Classify every check and action, deduplicate, order"]
    A -->|"Yes, deploy present (no #<id>)"| B["1. Claim the deploy set"]
    B -->|"No check and no action"| I["8. Update items and decide another round or pass"]
    B --> C
    C --> P["3. Pin main when needed, read recorded approvals, ask nothing"]
    P -->|"Approved actions"| D["4. Run actions, rechecking before irreversible ones"]
    P -->|"Declined or unanswered: stays recorded"| D
    D -->|"Deployment bug"| R1["Fix, merge, redeploy or retry"]
    R1 --> D
    D -->|"A check can run, or an approved action depends on the rollout"| E["5. Deploy, one rollout for the invocation"]
    D -->|"Neither"| H["7. File failures, approvals and decisions"]
    E -->|"Deployment bug"| R2["Fix, merge, redeploy"]
    R2 --> E
    E --> E2["5. Run approved actions that depend on the rollout"]
    E2 --> F["6. Verify"]
    F --> H
    H --> I
    I -->|"Another free deploy-set item can make progress now, or count capacity remains with a free item"| B
    I -->|"Targeted #<id> (one bounded round), remaining items only wait, or explicit count stopped"| J["9. Record run outcomes, release, report once"]
```

## Default delivery mode

### 1. Claim a round

1. Claim with the helper, never by listing items yourself.
2. Resolve the repository with `gh repo view --json nameWithOwner --jq .nameWithOwner`.
3. **When `#<id>` tokens are given:** strip the leading `#` from each token and run `python3 sandboxes/scripts/pending_work_claims claim-ids --repo <owner/name> --select ready-for-agent --ids <n,...>`. It prints JSON with `select`, `ids`, `claimed` (each with `linked_issues` and `linked_prs`), `held`, `failed` and `refused`. If it exits `2` (`refused`), claim nothing and change nothing, report each failing/held ID and its reason, and for any ID lacking `ready-for-agent` instruct the operator to run `$create-pending-work #<id> ...` first, then stop. If it exits `1` (`failed`), report each failed item and continue only with any items that were claimed (or stop if none were claimed).
4. **When `count` is given or omitted:** start a claim round with `python3 sandboxes/scripts/pending_work_claims walk --repo <owner/name> --select ready-for-agent --count <remaining> --order oldest` when `count` was given; with `count` omitted, omit `--count` and the walk claims every currently free ready item. On the first round `<remaining>` is `count`; later it is `count` minus the selected work items claimed in earlier rounds. It claims the oldest free ready work items first (FIFO) and prints JSON with `claimed`, `held`, `failed` and `count` (`null` when omitted).
5. Fix the round's selection once claimed, before any inspection. Its selected items consume their count slots when `count` was given even if fixed, outdated, duplicate or newly blocked; never replace a selected item. Held or failed items take no count slot and are never inspected; report their numbers across all rounds.
6. If the walk returns no claimed items, continue to step 7; failed items are reported and do not count as progress. Otherwise continue this round.

What the helper claims and why each round's selection is fixed: [Selection](../../../docs/agents/pending-work.md#selection) and [work claims](../../../docs/agents/pending-work.md#work-claims).

### 2. Classify and check conflicts (per round)

1. A read-only subagent per newly claimed work item applies the shared [classification brief](../../../docs/agents/pending-work.md#classification-brief) against `main`. It returns a triage report: the parts an agent can start, settled work with evidence, routine choices, operator decisions and actions, defects classified for the [bug-filing gate](../../../docs/agents/pending-work.md#bugs-found-during-the-run), and external blockers. Never ask a [settled decision](../../../docs/agents/pending-work.md#recorded-answers-pending-questions-and-routing) again.
2. Run the [conflict check](../../../docs/agents/pending-work.md#conflict-check) for this round: the round's newly claimed items against each other and every other open `ready-for-agent` item.
3. Settle routine conflicts; when one makes an item wait for work this run does not deliver, add the native blocker or `Blocked by:` line and the `waiting-on-issue` cause label.
4. For each conflict that needs the operator, do not ask: publish its own decision issue with `create-issue`, label the affected items per the [conflict check](../../../docs/agents/pending-work.md#conflict-check) (`needs-operator-decision` and links to the question; state label `blocked` unless an agent can start an untouched part), and leave the conflicting work out of steps 3–4. Continue with every unaffected item.

### 3. Implement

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
7. Continue independently safe settled work; return dependent work to this caller for step 7 updates and step 8 recording without asking the operator.

### 4. Review and merge

1. Run `implement-work`'s **REVIEW/MERGE** portion as the coordinator: obtain independent review and merge through the shared [merge gate](../../../docs/agents/pending-work.md#merge-gate).
2. Keep one independent review round per PR (parallel slice reviewers count as that one round), then allow at most two consolidated repair + focused re-review rounds per PR in this run. Only blocking findings require repair or re-review: issues affecting correctness, security or privacy, data loss, an accepted ADR or recorded operator decision, or a required check or evidence gate. Record non-blocking findings on the PR or issue; they never block merge or trigger another round. Do not routinely defer work to another run; after the second repair/re-review round, remaining blocking findings leave the PR open as a rare exception with a concrete blocker, while normal work finishes in the same run.
3. When `main` moved, a clean sync does not restart full review; a conflicting resolution that changes code gets a focused delta review from the coordinator, not a new full review round. Run final required verification on each PR's final reviewed and synced head before merge as affected `pnpm check` per [ADR 0187](../../../docs/adr/0187-developer-checks-and-prepared-test-run-builds.md); run `--all` only for a broad or uncertain change, shared configuration changes, or check-runner changes. Do not run `--all` after every repair or clean sync.
4. [`save-changes`](../save-changes/SKILL.md) step 5 takes the [merge lock](../../../docs/agents/pending-work.md#work-claims) for each merge; do not wrap it in another lock.
5. Defer feedback until the final merge of the invocation across all rounds and passes, including repairs, in step 8.

### 5. Handle bugs

Apply the shared [bug-filing gate](../../../docs/agents/pending-work.md#bugs-found-during-the-run) to defects found while classifying, implementing or testing:

1. Fix settled, small defects within the selected item's scope in the current PR or within the run's bounded repair budget through `implement-work` in steps 3–4; open no new issue for them. This uses the same at most two consolidated repair + focused re-review rounds per PR and adds no extra rounds.
2. Publish accepted evidenced, actionable out-of-scope defects individually through [`create-issue`](../create-issue/SKILL.md), one ordinary bug issue per defect; never batch bugs or publish incidental observations, and record non-issue observations on the origin or in the report.

### 6. Finish round, relabel, and release relabel-only claims

1. Never deploy or verify live. Run each post-merge check of this round's items that the run can run, following [post-merge checks](../../../docs/agents/pending-work.md#post-merge-checks): it needs no deployment, no operator action, no approval and no destructive or live-state change. Keep every other check on its item with the cause that gates it; `waiting-for-deployment` marks a deployment that `complete-pending-work` deploy mode performs. Create no separate check issue.
2. Close each item from this round whose requirements are satisfied, including items whose checks have all passed, per [issue maintenance](../../../docs/agents/pending-work.md#issue-maintenance); keep an item with remaining requirements, decisions, checks or blockers open with its remaining scope.
3. After the round's merges and closures, apply direct-unblocked label updates for open items whose recorded blocker (native `blocked_by`, `Blocked by: #<n>`, or a body gate) names a PR merged or an item closed in that round:
   - Claim each one first, leaving an item held by another run unchanged.
   - Clear `waiting-on-issue` when no dependency or routed-scope gate remains. Apply `ready-for-agent` only when nothing else gates the item; otherwise keep or apply `blocked` with the remaining cause labels. Record an evidence comment.
   - Release each claim made only to relabel the item after relabeling and before the next walk (or the final phase when no next walk starts), so this run can claim a newly ready item as work and other runs are not blocked. An item already claimed as selected work stays held across repeat passes until the single final release.
4. When `#<id>` was given, run **one bounded round** on only those named items and their open linked groups — do not refill from the backlog and do not start a repeat pass; continue straight to step 7. Otherwise, if `count` was given and total claimed is below `count` and a free ready item exists, start another claim round in step 1 with `remaining = count - total claimed`. When `count` is omitted and a free ready item exists, start another claim round in step 1 with no `--count`. A walk that claims nothing ends the claim rounds for this pass and continues to step 7, even if it returned free ready items in `failed`; report those failed items and do not repeat for them. A repeat pass is part of the same run: keep selected-item claims held, do not reset repair rounds, budgets, the final report, decision batch, feedback or claim release, and never wait, sleep or poll for future ready items. Each claiming round adds at least one claimed item, so rounds are finite. Do not start the run-level decision batch, feedback or final claim release until all passes are done.

### 7. Update work items

Apply this update pass when the claim rounds for a pass end, before deciding whether another pass starts:

- **Work items.** For items handled in the run not yet updated, in one update pass per item across all rounds, comment completed work, close any satisfied work item not already closed or keep it open, and tick or annotate checklists, per [issue maintenance](../../../docs/agents/pending-work.md#issue-maintenance).
- **Labels.** Label each handled work item from every round, and the issue or PR paired with it, per [Labels](../../../docs/agents/pending-work.md#labels-and-live-gates): `ready-for-agent` or `blocked`, never both, plus its cause labels (`needs-operator-decision`, `needs-operator-action`, `waiting-on-issue`, `waiting-for-deployment`). Apply `waiting-on-issue` when an open native blocker or remaining scope routed to an open origin issue gates any required part, naming the blocking issue(s) in the body, and clear it when no dependency or routed-scope gate remains. Apply `needs-operator-decision` or `needs-operator-action` only when recording or confirming that gate; never clear either label, because `create-pending-work` owns both. Never clear `approved-action-pending`, which deploy mode owns. An item with nothing left that an agent can start becomes `blocked`.
- **Unblocked items.** If this update pass's updates or closures directly unblock, free or create new ready work, apply step 6 direct-unblocked relabeling to the open items it unblocks and release any relabel-only claim before the next walk.
- **Actions.** Record each new [operator action](../../../docs/agents/pending-work.md#operator-actions) on its item. An approval it finds is an operator decision (`needs-operator-decision`), never an approved action; `create-pending-work` asks it. Hold new operator decisions from every pass for step 8's one batch.
- **Repeat or finish.** When `#<id>` was given, do not start another round or repeat pass; continue straight to step 8. When `count` was omitted, start another claim round in the same invocation at step 1 only when this pass made durable progress — its updates or closures directly unblocked, freed or created new ready work, or a walk claimed at least one item — and free ready work exists. Never repeat merely because a free `ready-for-agent` item remains after a walk failed to claim it: a full pass that makes no durable progress stops and continues to step 8 even if a failed walk left a free ready item, and reports failed and held items. Earlier selected-item claims stay held. With an explicit `count`, never start another round after this update pass: stop at the cap or when a walk claims nothing and continue to step 8. Never wait, sleep or poll for future work.

### 8. Record run outcomes, report and release (once after the final pass)

- **Decisions.** Apart from the per-conflict issues of step 2, use `create-issue` to publish at most one new [pending decision issue](../../../docs/agents/pending-work.md#pending-question-issues) for the entire run across all rounds and passes, holding every other new operator decision as `Status: pending` blocks, and apply `needs-operator-decision` and the correct state label (`blocked` unless an agent can start a part) to each open origin yourself. Never clear `needs-operator-decision` or `needs-operator-action`; those labels stay for `create-pending-work`.
- **Feedback.** After the final merge of the invocation across all rounds and passes, including repairs, follow [`save-changes`](../save-changes/SKILL.md) step 6 once for the coordinated run. No subagent or individual PR submits a separate batch; submit no empty batch and do not duplicate bug issues.
- **Claims.** After the final work-item updates and repeat check, release every claim this run still holds in one final release, including selected-item and conflict-check claims from every round and pass, complete or not:
  - `python3 sandboxes/scripts/pending_work_claims release-own --repo <owner/name> --issues <n,...> --prs <n,...>`, passing each claimed item's number under `--issues` or `--prs` by its `kind`, plus its `linked_issues` under `--issues` and its `linked_prs` under `--prs` from the `walk` or `claim-ids` JSON outputs.
  - Relabel-only claims were released after relabeling and before refill; release any still held here too.
  - Report any item the helper keeps or fails to release. Ownership and crash rules: [work claims](../../../docs/agents/pending-work.md#work-claims).

**Report:**

- claimed work items and held, failed or unclaimed items across all rounds and passes;
- merged PRs, and open items with reasons;
- updated items;
- agent choices;
- recorded operator actions and relabeled unblocked items;
- the [progress report](../../../docs/agents/pending-work.md#progress-report): pre-existing work items closed; follow-up issues filed by kind (bug, decision) with URLs or none; net issue change attributable to the run (closed minus opened); current open counts by workflow label (ready, blocked, operator decision, operator action, approved action, waiting on issue, waiting for deployment) from read-only label counts only;
- post-merge checks run, passed and left on their items, with the cause that gates each left check;
- blockers and released claims.

Then stop; the invocation starts no other skill's procedure, waits for no future work and starts no new invocation.

## Deploy mode

The shared [pending-work contract](../../../docs/agents/pending-work.md#live-verification) owns the task records and [approval and execution rules](../../../docs/agents/pending-work.md#approvals-and-action-execution); [operator actions](../../../docs/agents/pending-work.md#operator-actions) owns the action record. Deploy mode follows today's live verification steps, except that it never asks the operator, never verifies or performs operator steps, and never clears `needs-operator-decision` or `needs-operator-action`.

### 1. Claim the deploy set

1. Resolve the repository with `gh repo view --json nameWithOwner --jq .nameWithOwner`.
2. **When `#<id>` tokens are given:** strip the leading `#` from each token and claim with `python3 sandboxes/scripts/pending_work_claims claim-ids --repo <owner/name> --select deploy --ids <n,...>`. It prints JSON with `select`, `ids`, `claimed` (each with `linked_issues` and `linked_prs`), `held`, `failed` and `refused`. If it exits `2` (`refused`), claim nothing and change nothing, report each failing/held ID and its reason, and for any ID lacking deploy-set eligibility (`waiting-for-deployment` issue or `approved-action-pending` issue/PR, ready or blocked) instruct the operator to run `$create-pending-work #<id> ...` first, then stop. If it exits `1` (`failed`), report each failed item and continue only with any items that were claimed (or stop if none were claimed).
3. **When `count` is given or omitted:** claim with the helper, never by listing items yourself, through the combined deploy selection. Start a claim round with `python3 sandboxes/scripts/pending_work_claims walk --repo <owner/name> --select deploy --count <remaining>` when `count` was given; with `count` omitted, omit `--count`. On the first round `<remaining>` is `count`; later it is `count` minus the deploy work items claimed in earlier rounds. The selection claims every free open issue labeled `waiting-for-deployment` and every free open non-draft `main`-targeting PR and issue labeled `approved-action-pending`, ready or blocked. It never claims an item that only carries `needs-operator-decision` or `needs-operator-action`. The helper orders matches newest `createdAt` first (`--order newest`, the default) with PRs before issues, claims linked groups atomically, and prints JSON with `claimed`, `held`, `failed` and `count` (`null` when omitted).
4. Fix the round's selection once claimed, before any inspection. Its selected items consume count slots when `count` was given even if they later prove obsolete or blocked; never replace a selected item. Held or failed items take no count slot and are never inspected; report their numbers across all rounds and passes.
5. If the walk returns no claimed items, end the claim rounds for this pass and continue to step 8, then step 9.
6. If the claimed items hold neither a check nor an action, still continue to step 8 to update their labels and items, then step 9, without deploying.

### 2. Classify

- A read-only subagent per claimed item classifies every check and action under [running live verification](../../../docs/agents/pending-work.md#running-live-verification), with targets, commands or operator steps, prerequisites, dependencies and retry condition.
- Run a check shared by several issues once.
- Deduplicate and order the approved actions as that section states.

### 3. Read approvals

1. When a check or action needs a deployment or a commit, pin the latest remote `main` once for the invocation; repeat passes keep the same pin.
2. Ask nothing on any pass. Read each claimed action's recorded `Result:`: only an approved one runs, and a declined or unanswered one stays recorded for `create-pending-work` to ask again.
3. Operator steps are never verified or performed here; a check or action that depends on one stays blocked and recorded for `create-pending-work`.

### 4. Run actions

- Declare the deadline, request budget, retry limit and time budget once for the invocation; every repeat pass shares them and never resets them.
- Run the approved actions that do not depend on the rollout, in order, under the [execution rules](../../../docs/agents/pending-work.md#approvals-and-action-execution). Never verify or perform an operator step. Terminate a sandbox an approval names only after re-checking that named target.
- An approved action that deploys follows step 5's procedure and is the invocation's rollout.
- Record each result on its action.

### 5. Deploy

1. When a runnable check needs a deployment that no action already performed, or an approved action depends on the rollout, read and follow [`deploy-core-factory-stack`](../deploy-core-factory-stack/SKILL.md) for the invocation's one coordinated CLI rollout, with the commit the [rollout rules](../../../docs/agents/pending-work.md#running-live-verification) give. Repeat passes reuse that rollout and its budgets and never start another rollout.
2. Deploy only what the checks and actions require and reuse healthy matching deployments.
3. Handle a failed deployment under that skill's [caller contract](../deploy-core-factory-stack/SKILL.md#caller-contract).
4. Right after the rollout and before step 6, run the approved actions that depend on it, under step 4's rules.

### 6. Verify

- Run each runnable check against its live environment and record its result, actual revision and evidence in its item, per [running live verification](../../../docs/agents/pending-work.md#running-live-verification). A check gated by an operator step stays blocked.
- End every Agent Workflow the run started and terminate only the sandboxes it launched or the sandbox an approval names.

### 7. File failures, approvals and decisions

- **Bugs.** For each failed check, use [`create-issue`](../create-issue/SKILL.md) to publish one individual `ready-for-agent` [bug issue](../../../docs/agents/pending-work.md#bugs-found-during-the-run), or reuse the matching one, and set the check `blocked` with `Blocker: #<bug>`. For any other defect, apply the shared [bug-filing gate](../../../docs/agents/pending-work.md#bugs-found-during-the-run). A deployment bug fixed in this run follows that gate's no-issue rule. A failed check's bug issue waits for a later `complete-pending-work` run, not the same invocation; this invocation does not start that run or wait for the fix.
- **Decisions.** Collect the invocation's new operator decisions, including each check that can never run, for step 9's one [pending decision issue](../../../docs/agents/pending-work.md#pending-question-issues) batch; record each on its item and apply its labels to its open origins when the batch is published.
- **New approvals and operator steps.** Record a need for an approval as an operator decision (`needs-operator-decision`) on its item and a new operator step as an [operator action](../../../docs/agents/pending-work.md#operator-actions) with `needs-operator-action`, for `create-pending-work` to handle in a later run. Apply those cause labels as handoff and never clear either label.
- **Blockers.** Record the missing prerequisite, required operator step and retry condition on the check.

### 8. Update items and decide another round or pass

1. [Close or rewrite](../../../docs/agents/pending-work.md#running-live-verification) each claimed item this pass handled, then apply [Labels](../../../docs/agents/pending-work.md#labels-and-live-gates): `approved-action-pending` comes off when its action is `done` or `obsolete`, `waiting-on-issue` comes off when no dependency or routed-scope gate remains, and `waiting-for-deployment` comes off once the rollout has run or failed with a recorded blocker. Set the status from what remains: `ready-for-agent` when an agent can start a part, else `blocked` with its cause labels. Never clear `needs-operator-decision` or `needs-operator-action`, and never verify or perform an operator step; leave both for `create-pending-work`. Keep every claim held.
2. When `#<id>` was given, run **one bounded round** (no backlog refill and no repeat pass) and proceed straight to step 9. With an explicit `count`, start another claim round at step 1 when total claimed is below `count` and a free deploy-set item exists; a walk claims nothing ends the claim rounds, and the run starts no repeat beyond the cap. With `count` omitted, repeat the procedure in the same invocation at step 1 while another free item in the deploy claim sets can make progress now, within the invocation's one coordinated rollout and its budgets. Earlier claims stay held; never wait, sleep or poll for future work. Run-level outcomes stay singular across rounds and passes.
3. A pass whose remaining items only wait on operator steps, open bug fixes, missing prerequisites or exhausted budgets stops and continues to step 9, reporting them. Never start another skill's procedure: a failed check's ready bug issue waits for a later `complete-pending-work` run, not this invocation.

### 9. Record run outcomes, release and report (once after the final pass)

1. **Decisions.** Publish at most one [pending decision issue](../../../docs/agents/pending-work.md#pending-question-issues) through [`create-issue`](../create-issue/SKILL.md) for the invocation's collected new operator decisions, including each check that can never run, and apply its labels to it and its open origins.
2. **Feedback.** After the invocation's final repair merge across all passes, follow [`save-changes`](../save-changes/SKILL.md) step 6 once. Submit no empty batch and do not duplicate bug issues.
3. **Release.** Release every claim this invocation made across every round and pass once: `python3 sandboxes/scripts/pending_work_claims release-own --repo <owner/name> --issues <n,...> --prs <n,...>`, passing each claimed item's number under `--issues` or `--prs` by its `kind`, plus its `linked_issues` under `--issues` and its `linked_prs` under `--prs` from the `walk` or `claim-ids` JSON output. Report any item the helper keeps or fails to release.

**Report:**

- claimed work items and held or failed items across all rounds and passes;
- the [progress report](../../../docs/agents/pending-work.md#progress-report): pre-existing work items closed; follow-up issues filed by kind (bug, decision) with URLs or none; net issue change attributable to the run (closed minus opened); current open counts by workflow label (ready, blocked, operator decision, operator action, approved action, waiting on issue, waiting for deployment) from read-only label counts only;
- approved actions `approved`, `declined`, `unanswered`, `skipped`, `failed` and `done`, and approvals or actions recorded for a later `create-pending-work` run;
- checks passed, failed, blocked and deferred, with actual component commits;
- the pinned commit, deployments and budget used, or none;
- deployment bug PRs and merge commits, and bug and decision issue URLs;
- closed, rewritten and relabeled items;
- blockers with required operator steps and released claims.

Then stop; the invocation starts no other skill's procedure, waits for no future work and starts no new invocation.
