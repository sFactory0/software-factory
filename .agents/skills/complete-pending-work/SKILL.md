---
name: complete-pending-work
description: Triage, classify and relabel free open work items in batches of up to 4 grouped items, reconcile via reconcile-work-items, record operator requests in item bodies, implement and merge ready work (Phase 1), and when deploy is passed also run approved actions, deploy pinned main once and verify live checks in Phase 2; with no count, repeat the active phase while progress is possible.
disable-model-invocation: true
---

# Complete Pending Work

Always run **Phase 1: Triage and delivery** in one repository, and when `deploy` is passed also run **Phase 2: Deploy and verify** once after Phase 1 completes in the same invocation:

- **Phase 1: Triage and delivery (always runs when arguments are valid).** Select free open work items (PRs and issues) regardless of label — `ready-for-agent`, cause-labeled only, or unlabeled — oldest first in bounded claim rounds of at most 4 grouped work items (`--count <batch>` where `batch = min(4, remaining)`, or `4` when `count` is omitted; never omit `--count`). Read and follow [`reconcile-work-items`](../reconcile-work-items/SKILL.md) to reconcile requests, verify reported-done operator steps read-only, classify each item, record new operator questions, approvals, and operator steps in the item body it gates, maintain issues/checklists, and assign or replace workflow labels; settle routine choices and conflicts, implement every part an agent can start through [`implement-work`](../implement-work/SKILL.md) in at most two active independent delivery lanes, merge one PR at a time, and run the post-merge checks it can run without a deployment or an operator action. It never asks the operator, never deploys or verifies live, never performs an operator step, and never runs an approved action.
- **Phase 2: Deploy and verify (additive, only when `deploy` is passed).** Run once after Phase 1 completes for carried-over Phase 1 items heading into Phase 2 plus remaining free deploy-set items (`waiting-for-deployment` issues and `approved-action-pending` PRs and issues, with or without `ready-for-agent`) claimed in batches of at most 4 grouped work items (`walk --select deploy --count <batch>`, never omitting `--count`): run approved actions, pin remote `main` once after Phase 1's merges, deploy only required targets once through [`deploy-core-factory-stack`](../deploy-core-factory-stack/SKILL.md) when a runnable check or rollout-dependent approved action exists, run the live checks, and file one individual `ready-for-agent` bug issue for each failed non-deployment check (waiting for a later run). It fixes only deployment bugs through `implement-work`. It never asks the operator or performs an operator step; it reconciles requests, verifies reported-done operator steps read-only, maintains issues, and updates labels by reading and following [`reconcile-work-items`](../reconcile-work-items/SKILL.md) — clearing `needs-operator` only when no operator decision, unanswered/declined approval, or pending operator step remains, clearing `approved-action-pending` when its action is `done` or `obsolete` (a failed action keeps it for retry), and clearing `waiting-for-deployment` after its rollout or failed rollout with a blocker (keeping it on any item whose required code failed to merge in Phase 1).

