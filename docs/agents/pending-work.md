# Pending Work

Shared handoff, decision, labeling, acceptance, and merge policy for the pending-work workflow within the thirteen **Work-Item Lifecycle Skills** defined in [`GLOSSARY.md`](../reference/glossary.md) — specifically `align-design`, `complete-pending-work`, `list-operator-decisions`, `reconcile-work-items`, `implement-work`, and `create-issue` ([ADR 0237](../adr/0237-pending-work-counts-bound-the-queue-and-labels-are-the-handoff.md), [ADR 0242](../adr/0242-complete-live-verification-deploys-and-verifies.md), [ADR 0243](../adr/0243-one-owner-per-agent-skill-rule-and-mechanical-skill-checks.md), [ADR 0244](../adr/0244-operator-actions-are-approved-once-and-blocked-means-nothing-can-start.md), [ADR 0250](../adr/0250-approvals-are-decisions-and-operator-steps-are-the-only-operator-actions.md), [ADR 0252](../adr/0252-merge-complete-live-verification-into-complete-pending-work.md), [ADR 0254](../adr/0254-merge-create-pending-work-into-complete-pending-work.md), [ADR 0256](../adr/0256-bound-complete-pending-work-delivery-and-review-cost.md)).

- Backlog delivery applies only to `complete-pending-work`.
- Both `complete-pending-work` and `list-operator-decisions` process at most **4 grouped work items per batch** (PRs + issues combined; a PR plus its linked open issues is 1 group, and a legacy decision issue plus its open origin is 1 group) and finish all agent-doable work on the current batch before claiming the next.
- Both `complete-pending-work` and `list-operator-decisions` read and follow [`reconcile-work-items`](https://github.com/YoungMahesh/software-factory/blob/main/.agents/skills/reconcile-work-items/SKILL.md) for per-item request reconciliation, read-only verification of reported-done operator steps, classification against `main`, newly discovered request recording, issue maintenance (closures, body rewrites, verified ordinary checklist ticks), and state/cause label updates on their claimed items and linked pairs.
- Only `complete-pending-work` with `deploy` (Phase 2) deploys, runs approved actions, or verifies live; Phase 1 never does. `complete-pending-work` never asks the operator.
- Only `list-operator-decisions` asks the operator, in multi-round `detailed-questions` chat alongside `detailed-operator-steps` with per-round saving of clear answers, step reports, and newly raised follow-up `Status: pending` blocks in item bodies, and queues one verification-contradiction follow-up `Q` per step whose completion report read-only verification positively contradicts. It claims batches of up to 4 grouped work items (requiring `T3CODE_THREAD_ID`, `#1085`), runs `reconcile-work-items` before presenting and after saving, and keeps its non-editing limits: no repository files, code, or branches, no PRs, no merges, no deploys, no bug issues, no decision issues, no conflict checks, no approved actions, and no manual operator steps.
- New operator questions, approvals, and operator steps are recorded in the body of the item they gate; no new separate decision issues are created. Existing decision issues remain valid until their outcomes close.

**Contents**

- [Repeat rules](#repeat-rules)
- [Skill handoffs](#skill-handoffs)
    - [Issue handoff content](#issue-handoff-content)
    - [Progress report](#progress-report)
- [Decision authority](#decision-authority)
- [Operator actions](#operator-actions)
- [Selection](#selection)
- [Recorded answers, operator requests, and routing](#recorded-answers-operator-requests-and-routing)
- [Conflict check](#conflict-check)
- [Classification brief](#classification-brief)
- [Issue maintenance](#issue-maintenance)
- [Operator requests and list-operator-decisions](#operator-requests-and-list-operator-decisions)
- [Labels and live gates](#labels-and-live-gates)
- [Live verification](#live-verification)
    - [Post-merge checks](#post-merge-checks)
    - [Running live verification](#running-live-verification)
    - [Approvals and action execution](#approvals-and-action-execution)
    - [Bugs found during the run](#bugs-found-during-the-run)
- [Work claims](#work-claims)
- [Merge gate](#merge-gate)

The pending-work entry points (distinct from the full thirteen-skill **Work-Item Lifecycle Skills** group defined in [`GLOSSARY.md`](../reference/glossary.md)):

- **`complete-pending-work` is the single backlog delivery entry point.**
    - `$complete-pending-work [count | #<id> ...] [deploy]` accepts optional positive `count` or at most 4 explicit `#<positive-integer>` IDs (mutually exclusive) and optional additive `deploy` in either order; more than 4 targeted IDs is refused before claiming with zero writes, and invalid input prints exactly `Usage: complete-pending-work [count | #<id> ...] [deploy]` and changes nothing. It selects free open work items oldest first (`ready-for-agent`, cause-labeled only, or unlabeled) in batches of at most **4 grouped work items** (`--count <batch>` where `batch = min(4, remaining)`, or `batch = 4` when `count` is omitted; never omit `--count`; [Selection](#selection)), or exact `#<id>` open items.
    - Omitted `count` repeats only its own active phase under [repeat rules](#repeat-rules); explicit `count` or `#<id> ...` is bounded. A clear user stop message drains only **in-hand work** and ends the run early under [repeat rules](#repeat-rules).
    - It reads and follows `reconcile-work-items` for per-item reconciliation, read-only verification of reported-done operator steps, issue maintenance, and state/cause label updates; settles routine choices and [conflicts](#conflict-check); implements through `implement-work` in at most two active independent delivery lanes and merges one PR at a time through the [merge gate](#merge-gate); runs post-merge checks; and with `deploy` runs approved actions and live verification. It never asks the operator and never performs an operator step.
    - It writes issues, item bodies, comments, labels, checklist ticks and closures; repository files and branches change only through writing subagents in `implement-work`.
- **`list-operator-decisions` is the operator-invoked request skill.**
    - `$list-operator-decisions [count | #<id> ...]` accepts optional positive `count` or explicit `#<positive-integer>` IDs (mutually exclusive); invalid input prints exactly `Usage: list-operator-decisions [count | #<id> ...]` and changes nothing. It is **no longer claim-free**: it claims through `sandboxes/scripts/pending_work_claims` (`claim-ids --select open`), requiring a valid `T3CODE_THREAD_ID` (exits `2` refused, zero writes when missing or malformed; `#1085`).
    - Targeted `#<id>` validates and atomically claims all named IDs fail-all upfront via `claim-ids --select open --ids <n,...>` (asking nothing and writing nothing on refusal/failure) and processes them in chunks of at most 4 grouped work items; queue runs scan open issues, open non-draft `main`-targeting PRs, and existing open decision issues, skip items already carrying `claimed` (reporting held items without inspecting bodies), filter to items with pending operator requests first, order oldest first (legacy decision issue + open origin = 1 item), take `batch = min(4, remaining)` (or `4` when `count` is omitted), and claim atomically via `claim-ids --select open --ids <n,...>` (re-filtering held IDs and retrying within the batch on claim race).
    - It reads and follows `reconcile-work-items` both before presenting each batch's Round N AND immediately after saving each round's clear answers, approval results, step reports, and newly raised follow-up `Status: pending` blocks (and before presenting newly raised follow-up `Q`s in Round N+1) — reconciling routine (`Status: resolved-by-agent`) and outdated/waived (`Status: obsolete` / `Action state: obsolete`) requests, verifying reported-done operator steps read-only, closing satisfied items, rewriting partly outdated bodies, ticking/annotating verified ordinary checklists, and recomputing state and cause labels with evidence comments.
    - It presents pending operator questions, approvals, and operator steps in multi-round `detailed-questions` chat and `detailed-operator-steps` under a shared 5-prompt-per-round cap (`Q` + `S` ≤ 5, no upper cap on rounds; ordered newly raised follow-up `Q`s first, then remaining unasked queued `Q`s oldest first, then remaining unasked queued `S`s oldest first; continuous unique `Q1`–`Qn` and `S1`–`Sn` numbering across rounds and batches; `detailed-operator-steps` emits the disclaimer intro once per round, uses purpose-focused `Why:`, concrete verification next steps via `reconcile-work-items` in `If you reply yes:` and the Mermaid `yes` branch, and keeps `Action state: pending` until read-only verification succeeds; `detailed-questions` and its sandbox mirror stay unchanged). Ambiguous, uncertain, or factual-premise replies to a `Q` or `S` trigger in-session investigation (code, ADRs, docs, git history) before writing or ending the round: record directly only when an unambiguous conditional reply's condition is confirmed (quoting reply and verified evidence; never setting `Status: resolved-by-agent`, `Action state: done`/`obsolete` directly from a reply, or overriding an accepted ADR), otherwise ask at most one clarifying follow-up `Q` carrying verified findings at top priority in Round N+1 within `Q` + `S` ≤ 5 (no new `Status: pending` block written; if still ambiguous or unanswered, leave the original block untouched and report verified findings in Step 4 chat only). When post-save read-only verification via `reconcile-work-items` positively contradicts a reported-done operator step (distinct from missing or inconclusive evidence), it queues one verification-contradiction follow-up `Q` per contradicted step per run at top priority in Round N+1 within `Q` + `S` ≤ 5 using the existing `detailed-questions` format, keeps the original action record as the single record with `Action state: pending` and no new `Status: pending` block, and saves a clear reply as a decision/waiver note with date and exact quote for post-save `reconcile-work-items`; missing or inconclusive evidence keeps `Action state: pending`, the recorded gap, and the Round N+1 recap, and an unanswered or still-ambiguous reply after the single clarification bound stays pending for Step 4 chat only.
    - It finishes all agent-doable work on the current batch of up to 4 grouped work items before touching the next batch. Right after the batch's processed gate finishes and before moving to the next batch (or next targeted chunk), it releases every item in that completed batch (including `linked_issues` and `linked_prs`) via `release-own` — concurrent runs may pick up released items immediately — and tracks released IDs in memory to skip them on later queue scans in the same run (retrying any failed per-batch `release-own` in the final safety-net `release-own`). When `count` is omitted (or `count > 4` and `total_claimed < count`), it re-scans unclaimed open items (skipping the in-run released set) for the next batch of up to 4, and stops immediately on no reply, a clear user stop message, no free matching work, or no durable progress.
    - It never edits repository files, code, or branches, opens PRs, merges, deploys, files bug issues, creates decision issues, runs conflict checks, runs approved actions, or performs manual operator steps.
- **Phase 1: Triage and delivery (always runs when arguments are valid).** Claims free open work items in any state (oldest first, FIFO) in bounded claim rounds of at most 4 grouped items (`--count <batch>`, never omitting `--count`), or exact `#<id>` items (one bounded round, `--select open`; [Selection](#selection)). Reconciles via `reconcile-work-items`, runs [conflict checks](#conflict-check) per round, implements through `implement-work`, applies [Bugs found during the run](#bugs-found-during-the-run), keeps post-merge checks in origin `## Live checks` and runs eligible [post-merge checks](#post-merge-checks), finishes updating/relabeling the batch, relabels directly unblocked items, and releases every non-carryover item (closed, delivered/answered, parked/skipped, including `linked_issues` and `linked_prs`) plus that batch's conflict-check claims via `release-own` before the next batch, passing released IDs via `walk --exclude-ids <n,...>` (omitted when empty; directly unblocked IDs removed). Repeats on omitted `count` only under [repeat rules](#repeat-rules). Never deploys or verifies live or performs an operator step. When `deploy` is passed, only items carrying over into Phase 2 (`waiting-for-deployment` or `approved-action-pending`) stay claimed across remaining Phase 1 batches and release when their Phase 2 batch completes (`waiting-for-deployment` stays on items heading into Phase 2).
- **Phase 2: Deploy and verify (additive, only with `deploy`).** Runs once after Phase 1 completes, sharing the same run-wide `count` cap (carried-over Phase 1 items consume no second slot). On queue runs, if `count` is omitted or `total_claimed < count`, claims remaining free deploy-set items (`waiting-for-deployment` issues and `approved-action-pending` PRs/issues, with or without `ready-for-agent`) in batches of at most 4 grouped items via `walk --select deploy --count <batch>` (never omitting `--count`; [Selection](#selection)). Runs approved [operator actions](#operator-actions), pins remote `main` once after Phase 1's merges (marking dependent checks `blocked` and keeping `waiting-for-deployment` on any item whose required code failed to merge in Phase 1, with no useless rollout for it), runs one coordinated rollout through `deploy-core-factory-stack` when needed, runs pending live checks, fixes only [deployment bugs](#approvals-and-action-execution), records new operator requests in item bodies, and files one `ready-for-agent` bug issue per failed non-deployment check ([repeat rules](#repeat-rules)). It reconciles, verifies reported-done operator steps read-only, maintains issues, and updates labels via `reconcile-work-items` per [Labels and live gates](#labels-and-live-gates): it clears `approved-action-pending` once done/obsolete, clears `waiting-for-deployment` after rollout/recorded failure (except unmerged Phase 1 items), clears `needs-operator` when no operator decision, unanswered/declined approval, or pending operator step remains, and never asks the operator.
- Run-level outcomes stay singular across all rounds, passes and both phases: one final report, one Agent Feedback submission after the final merge across both phases, and one final safety-net claim release (covering the last batch, any Phase 2 carryovers still held, claimed-but-unstarted items left after a stop message, and any earlier claim whose per-batch `release-own` failed) ([repeat rules](#repeat-rules)). A stop message does not skip or duplicate those final outcomes. No new decision issues are published.

Target repository and overlap:

- Resolve the target GitHub repository from the checkout with `git remote`/`gh repo view` as described in [`issue-tracker.md`](issue-tracker.md).
- Each invocation touches only that repository.
- Invocations may overlap in one sandbox, because each claims its work items before doing anything else ([work claims](#work-claims)).

## Repeat rules

When `count` is omitted and no `#<id>` is given, `complete-pending-work` repeats only its own active procedure in batches of at most **4 grouped work items** until no GitHub work item it can make progress on remains; `list-operator-decisions` likewise loops across unclaimed batches of at most **4 grouped work items** when `count` is omitted or `count > 4` and `total_claimed < count`. Targeted `#<id> ...` invocations run on only those named items (no backlog refill; `complete-pending-work` accepts at most 4 targeted IDs and refuses more before claiming with zero writes; `list-operator-decisions` keeps accepting >4 claimed groups and processes them in chunks of at most 4). Repeat passes have no cross-skill handoff: no skill starts another skill's procedure or reads and follows another skill's procedure as a repeat pass; a later run is a separate invocation. A repeat pass belongs to the same invocation and never resets run-level limits or budgets.

- **One run, repeated passes.** A repeat pass is part of the same run. It never resets run-level limits or budgets or repeats a run-level outcome: the at most two consolidated repair and focused re-review rounds per PR, the single coordinated rollout and its declared deadline and attempt limit, one final report, one Agent Feedback submission after the final merge, and one final safety-net claim release (for remaining held items and any failed per-batch `release-own`) stay singular across passes.
- **Batch cap and processed gate.** Both `complete-pending-work` (Phase 1 and Phase 2) and `list-operator-decisions` process at most **4 grouped work items per batch** (PRs + issues combined; a PR plus its linked open issues is 1 group, and a legacy decision issue plus its open origin is 1 group). Finish all agent-doable work on the current batch — parking items that cannot finish with updated labels and recorded gates — before releasing its non-carryover claims and claiming the next batch.
- **Per-batch claim release.** Every non-carryover item in a completed batch (closed, delivered/answered, and parked/skipped such as `needs-operator`, `waiting-on-issue`, declined approvals, or unverified steps) — including its `linked_issues` and `linked_prs` — plus that batch's conflict-check claims releases via `release-own` right after the batch's processed gate finishes and before moving to the next batch (or next targeted chunk in `list-operator-decisions`). Concurrent runs may pick up released items immediately. `complete-pending-work` passes released IDs (and parked conflict-check items) via `walk --exclude-ids <n,...>` (omitted when empty), removing an ID when a later batch's merge or closure directly unblocks it (clearing `waiting-on-issue` and applying `ready-for-agent`); `list-operator-decisions` tracks released IDs in memory to skip them on later queue scans in the same run. When `complete-pending-work` runs with `deploy`, items carrying over from Phase 1 into Phase 2 (`waiting-for-deployment` or `approved-action-pending`) stay claimed across remaining Phase 1 batches and release when their Phase 2 batch completes (preserving [ADR 0252](../adr/0252-merge-complete-live-verification-into-complete-pending-work.md) reservation atomicity and no-second-`count`-slot accounting). A claim made only to relabel a directly unblocked item still releases after relabeling and before the next walk. If a per-batch `release-own` exits `1`, keep those failed IDs recorded as still held, report them, still exclude them from later batches in this run, and retry releasing them in the final safety-net `release-own`.
- **No waiting.** Never wait, sleep or poll for future work. A pass that makes no durable progress ends the run.
- **`complete-pending-work` Phase 1 (triage and delivery).** Bounded claim rounds use the all-state `--select open` queue with `--count <batch>` (`batch = min(4, remaining)`, or `4` when `count` is omitted; never omit `--count`) and `--exclude-ids <n,...>` when earlier completed batches released or parked IDs (omitting the flag when empty). With `count` omitted, another claim round runs in the same invocation before the final report, feedback and safety-net claim release only when the pass made durable progress — final work-item updates, label changes, closures or recorded requests directly unblocked, freed or created new ready work, a recorded answer or resolution changed an item's state, or a walk claimed at least one item — and free open work exists. A full pass that makes no durable progress stops even if a failed walk left a free open item; it never repeats merely because an unclaimable free open item remains, and reports failed and held items. An explicit `count` keeps its bounded claim rounds under the run-wide hard cap and starts no repeat pass beyond the cap or after a walk claims nothing. An unchanged pending operator request is not durable progress.
- **`complete-pending-work` Phase 2 (with `deploy`).** Runs once after Phase 1 completes, sharing the same run-wide `count` cap (carried-over Phase 1 items consume no second slot), claiming remaining free deploy-set items with `--count <batch>` (`batch = min(4, remaining)`, or `4` when `count` is omitted; never omit `--count`). With `count` omitted, it repeats its own procedure while another free item in its deploy claim sets can make progress now, within the invocation's one coordinated rollout and its declared deadline and attempt limit. Phase 2 repeats only Phase 2 and never loops back into Phase 1 for failed-check bug issues. A pass whose remaining items only wait on operator steps, open bug fixes, missing prerequisites or exhausted limits stops and reports them. Items whose required code failed to merge in Phase 1 also keep `waiting-for-deployment` with dependent checks `blocked` and trigger no useless rollout. It asks nothing, never performs an operator step, reconciles and verifies reported-done operator steps read-only via `reconcile-work-items`, fixes only deployment bugs, and clears operator labels only when their recorded gates are gone; its one coordinated rollout and declared deadline and attempt limit cover the whole invocation across repeat passes. A failed check's `ready-for-agent` bug issue waits for a later `complete-pending-work` run, not the same invocation. An explicit `count` stops at the shared cap or when a walk claims nothing and starts no repeat beyond the cap.
- **`list-operator-decisions`.** Claims batches of at most 4 grouped work items via `claim-ids --select open` (fail-all upfront for `#<id>`, processed in chunks of at most 4; queue scan skipping `claimed`, filter to pending operator requests oldest first, `batch = min(4, remaining)` or `4` when omitted). Runs `reconcile-work-items` before presenting each batch's Round N and immediately after saving each round's changes (resolving routine/obsolete requests, verifying reported-done steps read-only, closing/rewriting/ticking verified checklists, and recomputing state/cause labels). Asks remaining pending requests in multi-round `detailed-questions` chat (max 5 questions per round via `detailed-questions`, no upper cap on rounds, shared 5-prompt-per-round cap `Q` + `S` ≤ 5 across `detailed-questions` and `detailed-operator-steps`, follow-up `Q`s (including verification-contradiction follow-ups) → queued `Q`s oldest first → queued `S`s oldest first, unique `Q1`–`Qn` and `S1`–`Sn` numbering across rounds and batches), saving clear answers, reports, and newly raised follow-up `Status: pending` blocks in place immediately after each round before presenting Round N+1 (ambiguous, uncertain, or factual-premise replies trigger one in-session investigation and at most one clarifying follow-up `Q` at top priority within `Q` + `S` ≤ 5; direct write only for a confirmed unambiguous conditional reply with quote and verified evidence, never setting `Status: resolved-by-agent`, `Action state: done`/`obsolete` directly from a reply, or overriding an accepted ADR; unresolved clarifications write no new `Status: pending` block and report findings in Step 4 chat only). When post-save read-only verification positively contradicts a reported-done operator step (distinct from missing or inconclusive evidence), queues one verification-contradiction follow-up `Q` per contradicted step per run at top priority in Round N+1 within `Q` + `S` ≤ 5 (existing `detailed-questions` format; original action record stays the single record with `Action state: pending` and no new `Status: pending` block; clear reply saved as a decision/waiver note with date and exact quote for post-save `reconcile-work-items`; missing or inconclusive evidence keeps pending, recorded gap, and Round N+1 recap; unanswered or still-ambiguous after the single clarification bound stays pending for Step 4 chat only). Never re-asks skipped/unanswered items or clear declines in the same run, with the single narrow exception of that one verification-contradiction follow-up `Q` per contradicted step per run. When `count` is omitted (or `count > 4` and `total_claimed < count`), releases every item in the completed batch (including `linked_issues` and `linked_prs`) via `release-own` right after the processed gate finishes and before moving to the next batch (or next targeted chunk), tracks released IDs in memory to skip them on later queue scans in the same run (retrying any failed per-batch `release-own` in the final safety-net `release-own`), re-scans unclaimed open items (excluding the in-run released set) for the next batch of up to 4, and stops immediately on no reply, a clear user stop message, no free matching work, or no durable progress; never waits, sleeps, or polls.
- **Stop message and in-hand work (`complete-pending-work`).**
    - **Stop message:** a clear user chat message delivered during the active invocation — including a steered message (e.g., T3 Code's `thread.steerQueuedMessage` in `sandboxes/shared/t3-keybindings.json`) — asking the run to stop. It is distinct from T3 Code's hard stop button and from operator answers or step reports recorded in item bodies. Unrelated user messages do not trigger drain. React when the message reaches the run; never poll, wait, or sleep for messages.
    - **Reply once in chat:** immediately name the in-hand work items and say the run will stop after that work completes. If nothing is in hand, say so and proceed directly to finalization. This one-time reply is a statement, not a question, and does not change the never-ask rule.
    - **In-hand work:** distinct from selected or claimed work items. **In-hand work** is only work already started — implementation, repair, review, merge, post-merge check, or a Phase 2 action or check already under way. Classification alone does not start an item. In-hand work finishes under normal rules, including its delivery PRs, bug-filing gate, repair budget, labels, and item updates; those records are not new work started by the run.
    - **Claimed but unstarted items:** leave them untouched and release their claims in the final safety-net claim release for a later run (completed earlier batches were already released between batches).
    - **No new work:** after the stop message, start no claim round, backlog refill, repeat pass, selection, `walk` claim, delivery of a new work item, or work on any issue or PR not already in hand.
    - **Deploy and Phase 2:** start no deployment, approved action, or Phase 2 pass after the stop message. If a rollout or approved action is already under way, finish that operation and verify the in-hand checks it belongs to. Leave untouched Phase 2 items with `approved-action-pending` / `waiting-for-deployment` for a later run.
    - **Finalization:** still perform one final record/report, one Agent Feedback submission after the final merge, and one final safety-net claim release; the report states the stop, completed in-hand work, items left for later, claims released per batch, and any unstarted, carryover, or failed-release claims handled in that final release. No new invocation starts.

## Skill handoffs

Each procedure has one owner; callers supply scope and authority rather than copying its steps:

| Skill | Responsibility | Handoff |
| --- | --- | --- |
| [align-design](https://github.com/YoungMahesh/software-factory/blob/main/.agents/skills/align-design/SKILL.md) | Discuss and refine the design; once no unresolved decisions remain, present the recap (splitting a multi-item design into proposed issues) and directly offer the next-action choice | Pass the agreed design to `create-issue` (once per item in dependency order for a multi-item design) or `implement-work` |
| [complete-pending-work](https://github.com/YoungMahesh/software-factory/blob/main/.agents/skills/complete-pending-work/SKILL.md) | Single backlog delivery entry point: Phase 1 selects free open states oldest-first in batches of at most 4 grouped items (`--count <batch>`, never omitting `--count`), reconciles via `reconcile-work-items`, settles conflicts, implements and merges settled work, keeps post-merge checks on their origin issues and runs the checks it can; when `deploy` is passed, Phase 2 runs once after Phase 1 for carried-over items plus remaining free deploy-set items in batches of at most 4, runs approved actions, pins `main` once after Phase 1 merges, deploys once when needed, runs live checks and records results | Read and follow `reconcile-work-items` for reconciliation, read-only step verification, maintenance and labels; use `implement-work` for delivery, repairs and deployment bug fixes; use `create-issue` for accepted bugs and ordinary work records; follow `deploy-core-factory-stack` for the Phase 2 rollout |
| [list-operator-decisions](https://github.com/YoungMahesh/software-factory/blob/main/.agents/skills/list-operator-decisions/SKILL.md) | Claim open work items in batches of at most 4 grouped items (`claim-ids --select open`, requiring `T3CODE_THREAD_ID`, fail-all upfront for `#<id>`, oldest-first unclaimed scan for queue runs), reconcile via `reconcile-work-items` before presenting and after saving, present remaining pending operator questions, approvals and operator steps in multi-round `detailed-questions` chat and `detailed-operator-steps`, investigate ambiguous, uncertain, or factual-premise replies in session (at most one clarifying follow-up `Q`; confirmed conditional reply direct-write only), save clear answers, reports, and clear-answer follow-up `Status: pending` blocks in item bodies after each round, loop across batches on omitted `count` or `count > 4` until stopped/no work/no progress, release each completed batch's (and targeted chunk's) claims via `release-own` between batches while skipping released IDs in memory, and run a final safety-net `release-own` at the end | Read and follow `reconcile-work-items` for reconciliation, read-only step verification, maintenance and labels; `list-operator-decisions` coordinates a shared 5-prompt-per-round cap (`Q` + `S` ≤ 5, no upper cap on rounds; follow-up `Q`s → queued `Q`s oldest first → queued `S`s oldest first) across both helpers (`detailed-questions` and its sandbox mirror stay unchanged); `detailed-questions` owns unique `Q1`–`Qn` numbering, plain-chat rule, question format, and answer interpretation; `detailed-operator-steps` owns unique `S1`–`Sn` numbering across rounds, once-per-round disclaimer intro, `Origin`/`Why`/`If you reply yes` format (purpose-focused `Why:` and concrete verification next steps via `reconcile-work-items` in `If you reply yes:` and the Mermaid `yes` branch), and reply interpretation (keeping `Action state: pending` until read-only verification succeeds). Unresolved clarifications write no new `Status: pending` block and report verified findings in Step 4 chat only |
| [reconcile-work-items](https://github.com/YoungMahesh/software-factory/blob/main/.agents/skills/reconcile-work-items/SKILL.md) | Shared factory-repo-only, model-invocable owner of the ordered per-item reconciliation procedure on caller-claimed items and their linked pairs: reconcile all three request kinds (routine `Status: resolved-by-agent`, outdated/waived `Status: obsolete` or `Action state: obsolete`), verify reported-done operator steps read-only, classify against `main` via read-only subagents, record newly discovered operator requests in item bodies, maintain issues and verified ordinary checklists, and recompute state and cause labels with evidence comments | Called by `list-operator-decisions` and `complete-pending-work` via "read and follow"; never claims, edits code/branches, opens PRs, merges, deploys, files bugs, runs conflict checks, runs approved actions, performs operator steps, or asks the operator |
| [implement-work](https://github.com/YoungMahesh/software-factory/blob/main/.agents/skills/implement-work/SKILL.md) | Implement or repair, check, review, and merge assigned settled work | Use `pr` and follow `save-changes`; return evidence and remaining work to the caller |
| [create-issue](https://github.com/YoungMahesh/software-factory/blob/main/.agents/skills/create-issue/SKILL.md) | Deduplicate and publish ordinary work and bug issues with the appropriate schema and labels | Return the created or matching issue and its state; leave existing-record maintenance, including legacy decision issues, to the caller |

**Inputs.**

- A handoff carries the verified target repository, agreed scope, accepted decisions and their evidence, relevant code/ADRs, observable acceptance criteria, dependencies, and known live checks. Include an existing issue/PR and branch when present.
- Delivery also carries the caller/run identity, assigned change sets, writing-subagent versus coordinator role, repair and retry limits, and who owns final records and feedback.
- A confirmed design is a valid delivery input without first creating an issue.
- Missing discoverable facts are investigated; missing operator decisions are returned as such.

**Authorization.**

- Design confirmation establishes the requested behavior, not permission to publish or implement.
- Once no unresolved decisions remain, Align Design presents the recap and directly offers **Create GitHub issue** or **Implement now** for a single cohesive change, or lists the proposed issues and directly offers **Create `<N>` GitHub issues** or **Implement now** for a multi-item design, without a separate final yes-confirmation round, then waits for the choice; selecting `1` or `2` confirms the presented design for that action, while silence or bare agreement authorizes neither. A free-text request for one combined issue creates one issue, and an edited split is restated before publication. Honor an already explicit action request without asking again.
- Issue creation authorizes publication of the agreed work; it does not by itself authorize implementation. An item carrying `ready-for-agent` is the explicit implementation request: the label satisfies an "explicit implementation request" gate in the item's body, and an item without `ready-for-agent` does not.
- Implement now authorizes implementation through reviewed, gated merging, not deployment or unrelated issue publication.
- A shared-skill call inherits only the caller's authorized scope, access, roles and limits; it never starts a fresh backlog run or resets a repair, retry or deployment budget.

**Execution roles.**

- The coordinator owns delegation, ADR numbering, independent review, sequential merges and final records.
- Writing subagents receive only the preparation portion of `implement-work`: implement, check, commit, sync, push, and prepare/update the assigned PR. They never merge, edit issues, or submit feedback. Nested delegation is opt-in only when the brief explicitly authorizes it for a major task: max depth coordinator -> child -> grandchild; grandchildren never delegate, merge, edit issues, open PRs, or submit feedback, default to read-only research, review or tests, and write only in separate isolated worktrees that their first-level child integrates into their branch. Keep one PR owner per branch and at most 3 active grandchildren per parent; the parent verifies their results before using them.
- The coordinator completes the review/merge portion of the same procedure.
- `complete-pending-work` runs at most two active independent delivery lanes per invocation. Each lane owns one independent change set/PR through `implement-work` PREPARE, writer self-audit, review, repair and ready-to-merge; queued independent change sets start when a lane frees. Lanes must be independent under the [conflict check](#conflict-check), use isolated worktrees, and keep one PR owner per branch. Per-PR caps, claims, `count`, rollout budgets, nested delegation, final report, feedback and claim release are unchanged.
- Prepare independent changes in parallel; merge one PR at a time through the [merge gate](#merge-gate).
- Submit `save-changes` feedback once after the run's final merge, including bounded repairs, not once per subagent or PR.

**Outputs and failures.**

- Return branch, issue/PR URLs and head/merge commits, check verdicts and on-demand timing, review findings, routine choices with rationale, classified defect findings, operator decisions, external blockers, and remaining acceptance work. Complete Pending Work also returns its [progress report](#progress-report).
- Distinguish merged implementation from satisfied live checks.
- Stop dependent work on a failed gate or missing decision/prerequisite, and continue independently safe settled work within the original limits.
- Helpers return decisions to the caller: Align Design resumes discussion for a design decision; `complete-pending-work` in either phase records pending operator requests in item bodies without asking in chat. Only `list-operator-decisions` asks the operator, in a separate invocation; `complete-pending-work` asks nothing in either phase and never performs operator steps ([operator actions](#operator-actions)).
- A `complete-pending-work` run records a request on the item it gates and continues with every independently safe part; the next `list-operator-decisions` invocation presents it, and a later `complete-pending-work` run consumes the answer.
- Report missing prerequisites as blockers, not design questions.
- Issue publication still needs the caller's authority.

**Repeatability.**

- Reuse a matching issue or canonical decision block, preserve actual answers and evidence, and repair an existing PR on its own branch; never open a replacement PR.
- If a request may already have published an artifact, reconcile it before retrying.
- Deduplication is a targeted lookup of the same finding or work, not permission to classify or relabel unrelated backlog items.
- A repeat pass belongs to the same invocation under [repeat rules](#repeat-rules); a rerun is a separate invocation and never implies another rollout or clears a required live check from merge evidence.

**Supporting skills.**

- [detailed-questions](https://github.com/YoungMahesh/software-factory/blob/main/.agents/skills/detailed-questions/SKILL.md) owns decision-question formatting and answer interpretation; callers own which decisions may be asked, design agreement, and action authorization.
- [detailed-operator-steps](https://github.com/YoungMahesh/software-factory/blob/main/.agents/skills/detailed-operator-steps/SKILL.md) owns manual operator-step confirmation formatting (`Origin`, purpose-focused `Why`, Mermaid diagram with concrete `reconcile-work-items` verification `yes` branch, `S1`–`Sn`, concrete `If you reply yes`, `If not done yet / skipped`), the once-per-round disclaimer intro, unique `S1`–`Sn` numbering across rounds, and reply interpretation (referencing `detailed-questions` for the plain-chat channel rule); callers (`list-operator-decisions` and `complete-pending-work`) own persistence and invoke `reconcile-work-items` for read-only verification and label changes.
- [pr](https://github.com/YoungMahesh/software-factory/blob/main/.agents/skills/pr/SKILL.md) owns PR descriptions/evidence.
- [save-changes](https://github.com/YoungMahesh/software-factory/blob/main/.agents/skills/save-changes/SKILL.md) owns commit/sync/check/PR/merge mechanics.
- [deploy-core-factory-stack](https://github.com/YoungMahesh/software-factory/blob/main/.agents/skills/deploy-core-factory-stack/SKILL.md) retains deployment authority, budgets and acceptance.
- Consult `codebase-design` or `domain-modeling` for module design or terminology/ADR work when needed.

### Issue handoff content

- **Ordinary design issue:** the problem and desired behavior, scope and exclusions, agreed decisions with truthful confirmation evidence, final Mermaid diagram, relevant code/ADR links, unchecked observable acceptance criteria, and deferred details/dependencies/live checks. A design agreement is settled scope; do not invent an operator quotation or add the decision-issue follow-up marker to an ordinary issue.
- **Multi-item design:** `align-design` splits when items are independently implementable, reviewable, or mergeable, or have different readiness states or blockers; a single cohesive change keeps one issue. Before the numbered menu, list each proposed issue with its title, concise scope, expected labels (`ready-for-agent`, or applicable cause label(s) when nothing can start), and dependencies. Choosing publication passes each item to `create-issue` once in dependency order. A free-text request for one combined issue becomes one ordinary design issue; an edited split is restated before publication.
- **New bug issue:** carries the [bug evidence](#bugs-found-during-the-run).
- **Decision issue:** new operator questions live in item bodies under [Operator requests and list-operator-decisions](#operator-requests-and-list-operator-decisions); existing decision issues keep their hidden marker, status, and explicit origins and remain valid until their outcomes close.

Publication by `create-issue`:

- It applies [labels and live checks](#labels-and-live-gates) at publication, using the label mapping in `triage-labels.md`: ordinary unblocked agreed work is `ready-for-agent`; an unresolved operator decision, operator step, or external prerequisite omits `ready-for-agent` and carries its applicable cause label(s).
- For a multi-item design, call `create-issue` once per proposed item in dependency order. Add native `blocked-by` edges and `waiting-on-issue` only where an item depends on another, and create no parent tracking issue unless the operator explicitly requests one. No separate Live Verification Issue is auto-created; post-merge checks stay on their origin issue ([ADR 0249](../adr/0249-post-merge-checks-stay-on-their-issues-and-labels-have-categories.md)).
- Return one summary with every item's URL, GitHub Issue type, labels, dependencies and `created`/`reused`/`blocked` outcome. GitHub issue creation is not atomic ([ADR 0222](../adr/0222-agent-feedback-api-files-github-issues.md)): on partial failure report every item, add no dependency edge targeting a failed issue, and never blindly retry an uncertain creation.
- `align-design` hands publication to `create-issue` rather than duplicating its publication and deduplication rules ([ADR 0243](../adr/0243-one-owner-per-agent-skill-rule-and-mechanical-skill-checks.md)).
- Required live checks are recorded in the body with their evidence.
- It publishes only to the verified target repository with the authorized caller's content.
- The publisher never invents answers, ticks acceptance, closes work, or changes unrelated records.
- Existing issue-body, checklist and label maintenance stays with the authorized caller under the sections below.

### Progress report

`complete-pending-work`'s final report covers both phases (when `deploy` is passed), all claimed items, claim rounds and repeat passes and also states:

- pre-existing work items closed by the run;
- follow-up bug issues filed by the run;
- net issue change attributable to the run: issues closed minus issues opened by the run, including follow-ups;
- current open counts by workflow label: ready (`ready-for-agent`), needs operator (`needs-operator`), approved action (`approved-action-pending`), waiting on issue (`waiting-on-issue`), waiting for deployment (`waiting-for-deployment`), and claimed (`claimed`), across open PRs and issues.

When invoked with `deploy`, Phase 2 also reports its actions, checks, pinned commit, deployments, budgets and actual component commits. When a stop message ended the run early, the report also states the stop, completed in-hand work, and items left for later (including claimed-but-unstarted items whose claims were released in the final safety-net `release-own` and untouched Phase 2 items keeping their cause labels). The report also lists claims released per batch and any kept or failed releases. Obtain the current open counts with read-only label counts only; never inspect or update work items outside the scope the run handles to produce them.

## Decision authority

[ADR 0236](../adr/0236-routine-engineering-decisions-belong-to-agents.md) assigns routine engineering decisions to agents within authorized work.

**Routine choices (agents decide):**

- Investigate the code, evidence, repository conventions, accepted ADRs, and recorded operator decisions first; choose a compatible default, using sound engineering practice where these leave details open.
- Missing documentation, uncertainty, or several reasonable implementations require investigation, not automatic escalation.
- Coordinators and subagents may settle behavior-preserving cleanup or refactoring, validation and error details, tests, and established safeguards when those choices stay within this boundary.
- Record the chosen outcome with a compact rationale and evidence in the work record; do not request approval merely to document an already approved decision or ADR.

**Operator decisions (reserved for the operator):**

- Consequential product, public-contract, or architecture choices.
- Substantive amendment or reversal of accepted ADRs.
- Overriding a recorded operator choice.
- Significant new cost, data, security, or recovery risk.
- Irreversible actions beyond existing authorization.
- Expressly reserved approvals.

Approving a step whose outcome is already settled, such as an authorized irreversible operation, is an approval of an [operator action](#operator-actions), recorded as an operator decision until answered ([ADR 0250](../adr/0250-approvals-are-decisions-and-operator-steps-are-the-only-operator-actions.md)).

**Limits:**

- Every operator question must identify the concrete consequence or cited rule requiring operator judgment.
- A routine implementation detail does not become an operator decision merely because it was previously phrased as a question.
- Preserve real operator answers and rejections; never relabel them as agent choices or silently override them.
- Missing credentials, authorization, infrastructure, or required live evidence remain non-decision blockers.
- This authority changes neither task scope nor operational safety, checks, review and merge gates, attempt limits, budgets, or role permissions.
- `complete-pending-work` triages and implements agent-settled work, including reasonable discoveries during writing or repair, in the same invocation under its existing limits. `list-operator-decisions` reads and follows `reconcile-work-items` to resolve routine questions (`Status: resolved-by-agent`) and retire outdated/waived requests (`Status: obsolete` / `Action state: obsolete`) against verified evidence; in chat reply handling itself it records only clear operator answers and reports without settling routine questions or overriding an accepted ADR.
- When a run discovers an operator decision or external prerequisite in a selected work item, independently safe settled slices still proceed and dependent work waits; no implementation or merge may assume missing approval.
- A work item already known to need one is still `ready-for-agent` while an agent can start another part of it ([Labels](#labels-and-live-gates)); only that part is delivered.

**Sandboxes:**

- Terminating a sandbox the run did not launch is an irreversible action beyond existing authorization, so it is reserved to the operator.
- An agent terminates only the sandboxes its own run launched, or a sandbox an approval names ([ADR 0250](../adr/0250-approvals-are-decisions-and-operator-steps-are-the-only-operator-actions.md), amending [ADR 0238](../adr/0238-agents-never-terminate-sandboxes-they-did-not-create.md)). It reports any other sandbox instead of closing it.

## Operator actions

An **operator action** is a step that needs the operator's approval or the operator's own hands before agent work or acceptance can proceed. It differs from an operator decision, which chooses between outcomes: an action carries out a settled outcome, and the operator's approval of it is an operator decision until answered ([ADR 0250](../adr/0250-approvals-are-decisions-and-operator-steps-are-the-only-operator-actions.md)). While a choice is open, record the [decision](#operator-requests-and-list-operator-decisions); record the action once it is answered.

- **Approval:** an agent runs the commands after the operator approves them, such as a purge or a secret cutover. The approval is an operator decision (`needs-operator`) that `list-operator-decisions` asks and records in the item body; either `list-operator-decisions` or `complete-pending-work` applies `approved-action-pending` via `reconcile-work-items` when `Result: approved` is recorded with no open follow-up gating its scope ([ADR 0250](../adr/0250-approvals-are-decisions-and-operator-steps-are-the-only-operator-actions.md)).
- **Operator steps:** only the operator can perform them, such as an OAuth sign-in or saving a credential. They carry `needs-operator`. Either caller records newly discovered steps via `reconcile-work-items`; `list-operator-decisions` presents them via `detailed-operator-steps` and records the operator's completion report (keeping `Action state: pending`); either `list-operator-decisions` or `complete-pending-work` verifies that report read-only via `reconcile-work-items` and clears `needs-operator` when no operator decision, unanswered/declined approval, or pending operator step remains. Neither ever performs the step. When read-only verification positively contradicts a completion report (distinct from missing or inconclusive evidence), `list-operator-decisions` queues one verification-contradiction follow-up `Q` for that contradicted step per run within the shared `Q` + `S` ≤ 5 cap using the existing `detailed-questions` format; the original action record stays the single record with `Action state: pending` and no new `Status: pending` block, and missing or inconclusive evidence keeps `Action state: pending` with the recorded gap and next-round recap instead. A step an agent could perform is an approval, not an operator step: terminating a sandbox the run did not launch needs an approval that names that sandbox ([ADR 0250](../adr/0250-approvals-are-decisions-and-operator-steps-are-the-only-operator-actions.md), amending [ADR 0238](../adr/0238-agents-never-terminate-sandboxes-they-did-not-create.md)).
- **Not an action:** work an agent is already authorized to do. The only deployment in it is `complete-pending-work`'s Phase 2 [rollout](#running-live-verification) when invoked with `deploy`, which the operator's `deploy` invocation authorizes.
- **Other deployments and production records:** any deployment outside that rollout, such as of a recorded commit, and any production record edit, is an action that needs approval. Such a deployment is not operator-only: after approval an agent runs it through the Factory Host ([ADR 0220](../adr/0220-live-verification-runs-from-factory-repository-sandboxes-through-the-factory-host.md)). Reclassify an issue body that says it is.

Record each action in the body of the item it gates. Label the item `needs-operator` while an approval or operator step is open, and `approved-action-pending` once `reconcile-work-items` applies a recorded yes (with no open follow-up gating its scope):

```markdown
### Action <k>: <action name>

- Target: <exact resource and environment>
- Commands: <exact commands an agent runs once approved, or none>
- Operator steps: <instructions for what only the operator can do, or none>
- Preconditions: <read-only checks that must hold just before it runs>
- Effect: <what changes>
- Undo: <how to undo it, or "Irreversible: cannot be undone">
- Unblocks: <items, parts or checks that wait on it>
- Action state: pending
```

- `Action state` is `pending`, `done` or `obsolete`. Action numbers never change.
- `list-operator-decisions` adds `Result: approved` or `Result: declined` with the date and operator scope; `complete-pending-work` records execution `Result:` values and evidence (`done`, `failed`, `skipped`), and either caller via `reconcile-work-items` marks outdated/waived actions or steps `Action state: obsolete` (with date, attribution, and verified evidence or recorded operator waiver) and verifies reported-done operator steps read-only (`Action state: done` only on verified evidence). A declined, unanswered, skipped or failed action stays `pending`; a reported-done operator step stays `pending` until read-only verification succeeds.
- **Verification-contradiction follow-up questions:** when post-save read-only verification positively contradicts a reported-done operator step in `list-operator-decisions` (distinct from missing or inconclusive evidence), queue one verification-contradiction follow-up `Q` for that contradicted step per run at top priority in Round N+1 within `Q` + `S` ≤ 5 (follow-up-`Q` ordering first, then remaining queued `Q`s oldest first, then queued `S`s oldest first). Use the existing `detailed-questions` format with origin and item link, the operator's exact report, verified contradiction evidence, a compact Mermaid diagram, recommended answer, and consequences (no new question template in `detailed-questions`). It offers the operator: keep the step pending until actually completed (recommended), correct facts or supply evidence for re-verification, or record an explicit waiver so post-save `reconcile-work-items` can mark it `Action state: obsolete`. Keep the original action record as the single record: `Action state` stays `pending`, no new `Status: pending` block is written, and no new decision issue is created; never mark `Action state: done` or `obsolete` directly from chat, and post-save `reconcile-work-items` remains the owner of verification and obsolescence. A clear reply is saved as a decision/waiver note with the date and exact quote in the action record while `Action state` stays `pending`, and post-save `reconcile-work-items` evaluates it against verified evidence/waiver rules: corrected facts or evidence can let it mark `Action state: done`, a clear waiver can mark it `Action state: obsolete`, and otherwise it stays `pending`. An ambiguous, uncertain, or factual-premise reply applies the existing in-session investigation and single-clarification bound; if unanswered or still ambiguous after that bound, do not loop: leave `Action state: pending` and report in Step 4 chat only. Missing or inconclusive evidence does not trigger this `Q`; it keeps the present behavior (`Action state: pending`, recorded gap, shown in Round N+1 recap).
- Find exact targets and commands from the code and environment before recording them; say what is still unknown, never guess. A record lives in an issue or PR body, so it holds no secret value and no private project or operator detail ([VISION](https://github.com/YoungMahesh/software-factory/blob/main/VISION.md) principle 1); use a placeholder or configuration name instead.
- Label lifecycle and verification ownership follow [Labels and live gates](#labels-and-live-gates): both `complete-pending-work` and `list-operator-decisions` update labels and verify reported-done operator steps read-only through `reconcile-work-items`.

## Selection

When given, `count` is a hard limit on the selected work items (PRs and issues), never a count of qualifying work. When `count` is omitted, repeated batches select free eligible work items up to **4 grouped work items per batch** until no eligible progress remains. With an explicit `count` no repeat pass runs beyond the cap; omitted-count repeats and the processed gate follow [repeat rules](#repeat-rules).

**Targeted `#<id>` selection:** `complete-pending-work` accepts one or more explicit `#<positive-integer>` GitHub IDs instead of `count` (`count` and `#<id>` are mutually exclusive), with at most 4 IDs per run: more than 4 is refused before claiming with zero writes (exit `2`). A targeted run claims through `pending_work_claims claim-ids --select open --ids <n,...> --max-ids 4` with a fail-all pre-claim check across every requested ID before any write: missing, closed, draft PR, non-`main` PR, already-claimed, or claimed-linked-partner items refuse the whole request with zero writes. Any open label set (`ready-for-agent`, cause-labeled only, or unlabeled) is eligible, with or without `deploy`. Eligible targeted runs execute **one bounded round** on only those named items and their open linked groups, with no backlog refill and no repeat pass. Every claimed item goes through Phase 1 classification, request reconciliation, labelling, and any startable implementation; an item whose only remaining work is deployment or an approved action carries into Phase 2 when `deploy` is passed.

**Claimed `list-operator-decisions` selection:** `$list-operator-decisions [count | #<id> ...]` is **no longer claim-free** (`T3CODE_THREAD_ID` required; exits `2` refused, zero writes when missing/malformed, `#1085`): targeted `#<id>` runs accept more than 4 IDs (unlike `complete-pending-work`), claim all named IDs fail-all upfront via `claim-ids --select open --ids <n,...>` without `--max-ids`, and process them in chunks of at most 4 grouped work items (releasing each completed chunk's claims via `release-own` before moving to the next chunk while remaining chunks stay held until finished); queue runs scan open items, skip items already carrying `claimed` (reporting held items without inspecting bodies) and any ID released earlier in this run (tracked in memory), filter to pending operator requests oldest first, take `batch = min(4, remaining)` (or `4` when `count` is omitted), and claim atomically via `claim-ids --select open --ids <n,...>`, releasing each completed batch's claims via `release-own` before the next scan. See [Operator requests and list-operator-decisions](#operator-requests-and-list-operator-decisions).

1. Build one list of open non-draft PRs targeting `main` and open issues.
2. Order it per phase:
    - `complete-pending-work` Phase 1 orders oldest `createdAt` first (FIFO, `walk --order oldest`), so newly filed items cannot preempt older backlog.
    - `complete-pending-work` Phase 2 queue refill orders remaining free deploy-set items newest `createdAt` first (`walk --select deploy`, `--order newest` default), with PRs before issues so a labeled linked issue joins its PR's group.
3. Apply each phase's label filter:
    - `complete-pending-work` Phase 1 keeps every open work item regardless of label: `ready-for-agent`, cause-labeled only, or unlabeled.
    - `complete-pending-work` Phase 2 queue refill (`walk --select deploy`) stays deploy-set-only: open issues labeled `waiting-for-deployment` and open PRs and issues labeled `approved-action-pending`, ready or blocked, so Phase 2 never grabs an undelivered ready item.
4. `complete-pending-work` uses one shared run-wide `count` cap across both phases and caps every `walk` call at **4 grouped work items per batch**: in Phase 1, each round calls `walk --select open --order oldest --count <batch>` (plus `--exclude-ids <n,...>` when earlier batches released or parked IDs, omitting the flag when empty) where `batch = min(4, remaining)` (`remaining = count - total_claimed`) when `count` is given, or `batch = 4` when `count` is omitted (never omit `--count`). When `deploy` is passed, only Phase 1 items carrying over into Phase 2 (`waiting-for-deployment` or `approved-action-pending`) stay claimed across remaining Phase 1 batches without taking a second slot and release when their Phase 2 batch completes; non-carryover Phase 1 items release when their batch completes and pass via `walk --exclude-ids <n,...>`. Phase 2 claims only remaining free deploy-set items with `walk --select deploy --count <batch>` (`batch = min(4, remaining)` when `count` is given, or `batch = 4` when `count` is omitted; never omit `--count`, plus `--exclude-ids <n,...>` when non-empty). Claimed items are removed from the candidate list before the count is taken, so they take no slot ([work claims](#work-claims)). A linked group claimed together counts as one selected work item for `count`, and every member travels with it.

The selection is fixed per claim round:

- Each round's selection is fixed once claimed, before any inspection; all rounds' selected items are the run's selection.
- With an explicit `count`, every selected work item counts toward `count`, including one that turns out to be fixed, outdated, duplicate, already settled, or blocked by something found later, and no other item replaces it. A later round claims only remaining capacity; it never replaces an item selected in an earlier round. When `count` is omitted, each round selects at most **4** currently free eligible grouped work items instead.
- Never search, reconcile labels for, classify, or update work items outside the selection, apart from the exceptions below.
- **Processed gate:** finish all agent-doable work on the current batch of up to 4 grouped work items (parking items that cannot finish with updated labels and recorded gates), then release every non-carryover item (and conflict-check claim) via `release-own` before claiming the next batch. After a round's merges, closures, updates, unblocked-item relabeling, and per-batch `release-own`, Phase 1 starts another claim round with `--count <batch>` (and `--exclude-ids <n,...>` when non-empty, omitting any directly unblocked ID) while a free open item exists and either `count` is omitted or total claimed is below `count`; once Phase 1 finishes and `deploy` was passed, Phase 2 claims only remaining free deploy-set items in batches of at most 4 under the same shared cap. Continuation, no-durable-progress stopping, explicit-`count` caps, and Phase 2 budget limits follow [repeat rules](#repeat-rules). A walk claiming nothing ends the claim rounds for the pass and is not durable progress, even if it lists free items in `failed`. It never waits, sleeps or polls for future items. Each claiming round adds at least one claimed item, so rounds are finite. Held or failed items take no count slot and are never inspected; report them. A clear user stop message ends further claim rounds and starts no new selection; completed earlier batches were already released, and claimed-but-unstarted items stay untouched until the final safety-net claim release ([repeat rules](#repeat-rules)).

Exceptions:

- **Conflict check.** [The conflict check](#conflict-check) lets `complete-pending-work` Phase 1 read every open work item and maintain the ones that conflict with a claimed item.
- **Linked context.** Read a work item directly linked from a selected one (a decision issue, origin, or blocker) only as needed for context. Do not search from it, classify it, or update it.
- **Answered origins.** `complete-pending-work` may change only the labels, with an evidence comment, of the direct origin of a block it answers or resolves, even outside the selection ([Labels](#labels-and-live-gates)).
- **Unblocked items.** After a round's merges and closures, `complete-pending-work` Phase 1 may relabel (with an evidence comment) open items whose recorded blocker (native `blocked_by`, `Blocked by: #<n>`, or a body gate) names a PR it merged or an item it closed in that round. It claims each first (leaving another run's held item unchanged), clears `waiting-on-issue` when no dependency or routed-scope gate remains, applies `ready-for-agent` only when an agent can start a part (else omits it and keeps remaining causes), removes that ID from this run's `--exclude-ids` when `waiting-on-issue` is cleared and `ready-for-agent` applied so the same run can claim it in a subsequent batch, and releases a claim made only to relabel the item after relabeling and before the next walk. Non-carryover selected-item claims release when their batch finishes (excluded via `--exclude-ids` unless directly unblocked), while Phase 2 carryovers under `deploy` stay held until their Phase 2 batch completes; the final safety-net `release-own` covers anything still held.

What counts as one work item:

- **One work item.** A legacy decision issue and its open origin PR or issue are one work item, ordered by the newer of the two.
    - An issue referenced by a selected PR's title or body as the whole reference `#<n>` is still its own work item; handle it together with that PR, which carries the implementation.
    - Legacy follow-up decision issues carry the hidden body marker `<!-- complete-pending-work:follow-up -->`.
- **Closed origin.** A decision issue whose origin is closed or absent is a work item of its own.

Reconcile existing pending blocks first, per [recorded answers, operator requests, and routing](#recorded-answers-operator-requests-and-routing), for the selected records and their linked origins only. A stale label outside the selection stays until a later run's walk selects it.

## Recorded answers, operator requests, and routing

Read and reconcile operator state before backlog exclusions, routing, selection, labels, or asking. Decision state is:

- Operator request blocks in an issue or PR body: decision blocks that state `Status: pending`, `Status: answered`, `Status: resolved-by-agent`, or `Status: obsolete`, and action records that state `Action state` (`pending`, `done`, or `obsolete`) and `Result`. These are the canonical records for new requests and their answers; the body of the item they gate holds them under [Operator requests and list-operator-decisions](#operator-requests-and-list-operator-decisions).
- The legacy `Recorded operator decisions` section marked by `<!-- complete-pending-work:recorded-answer -->` in an issue body; those answers apply to that issue.
- Compact agent-choice records in the originating or normal work issue body; those choices are settled work, with their recorded rationale/evidence and remaining outcomes.
- Existing open decision issues, whose blocks each state `Status: pending`, `Status: answered`, `Status: resolved-by-agent`, or `Status: obsolete`. A legacy block without a status is treated as answered; preserve its actual answer. Existing decision issues remain valid until their outcomes close.

**Reconciling pending blocks** (both `complete-pending-work` and `list-operator-decisions`, via [`reconcile-work-items`](https://github.com/YoungMahesh/software-factory/blob/main/.agents/skills/reconcile-work-items/SKILL.md)):

- Investigate all three pending request kinds (questions, approvals, and operator steps) under [decision authority](#decision-authority) against current code, docs, accepted ADRs, git history, and linked records — including linked open PRs and issues even when normal backlog exclusions or prior routing would skip them.
- Resolve genuinely routine questions in place before routing:
    - Preserve the original question, origin fields, history, and every real operator answer or rejection.
    - Set `Status: resolved-by-agent` and add the chosen outcome, resolving agent/run attribution and date, brief rationale/evidence, and required remaining outcomes.
    - Do not use `Status: answered`, invent an operator answer, or infer that implementation or acceptance is complete.
- Retire outdated, no-longer-relevant, or waived requests in place with date, attribution, and verified evidence (or a recorded operator waiver quoting the answer): `Status: obsolete` for questions and `Action state: obsolete` for approvals and operator steps.
- Questions that are still operator decisions stay `pending` and retain their canonical question record.
- If evidence cannot establish a compatible choice or verify obsolescence, keep the request `pending` and investigate further or record the actual gap; uncertainty alone does not establish operator ownership or obsolescence, and an accepted ADR is never overridden.

**New routine choices:**

- Persist only the compact outcome, agent attribution, rationale/evidence, and remaining work in the originating or normal work issue body.
- For backlog PR-origin work, reuse a linked normal issue, or create an ordinary work issue through `create-issue` if none exists.
- Direct design delivery without an issue records these choices in the PR and returns them to Align Design; it does not require publishing a new issue.
- Never create an extra decision issue for a new routine choice.
- Existing pending blocks keep their original location when resolved in place.
- Decision reconciliation adds only the decision records and linked origins it touches to the run's updates, never other work items.

**Block contents:**

- Each decision block has an explicit `Originating PR: #<n>` or `Originating issue: #<n>` field with links; a conflict block names every affected item.
- An answered block contains the complete numbered question (with recommended answer, consequences, and Mermaid diagram), origin, unambiguous operator answer, and required outcomes: ADR change, implementation change, both, revert/cleanup, or rejection.
- A resolved-by-agent block retains that question material and origin, plus the agent-resolution fields above.
- A pending block contains the same question material and origin without an answer; either caller via `reconcile-work-items` records it and `list-operator-decisions` asks it. `complete-pending-work` never asks in chat or creates a duplicate.

**Settled records:**

- A recorded operator answer or agent resolution is settled and is never asked again. Convert it to its required outcomes.
- Leave decision records intact when rewriting an issue body; removing a decision gate never satisfies remaining implementation, checks, or live checks.
- Keep the issue open until those outcomes are verified, including on `main` for implementation and against the live environment for a live check.
- For a recorded rejection, `complete-pending-work` opens no PR, and closes with a comment a PR that implements only rejected work.

**Routing:**

- A block whose `Originating PR` or `Originating issue` names an open work item belongs to that item.
    - Pass `answered` and `resolved-by-agent` blocks into its classification as settled; a `pending` block gates the work that depends on it, and the item's state follows [Labels](#labels-and-live-gates).
    - A legacy decision issue and its open origin are one work item under [Selection](#selection), so neither is asked or implemented twice.
- New requests live in the body of the item they gate, so no routing is needed; the canonical block is updated in place in that item's body.
- A legacy decision issue whose origin is closed or absent is its own work item, and `complete-pending-work` applies its settled blocks. In Phase 2 (with `deploy`) it also reads the settled blocks of the items it carries over or claims.
- Existing open follow-up decision issues created under earlier routing remain valid and follow these rules.

`complete-pending-work` consumes recorded operator answers and agent-resolved outcomes in the same invocation when the originating work item is selected, within its normal selection (the count cap when given, capped at 4 grouped work items per batch via `--count <batch>` — never omitting `--count`) and scope. It never asks settled blocks again. `list-operator-decisions` reads pending blocks from item bodies and existing open decision issues, saves answers in place, and runs `reconcile-work-items` post-save to verify reported-done steps, maintain issues, and update labels. Post-save verification distinguishes evidence that positively contradicts a completion report from missing or inconclusive evidence; only a positive contradiction queues the one verification-contradiction follow-up `Q` per contradicted step per run, while missing or inconclusive evidence keeps `Action state: pending` and the recorded gap.

## Conflict check

Work items **conflict** when their requested outcomes cannot both hold, one duplicates or replaces another, or one must land before another. Touching the same file is not a conflict.

**When and how:**

- `complete-pending-work` Phase 1 checks after selection and before recording answers or implementing. It checks each claim round's newly claimed items after selection and before recording answers or implementing that round. Phase 2 (with `deploy`) does not run the conflict check: it handles deferred actions and checks, not new implementation work.
- One read-only subagent compares titles and bodies, reading linked records and code only to confirm a suspected conflict.
- Every run, every repeat pass and every Phase 1 claim round checks again; no "already checked" marker is kept.

**Scope:**

- `complete-pending-work` Phase 1 compares each round's newly claimed items (including targeted `#<id>` items) with each other and with every other open work item in any state, including items claimed in earlier rounds.

**Routine conflicts** are settled by the agent under [decision authority](#decision-authority):

- Close a duplicate or replaced item, narrow its scope per [issue maintenance](#issue-maintenance), or set an order.
- Record the outcome, rationale and evidence in each affected item.
- When an item must wait for one this run does not deliver, add the native blocker or `Blocked by:` line and apply the [state label](#labels-and-live-gates) and the `waiting-on-issue` cause label, naming the blocking issue(s) in the body.

**Conflicts that need the operator** are never guessed:

- Each affected item gets `needs-operator` and links to the question, and the conflicting work is neither implemented nor merged. Remove `ready-for-agent` unless an agent can start a part the conflict does not touch.
- Each conflict gets one canonical question block recorded in one affected item body, with one `Originating PR:` or `Originating issue:` line per affected item, and the other affected items link to it. One conflict gets its own block, separate from unrelated questions.
- Reuse an existing block for the same conflict.
- `complete-pending-work` records the block, labels the affected items, and continues with every unaffected item; `list-operator-decisions` presents it to the operator and saves a clear answer in place.

**Items outside the selection:**

- They are claimed with `pending_work_claims claim` before any write and released when that batch finishes updating them (adding parked conflict items to `--exclude-ids`); any failed release is retried in the final safety-net `release-own`.
- They are maintained only for the conflict, never implemented, and take no `count` slot when a `count` is given.
- An item held by another run is read and reported, never edited.

## Classification brief

Dispatch one read-only subagent per item, splitting a large item across read-only subagents when useful. Each returns a compact triage report and changes no files.

**The report:**

- **State:** whether an agent can start any part of the item now, and which part ([Labels](#labels-and-live-gates)).
- **Operator actions:** each [operator action](#operator-actions) the item or a check on it waits for, with the fields of its record.
- **Settled items:** work fixed by accepted ADRs, [`domain.md`](domain.md), [`GLOSSARY.md`](../reference/glossary.md), docs, current code, a recorded operator answer, or a compatible agent choice under [decision authority](#decision-authority). Cite supporting files and affected paths, and give a compact rationale/evidence for new agent choices. Convert each settled decision to its required outcomes; distinguish independent slices from dependent work.
- **Operator decisions:** only choices reserved by [decision authority](#decision-authority). For each, return the origin facts: what the agent wants to do, the steps or actions and results that led there with links to the item or PR, the concrete consequence or cited rule requiring operator judgment, and a recommended answer.
- **Blockers:** non-decision blockers such as open native blockers (per [`issue-tracker.md`](issue-tracker.md)), dependency issues, unavailable infrastructure, credentials that cannot be supplied in chat, or an externally required check. Report every live check (see [Labels and live gates](#labels-and-live-gates)) with its live check record; a pending post-merge live check does not block a merge; it stays on its issue with the cause that gates it. Report blockers; never turn them into questions.
- **Defects:** classify each defect found under [Bugs found during the run](#bugs-found-during-the-run), with expected and observed behavior, reproduction or evidence, origin, and whether the fix is settled and within the item's scope.

**By record type:**

- **PR:** classify failing required checks, mergeability and conflicts, unresolved review comments, PR body evidence, and settled decisions routed to it, and judge whether repair stays within the PR's settled scope.
- **Ordinary issue:** classify each requested behavior against current `main` and accepted ADR amendments as already fixed, outdated, remaining and needing implementation, remaining and needing an operator decision, or blocked by a non-decision blocker. Cite evidence for completed and outdated parts and state the remaining scope for a partial body rewrite.
- **Decision issue:** reassess pending blocks first; route settled blocks to open origins, and classify their remaining outcomes separately only when the origin is closed or absent.

**Sandbox existence:** `Sandbox.from_id` does no existence check: it returns a handle with no server-side validation or status inspection ([Modal SDK reference](https://github.com/YoungMahesh/software-factory/blob/main/.agents/skills/modal/references/api/Sandbox.md)). Existence needs `poll()`, which asks Modal. Only `modal.exception.NotFoundError` from `poll()` means the sandbox is absent; any other error is inconclusive. `_probe_profile` in `sandboxes/sandbox/_sandbox_lookup.py` implements this rule. Live confirmation that Modal raises `NotFoundError` for a missing ID is pending on the live check in #810.

Subagents investigate and choose within decision authority; only genuine operator decisions or actual non-decision blockers return as such.

A triage report with settled work, recorded answers, agent resolutions, or non-decision blockers yields no question: persist routine choices, leave implementation or merge to `complete-pending-work`, and report blockers. The work item still counts toward `count` when one is given.

## Issue maintenance

**Evidence:**

- Apply these rules in both `complete-pending-work` and `list-operator-decisions` through [`reconcile-work-items`](https://github.com/YoungMahesh/software-factory/blob/main/.agents/skills/reconcile-work-items/SKILL.md), using current `main`, accepted ADR amendments, and settled decision records as evidence.
- A decision record establishes the chosen outcome, not its delivery.
- Ordinary code classification verifies against `main` only: never scan merged PRs.
- Accepting a live check separately requires the evidence described under [Running live verification](#running-live-verification).
- Never close or rewrite from an uncertain verdict.

**Outcomes:**

- **Fully fixed or outdated:** post one comment citing the evidence (merged PR, current code or docs, or accepted ADR amendment), then close the issue per [`issue-tracker.md`](issue-tracker.md). Do not rewrite the body first. An issue with an open live check is not fully fixed: leave it open with the check recorded, even when the merged code is complete, until its checks pass or are obsolete ([post-merge checks](#post-merge-checks)).
- **Partly fixed or outdated:** rewrite the active body to the remaining requested behavior, with a short `Completed / outdated` section listing each finished or obsolete part and its evidence or link. Preserve still-relevant rationale and every recorded-decision block. Leave the issue open for the remainder.
- **Closing handled items:** both `complete-pending-work` and `list-operator-decisions` (via `reconcile-work-items`) close a work item only when all its requirements, decisions, required live checks and blockers are satisfied, or its remaining checks are passed or obsolete ([post-merge checks](#post-merge-checks)); otherwise keep it open with its remaining scope.

**Checklist reconciliation:**

- Both `complete-pending-work` and `list-operator-decisions` (through `reconcile-work-items`, on their claimed items and linked pairs only) may reconcile an ordinary implementation checklist on a claimed issue.
- They may tick a `- [ ]` item to `- [x]` or append a `(merged #<PR>, <sha>)` annotation only when `origin/main` verifies that item and cites the merged PR and delivering commit.
- No merge ticks a live checklist item; a [post-merge check](#post-merge-checks) stays unticked until it passes.
- These limited edits preserve all other author text and never treat a follow-up decision body or PR body as an issue checklist.
- A body rewrite covers only scope a checklist cannot express.
- Writing subagents stay forbidden from editing issues.

**Scope and reversions:**

- Apply these rules only to the claimed work items from each batch/claim round and repeat pass, their linked decision issues and origins, items in a [conflict](#conflict-check), bug issues `complete-pending-work` files or updates, items a `complete-pending-work` Phase 2 run carries over or claims (with `deploy`), and the labels of [unblocked items](#selection).
- Decision reconciliation permits only decision, issue-maintenance, and label updates outside the usual implementation scope.
- Leave every other issue untouched.
- Already-merged work is never reverted automatically.

## Operator requests and list-operator-decisions

**Records in item bodies:**

- Each new operator question, approval request, or operator step is recorded in the body of the item it gates (issue or PR), in one canonical block per request:
    - **Question block:** `Status: pending`, the complete numbered question with origin, Mermaid diagram, recommended answer, consequences and links, the explicit `Originating PR: #<n>` or `Originating issue: #<n>` field, and required outcomes when answered. Update it in place to `Status: answered` with the unambiguous operator answer and outcomes, `Status: resolved-by-agent` with attribution, date, rationale/evidence, and remaining outcomes, or `Status: obsolete` with date, attribution, and verified evidence (or recorded operator waiver).
    - **Action record:** the `### Action <k>` format of [Operator actions](#operator-actions), with target, exact commands or operator steps, preconditions, effect, undo, unblocks, `Action state: pending`, and a `Result:` once observed. Never change action numbers.
- Record a conflict's canonical question in one affected item and link it from the other affected items.
- Do not create a new decision issue for a new question, approval, or step. Existing open decision issues remain valid and are maintained in place under [Recorded answers, operator requests, and routing](#recorded-answers-operator-requests-and-routing); preserve their hidden markers, statuses, origins and answers.
- Never duplicate a request already recorded for the item; report the existing block instead.
- Include no secret values or private project/operator details; use a placeholder or configuration name, omit sensitive material, and report the omission.

**Recording requests and answers:**

- Either caller via `reconcile-work-items` records each newly discovered request in its item body (including a live check that can never run — waive it or build a way to run it) and applies the cause and state labels per [Labels and live gates](#labels-and-live-gates). `complete-pending-work` never asks the operator.
- Only `list-operator-decisions` asks the operator. Under `$list-operator-decisions [count | #<id> ...]` (invalid input prints exactly `Usage: list-operator-decisions [count | #<id> ...]`; **no longer claim-free**, requiring valid `T3CODE_THREAD_ID`, `#1085`), it either atomically claims all requested `#<id>` items fail-all upfront via `claim-ids --select open --ids <n,...>` (asking nothing and writing nothing on refusal/failure, then processing claimed groups in chunks of at most 4), or scans open issues, open non-draft `main`-targeting PRs, and existing open decision issues, skipping items already carrying `claimed` (reporting held items without inspecting bodies), filtering to pending operator requests oldest first (legacy decision issue + open origin = 1 item), taking `batch = min(4, remaining)` (or `4` when `count` is omitted), and claiming atomically via `claim-ids --select open --ids <n,...>` (re-filtering held IDs and retrying within the batch on claim race). Before presenting each batch's Round N, it reads and follows `reconcile-work-items`. It presents remaining pending questions and approvals in multi-round [`detailed-questions`](https://github.com/YoungMahesh/software-factory/blob/main/.agents/skills/detailed-questions/SKILL.md) chat (which owns unique `Q1`–`Qn` numbering, plain-chat rule, question format, and answer interpretation; it and its sandbox mirror stay unchanged) and presents pending operator steps via [`detailed-operator-steps`](https://github.com/YoungMahesh/software-factory/blob/main/.agents/skills/detailed-operator-steps/SKILL.md) (unique `S1`–`Sn` numbering across rounds and batches, once-per-round disclaimer intro, `Origin`/`Why`/`If you reply yes` with purpose-focused `Why:` and concrete verification next steps via `reconcile-work-items` in `If you reply yes:` and the Mermaid `yes` branch, keeping `Action state: pending` until read-only verification succeeds), coordinating a shared 5-prompt-per-round cap (`Q` + `S` ≤ 5, no upper cap on rounds; operator steps fill remaining round slots and continue into Round 2+), recaps settled answers, step reports, and reconciliation outcomes in Round 2+ with per-question diagrams and no extra final confirmation round ([ADR 0250](../adr/0250-approvals-are-decisions-and-operator-steps-are-the-only-operator-actions.md)), orders each round with follow-up `Q`s (verification-contradiction follow-up `Q`s from post-save verification, clarifying follow-up `Q`s from ambiguous replies, and newly raised follow-up `Q`s from clear answers) first, then remaining unasked queued `Q`s (oldest first), then remaining unasked queued `S`s (oldest first), and never re-asks items already answered, clearly declined, skipped/unanswered, or already given one clarifying follow-up round in the same run, with the single narrow exception of one verification-contradiction follow-up `Q` per contradicted reported-done operator step per run. Any ambiguous, uncertain, or factual-premise reply to a `Q` or `S` triggers in-session investigation (code, ADRs, docs, git history — same grounding step as `align-design`) before writing to GitHub or ending the round: record directly only when the operator's reply already stated an unambiguous outcome conditional on a discoverable fact and investigation confirms that condition (quoting both reply and verified repo/ADR/doc evidence; never setting `Status: resolved-by-agent`, marking an `Sn` step `Action state: done` or `obsolete` directly from a reply, or overriding an accepted ADR); otherwise leave the original block untouched as `pending` and ask at most one clarifying follow-up `Q` carrying the verified findings in Round N+1. Immediately after Round N's reply and before presenting Round N+1, it saves clear answers (and confirmed conditional answers), reports, and (as a narrow exception to never creating a second record) each newly raised follow-up operator question from Round N's **clear** answers as a new `Status: pending` canonical decision block in the **same originating item body**, linked to its parent question (never creating a new decision issue) — and then immediately reads and follows `reconcile-work-items` to resolve routine follow-ups, mark obsolete requests, verify newly reported-done operator steps read-only, maintain issues/checklists, and recompute state and cause labels before presenting Round N+1's newly raised follow-up `Q`s. By contrast, when a clarifying follow-up `Q` from an ambiguous reply goes unanswered or remains ambiguous in Round N+1, do not record the ambiguous reply or create a new `Status: pending` follow-up block; leave the original `Q`/`S` untouched as `pending` and summarize the verified findings in the Step 4 chat report only, without looping again on that item. When post-save read-only verification positively contradicts a reported-done operator step (distinct from missing or inconclusive evidence), queue one verification-contradiction follow-up `Q` for that contradicted step per run at top priority in Round N+1 within `Q` + `S` ≤ 5 using the existing `detailed-questions` format (origin with item link, operator's exact report, verified contradiction evidence, compact Mermaid diagram, recommended answer, and consequences; keep the step pending until actually completed [recommended], correct facts or supply evidence for re-verification, or record an explicit waiver); keep the original action record as the single record with `Action state: pending` and no new `Status: pending` block, save a clear reply as a decision/waiver note with date and exact quote for post-save `reconcile-work-items` (corrected facts or evidence can let it mark `Action state: done`, a clear waiver can mark it `Action state: obsolete`, and otherwise it stays `pending`), apply the existing in-session investigation and single-clarification bound to an ambiguous, uncertain, or factual-premise reply, and if unanswered or still ambiguous after the bound leave `Action state: pending` and report in Step 4 chat only. Missing or inconclusive evidence keeps the present behavior (`Action state: pending`, recorded gap, shown in Round N+1 recap) and never triggers the contradiction `Q`. Never infer an answer. If the operator does not reply to Round N+1 (or sends a clear stop message), Rounds 1..N's saved answers, post-save maintenance/label updates, and clear-answer pending follow-up blocks stay persisted on GitHub, no further batch starts, and the final safety-net `release-own` runs (for the current batch, any unstarted items, and any earlier failed per-batch `release-own`). Otherwise, after finishing all agent-doable work on the current batch of up to 4 grouped items, it releases that completed batch's claims (including `linked_issues` and `linked_prs`) via `release-own` right after the processed gate finishes (recording released IDs in memory to skip them on later scans; concurrent runs may pick up released items immediately; any failed per-batch `release-own` keeps those IDs recorded as still held, reported, excluded from later scans, and retried in the final safety-net `release-own`), and queue mode loops to the next unclaimed batch when `count` is omitted (or `count > 4` and `total_claimed < count`) and the batch made durable progress.
- `list-operator-decisions` never edits repository files, code, or branches, opens PRs, merges, deploys, files bug issues, creates decision issues, runs conflict checks, runs approved actions, or performs manual operator steps.
- A recorded approval is `Result: approved` or `Result: declined` with its date and scope; if an approval's final target or effect still depends on an open follow-up question, keep the approval `pending` until that follow-up is settled. A declined approval stays pending and is shown again by a later list run. A reported-done operator step records the operator's report, date, and observed evidence while `Action state` stays `pending` until `reconcile-work-items` verifies recorded evidence read-only. A clarified `Sn` step keeps `Action state: pending` in chat reply handling: if Round N+1 confirms keeping the step pending, leave it untouched and note it in Step 4; if it clearly answers a waiver/obsolescence `Q`, save that decision note with date and exact quote for post-save `reconcile-work-items`. A clear reply to a verification-contradiction follow-up `Q` is saved as a decision/waiver note with date and exact quote in the action record while `Action state` stays `pending`.
- Post-save `reconcile-work-items` (in `list-operator-decisions`) or the next `complete-pending-work` run consumes settled outcomes and reports: an approval settled as `Result: approved` (with no open follow-up gating its scope) applies `approved-action-pending`; a reported-done operator step is verified read-only and only verified evidence sets it `Action state: done` (verification explicitly distinguishes a positively contradicted report from missing or inconclusive evidence, keeps `Action state: pending` and records the gap for both, and marks it `Action state: obsolete` only on verified evidence or a recorded operator waiver); an outdated or waived request is marked `Status: obsolete` or `Action state: obsolete`. Execution of an approved action happens only in `complete-pending-work` Phase 2 with `deploy`, under [Approvals and action execution](#approvals-and-action-execution); a declined or unanswered approval keeps `needs-operator`.
- Routine pending blocks are resolved in place as `Status: resolved-by-agent` by `reconcile-work-items` (from either caller) under the reconciliation rules; a later `list-operator-decisions` run never asks a routine question.
- Close an existing decision issue only once no block is pending and every outcome from `answered` or `resolved-by-agent` blocks has merged, verified, or is rejected with nothing left (`obsolete` blocks carry no remaining outcome). Leave the affected PR or issue open and stop only dependent work while a request is pending; independently safe parts continue.

## Labels and live gates

The labels and live check rules come from [`triage-labels.md`](triage-labels.md), and [ADR 0237](../adr/0237-pending-work-counts-bound-the-queue-and-labels-are-the-handoff.md) amends [ADR 0228](../adr/0228-blocked-issues-carry-a-blocked-label.md) to record the contract; [ADR 0243](../adr/0243-one-owner-per-agent-skill-rule-and-mechanical-skill-checks.md) (amended 2027-01-01) adds `reconcile-work-items` as the single owner of the shared per-item reconciliation procedure; [ADR 0244](../adr/0244-operator-actions-are-approved-once-and-blocked-means-nothing-can-start.md) (amended 2026-12-27) owns startable work, operator actions and the cause-label names, [ADR 0249](../adr/0249-post-merge-checks-stay-on-their-issues-and-labels-have-categories.md) adds `waiting-for-deployment`, the four label categories and checks kept on their issues, [ADR 0250](../adr/0250-approvals-are-decisions-and-operator-steps-are-the-only-operator-actions.md) (amended 2027-01-01) defines approvals, operator steps, and shared read-only verification via `reconcile-work-items`, [ADR 0252](../adr/0252-merge-complete-live-verification-into-complete-pending-work.md) (amended 2026-12-30 for the additive `deploy` phase) merges live verification into `complete-pending-work` with `deploy` and retires legacy verification issues and their label, and [ADR 0254](../adr/0254-merge-create-pending-work-into-complete-pending-work.md) (amended 2027-01-01) routes both `complete-pending-work` and `list-operator-decisions` through `reconcile-work-items` for reconciliation, verification, issue maintenance, and label updates. A 2027-01-01 simplification (`Q1`–`Q6`) retires the umbrella blocked status label and merges the split operator decision and operator step labels into `needs-operator`, leaving six positive workflow labels (`ready-for-agent`, `needs-operator`, `waiting-on-issue`, `waiting-for-deployment`, `approved-action-pending`, and `claimed`).

- The issue or PR body is the source of truth: pending questions, the live check record, blocker links, and the checklist explain a label; labels mirror them.
- Record each change in a comment with its evidence.
- Labels apply to PRs and issues alike.

**The labels:**

- **Startability (`ready-for-agent`).** Every open PR and issue carries `ready-for-agent` when an agent can start at least one part of it now; its absence beside one or more cause labels means no agent can start any part. An item with no workflow label is new and awaiting triage by `complete-pending-work`. Whoever opens an issue or PR applies `ready-for-agent` or the applicable cause label(s) at creation.
- **`ready-for-agent`** means an agent can start at least one part of the item now: implement, repair or merge settled work, run a [post-merge check](#post-merge-checks), or with `deploy` run an approved action or live check in Phase 2.
    - For a PR it does not mean ready to merge; checks, review and ADR alignment still gate the merge.
    - A pending post-merge check does not block the merge; `complete-pending-work` runs it when it can, and otherwise it stays on its issue with the cause that gates it ([post-merge checks](#post-merge-checks)).
- **Nothing startable (no `ready-for-agent`).** What gates a part, and therefore removes `ready-for-agent` when no other part can start: an unanswered operator decision or pending block, an operator step, a missing credential or authorization, an open native blocker or remaining scope routed to an open issue (per [`issue-tracker.md`](issue-tracker.md), including the `Blocked by:` fallback), an approved [operator action](#operator-actions) that only `complete-pending-work` with `deploy` runs in Phase 2, a deployment that only `complete-pending-work` with `deploy` performs in Phase 2, or a required live check that cannot run and stays on the item.
    - A live check that a PR needs before it is safe to merge is one of its checks and still gates that merge: a run that cannot run it without deploying does not merge the PR.
    - Name the cause with a cause label and record it in the body (a rare non-operator, non-issue, non-deployment external blocker stays recorded in the body without `ready-for-agent`).
- **Linked pair.** A PR and an issue it references as the whole `#<n>` share startability: both omit `ready-for-agent` only when no agent can start any part of either, and otherwise both carry `ready-for-agent`, so a waiting PR never blocks its own prerequisite. Apply each change to both, even when one is outside the selection.
- **Cause labels** may sit beside `ready-for-agent` or stand alone when nothing can start; an item can carry more than one. Each gate that holds a part back carries its label:
    - **`needs-operator`:** at least one operator decision (including an unanswered/declined approval of an agent-runnable action) or operator step (a step no agent can perform even when asked, such as a sign-in) waits on the item. The request is recorded in the item body (a block or action record), or in a legacy decision issue linked from the origin. Both `complete-pending-work` and `list-operator-decisions` manage this label through `reconcile-work-items`: apply it while any operator decision, unanswered/declined approval, or pending operator step is open, verify reported-done operator steps read-only, and clear it only once every decision is `answered`, `resolved-by-agent`, or `obsolete` (with no open follow-up gating an approval's target/effect) and no operator step remains `pending`. Neither caller ever performs a step.
    - **`approved-action-pending`:** an approved [operator action](#operator-actions) has not run yet. Either caller via `reconcile-work-items` applies it when `Result: approved` is recorded with no open follow-up gating its scope; `complete-pending-work` with `deploy` (Phase 2) runs the action, and the label clears when the action is `done` or `obsolete`, so `ready-for-agent` is omitted while only this action remains. A failed action keeps the label for a retry.
    - **`waiting-on-issue`:** an open native blocker (`blocked_by` or `Blocked by: #<n>`) or remaining scope routed to an open origin issue gates any required part of the item. The body names the blocking issue(s). Either caller via `reconcile-work-items` recomputes it (and `complete-pending-work` also applies it whenever a [conflict check](#conflict-check) adds a native blocker or `Blocked by:` line); it clears when no dependency or routed-scope gate remains.
    - **`waiting-for-deployment`:** a required part of an issue waits for a deployment that only `complete-pending-work` with `deploy` (Phase 2) performs. Triage and `complete-pending-work` Phase 1 add it. Phase 2 carries over or claims the issue and clears the label once its rollout has finished, or once the rollout has failed and its blocker is recorded — except an item whose required code failed to merge in Phase 1 keeps `waiting-for-deployment` with its dependent checks marked `blocked` — and then recomputes `ready-for-agent`. `list-operator-decisions` never clears it. A pull request never carries it, because a deployment of `main` cannot test a pre-merge check.
- **Claim marker.** `claimed` is a process marker, not a state. It sits beside `ready-for-agent` or any cause labels, never changes them, and is not described by the body. Its claim comment names the holding thread ([work claims](#work-claims)).
- **Kind.** A GitHub issue type (`Bug`, `Feature` or `Task`) names what an item is, and it is optional.
- **Live checks** have no label.
    - Each live check is recorded in the body: the remaining check, target environment and revision, expected result and clearing evidence, blocker, and operator action or none.
    - A live check is never an operator decision.
    - A post-merge check sits in its origin issue's `## Live checks` section ([post-merge checks](#post-merge-checks)).

**Who changes labels:**

- `create-issue` applies labels at creation for its caller.
- `implement-work` prepares PR labels and returns discovered state changes; the coordinator updates the handled records within the caller's scope.
- Direct design delivery uses the same state and live check meanings without selecting backlog work or modifying unrelated records.
- `list-operator-decisions` updates state and cause labels on its claimed items and linked pairs by reading and following `reconcile-work-items` (both before presenting each batch's Round N and immediately after saving each round's answers, reports, and follow-up blocks); it never runs Phase 2 and never clears `waiting-for-deployment`.
- `complete-pending-work` labels items it creates and handles by reading and following `reconcile-work-items` under the ownership rules above:
    - **Phase 1 (triage and delivery):** labels every handled item, its paired item, the direct origin of any block it answers or resolves (even outside the selection), and [conflict-check](#conflict-check) items. It applies or removes `ready-for-agent`, applies and clears `needs-operator` when any operator decision, unanswered/declined approval, or operator step exists or is gone (verifying a reported-done operator step read-only before clearing), applies `approved-action-pending` when `Result: approved` is recorded with no follow-up gating its scope, clears `waiting-on-issue` when no dependency or routed-scope gate remains, keeps `waiting-for-deployment` on items heading into Phase 2 when `deploy` is passed and clears it when gone, and omits `ready-for-agent` once nothing remains to start. It opens PRs and accepted bug issues as `ready-for-agent` (or with applicable cause label(s) when nothing can start). Outside the selection it relabels only conflict-check items, unblocked items, and the direct origin of an answered or resolved block.
    - **Phase 2 (with `deploy`):** labels carried-over and claimed items, their linked pairs (claiming an unclaimed partner first), and bug issues it files with their open origins. It runs an approved action whose `approved-action-pending` applies, clears `approved-action-pending` once the action is `done` or `obsolete`, clears `waiting-for-deployment` from each claimed issue after the rollout has run or failed with its blocker recorded (keeping it on any item whose required code failed to merge in Phase 1), clears `waiting-on-issue` when no dependency or routed-scope gate remains, clears `needs-operator` once no operator decision, unanswered/declined approval, or pending operator step remains (after read-only verification), and recomputes `ready-for-agent` from what remains. It relabels nothing else.
- A gated item outside every selection keeps its labels until a later walk selects it, unless a merge or closure unblocks it, or Phase 2 (with `deploy`) clears a waiting label after handling it.

**Clearing a required live check:**

- It needs recorded evidence that satisfies it, or a finding that the requirement is obsolete.
- Merged code and offline tests never clear a required live check.
- A failed live check becomes repair work, and the check stays open with the new evidence.
- **Merge:** a live check blocks a PR only when the PR's own change needs that check before it is safe to merge; a live check that covers only post-merge acceptance does not block the PR.
- **Checklists:** merge alone never ticks a live check item.

## Live verification

[ADR 0242](../adr/0242-complete-live-verification-deploys-and-verifies.md) split delivery from verification, [ADR 0249](../adr/0249-post-merge-checks-stay-on-their-issues-and-labels-have-categories.md) keeps post-merge checks on their issues, and [ADR 0252](../adr/0252-merge-complete-live-verification-into-complete-pending-work.md) (amended 2026-12-30) merges that operator-invoked verification procedure into `complete-pending-work` as its additive Phase 2 when invoked with `deploy` and retires the separate verification issue and its label:

- `complete-pending-work` Phase 1 always runs when arguments are valid: it triages, records operator requests, labels, implements, checks and merges, then runs each post-merge check it can run without a deployment or an operator action.
- `complete-pending-work` Phase 2 runs once after Phase 1 completes, only when the operator invokes it with `deploy`: it carries over Phase 1 items heading into Phase 2, claims remaining free deploy-set items, runs approved operator actions, pins remote `main` once after Phase 1's merges, deploys when a runnable check or rollout-dependent approved action needs it, and runs the live checks.
- Repeat passes of Phase 2 stay within the invocation's one coordinated rollout and its declared deadline and attempt limit, ask nothing, never perform an operator step (a reported-done step is verified read-only), never loop back into Phase 1 for failed-check bug issues, and never hand off to another skill's procedure ([repeat rules](#repeat-rules)). After a stop message, no new deployment, approved action, or Phase 2 pass starts; only a rollout or approved action already under way finishes with its in-hand checks, and untouched items keep `approved-action-pending` / `waiting-for-deployment` for a later run.
- No scheduler, Dashboard surface, automatic workflow or state store is added: issue bodies hold the tasks, results, operator requests and retry conditions, and deployment evidence is recorded in the run report.

```mermaid
flowchart TD
    A[complete-pending-work Phase 1: triage and delivery] --> B[Implement, check, merge]
    B --> C[Run each post-merge check that needs no deployment, action or decision]
    C -->|Passes| D[Record the pass; close the item when nothing else remains]
    C -->|Fails| E[File ready bug issue and block the check on it]
    C -->|Needs a deployment, an action or a decision| F[Check stays on its issue with its cause label]
    F --> G{deploy passed?}
    G -->|No| Z[Stop and report]
    G -->|Yes| S[Phase 2: carry over Phase 1 items, claim remaining waiting-for-deployment issues and approved-action-pending items]
    S --> Q[Approvals recorded in item bodies; ask nothing]
    Q --> R[Run approved actions; never perform operator steps]
    R --> H[Pin main once after Phase 1 merges, deploy once when needed, then run live checks]
    H -->|Passes| J[Record the pass; clear waiting-for-deployment and set the status]
    H -->|Fails| I[File ready bug issue and block the check on it]
    H -->|Deployment bug| K[Fix, merge and redeploy] --> H
    H -->|Phase 1 code failed to merge| W[Mark dependent checks blocked; keep waiting-for-deployment]
    I -->|Later run| A
```

### Post-merge checks

`complete-pending-work` keeps each post-merge check of merged code in its origin issue's `## Live checks` section, one `### Task <k>` record per check, and runs the checks it can. An item closes only when every check is passed or obsolete and nothing else it asks for remains open ([ADR 0249](../adr/0249-post-merge-checks-stay-on-their-issues-and-labels-have-categories.md)).

Task record:

```markdown
### Task <k>: <check name>

- Check: <steps and what to observe>
- Environment: <target environment>
- Required revision: <merged SHA or component identity>
- Expected result: <observable outcome>
- Clearing evidence: <what a pass must record>
- Blocker: <cause or #<bug>, or none>
- Operator action: <Action <k> recorded in this issue, or none>
- Status: pending
```

- `Status` is `pending`, `blocked`, `deferred`, `passed` or `obsolete`, and task numbers never change.
- A verification run adds `Result:` (`passed`, `failed`, `blocked` or `deferred`, with timestamp, deployed revision and component identity, expected and observed result, and evidence links) and `Retry when:`.
- If a check cannot observe a live identity, record it as unavailable, never guessed.
- When several issues share one check, the record may name `Origin: #<n> (PR #<p>)`; no separate issue or marker is used.

- A selected item whose only remaining work is a live check counts toward `count` when one is given; its claim round runs the check when it can.
- An item with remaining work stays open and keeps its checks.

After each merge, for every check of the round's items:

1. Run each check whose required revision is merged and that needs no deployment, no operator action, no approval and no destructive or live-state change, from the sandbox's checkout of merged `main`. Record its `Result:` with the time, revision, evidence and expected result.
2. A passing check gets `Status: passed`. A failing check gets one individual `ready-for-agent` bug issue, or the matching one, and `Blocker: #<bug>`; the item carries `waiting-on-issue` while that bug is open.
3. Any other check stays `pending` with the cause that gates it: `needs-operator` for an operator step, approval, or decision, `approved-action-pending` for an approved action, `waiting-for-deployment` for a deployment, and `waiting-on-issue` for another open issue.
4. Keep the item open until every check is passed or obsolete. A merge alone never passes a check.

### Running live verification

**Claim and classify:**

- Phase 2 (with `deploy`) carries over Phase 1 items heading into Phase 2 (consuming no second slot) and on queue runs claims remaining free deploy-set items with `walk --select deploy` (passing `--exclude-ids <n,...>` when non-empty) under [Selection](#selection) (shared run-wide `count` cap across both phases; omitted-count repeats follow [repeat rules](#repeat-rules)). Carried-over Phase 1 claims stay held until their Phase 2 batch completes (non-carryover Phase 1 items were already released after their batches and excluded via `--exclude-ids`). If the Phase 2 items hold neither a check nor an action, it updates their labels and items and stops without deploying, reporting held items.
- Read-only subagents classify every check and every action before anything runs, reading settled decision blocks and recorded answers in item bodies and any existing decision issues that originate from a Phase 2 item. A check is runnable, blocked or deferred, with its required targets and prerequisites. Any item whose required code failed to merge in Phase 1 has its dependent checks marked `blocked` and keeps `waiting-for-deployment` (no useless rollout is started for it).
- Deduplicate actions with the same target and commands or steps. Order approved actions by how many items each unblocks, most first; an action never runs before something it depends on, including the rollout and any required operator step. Operator steps are never performed; a reported-done step is verified read-only via `reconcile-work-items` and recorded.
- One pending check, or one approved action that depends on the rollout, is enough to deploy.
- A blocker that names an issue clears when that issue closes, and the required revision then includes its merged fix.
- Never repeat an unchanged failed check: retry only after a relevant fix merged, a recorded blocker cleared, or an explicit retest request.
- Unanswered decisions, missing credentials or authentication, pending operator steps, and actions that are not approved remain blockers.
- A check that can never run becomes a pending operator question recorded in its item body under [Operator requests and list-operator-decisions](#operator-requests-and-list-operator-decisions). Its record stays `blocked` and links it; a recorded waiver makes it `obsolete`.
- If no check can run and no action is approved, record the blockers and do not deploy.

**One pinned rollout.**

- Once something can run, pin the latest remote `main` **once, after Phase 1's merges**, and record its full SHA so newly merged fixes are included in the pin; later movement of `main` never changes it.
- Declare a finite elapsed-time deadline (4 hours by default, or a shorter caller deadline) and attempt limit before execution.
- Allow at most one coordinated rollout per invocation, including a rollout an approved action performs, through [`deploy-core-factory-stack`](https://github.com/YoungMahesh/software-factory/blob/main/.agents/skills/deploy-core-factory-stack/SKILL.md). The only later deployments are that skill's repair redeployments and transient-failure resubmissions, which belong to the same rollout ([ADR 0233](../adr/0233-core-factory-stack-acceptance-drives-redeployment-and-rollback.md), [ADR 0244](../adr/0244-operator-actions-are-approved-once-and-blocked-means-nothing-can-start.md), [ADR 0252](../adr/0252-merge-complete-live-verification-into-complete-pending-work.md)). The single coordinated rollout and the declared deadline and attempt limit cover every repeat pass of the invocation and are never reset for another pass.
- The rollout deploys the pin. An approved action's deployment instead passes the commit its approval showed, and is the run's one coordinated rollout. A repair redeployment pins latest `main` with the fix. A check the deployed revision cannot satisfy waits for the next run.
- Deploy only the targets the runnable checks and approved actions require, each stack action once per attempt in dependency order (the **Core Factory Stack** and any other required retained stack).
- Reuse healthy matching deployments instead of redeploying; an incomplete or uncertain deployment outcome is a blocker to inspect, not permission to resubmit blindly.
- Do not deploy unrelated projects or change a release channel. If the channel cannot deploy the pin, record the blocker.
- Follow [ADR 0215 and its amendments](../adr/0215-one-click-deploys-the-whole-factory-stack.md), [ADR 0247](../adr/0247-remove-the-core-deployment-stack.md) and the [deployment guide](../guides/deployment-backend.md) for reservations, preflight and downgrade protection.

**Authorization.**

- The operator's `deploy` invocation authorizes this rollout; each approval authorizes that action as shown. Both cover the provider status calls needed to complete them and the selected checks and actions, the [ADR 0199](../adr/0199-manual-external-data-refresh-and-direct-bulk-transfers.md) exception.
- It authorizes no background polling or unrelated refresh.
- On failure, a command that cannot finish before the deadline, or limit exhaustion, keep the pin, observed state and next permitted action in the issue and report it; never extend the deadline or attempt limit.

**Verify and record.**

- Dependent checks wait for a healthy, verified deployment; independent ones proceed only with truthful evidence for their actual live revision.
- Record the pinned release separately from component identities: reused images or unchanged Vercel releases can legitimately have older source commits, so verify their fingerprints and digests and never retag them.
- Privileged verification and deployment run on the Factory Host, or from an Admin Sandbox through strict host-key-checked SSH ([ADR 0220](../adr/0220-live-verification-runs-from-factory-repository-sandboxes-through-the-factory-host.md)); host credentials stay on the host.
- Browser checks **must use the T3 Code shared `preview_*` browser**:
    - Call `preview_status` first, use an automatable tab or `preview_open`, and prefer snapshot locators.
    - Obtain dashboard authentication with `modal-sandbox agent-session start`, open the one-time `login_url` there, and end it with `modal-sandbox agent-session end <workflow_id>`; never ask for or print `WEB_UI_PASSWORD` ([ADR 0232](../adr/0232-agent-sessions-for-autonomous-factory-dashboard-testing.md)).
    - A missing browser, Host access or session is a recorded blocker, never a silent substitute.
- CLI/API checks remain fine where the check calls for them.
- Terminate only the sandboxes this run launched, or the sandbox an approval names ([ADR 0250](../adr/0250-approvals-are-decisions-and-operator-steps-are-the-only-operator-actions.md)).
- A check passes only on evidence from its environment.

**Failures.**

- For a failed check that is not a [deployment bug](#approvals-and-action-execution), file one individual `ready-for-agent` [bug issue](#bugs-found-during-the-run), or reuse the matching one, and set the check `blocked` with `Blocker: #<bug>`, in the record rather than as a native dependency so other checks stay runnable. That bug issue waits for a later `complete-pending-work` run; this invocation does not start that run or wait for the fix.

**Close or rewrite.**

- For each carried-over or claimed issue labeled `waiting-for-deployment`, record each check's result. Remove the label once the rollout has run, or has failed with its blocker recorded — except keep `waiting-for-deployment` on any item whose required code failed to merge in Phase 1 (its dependent checks stay `blocked`) — and apply `ready-for-agent` only when an agent can start a part (else omit it and keep the remaining cause labels). Close the issue only when every check is passed or obsolete.
- Close another claimed item only when every requirement it records is satisfied, with evidence.
- Otherwise rewrite it to the remaining checks and actions, move finished ones with their evidence to a short `Completed / outdated` section, keep every other record, and relabel. The run implements none of the item's remaining work. It clears `needs-operator` when no operator decision, unanswered/declined approval, or pending operator step remains (after read-only verification), and never performs an operator step.
- Each pass records its updates, releases the completed Phase 2 batch's claims (including carried-over items and linked pairs) via `release-own` before moving to the next Phase 2 batch, and then checks the [repeat rules](#repeat-rules); the run's final report, feedback and safety-net claim release happen once after the final pass.
- A check that an issue linking to this one ties to a merge outside the pinned revision stays pending.

### Approvals and action execution

**Approvals are decisions, asked before the run** ([ADR 0250](../adr/0250-approvals-are-decisions-and-operator-steps-are-the-only-operator-actions.md)):

- `list-operator-decisions` asks each approval on its item as an operator decision, one question per deduplicated action, in multi-round [detailed-questions](https://github.com/YoungMahesh/software-factory/blob/main/.agents/skills/detailed-questions/SKILL.md) chat. Each shows the target, exact commands, effect and how to undo it, and marks an irreversible action "Irreversible: cannot be undone". A question for a sandbox termination names that sandbox.
- Only a clear yes approves, and only that target and effect (keeping the approval `pending` if its final target or effect still depends on an open follow-up question). `list-operator-decisions` records `Result: approved` or `Result: declined` in the item body immediately after that round, and its post-save `reconcile-work-items` pass (or the next `complete-pending-work` run) applies `approved-action-pending` when `Result: approved` has no open follow-up gating its scope. A no or an unanswered question keeps `needs-operator`, and a later `list-operator-decisions` run asks again; unaffected work continues. There is no second confirmation.
- A question for an action that deploys shows the commit and says it may move forward to include deployment bug fixes.
- `complete-pending-work` asks nothing in either phase; operator-step verification and operator-label ownership follow [Labels and live gates](#labels-and-live-gates).
- When nothing needs approval, nothing is asked. A need found later in the run, including a later repeat pass, is recorded in its item body with its cause label for `list-operator-decisions` to present.

This chat answer path is a stopgap until the Factory Dashboard can take approvals ([VISION](https://github.com/YoungMahesh/software-factory/blob/main/VISION.md) principle 11, [ADR 0244](../adr/0244-operator-actions-are-approved-once-and-blocked-means-nothing-can-start.md)).

**Execution:**

- In Phase 2 (with `deploy`), declare a finite retry limit and time budget before the first action. They cover every repeat pass of the invocation and are never reset.
- Just before an irreversible action, recheck its target and preconditions read-only. On a mismatch with what was approved, skip it and report why. This is a safeguard, not a confirmation.
- Retry a failed action without new approval only when the retry keeps the approved target and effect, within the declared budgets. A transient failure may be retried as is; any other retry needs the cause fixed first, by routine engineering ([ADR 0236](../adr/0236-routine-engineering-decisions-belong-to-agents.md)). A failed action stops the actions that depend on it. A deployment's retries follow the [deployment skill's caller contract](https://github.com/YoungMahesh/software-factory/blob/main/.agents/skills/deploy-core-factory-stack/SKILL.md#caller-contract).
- **Deployment bugs are the only new code in Phase 2.** A deployment bug is a defect that makes an approved deployment (the run's rollout or one an action performs) or its acceptance checklist fail. Phase 2 fixes it through `implement-work` (checks, review, merge) and redeploys under the [deployment skill's caller contract](https://github.com/YoungMahesh/software-factory/blob/main/.agents/skills/deploy-core-factory-stack/SKILL.md#caller-contract). Phase 1 never deploys.
- No secret enters chat or the sandbox; privileged commands run on the Factory Host ([ADR 0220](../adr/0220-live-verification-runs-from-factory-repository-sandboxes-through-the-factory-host.md)).
- An approval may name a sandbox the run did not launch; Phase 2 (with `deploy`) terminates only that named sandbox, after its recheck ([ADR 0250](../adr/0250-approvals-are-decisions-and-operator-steps-are-the-only-operator-actions.md), amending [ADR 0238](../adr/0238-agents-never-terminate-sandboxes-they-did-not-create.md)).

### Bugs found during the run

`complete-pending-work` applies this bug-filing gate in both phases instead of filing every bug it notices:

- **Settled in-scope defect.** A settled, small defect within a selected item's scope is fixed in the current PR or within the run's bounded repair budget (`complete-pending-work` Phase 1 only); open no new issue for it. The budget is the review cap of at most two consolidated repair and focused re-review rounds per PR in the same run; bug repairs use those rounds and never add extra ones. Repeat passes are part of the same run and never reset these rounds. Repairs do not count toward `count` (when given) or authorize unrelated work.
- **Evidenced, actionable defect outside repair scope.** Publish one ordinary individual bug issue through `create-issue`, or update the matching one, even if nothing merged. Include origin or check links, expected and observed behavior, reproduction steps or evidence, fix status (remaining repair scope or blocker, with the fix PR and merged SHA when one exists), and the labels: `ready-for-agent` when startable, or the applicable cause label(s) when something external prevents progress. Never batch bugs into one issue.
- **Observations.** Incidental, unconfirmed, not-reproduced, one-off flake or cleanup observations create no issue; record them on the origin issue or PR comment or in the run report.
- **Failed live checks.** Keep one individual `ready-for-agent` bug issue per failed check of `complete-pending-work` in either phase, or reuse the matching one, because the check records `Blocker: #<bug>`. A live bug includes the exact deployed SHA, component identity and pending retest. A deployment bug that was repaired and whose redeployment then passed needs no issue; the ledger and PR record it.
- **No batching.** Each bug issue holds one defect; no new decision issues are created for operator questions.
- **No duplicate feedback.** Do not duplicate published bugs through the [Agent Feedback API (ADR 0222)](../adr/0222-agent-feedback-api-files-github-issues.md); other Agent Feedback keeps its path.

Per phase:

- **Phase 1 (triage and delivery)** also applies the gate while classifying, implementing or testing. A selected bug whose fix merged and only needs a live retest keeps that retest in its own `## Live checks` section ([post-merge checks](#post-merge-checks)) and closes only when that check passes.
- **Phase 2 (with `deploy`)** fixes only [deployment bugs](#approvals-and-action-execution); every failed non-deployment check's bug issue waits for a later `complete-pending-work` run, not this invocation or a repeat pass (Phase 2 never loops back into Phase 1).

## Work claims

Claims let parallel runs in one sandbox take disjoint work ([ADR 0237](../adr/0237-pending-work-counts-bound-the-queue-and-labels-are-the-handoff.md), work-claims amendment). The helper is `sandboxes/scripts/pending_work_claims`, and [`release-claims`](https://github.com/YoungMahesh/software-factory/blob/main/.agents/skills/release-claims/SKILL.md) is the operator's release request.

- **Record.** A claim is the `claimed` label on a PR or issue, plus one claim comment that names the holding T3 thread and the claim time. The label is the held state. The comment names the holder.
- **Claim.**
    - `walk --select deploy` claims the combined deploy claim set defined in [Selection](#selection) (`--order` defaults to `newest`, with PRs before issues; explicit `--count` caps grouped work items) and stays deploy-set-only so Phase 2 of queue runs never grabs an undelivered ready item.
    - `walk --select open` and the helper-only `walk --select ready-for-agent` claim every free match when `--count` is omitted; an explicit `--count` must be a positive integer and caps the selection at the newest or oldest matches. Optional `walk --exclude-ids <n,...>` (validated before taking the lock: non-empty unique positive integers, no booleans, exit `2` with zero writes and no lock file created) omits excluded IDs from `held` and skips matching items and any linked group containing an excluded ID across `open`, `ready-for-agent`, `deploy`, and `ready-or-deploy` (including `--dry-run`). Existing `walk` return keys stay unchanged.
    - `claim-ids --repo <owner/name> --select open|ready-for-agent|ready-or-deploy --ids <n,...>` (plus `--select deploy` when called directly) validates non-empty unique comma-separated positive integers, and its optional positive `--max-ids <n>` refuses a request with more IDs than the cap before the lock or any write (exit `2`), runs a fail-all pre-claim check across every requested ID under the claim lock before any write (existence, open state, PR non-draft/`main` base, claim status, label eligibility, linked-partner claim status), and claims each eligible linked group in request order while deduplicating overlapping requested IDs in the same group. `complete-pending-work` uses `--select open --max-ids 4`, which accepts any open state label and refuses more than 4 targeted IDs before claiming with zero writes; `list-operator-decisions` omits `--max-ids` and keeps accepting more than 4 targeted IDs in chunks of at most 4 grouped work items. `ready-or-deploy` is the helper-only union of `ready-for-agent` and `deploy`. Prints JSON with `select`, `ids`, `claimed` (each with `linked_issues` and `linked_prs`), `held`, `failed` and `refused`; exits `0` on success, `1` on claim failure, or `2` on usage error or refusal (zero writes). Ineligible reasons name the missing label or eligibility rule; no redirect to a retired skill is printed (and PRs carrying `waiting-for-deployment` are rejected explicitly with the issues-only message).
    - `walk --order newest|oldest` selects the order (default `newest`); `complete-pending-work` Phase 1 passes `oldest`, Phase 2 uses `newest` ([Selection](#selection)).
    - `complete-pending-work` Phase 1 calls `walk --select open --order oldest --count <batch>` (plus `--exclude-ids <n,...>` when non-empty) where `batch = min(4, remaining)` with explicit `count`, or `batch = 4` when `count` is omitted (never omit `--count`), finishing all work on the batch before releasing non-carryover and conflict-check claims (removing directly unblocked IDs from `--exclude-ids`) and claiming the next, and starting another round in the same invocation only when the pass made durable progress (updates, labels, closures or recorded requests created or freed new ready work, or a walk claimed at least one item) and free open work exists ([repeat rules](#repeat-rules)).
    - When `deploy` is passed on a queue run, Phase 2 calls `walk --select deploy --count <batch>` (plus `--exclude-ids <n,...>` when non-empty) where `batch = min(4, remaining)` (`remaining = count - total_claimed`) with explicit `count` when capacity remains, or `batch = 4` when `count` is omitted (never omit `--count`); carried-over Phase 1 items consume no second slot and release when their Phase 2 batch completes ([repeat rules](#repeat-rules)).
    - **`list-operator-decisions` claims batches of up to 4 grouped work items** through `claim-ids --select open --ids <n,...>` (fail-all upfront for targeted `#<id> ...`, processed in chunks of at most 4; queue scan skipping `claimed` and in-run released IDs, filtered to pending operator requests oldest first, `batch = min(4, remaining)` or `4` when `count` is omitted, re-filtering held IDs on race). Each completed batch (and each completed targeted chunk) releases its own claims (including `linked_issues` and `linked_prs`) via `release-own` right after the processed gate finishes and before moving to the next batch/chunk (remaining targeted chunks stay held until finished), tracking released IDs in memory to skip them on later queue scans. The final safety-net `release-own` covers anything still held at invocation end.
    - **Thread identity prerequisite.** `pending_work_claims` requires `T3CODE_THREAD_ID` to be set to the calling thread's own valid ID and exits `2` (refused, zero writes) when missing or malformed (blocking both `complete-pending-work` and `list-operator-decisions`). Callers in non-T3 shells stop and report instead of passing, inventing, or guessing another thread's ID ([ADR 0237](../adr/0237-pending-work-counts-bound-the-queue-and-labels-are-the-handoff.md)). Exporting `T3CODE_THREAD_ID` in T3 Code's runtime shell remains an external prerequisite tracked in `#1085` (refusal wording and validation already merged in `#1093` and `#1109`).
    - A run claims under the sandbox claim lock, an exclusive `flock` on an empty file in `~/.config/software-factory/`.
    - Selection reads labels only: a labeled item is held and is not inspected further.
    - A claim writes the label first and the comment second, and any failure undoes the group's own writes; if rollback fails, the error names the item still labeled.
    - A PR and the open issues its title or body names as a whole `#<n>` form one group, and so do an open issue and the open non-draft `main`-targeting PRs that name it with their linked issues. A group is claimed all or nothing and counts as one selected grouped work item for `--count`, and the walk summary reports other group issues in `linked_issues` and other group PRs in `linked_prs`.
- **Per-batch release and final safety-net release.** Every non-carryover item in a completed batch (closed, delivered/answered, and parked/skipped) — including its `linked_issues` and `linked_prs` — plus that batch's conflict-check claims releases via `release-own` right after the processed gate finishes and before moving to the next batch (or next targeted chunk in `list-operator-decisions`); concurrent runs may pick up released items immediately. When `complete-pending-work` runs with `deploy`, Phase 2 carryovers (`waiting-for-deployment` or `approved-action-pending`) stay held across remaining Phase 1 batches and release when their Phase 2 batch completes. A claim made only to relabel a directly [unblocked item](#selection) is released after relabeling and before the next walk. If a per-batch `release-own` exits `1`, keep those failed IDs recorded as still held, report them, still exclude them from later batches in this run, and retry releasing them in the final safety-net `release-own`. The run's final safety-net `release-own` covers the last batch, any Phase 2 carryovers still held, claimed-but-unstarted items left untouched after a stop message ([repeat rules](#repeat-rules)), and any earlier claim whose per-batch `release-own` failed.
- **Release.**
    - A thread releases only claims whose comment names its own thread. It deletes the comment first and the label last, under the claim lock.
    - Nothing else releases a claim: no agent scans for, checks, or prunes another thread's claim.
    - The operator can release named items, or every claim with no arguments, whatever their owners. Calling it with no arguments does not check whether an owner thread is still running.
- **Crashes.** Because the label is written first and removed last, a crash never frees a held item. A stale claim stays until the operator asks for its release.
- **Merge lock.**
    - Every merge made by [`save-changes`](https://github.com/YoungMahesh/software-factory/blob/main/.agents/skills/save-changes/SKILL.md) step 5 (a typed `save-changes`, a backlog run or an Align Design delivery) runs under a second empty lock file, `pending-work-merge.lock`, so two merges in one sandbox cannot overlap.
    - That step alone takes the lock and no caller wraps it, because a `flock` is not re-entrant.
    - Under the lock it only confirms that the PR head contains the latest `main` and merges; sync, verification and review run outside it.
- **Rollouts.** Not claimed. The Factory Reservation ledger already serializes guarded deployments ([deploy-core-factory-stack](https://github.com/YoungMahesh/software-factory/blob/main/.agents/skills/deploy-core-factory-stack/SKILL.md)).

## Merge gate

**Ownership:**

- `implement-work` owns delivery through merging for Complete Pending Work in either phase, an authorized Align Design implementation, and deployment bug fixes during `complete-pending-work` Phase 2 (with `deploy`).
- The coordinator performs that procedure's review and merge portion; writing subagents only prepare PRs.
- The coordinator edits no code, branch or PR itself, so even a one-line review fix goes to a writing child's PREPARE.
- `list-operator-decisions` never merges, opens PRs, deploys, or edits repository code, files, or branches (though it claims items, reconciles, verifies reported-done steps read-only, maintains issues, and updates labels via `reconcile-work-items`).
- A writing child returns a passing writer self-audit or discloses a blocker before review; the self-audit result stays in the handoff delivery result, not a new PR-body section, and does not replace independent review or consume a review round.
- Keep independent review required. The default is one independent focused reviewer who receives the actual diff, agreed scope, acceptance criteria, relevant ADRs and recorded decisions, check evidence, and the blocking-finding definition. Use parallel slice reviewers only for a large PR — multiple independently reviewable slices/subsystems or a diff too large for one reviewer's context — and their reports still form one review round. Use one initial independent review round per PR, then at most two consolidated repair + focused re-review rounds per PR in the same Complete Pending Work or implementation run. Do not routinely defer work to another run.
- Only blocking findings require repair or re-review: correctness, security or privacy, data loss, an accepted ADR or recorded operator decision, or a required check or evidence gate. Record non-blocking findings (wording, style, optional test coverage, incidental cleanup) on the PR or issue; they never block merge or trigger another round.
- After the second repair/re-review round, remaining blocking findings leave the PR open as a rare exception with a concrete blocker; normal work finishes in the same run.
- After a repair or a code-changing sync conflict, focused re-review is changed-hunks-only: check the prior blocking findings and their resolutions, `git diff <last-reviewed-head>..<new-head>`, directly affected callers and tests, and required checks and evidence on the new head. Untouched hunks keep their prior verdict, and a clean sync needs no review. This keeps the one-initial-review and at-most-two consolidated repair + focused re-review round caps, the blocking-only rule and the rare-exception stop unchanged.
- At most two active independent delivery lanes may prepare and review PRs in parallel; each lane owns one independent change set/PR through PREPARE, writer self-audit, review, repair and ready-to-merge, and queued change sets start when a lane frees. Lanes stay independent under the [conflict check](#conflict-check), use isolated worktrees and keep one PR owner per branch.

**Merging:**

- Merge one PR at a time across lanes, newest by `createdAt` first unless a [resolved conflict](#conflict-check) sets another order.
- Follow [`save-changes`](https://github.com/YoungMahesh/software-factory/blob/main/.agents/skills/save-changes/SKILL.md) step 5, which runs `gh pr merge --merge` under the [merge lock](#work-claims).
- Merge only once the coordinator has reviewed the actual diff against its agreed scope and ADRs, required checks pass, blocking review findings are addressed, and no pending operator decision affects the change.
- When `main` moved, a writing child repeats the sync-and-retry rule once as its PREPARE, outside the merge lock. A clean sync needs no review; a conflicting resolution that changes code gets changed-hunks-only focused re-review from the coordinator, not a new full review round, under the re-review rule above. Final required verification on the new head is affected `pnpm check` per [ADR 0187](../adr/0187-developer-checks-and-prepared-test-run-builds.md); `--all` criteria and docs-only reuse follow [`testing.md#verify-and-report`](../reference/testing.md#verify-and-report). The coordinator checks that result before retrying the merge; it never syncs, resolves conflicts or commits the merge itself.

**Sync conflicts:**

- Apply [decision authority](#decision-authority): resolve compatible choices within authorized scope and accepted requirements.
- Abort a merge requiring an operator decision and return it to the caller per [skill handoffs](#skill-handoffs), never a direct question from a subagent.

**When the gate fails or passes:**

- Never ask the user once the merge gate passes.
- Leave a PR open and report the gap when checks are failed/incomplete, an ADR or semantic conflict needs an operator answer, a blocking review finding remains after the two repair/re-review rounds, or an external blocker remains.
- `complete-pending-work` in either phase records new operator requests in item bodies per [Operator requests and list-operator-decisions](#operator-requests-and-list-operator-decisions); Align Design resumes discussion without assuming publication authority.
- A live check blocks the merge only as [Labels and live gates](#labels-and-live-gates) states.

**After the run's final merge,** including bounded repairs, follow `save-changes` step 6 once; do not submit ordinary backlog-run bugs again through Agent Feedback.