`count` is an optional single shared run-wide hard cap on total claimed work items across both phases, mutually exclusive with one or more (at most 4) targeted `#<id>` GitHub IDs. More than 4 targeted IDs is refused before claiming with zero writes. Explicit `#<id> ...` runs one bounded round on only those named items (and their open linked groups), with no backlog refill and no repeat pass. The omitted-count repeat rules and the stop-message drain rule (**in-hand work** definition) live under [repeat rules](../../../docs/agents/pending-work.md#repeat-rules). This skill repeats only its own active phase (Phase 2 never loops back into Phase 1 for failed-check bug issues) and never starts another skill's procedure. The shared [pending-work contract](../../../docs/agents/pending-work.md) holds the rules; this file holds the invocation, the steps and this skill's own limits.

## Limits

- Follow the delegation rules in [`AGENTS.md`](../../../AGENTS.md):
  - Keep coordinator context to metadata, triage reports, PR links, check results and decisions.
  - Run independent work in parallel.
  - Give writing subagents isolated worktrees.
  - Name ADRs and an exit criterion in every brief.
  - Allow nested delegation only when the brief explicitly authorizes it for a major task, under `AGENTS.md`: depth is at most coordinator -> child -> grandchild, with one PR owner per branch and at most 3 active grandchildren per parent. Grandchildren never delegate, merge, edit issues, open PRs or submit feedback; they default to read-only research, review or tests, write only in separate isolated worktrees that their parent integrates, and the parent verifies their results.
- Settle routine engineering choices yourself under [decision authority](../../../docs/agents/pending-work.md#decision-authority) and implement them in this run. Resolve genuinely routine pending blocks in place as `Status: resolved-by-agent` before recording or routing them.
- Never ask the operator a question, in chat or with the AskUserQuestion tool or any other question tool. Record each new operator decision, approval and operator step in the body of the item it gates; `list-operator-decisions` presents them to the operator in a separate run. The one-time chat reply acknowledging a stop message (a statement naming in-hand work and that the run will stop after it completes, under [repeat rules](../../../docs/agents/pending-work.md#repeat-rules)) is not a question and does not change this rule.
- This skill owns every workflow state and cause label lifecycle on items it handles (shared with `list-operator-decisions` via [`reconcile-work-items`](../reconcile-work-items/SKILL.md)): it reads and follows [`reconcile-work-items`](../reconcile-work-items/SKILL.md) to apply or remove `ready-for-agent`, apply and clear `needs-operator`, `waiting-on-issue`, `waiting-for-deployment` and `approved-action-pending`, and verify reported-done operator steps read-only; it never performs an operator step or runs an approved action outside Phase 2.
- Phase 2 runs approved actions and asks nothing on any pass; Phase 1 also asks nothing. `list-operator-decisions` is the only skill that asks the operator.
- Run-level outcomes remain singular across all claim rounds, repeat passes and both phases: one final report, one Agent Feedback submission after the final merge across both phases, and one final claim release. Phase 2 also has one coordinated rollout and its declared deadline and attempt limit. Per-PR review and repair rounds and the run's limits never reset across passes. No new decision issues are published. It never asks the operator, never performs an operator step, and shares per-item reconciliation, read-only verification of reported-done operator steps, and label updates with `list-operator-decisions` through [`reconcile-work-items`](../reconcile-work-items/SKILL.md).
- Run at most two active independent delivery lanes per invocation. Each lane owns one independent change set/PR through `implement-work` PREPARE (including the writer self-audit), review, repair and ready-to-merge; queued independent change sets start when a lane frees. Lanes must be independent under the conflict check, use isolated worktrees, and keep one PR owner per branch. Merges remain serial across lanes through the shared [merge gate](../../../docs/agents/pending-work.md#merge-gate) (newest `createdAt` first unless a resolved conflict orders otherwise) under `save-changes` step 5's [merge lock](../../../docs/agents/pending-work.md#work-claims). Per-PR caps, claims, `count`, rollout budgets, nested delegation, final report, feedback and claim release remain unchanged.
- With `count` omitted, repeat only this skill's active phase under the shared [repeat rules](../../../docs/agents/pending-work.md#repeat-rules). Phase 1 repeats only on durable progress and free work; Phase 2 repeats only Phase 2 while another free item in its deploy claim sets can make progress now, within the invocation's one coordinated rollout and its deadline and attempt limit, and never loops back into Phase 1 for failed-check bug issues. Never wait, sleep or poll for future work. On a clear user stop message, reply once in chat, finish only already-started in-hand work under normal rules, leave claimed-but-unstarted items untouched for the final claim release, and start no new work, claim round, refill, repeat pass, selection, `walk`, deployment, approved action or Phase 2 pass.

## Invocation

- `$complete-pending-work [count | #<id> ...] [deploy]` accepts either an optional positive integer `count` OR one or more (at most 4) explicit `#<positive-integer>` GitHub IDs (mutually exclusive), plus the optional additive flag `deploy`, in either order. `$complete-pending-work 3 deploy` and `$complete-pending-work deploy 3` are equivalent; `$complete-pending-work #42 #57 deploy` and `$complete-pending-work deploy #42 #57` are equivalent; `$complete-pending-work deploy` runs Phase 1 then Phase 2 with an omitted count, and `$complete-pending-work 3` runs Phase 1 only (delivery-only) with count 3.
- On any other argument — including a non-integer or non-positive count, mixed `count` and `#<id>`, duplicate IDs, malformed IDs such as `#0` or `#abc`, more than 4 targeted IDs, or a repeated `count` or `deploy` — print exactly `Usage: complete-pending-work [count | #<id> ...] [deploy]` and change nothing. More than 4 targeted IDs is refused before claiming with zero writes.
- **Targeted `#<id> ...` runs:** accept at most 4 explicit IDs; more than 4 is refused before claiming with zero writes (exit `2`). Fail-all pre-claim check with `claim-ids --select open --ids <n,...> --max-ids 4` (accepts any open work item state, PR or issue).
  - If any requested item is missing, closed, a draft or non-`main` PR, already claimed, or has a claimed linked partner, claim nothing and change nothing (exit `2`), report each failing ID and reason, then stop.
  - When all requested items pass, run one bounded round on only those named items and their open linked groups with no backlog refill and no repeat pass. Every claimed item goes through Phase 1 classification, request reconciliation, labelling and any startable implementation; items whose only remaining work is deployment or an approved action carry into Phase 2 when `deploy` was passed.
- **Queue runs (`count` given or omitted, no `#<id>`):**
  - `count` is one shared run-wide hard cap on total selected work items claimed across both phases.
  - Phase 1 claims all-state free work items oldest first (FIFO) via `walk --select open --order oldest --count <batch>` where `batch = min(4, remaining)` when `count` was given, or `batch = 4` when `count` is omitted (never omit `--count`). Finish all work on the current batch of up to 4 grouped work items (reconcile, classify, conflict-check, implement/review/merge, bug-file, post-merge checks, update, close/rewrite, relabel; park items that cannot finish with updated labels and recorded gates) before claiming the next batch. An explicit `count` stops at the cap or when a walk claims nothing and starts no repeat pass beyond it. With `count` omitted and no `#<id>` given, each round claims at most 4 free open grouped work items and the run repeats only on durable progress; a full pass that makes no durable progress stops even if a failed walk left a free open item, reporting failed and held items. When `deploy` is passed, Phase 1 finishes all bounded claim rounds first, keeping selected-item claims held for Phase 2, applying `approved-action-pending` where a recorded approval requires it, and leaving `waiting-for-deployment` on items heading into Phase 2.
  - When `deploy` is passed and Phase 1 completes, if `count` is omitted or `total_claimed < count`, Phase 2 claims only remaining free deploy-set items with `walk --select deploy --count <batch>` (passing `batch = min(4, remaining)` where `remaining = count - total claimed` when `count` was given, or `batch = 4` when `count` is omitted; never omit `--count`). Finish the current Phase 2 batch of up to 4 grouped items before claiming the next batch. Carried-over Phase 1 items stay held into Phase 2 and consume no second slot. `walk --select deploy` stays deploy-set-only so Phase 2 never grabs an undelivered ready item. With `count` omitted, Phase 2 repeats only Phase 2 while another free item in its deploy claim sets can make progress now, within the invocation's one coordinated rollout and its declared deadline and attempt limit; a pass whose remaining items only wait on operator steps, open bug fixes, missing prerequisites or exhausted limits stops and reports them. See [repeat rules](../../../docs/agents/pending-work.md#repeat-rules).
- Rounds are finite and never wait, sleep or poll for future items. Repeat passes belong to the same invocation and never reset repair rounds, deadline, attempt limit, the final report, feedback or claim release; selected claims stay held across passes and both phases and release once at the end.
- **Stop message during the run:** if a clear user chat message asking the run to stop arrives during the invocation (including a steered message via `thread.steerQueuedMessage` in `sandboxes/shared/t3-keybindings.json`), follow the [stop-message drain rule](../../../docs/agents/pending-work.md#repeat-rules): react on arrival (never poll, wait, or sleep), reply once in chat naming in-hand work (or none) and saying the run will stop after it completes, finish only already-started in-hand work, leave claimed-but-unstarted items untouched for the final claim release, start no new work or deploy/Phase 2 pass, and still run the single finalization step. Unrelated user messages, T3 Code's hard stop button, and operator answers in item bodies are distinct.
- Runs may overlap in one sandbox: each claims its work items before doing anything else, so no two runs take the same item ([work claims](../../../docs/agents/pending-work.md#work-claims)).
- Code changes only through writing-subagent worktrees.

## Flow

```mermaid
flowchart TD
    A{"Valid arguments?"} -->|No| U["Print Usage: complete-pending-work [count | #<id> ...] [deploy], change nothing"]
    A -->|"Yes, #<id> ..."| T["Phase 1: claim-ids --select open --max-ids 4 (fail-all; >4 IDs refused)"]
    T -->|"Refused (exit 2)"| R["Claim nothing; report each failing/held ID and reason"]
    T -->|"Claimed"| C
    A -->|"Yes, queue run (count or omitted)"| B["1. Phase 1: walk --select open --order oldest --count <batch> (<= 4)"]
    B -->|"Walk claims nothing"| G["7. Update work items, labels and operator requests"]
    B -->|"Claimed at least one"| C["2. Read and follow reconcile-work-items (steps 1-4), then conflict check"]
    C -->|"Conflict needs the operator: canonical question in one affected item body"| E["Label affected items; continue unaffected work"]
    C -->|"Settled work"| D["3. Implement in at most 2 active independent lanes (each owns one change set/PR; queue extra sets until a lane frees)"]
    C -->|"Nothing to implement"| H["6. Finish round: post-merge checks, unblocked labels, release relabel-only claims"]
    D -->|"Operator decision, approval request or operator step"| H
    D --> F["4. Review and merge: focused review default, changed-hunks-only re-review, one PR at a time"]
    F --> G5["5. Handle bugs"]
    G5 -->|"Settled in-scope defect: within repair budget"| D
    G5 -->|"Round work complete"| H
    H -->|"Targeted #<id> (one bounded round)"| G
    H -->|"Batch finished (queue run)"| G
    G -->|"Omitted count, free open work and durable progress"| B
    G -->|"Explicit count, total_claimed < count, prior walk claimed >= 1, and free open work (--count min(4, remaining))"| B
    G -->|"Explicit count reached, #<id> stopped, walk claimed nothing, or no durable progress (even if a failed walk left free work)"| M{"deploy passed?"}
    E --> H
    M -->|No| Z["Record run outcomes, report and release (once after the final pass)"]
    M -->|"Yes, queue run and capacity left (or omitted count)"| P2B["Phase 2.1: walk --select deploy --count <batch> (<= 4)"]
    M -->|"Yes, targeted run or count reached"| P2C
    P2B -->|"No carried-over or claimed Phase 2 items"| Z
    P2B -->|"Carried-over or claimed Phase 2 items"| P2C
    P2C --> P2P["Phase 2.3: pin main once after Phase 1 merges, read recorded approvals, ask nothing"]
    P2P --> P2D["Phase 2.4: run non-rollout approved actions"]
    P2D -->|"Deployment bug"| P2R1["Fix, merge, redeploy or retry"]
    P2R1 --> P2D
    P2D -->|"A check can run, or an approved action depends on the rollout"| P2E["Phase 2.5: deploy, one rollout for the invocation"]
    P2D -->|"Neither"| P2H["Phase 2.7: file failures and record operator requests"]
    P2E -->|"Deployment bug"| P2R2["Fix, merge, redeploy"]
    P2R2 --> P2E
    P2E --> P2E2["Phase 2.5: run rollout-dependent approved actions"]
    P2E2 --> P2F["Phase 2.6: verify runnable checks"]
    P2F --> P2H
    P2H --> P2I["Phase 2.8: update items, labels and operator requests; keep waiting-for-deployment on unmerged Phase 1 items"]
    P2I -->|"Omitted count and another free deploy-set item can make progress now, or explicit count remaining with free item"| P2B
    P2I -->|"Targeted #<id>, remaining items wait, or explicit count stopped"| Z
```

**Stop-message drain:** at any point above, if a clear user stop message arrives, reply once in chat naming the **in-hand work** (or none) and saying the run will stop after it completes; finish only already-started in-hand work (or an already-under-way Phase 2 rollout/approved action and its in-hand checks), leave claimed-but-unstarted items untouched, start no new claim round, refill, repeat pass, selection, `walk`, deployment, approved action or Phase 2 pass, and proceed to `Z` for the single final record, report, Agent Feedback submission and claim release ([repeat rules](../../../docs/agents/pending-work.md#repeat-rules)).

## Phase 1: Triage and delivery

### 1. Claim a round

1. Claim with the helper, never by listing items yourself.
2. Resolve the repository with `gh repo view --json nameWithOwner --jq .nameWithOwner`.
3. **When `#<id>` tokens are given:** accept at most 4 IDs; more than 4 is refused before claiming with zero writes (exit `2`). Strip the leading `#` from each token and run `python3 sandboxes/scripts/pending_work_claims claim-ids --repo <owner/name> --select open --ids <n,...> --max-ids 4`. It prints JSON with `select`, `ids`, `claimed` (each with `linked_issues` and `linked_prs`), `held`, `failed` and `refused`. If it exits `2` (`refused`), claim nothing and change nothing, report each failing/held ID and its reason, then stop. If it exits `1` (`failed`), report each failed item and continue only with any items that were claimed (or stop if none were claimed).
4. **When `count` is given or omitted:** start a claim round with `python3 sandboxes/scripts/pending_work_claims walk --repo <owner/name> --select open --order oldest --count <batch>`, where `batch = min(4, remaining)` when `count` was given and `batch = 4` when `count` is omitted (never omit `--count`). On the first round `<remaining>` is `count`; later it is `count` minus the selected work items claimed in earlier rounds. It claims at most 4 oldest free open grouped work items first (FIFO) and prints JSON with `claimed`, `held`, `failed` and `count`.
5. Fix the round's selection once claimed, before any inspection. Its selected items consume their count slots when `count` was given even if fixed, outdated, duplicate or newly blocked; never replace a selected item. Held or failed items take no count slot and are never inspected; report their numbers across all rounds.
6. If no items were claimed, continue to step 7; failed items are reported and do not count as progress. Otherwise continue this round.

What the helper claims and why each round's selection is fixed: [Selection](../../../docs/agents/pending-work.md#selection) and [work claims](../../../docs/agents/pending-work.md#work-claims).

### 2. Reconcile requests, classify and check conflicts (per round)

1. Read and follow [`reconcile-work-items`](../reconcile-work-items/SKILL.md) steps 1–4 for the round's newly claimed work items and their linked pairs: reconcile pending/recorded operator state (routine `Status: resolved-by-agent`, outdated/waived `Status: obsolete` or `Action state: obsolete`, preserving real answers/rejections), verify reported-done operator steps read-only (`Action state: done` only on verified evidence), classify each item against `main` via read-only subagents following the shared [classification brief](../../../docs/agents/pending-work.md#classification-brief), and record newly discovered operator requests in item bodies. Never ask a [settled decision](../../../docs/agents/pending-work.md#recorded-answers-operator-requests-and-routing) again.
2. Run the [conflict check](../../../docs/agents/pending-work.md#conflict-check) for this round: the round's newly claimed items against each other and every other open work item.
3. Settle routine conflicts; when one makes an item wait for work this run does not deliver, add the native blocker or `Blocked by:` line and the `waiting-on-issue` cause label.
4. For each conflict that needs the operator, do not ask: record the canonical question block in one affected item's body with links from the other affected items, apply `needs-operator` (removing `ready-for-agent` unless an agent can start an untouched part), and leave the conflicting work out of steps 3–4. Continue with every unaffected item.

### 3. Implement

1. Group settled work into independently reviewable change sets, and schedule at most two active independent delivery lanes per invocation. Each lane owns one independent change set/PR through `implement-work` PREPARE (including the writer self-audit), review, repair and ready-to-merge; queued independent change sets start when a lane frees. Lanes must be independent under the conflict check, use isolated worktrees, and keep one PR owner per branch.
2. Invoke [`implement-work`](../implement-work/SKILL.md) using the shared [skill handoffs](../../../docs/agents/pending-work.md#skill-handoffs). Supply:
   - assigned settled scope, evidence and recorded decisions;
   - relevant ADRs and coordinator-assigned ADR numbers;
   - acceptance criteria and live checks;
   - the existing PR branch when repairing one;
   - this run's limits.
3. Require the PR evidence policy and issue references `Refs #<n>`, never `Closes`, so acceptance and issue closure remain with this caller.
4. A selected PR is repaired on [its own branch](../../../docs/agents/pending-work.md#skill-handoffs), and a [recorded rejection](../../../docs/agents/pending-work.md#recorded-answers-operator-requests-and-routing) produces no PR.
5. Dispatch only the helper's **PREPARE** portion to each writing subagent in an isolated worktree. The helper owns implementation, repairs, `pnpm check`, and PR preparation; its subagents keep to the [execution roles](../../../docs/agents/pending-work.md#skill-handoffs) and ask no questions.
6. Require its delivery result: branch and PR URL, the passing writer self-audit or disclosed blocker, check evidence and missing evidence, routine choices with rationale, classified defect findings, and any operator decision, approval request or blocker.
7. Continue independently safe settled work; return dependent work to this caller for step 7 updates and final outcome recording without asking the operator.

### 4. Review and merge

1. Run `implement-work`'s **REVIEW/MERGE** portion as the coordinator: obtain independent review and merge through the shared [merge gate](../../../docs/agents/pending-work.md#merge-gate). Dispatch review only after the writer self-audit passes or discloses a blocker. Use the shared focused-review default, changed-hunks-only re-review, blocking-only repair rule, one-initial-review and at-most-two consolidated repair/re-review round caps, and rare-exception stop owned by `implement-work` and the merge gate; do not restate a parallel review procedure here.
2. Keep at most two active independent delivery lanes; a queued independent change set starts when a lane frees. Each lane owns one change set/PR through PREPARE, self-audit, review, repair and ready-to-merge; lanes remain independent under the conflict check and do not merge in parallel.
3. When `main` moved, follow the merge gate's sync rule: a clean sync needs no review, and a code-changing conflict resolution gets changed-hunks-only focused re-review. Final required verification on each PR's final reviewed and synced head before merge is affected `pnpm check` per [ADR 0187](../../../docs/adr/0187-developer-checks-and-prepared-test-run-builds.md); `--all` criteria and docs-only reuse follow [`testing.md#verify-and-report`](../../../testing.md#verify-and-report).
4. Merge one ready PR at a time across lanes, newest `createdAt` first unless a resolved conflict orders otherwise, through [`save-changes`](../save-changes/SKILL.md) step 5 under the [merge lock](../../../docs/agents/pending-work.md#work-claims); do not wrap it in another lock.
5. Defer feedback until the final merge of the invocation across all rounds, passes and both phases, including repairs, in the final recording step.

### 5. Handle bugs

Apply the shared [bug-filing gate](../../../docs/agents/pending-work.md#bugs-found-during-the-run) to defects found while classifying, implementing, or testing:

1. Fix settled, small defects within the selected item's scope in the current PR or within the run's bounded repair budget through `implement-work` in steps 3–4; open no new issue for them. This uses the same at most two consolidated repair + focused re-review rounds per PR and adds no extra rounds.
2. Publish accepted evidenced, actionable out-of-scope defects individually through [`create-issue`](../create-issue/SKILL.md), one ordinary bug issue per defect; never batch bugs or publish incidental observations, and record non-issue observations on the origin or in the report.

### 6. Finish round, relabel, and release relabel-only claims

1. Never deploy or verify live in Phase 1. Run each post-merge check of this round's items that the run can run, following [post-merge checks](../../../docs/agents/pending-work.md#post-merge-checks): it needs no deployment, no operator action, no approval and no destructive or live-state change. Keep every other check on its item with the cause that gates it; `waiting-for-deployment` marks a deployment that this skill with `deploy` (Phase 2) performs. When `deploy` is passed, leave `waiting-for-deployment` on items heading into Phase 2 (including items whose required code failed to merge in Phase 1) and keep selected-item claims held for Phase 2. Create no separate check issue.
2. Close each item from this round whose requirements are satisfied, including items whose checks have all passed, per [issue maintenance](../../../docs/agents/pending-work.md#issue-maintenance); keep an item with remaining requirements, decisions, checks or blockers open with its remaining scope.
3. After the round's merges and closures, apply direct-unblocked label updates for open items whose recorded blocker (native `blocked_by`, `Blocked by: #<n>`, or a body gate) names a PR merged or an item closed in that round:
   - Claim each one first, leaving an item held by another run unchanged.
   - Clear `waiting-on-issue` when no dependency or routed-scope gate remains. Apply `ready-for-agent` only when an agent can start a part; otherwise omit `ready-for-agent` and keep the remaining cause labels. Record an evidence comment.
   - Release each claim made only to relabel the item after relabeling and before the next walk (or before Phase 2 / the final phase when no next Phase 1 walk starts), so this run can claim a newly ready item as work and other runs are not blocked. An item already claimed as selected work stays held across repeat passes and into Phase 2 until the single final release.
4. **Processed gate and next round:** finish reconciling, classifying, conflict-checking, implementing/reviewing/merging, bug-filing, post-merge checks, updating, closing/rewriting, and relabeling the current batch of up to 4 grouped work items (parking items that cannot finish with updated labels and recorded gates) before claiming the next batch. If a stop message was received, start no further claim round, backlog refill, repeat pass, selection or `walk` claim; finish only already-started in-hand work (under normal rules, including its delivery PRs, bug-filing gate, repair budget, labels and item updates), leave claimed-but-unstarted items untouched, and continue straight to step 7 ([repeat rules](../../../docs/agents/pending-work.md#repeat-rules)). Otherwise, when `#<id>` was given, run **one bounded round** on only those named items and their open linked groups — do not refill from the backlog and do not start a repeat pass; continue straight to step 7. Otherwise, complete step 7's updates for this batch first; then, if `count` was given and total claimed is below `count` and a free open item exists, start another claim round in step 1 with `--count <batch>` where `batch = min(4, remaining)` (`remaining = count - total claimed`). When `count` is omitted and a free open item exists, start another claim round in step 1 with `--count 4` only when the pass made durable progress. A walk that claims nothing ends the claim rounds for this pass and continues to step 7, even if it returned free items in `failed`; report those failed items and do not repeat for them. A repeat pass is part of the same run: keep selected-item claims held, do not reset repair rounds, deadline, attempt limit, the final report, feedback or claim release, and never wait, sleep or poll for future work. Each claiming round adds at least one claimed item, so rounds are finite. Do not start the run-level feedback or final claim release until all passes and active phases are done.

### 7. Update work items

Apply this update pass at the end of each batch (and when a walk claims nothing), before deciding whether another Phase 1 pass starts (or before entering Phase 2). **Stop-message drain:** when a stop message was received, step 7 applies work-item updates, operator request records, and label updates **only** to already-started **in-hand work**; leave claimed-but-unstarted items untouched (even if classified), and skip claiming or relabeling newly unblocked items for a next walk that will not run ([repeat rules](../../../docs/agents/pending-work.md#repeat-rules)).

- **Reconcile, maintain, and relabel handled items:** read and follow [`reconcile-work-items`](../reconcile-work-items/SKILL.md) steps 1, 2, 4, 5, and 6 on the current batch's handled items and their linked pairs (only already-started in-hand work when draining after a stop message) to finish consuming saved answers/reports, resolve routine blocks (`Status: resolved-by-agent`) and obsolete requests (`Status: obsolete` / `Action state: obsolete`), verify reported-done operator steps read-only, record newly discovered operator requests in item bodies (never asking and never creating a decision issue), close/rewrite items and reconcile verified ordinary checklists (citing merged PR and SHA on `origin/main`, never ticking live checks from merge evidence alone), and recompute workflow labels (`ready-for-agent` when a part is startable, omitted when nothing can start, plus cause labels `needs-operator`, `approved-action-pending`, `waiting-on-issue`, `waiting-for-deployment`) with evidence comments. When `deploy` is passed, keep `waiting-for-deployment` on items heading into Phase 2 (including items whose required code failed to merge in Phase 1), and do not clear `approved-action-pending` in Phase 1 unless the action itself is verified `obsolete`. Park items that cannot finish with updated labels and recorded gates before claiming the next batch.
- **Unblocked items.** Skipped when draining after a stop message (no new claims or relabeling of unstarted or outside-selection items). Otherwise, if this update pass's updates or closures directly unblock, free or create new ready work, apply step 6 direct-unblocked relabeling to the open items it unblocks and release any relabel-only claim before the next walk.
- **Repeat, Phase 2, or finish.**
  - When `#<id>` was given, do not start another Phase 1 round or repeat pass.
  - When `count` was omitted (and no `#<id>`), start another Phase 1 claim round in the same invocation at step 1 with `--count 4` only when this pass made durable progress — its updates or closures directly unblocked, freed or created new ready work, or a walk claimed at least one item — and free open work exists. Never repeat merely because a free open item remains after a walk failed to claim it: a full pass that makes no durable progress stops even if a failed walk left a free open item, reporting failed and held items. Earlier selected-item claims stay held.
  - With an explicit `count`, start another Phase 1 claim round in the same invocation at step 1 with `--count <batch>` (`batch = min(4, remaining)`, `remaining = count - total claimed`) when `total_claimed < count`, the prior walk claimed at least one item, and free open work exists; stop only once `total_claimed >= count` or a walk claims nothing.
  - Never wait, sleep or poll for future work.
  - If a stop message was received, start no further Phase 1 round, no repeat pass, no selection, no `walk`, and do **not** enter Phase 2 even when `deploy` was passed; leave untouched items (including Phase 2 items carrying `approved-action-pending` / `waiting-for-deployment`) as they are and continue straight to [Record run outcomes, report and release](#record-run-outcomes-report-and-release-once-after-the-final-pass) ([repeat rules](../../../docs/agents/pending-work.md#repeat-rules)).
  - Once Phase 1 finishes: if `deploy` was **not** passed, continue to [Record run outcomes, report and release](#record-run-outcomes-report-and-release-once-after-the-final-pass). If `deploy` **was** passed, keep all selected-item claims held (and `waiting-for-deployment` on items heading into Phase 2) and continue to [Phase 2: Deploy and verify](#phase-2-deploy-and-verify-only-with-deploy).

## Phase 2: Deploy and verify (only with `deploy`)

Runs once after Phase 1 completes, only when `deploy` was passed. The shared [pending-work contract](../../../docs/agents/pending-work.md#live-verification) owns the task records and [approval and execution rules](../../../docs/agents/pending-work.md#approvals-and-action-execution); [operator actions](../../../docs/agents/pending-work.md#operator-actions) owns the action record. Phase 2 never asks the operator, never performs an operator step, never loops back into Phase 1, and owns clearing `approved-action-pending`, `needs-operator` and `waiting-for-deployment` when their gates are gone.

### 1. Carry over Phase 1 items and claim remaining deploy-set items

1. If a stop message was received, start no Phase 2 pass, run no `walk --select deploy`, start no deployment or approved action, leave untouched Phase 2 items with `approved-action-pending` / `waiting-for-deployment` for a later run, and continue straight to the final record/report/release step ([repeat rules](../../../docs/agents/pending-work.md#repeat-rules)).
2. Start from the carried-over Phase 1 items that belong in Phase 2 (items already claimed by this run that carry `waiting-for-deployment` or `approved-action-pending`, including Phase 1 items whose merged code waits on deployment or whose recorded approval set `approved-action-pending`). Carried-over items stay held and consume **no second slot** against `count`. If more than 4 grouped items carried over across multiple Phase 1 batches, Phase 2 processes carried-over items in chunks of at most 4 grouped items as well.
3. **When `#<id>` tokens were given:** do not run `walk --select deploy`; targeted runs execute one bounded round on only the IDs already claimed via `claim-ids --select open --max-ids 4` (with no backlog refill and no repeat pass). If none of those claimed items belong in Phase 2, skip straight to the final record/report/release step.
4. **When `count` is given or omitted (queue run):** if `count` is omitted or `total_claimed < count`, claim only remaining free deploy-set items with `python3 sandboxes/scripts/pending_work_claims walk --repo <owner/name> --select deploy --count <batch>`, where `batch = min(4, remaining)` (`remaining = count - total claimed`) when `count` was given, or `batch = 4` when `count` is omitted (never omit `--count`). `walk --select deploy` stays deploy-set-only: free open issues labeled `waiting-for-deployment` and free open non-draft `main`-targeting PRs and issues labeled `approved-action-pending`, with or without `ready-for-agent` — never plain `ready-for-agent` items and never items that only carry `needs-operator`. The helper orders matches newest `createdAt` first (`--order newest`, the default) with PRs before issues, claims linked groups atomically, and prints JSON with `claimed`, `held`, `failed` and `count`. Note that this run's own carried-over Phase 1 items appear in `held` and take no slot; report only other threads' held items as externally held.
5. Fix the Phase 2 round's selection once claimed, before any inspection. Newly claimed items consume count slots when `count` was given even if they later prove obsolete or blocked; never replace a selected item. Externally held or failed items take no count slot and are never inspected; report their numbers across all rounds and passes.
6. If `count` is already reached (`remaining == 0`) or `walk --select deploy` claims nothing, continue with any carried-over Phase 2 items; if there are neither carried-over Phase 2 items nor newly claimed items, proceed to step 8 (if any pass already ran) or straight to the final record/report/release step.
7. If the Phase 2 items hold neither a check nor an action, still continue to step 8 to update their labels and items, then the final record/report/release step, without deploying.

### 2. Classify

- If a stop message arrives during classification (before any rollout or approved action starts), leave classified-but-unstarted items untouched and proceed to the final record/report/release step without pinning `main`, deploying, or starting actions ([repeat rules](../../../docs/agents/pending-work.md#repeat-rules)).
- A read-only subagent per Phase 2 item classifies every check and action under [running live verification](../../../docs/agents/pending-work.md#running-live-verification), with targets, commands or operator steps, prerequisites, dependencies and retry condition.
- Any item whose required code failed to merge in Phase 1 has its dependent checks marked `blocked` and keeps `waiting-for-deployment` (no useless rollout is started for it).
- Run a check shared by several issues once.
- Deduplicate and order the approved actions as that section states.

### 3. Pin `main` and read approvals

1. If a stop message was received and nothing is already under way, skip pinning `main` and start no action or rollout; proceed to the final record/report/release step ([repeat rules](../../../docs/agents/pending-work.md#repeat-rules)).
2. When a runnable check or approved action needs a deployment or a commit, pin the latest remote `main` **once, after Phase 1's merges**, so newly merged fixes are included in the pin; Phase 2 repeat passes keep the same pin.
3. Ask nothing on any pass. Read each Phase 2 action's recorded `Result:`: only an approved one runs; a declined or unanswered one stays recorded and keeps `needs-operator` on its item (without `ready-for-agent` when nothing else can start).
4. Never perform an operator step; a check or action that depends on one stays blocked. Verify a reported-done operator step read-only through [`reconcile-work-items`](../reconcile-work-items/SKILL.md) and record the result.

### 4. Run actions

- Declare the elapsed-time deadline and attempt limit once for the invocation; every Phase 2 repeat pass shares them and never resets them.
- If a stop message was received, start no new approved action. If an approved action is already under way, finish it and verify the in-hand checks it belongs to; leave untouched items with `approved-action-pending` for a later run ([repeat rules](../../../docs/agents/pending-work.md#repeat-rules)).
- Run the approved actions that do not depend on the rollout, in order, under the [execution rules](../../../docs/agents/pending-work.md#approvals-and-action-execution). Never perform an operator step. Terminate a sandbox an approval names only after re-checking that named target.
- An approved action that deploys follows step 5's procedure and is the invocation's rollout.
- Record each result on its action.

### 5. Deploy

1. If a stop message was received, start no new deployment or rollout-dependent approved action. If a rollout is already under way, finish that operation and proceed to verify the in-hand checks it belongs to; leave untouched items with `waiting-for-deployment` / `approved-action-pending` for a later run ([repeat rules](../../../docs/agents/pending-work.md#repeat-rules)).
2. When a runnable check needs a deployment that no action already performed, or an approved action depends on the rollout, read and follow [`deploy-core-factory-stack`](../deploy-core-factory-stack/SKILL.md) for the invocation's one coordinated CLI rollout, with the commit the [rollout rules](../../../docs/agents/pending-work.md#running-live-verification) give. Never start a rollout solely for an item whose required code failed to merge in Phase 1. Repeat passes reuse that rollout and its deadline and attempt limit and never start another rollout.
3. Deploy only what the checks and actions require and reuse healthy matching deployments.
4. Handle a failed deployment under that skill's [caller contract](../deploy-core-factory-stack/SKILL.md#caller-contract).
5. Right after the rollout and before step 6, run the approved actions that depend on it, under step 4's rules (unless a stop message arrived before they started).

### 6. Verify

- Run each runnable check against its live environment and record its result, actual revision and evidence in its item, per [running live verification](../../../docs/agents/pending-work.md#running-live-verification). A check gated by an operator step or unmerged Phase 1 code stays blocked. If a stop message was received, verify only the in-hand checks that belong to an already-under-way rollout or approved action (or checks already under way), and start no new check for untouched items.
- End every Agent Workflow the run started and terminate only the sandboxes it launched or the sandbox an approval names.

### 7. File failures and record operator requests

When draining after a stop message, record bugs, operator requests, and blockers in this step **only** for already-started **in-hand work**; leave untouched Phase 2 items for a later run ([repeat rules](../../../docs/agents/pending-work.md#repeat-rules)).

- **Bugs.** For each failed non-deployment check, use [`create-issue`](../create-issue/SKILL.md) to publish one individual `ready-for-agent` [bug issue](../../../docs/agents/pending-work.md#bugs-found-during-the-run), or reuse the matching one, and set the check `blocked` with `Blocker: #<bug>`. For any other defect, apply the shared [bug-filing gate](../../../docs/agents/pending-work.md#bugs-found-during-the-run). A deployment bug fixed in Phase 2 follows that gate's no-issue rule. A failed check's bug issue waits for a later `complete-pending-work` run, not the same invocation; Phase 2 never loops back into Phase 1 or waits for the fix.
- **Operator requests.** Record each new operator question, approval request, or operator step in the body of its item using the [operator request records](../../../docs/agents/pending-work.md#operator-requests-and-list-operator-decisions), including any check that can never run. Never ask; never create a decision issue. Apply its cause labels and correct state.
- **Blockers.** Record the missing prerequisite, required operator step and retry condition on the check.

### 8. Update items and decide another Phase 2 pass

1. Read and follow [`reconcile-work-items`](../reconcile-work-items/SKILL.md) steps 1, 2, 4, 5, and 6 for each Phase 2 item this pass handled (when draining after a stop message, close, rewrite, or relabel **only** already-started **in-hand work** and leave untouched Phase 2 items with `approved-action-pending` / `waiting-for-deployment` for a later run), applying the Phase 2 [close/rewrite rules](../../../docs/agents/pending-work.md#running-live-verification) and [Labels](../../../docs/agents/pending-work.md#labels-and-live-gates): `approved-action-pending` comes off when its action is `done` or `obsolete`; `needs-operator` clears only when no operator decision, unanswered/declined approval, or pending operator step remains (after read-only verification); `waiting-on-issue` comes off when no dependency or routed-scope gate remains; and `waiting-for-deployment` comes off once the rollout has run or failed with a recorded blocker — except keep `waiting-for-deployment` on any item whose required code failed to merge in Phase 1 (its dependent checks stay `blocked`). Apply `ready-for-agent` only when an agent can start a part; otherwise omit it and keep the remaining cause labels. Never perform an operator step. Keep every claim held. Finish this batch of up to 4 grouped items before claiming the next batch.
2. If a stop message was received, start no further Phase 2 pass or `walk --select deploy`, leave untouched Phase 2 items with `approved-action-pending` / `waiting-for-deployment` for a later run, and continue straight to the final record/report/release step ([repeat rules](../../../docs/agents/pending-work.md#repeat-rules)). Otherwise, when `#<id>` was given, run **one bounded round** (no backlog refill and no repeat pass) and proceed straight to the final record/report/release step. With an explicit `count`, start another Phase 2 pass at step 1 (`walk --select deploy --count <batch>`, `batch = min(4, remaining)`) only when total claimed across both phases is below `count` and a free deploy-set item exists; a walk that claims nothing ends Phase 2, and the run starts no repeat beyond the cap. With `count` omitted, repeat **only Phase 2** in the same invocation at step 1 (`walk --select deploy --count 4`) while another free item in its deploy claim sets can make progress now, within the invocation's one coordinated rollout and its deadline and attempt limit. Earlier claims stay held; never wait, sleep or poll for future work. Run-level outcomes stay singular across rounds, passes and both phases.
3. A pass whose remaining items only wait on operator steps, open bug fixes, unmerged Phase 1 code, missing prerequisites or exhausted limits stops and continues to the final record/report/release step, reporting those waiting items. A run draining after a stop message likewise stops and continues to the final record/report/release step, reporting the stop, completed in-hand work, and untouched items left for later. Never loop back into Phase 1 or start another skill's procedure: a failed check's ready bug issue waits for a later `complete-pending-work` run, not this invocation.

## Record run outcomes, report and release (once after the final pass)

Run once after all passes of Phase 1 (and Phase 2 when `deploy` was passed), including when a stop message drained the run early (claims on unstarted claimed items are released here in the same single final release):

- **Operator requests.** Confirm every new operator question, approval request and operator step from all rounds and both phases is recorded on its item with its cause and state labels, every clear answer or report was consumed, and no decision issue was created for new requests.
- **Feedback.** After the final merge of the invocation across both phases, all rounds and all passes (including Phase 1 merges and Phase 2 deployment-bug repair merges), follow [`save-changes`](../save-changes/SKILL.md) step 6 once for the coordinated run. No subagent or individual PR submits a separate batch; submit no empty batch and do not duplicate bug issues.
- **Claims.** After the final work-item updates and repeat check across both phases, release every claim this run still holds in one final release, including selected-item, deploy-set and conflict-check claims from every round and pass, complete or not:
  - `python3 sandboxes/scripts/pending_work_claims release-own --repo <owner/name> --issues <n,...> --prs <n,...>`, passing each claimed item's number under `--issues` or `--prs` by its `kind`, plus its `linked_issues` under `--issues` and its `linked_prs` under `--prs` from the `walk` or `claim-ids` JSON outputs.
  - Relabel-only claims were released after relabeling and before the next walk; release any still held here too.
  - Report any item the helper keeps or fails to release. Ownership and crash rules: [work claims](../../../docs/agents/pending-work.md#work-claims).

**Report:**

- claimed work items (noting carried-over Phase 1 items and newly claimed Phase 2 items when `deploy` was passed) and held, failed or unclaimed items across both phases, all rounds and all passes;
- merged PRs (Phase 1 delivery PRs and any Phase 2 deployment bug PRs with merge commits), and open items with reasons;
- closed, rewritten, updated and relabeled items, plus relabeled unblocked items;
- agent choices;
- recorded and consumed operator requests: questions answered, approvals approved/declined, operator steps verified or pending, and new questions, approvals and operator steps recorded in item bodies for `list-operator-decisions`;
- when `deploy` was passed, approved actions `approved`, `declined`, `unanswered`, `skipped`, `failed` and `done`;
- the [progress report](../../../docs/agents/pending-work.md#progress-report): pre-existing work items closed; follow-up bug issues filed with URLs or none; net issue change attributable to the run (closed minus opened); current open counts by workflow label (ready, needs operator, approved action, waiting on issue, waiting for deployment, claimed) from read-only label counts only;
- post-merge checks run, passed, failed, blocked and deferred (leaving cause labels for left checks, and actual component commits when `deploy` was passed);
- when `deploy` was passed, the pinned commit, deployments, attempts used, and elapsed time (or none);
- blockers (including any required operator steps) and released claims;
- when stopped by a user stop message: the stop, completed in-hand work, and items left for later (including claimed-but-unstarted items whose claims were released and untouched Phase 2 items keeping `approved-action-pending` / `waiting-for-deployment`).

Then stop; the invocation starts no other skill's procedure, waits for no future work and starts no new invocation.
