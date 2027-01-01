---
name: list-operator-decisions
description: Claim open work items in batches of up to 4 grouped items, reconcile requests and verify reported-done steps read-only via reconcile-work-items, collect answers in multi-round detailed-questions chat with per-round saving and label updates, close satisfied items, and release claims once at the end.
disable-model-invocation: true
---

# List Operator Decisions

Claim open work items in batches of at most 4 grouped work items, reconcile pending requests and verify reported-done operator steps read-only through [`reconcile-work-items`](../reconcile-work-items/SKILL.md), present remaining pending operator questions, approvals, and operator steps in multi-round [`detailed-questions`](../detailed-questions/SKILL.md) chat alongside [`detailed-operator-steps`](../detailed-operator-steps/SKILL.md), save clear answers, step reports, and newly raised follow-up blocks after each round, re-reconcile to update labels and maintain issues, and release every claim once at the end.

The shared [pending-work contract](../../../docs/agents/pending-work.md) owns request records, routing, labels, batch rules, work claims, and decision authority; [`reconcile-work-items`](../reconcile-work-items/SKILL.md) owns the ordered per-item reconciliation procedure; this file holds the invocation, claiming/batching loop, chat loop, and this skill's own limits.

## Limits

- This skill is the only operator-facing pending-work skill for answering requests. It asks in multi-round [`detailed-questions`](../detailed-questions/SKILL.md) chat (single owner of unique `Q1`–`Qn` numbering, plain-chat rule, question format, and answer interpretation) and presents pending operator steps via [`detailed-operator-steps`](../detailed-operator-steps/SKILL.md) (single owner of unique `S1`–`Sn` numbering, operator-step confirmation formatting, the once-per-round disclaimer intro, and reply interpretation), coordinating one shared 5-prompt-per-round cap (`Q` + `S` ≤ 5) with no upper cap on rounds across both helpers (`detailed-questions` and its sandbox mirror stay unchanged).
- Per-item request reconciliation (routine `Status: resolved-by-agent` and outdated/waived `Status: obsolete` / `Action state: obsolete`), read-only verification of reported-done operator steps, classification against `main`, newly discovered request recording, issue closure/body rewrite/checklist reconciliation, and state/cause label updates happen strictly by reading and following [`reconcile-work-items`](../reconcile-work-items/SKILL.md) on this run's claimed items and their linked pairs.
- **Preserved non-editing limits:** this skill never edits repository files, code, or branches, never opens pull requests, never merges, never deploys, never files bug issues, never creates decision issues, never runs conflict checks, never runs approved actions, and never performs manual operator steps.
- From chat replies directly, record only clear operator answers or reports from the current run (including an unambiguous conditional answer once in-session investigation confirms its condition). Never write `Status: answered` from inference, never mark an `Sn` step `Action state: done` or `obsolete` directly from an unverified reply, never settle a routine question as `Status: resolved-by-agent` directly from a reply, and never override an accepted ADR.
- Routine pending questions (including routine follow-ups surfaced during chat) are not asked: [`reconcile-work-items`](../reconcile-work-items/SKILL.md) resolves them in place as `Status: resolved-by-agent` with attribution, date, rationale/evidence, and remaining outcomes.
- Never wait, sleep, or poll for future work, and never re-ask skipped/unanswered items or clear declines, items already answered, or items already given one clarifying follow-up round in the same run; the narrow exception is one verification-contradiction follow-up `Q` per contradicted reported-done operator step per run when post-save read-only verification positively contradicts the report, distinct from missing or inconclusive evidence (ambiguous, uncertain, or factual-premise replies trigger one in-session investigation and at most one clarifying follow-up round).
- Follow the delegation rules in [`AGENTS.md`](../../../AGENTS.md). Read-only subagents may run classification inside [`reconcile-work-items`](../reconcile-work-items/SKILL.md); writing subagents are never launched.

## Invocation

- `$list-operator-decisions [count | #<id> ...]` accepts either an optional positive integer `count` OR one or more explicit `#<positive-integer>` GitHub IDs (mutually exclusive).
- On invalid input (non-integer or non-positive `count`, mixed `count` and `#<id>`, duplicate IDs, malformed IDs such as `#0` or `#abc`, repeated `count`, or unknown flags such as `deploy`), print exactly `Usage: list-operator-decisions [count | #<id> ...]` and change nothing.
- **Thread identity and claiming prerequisite:** this skill is **no longer claim-free**. It claims through `sandboxes/scripts/pending_work_claims`, which requires `T3CODE_THREAD_ID` to be set to the calling thread's own valid ID and exits `2` (refused, zero writes) when missing or malformed (external prerequisite `#1085`; stop and report rather than inventing or passing another thread's ID).
- It resolves the target repository from the checkout with `git remote`/`gh repo view` as described in [`issue-tracker.md`](../../../docs/agents/issue-tracker.md) and touches only that repository.
- **Batch cap and loop:** at most **4 grouped work items** per batch (PRs + issues combined; a PR plus its linked open issues is 1 group, and a legacy decision issue plus its open origin is 1 group). Finish all agent-doable work on the current batch (reconcile, verify, present/save, re-reconcile labels/closures, park skipped/declined/unverified items) before claiming or touching the next batch.
  - When `count` is omitted (or `count > 4` and `total_claimed < count`), keep earlier batch claims held until the single final `release-own`, re-scan unclaimed open items for the next batch of `min(4, remaining)` (or `4` when `count` is omitted), and stop immediately on no reply, a clear user stop message, no free matching work, or no durable progress.
  - In targeted `#<id> ...` mode, claim all named IDs fail-all upfront, then process the claimed groups in chunks of at most 4 (no backlog refill).

## Flow

```mermaid
flowchart TD
    A{"Valid args?"} -->|No| U["Print Usage: list-operator-decisions [count | #<id> ...], change nothing"]
    A -->|"Yes: #<id> ..."| T["claim-ids --select open (atomic fail-all upfront)"]
    T -->|"Exit 2 refused or exit 1 nothing claimed"| F["Ask nothing, write nothing; report failing/held IDs"]
    T -->|"Claimed"| CH["Split claimed groups into chunks of <= 4"]
    CH --> R1
    A -->|"Yes: count or omitted"| Q["Scan open items; skip claimed; filter pending requests, oldest first"]
    Q -->|"No free matching items"| Z["Single final release-own (if any) + Step 4 report"]
    Q -->|"Take batch = min(4, remaining) or 4"| CL["claim-ids --select open --ids <batch>"]
    CL -->|"Race held or newly ineligible item"| RF["Re-filter ineligible IDs, report, retry within batch"]
    RF --> CL
    CL -->|"Exit 2 refused or nothing claimed"| Z
    CL -->|"Claimed"| R1["1b. Read and follow reconcile-work-items (pre-presentation)"]
    R1 --> S["2. Present Round N (shared cap Q + S <= 5; Round 2+ recaps earlier answers and step reports)"]
    R1 -->|"0 operator requests left after reconcile"| G["Processed gate: batch complete"]
    S -->|"No reply or clear user stop"| Z
    S -->|"Reply received"| R{"Reply type?"}
    R -->|"Clear answer or report"| D["3. Save clear answers, reports, and clear-answer follow-up blocks in place"]
    R -->|"Skipped/unanswered or clear decline"| K["Leave original block pending; do not re-ask this run"]
    R -->|"Ambiguous, uncertain, or factual premise"| I{"Already clarified once this run?"}
    I -->|Yes| K
    I -->|No| V["Investigate in session (code, ADRs, docs, git history)"]
    V -->|"Confirmed unambiguous conditional reply"| D
    V -->|"Otherwise"| C["Queue clarifying follow-up Q with verified findings (front of Round N+1, no issue write)"]
    C --> P
    D --> R2["3b. Read and follow reconcile-work-items (post-save: labels, verification, closures)"]
    R2 --> X{"Read-only evidence positively contradicts a reported-done step?"}
    X -->|"Yes: queue one verification-contradiction follow-up Q (top priority, Q + S <= 5)"| P{"Follow-ups or queued items left in batch?"}
    X -->|"No (missing or inconclusive keeps pending + recorded gap)"| P
    K --> P
    P -->|"Yes (routine/obsolete filtered out)"| S
    P -->|"No"| G
    G --> M{"More targeted chunks or queue capacity with durable progress?"}
    M -->|"Targeted chunk left"| CH
    M -->|"Queue: count omitted or total_claimed < count"| Q
    M -->|"No (or no durable progress)"| Z
```

## 1. Claim and reconcile a batch

1. Resolve the repository with `gh repo view --json nameWithOwner --jq .nameWithOwner`.
2. Claim the batch before reading bodies for processing or writing anything:
   - **Targeted `#<id> ...`:** strip the leading `#` from each token and run `python3 sandboxes/scripts/pending_work_claims claim-ids --repo <owner/name> --select open --ids <n,...>`. It validates and atomically claims all named IDs fail-all upfront (including linked open origins/PRs in each group). If it exits `2` (`refused`) or exits `1` (`failed`) with nothing claimed, ask nothing and write nothing, reporting each failing/held ID and its reason, then stop. If it exits `1` with partial claims (should not happen on fail-all refusal), report failed items and process only claimed items. Partition the claimed grouped items into chunks of at most 4.
   - **Queue (`count` or omitted):** perform a read-only scan of open issues, open non-draft pull requests targeting `main`, and existing open decision issues. Skip items already carrying `claimed` (report held items without inspecting their bodies). Filter to open work items with at least one pending operator question, approval request, or operator step (a legacy decision issue plus its open origin counts as 1 work item), oldest first (`createdAt`). Take `batch = min(4, remaining)` when `count` is given (where `remaining = count - total_claimed`) or `4` when `count` is omitted; `count` limits grouped work items, never questions. Claim the batch atomically via `python3 sandboxes/scripts/pending_work_claims claim-ids --repo <owner/name> --select open --ids <n,...>`.
     - If `claim-ids` refuses because an item or linked partner became ineligible between scan and claim (held, closed, draft, or non-`main`), re-filter out the ineligible IDs, report them, and retry within the batch using the next oldest matching free items (stopping the batch if none remain, or immediately on `T3CODE_THREAD_ID` refusal).
     - If `claim-ids` exits `2` because `T3CODE_THREAD_ID` is missing or malformed, stop immediately with zero writes and report the refusal.
   - Record every claimed item's number (`kind`: issue or PR) plus its `linked_issues` and `linked_prs` from the `claim-ids` JSON output for the single final `release-own`. Keep all earlier batch claims held across batches until Step 4.
3. **Pre-presentation reconciliation:** read and follow [`reconcile-work-items`](../reconcile-work-items/SKILL.md) on the current batch's claimed items and their linked pairs before extracting prompts for Round N. This resolves routine questions (`Status: resolved-by-agent`), retires outdated/waived requests (`Status: obsolete` / `Action state: obsolete`), verifies reported-done operator steps read-only (`Action state: done` only on verified evidence), classifies against `main`, records any newly discovered operator requests in item bodies, maintains issues/checklists, and recomputes state/cause labels with evidence comments.
4. Extract only the still-pending [operator requests](../../../docs/agents/pending-work.md#operator-requests-and-list-operator-decisions) that remain after reconciliation:
   - **Operator questions:** decision blocks with `Status: pending` reserved to the operator under [decision authority](../../../docs/agents/pending-work.md#decision-authority). Leave `answered`, `resolved-by-agent`, and `obsolete` blocks alone.
   - **Approval requests:** pending [operator actions](../../../docs/agents/pending-work.md#operator-actions) an agent carries out only after operator approval, where no clear `approved` result is recorded. Show the target, exact commands, effect, and how to undo it; mark an irreversible action "Irreversible: cannot be undone". A declined approval stays pending so it is shown again on a later run.
   - **Operator steps:** pending actions (`Action state: pending`) only the operator can perform by hand, such as a sign-in or saving a credential. Include the exact instructions and preconditions.
5. Deduplicate questions shared by several items in the batch: present the canonical block once and name the linked items.
6. If zero pending operator requests remain after pre-presentation reconciliation, skip Step 2–3 for this batch, count any resolutions, obsolescence marks, verifications, closures, body rewrites, checklist ticks, or label updates as durable progress, and advance to the processed gate.

## 2. Ask the operator

- Ask in multi-round [`detailed-questions`](../detailed-questions/SKILL.md) chat. [`detailed-questions`](../detailed-questions/SKILL.md) is the single owner of unique `Q1`–`Qn` numbering across rounds, no upper cap on rounds, plain-chat rule, question format, and answer interpretation; do not duplicate its formatting rules here ([ADR 0243](../../../docs/adr/0243-one-owner-per-agent-skill-rule-and-mechanical-skill-checks.md)).
- Read and follow [`detailed-operator-steps`](../detailed-operator-steps/SKILL.md) for all pending operator steps of the current batch; it is the single owner of `S1`–`Sn` numbering, operator-step confirmation formatting, the once-per-round disclaimer intro, and reply interpretation. Do not duplicate its formatting rules here ([ADR 0243](../../../docs/adr/0243-one-owner-per-agent-skill-rule-and-mechanical-skill-checks.md)).
- Coordinate one shared 5-prompt-per-round cap (`Q` + `S` ≤ 5) across `detailed-questions` and `detailed-operator-steps`, with no upper cap on chat rounds and continuous unique `Q1`–`Qn` and `S1`–`Sn` numbering across all rounds and batches. Operator steps fill remaining round slots and continue into Round 2+. `detailed-questions` and `sandboxes/shared/skills/detailed-questions/SKILL.md` stay unchanged.
- Open Round 2+ with a brief recap of settled answers, step reports, and reconciliation outcomes from earlier rounds. Follow-up questions follow `detailed-questions`' per-question compact Mermaid diagram (solid settled choice leading into dotted new options), with no combined cross-issue diagram and no extra final confirmation round ([ADR 0250](../../../docs/adr/0250-approvals-are-decisions-and-operator-steps-are-the-only-operator-actions.md)).
- **In-session investigation of ambiguous, uncertain, or factual-premise replies:**
  - Before writing to GitHub or ending the round, investigate any ambiguous, uncertain, or factual-premise reply to a pending `Q` or `S` against the codebase, accepted ADRs, docs, and git history (the same grounding step as `align-design`).
  - **Narrow direct-write rule:** proceed to Step 3 directly only when the operator's reply already stated an unambiguous outcome conditional on a discoverable fact and investigation confirms that condition (quote both the operator's conditional reply and the verified repo/ADR/doc evidence). Never mark an `Sn` step `Action state: done` or `obsolete` directly from a reply, never settle a routine question as `Status: resolved-by-agent` directly from a reply, and never override an accepted ADR.
  - **Clarifying follow-up `Q`:** otherwise leave the original `Q`/`S` untouched as `pending` (write no new `Status: pending` block to GitHub) and ask one clarifying follow-up `Q` carrying the verified findings in Round N+1 using `detailed-questions` format.
  - **Single clarification bound:** each ambiguous reply gets at most one clarifying follow-up round in the same run. If Round N+1 is still ambiguous or unanswered, leave the original `Q`/`S` untouched as `pending`, do not loop again on that item, and report the verified findings in Step 4 chat only.
  - **Clarified `Sn` step:** keep `Action state: pending` in chat reply handling (`reconcile-work-items` owns read-only verification and obsolescence marks against verified evidence/waivers per [ADR 0250](../../../docs/adr/0250-approvals-are-decisions-and-operator-steps-are-the-only-operator-actions.md) and [ADR 0254](../../../docs/adr/0254-merge-create-pending-work-into-complete-pending-work.md)). If Round N+1 confirms keeping the step pending, leave it untouched and note it in Step 4; if it clearly answers a waiver/obsolescence `Q`, save that decision note with date and exact quote so post-save `reconcile-work-items` evaluates it against verified evidence/waiver rules.
  - **Verification-contradiction follow-up `Q`s:** when post-save read-only verification positively contradicts a reported-done operator step (Step 3), queue one verification-contradiction follow-up `Q` at top priority in Round N+1 within `Q` + `S` ≤ 5. Use the existing [`detailed-questions`](../detailed-questions/SKILL.md) format (origin with item link, the operator's exact report, the verified contradiction evidence, a compact Mermaid diagram, recommended answer, and consequences; no new question template inside `detailed-questions`). It offers the operator a decision: keep the step pending until actually completed (recommended), correct facts or supply evidence for re-verification, or record an explicit waiver so post-save `reconcile-work-items` can mark the step `Action state: obsolete`. Keep the original action record as the single record with `Action state: pending`; write no new `Status: pending` block and create no new decision issue, and never mark `Action state: done` or `obsolete` directly from chat. Missing or inconclusive evidence never triggers this `Q`; it keeps the present behavior (`Action state: pending`, recorded gap, shown in Round N+1 recap). Enforce at most one contradiction follow-up `Q` per contradicted step per run; an ambiguous, uncertain, or factual-premise reply applies the existing in-session investigation and single-clarification bound, and a still-unanswered or still-ambiguous reply after that bound leaves the step pending and is reported in Step 4 chat only.
- Order prompts in each round up to the shared 5-prompt-per-round cap (`Q` + `S` ≤ 5): follow-up `Q`s first (verification-contradiction follow-up `Q`s queued by post-save read-only verification, clarifying follow-up `Q`s from ambiguous replies, and newly raised follow-up `Q`s from clear answers), then remaining unasked queued `Q`s from the current batch (oldest first), then remaining unasked queued `S`s from the current batch (oldest first).
- Never re-ask items already answered, skipped/unanswered items or clear declines, or items already given one clarifying follow-up round in an earlier round of this run, with the single narrow exception of one verification-contradiction follow-up `Q` per contradicted reported-done operator step per run (see above). Wait for the operator's reply after each round; if the operator does not reply or sends a clear stop message, proceed directly to Step 4 (single final `release-own` and report).
- Include no secret value or private project detail. Use a placeholder or configuration name instead; omit sensitive material and report the omission.

## 3. Record answers, reports, and follow-up blocks, then re-reconcile

Immediately after Round N's reply and before presenting Round N+1:

1. For each clear operator answer to an operator question, update its canonical decision block in place in the item body (or existing decision issue):
   - Change `Status: pending` to `Status: answered`.
   - Preserve the numbered question, origin, Mermaid diagram, recommended answer, consequences, and links.
   - Record the unambiguous answer (or, for a confirmed unambiguous conditional reply, quote both the operator's conditional reply and the verified repo/ADR/doc evidence), the date, and its required outcomes: ADR change, implementation change, both, revert/cleanup, or rejection. Never settle a routine question as `Status: resolved-by-agent` directly from a reply or override an accepted ADR.
   - Never create a separate answer issue.
2. For each clear approval or rejection of an approval request, update its action record in the item body:
   - Add `Result: approved` or `Result: declined`, with the date and the operator's exact scope (target and effect).
   - Keep `Action state: pending`. Approval covers only the named target and effect; if an approval's final target or effect still depends on an open follow-up question, keep the approval `pending` until that follow-up is settled.
3. For each operator report that a step is done, add the operator's report, date, and observed evidence to the action record in the item body while keeping `Action state: pending` until post-save `reconcile-work-items` checks recorded evidence read-only. Follow `detailed-operator-steps`' reply rules: restate any `Yes, but …` note or variation, record any missing required non-secret evidence explicitly without inventing it, and leave ambiguous or partial replies pending. For a clarified `Sn` step, keep `Action state: pending` during reply recording: if Round N+1 confirms keeping it pending, leave it untouched and note it in Step 4; if it clearly answers a waiver/obsolescence `Q`, save that decision note with date and exact quote for post-save `reconcile-work-items`.
4. **Verification-contradiction replies:** for a clear answer to a verification-contradiction follow-up `Q`, save it as a decision/waiver note with the date and exact quote in the action record while keeping `Action state: pending`; never mark `Action state: done` or `obsolete` directly from chat. Post-save `reconcile-work-items` evaluates that note against verified evidence/waiver rules: corrected facts or evidence can let it mark `Action state: done`, a clear waiver can mark it `Action state: obsolete`, and otherwise it stays `pending`. If the reply is ambiguous, uncertain, or factual-premise, apply the Step 2 in-session investigation and single-clarification bound; if unanswered or still ambiguous after the bound, do not loop: leave `Action state: pending` and report in Step 4 chat only.
5. **Follow-up question blocks (narrow exception to "never create a second record"):** record each newly raised follow-up operator question from Round N's **clear** answers (whether about to be asked in Round N+1 or left unanswered/ambiguous after its round) as a new `Status: pending` canonical decision block in the **same originating item body**, linked to its parent question. Never create a new decision issue. Update that follow-up block in place to `Status: answered` if clearly answered in a later round. (Do not write a new `Status: pending` block for a clarifying follow-up `Q` raised by an ambiguous reply — see item 6; a verification-contradiction follow-up `Q` is governed by item 4.)
6. For unconfirmed ambiguous, uncertain, partial, or missing replies (including a clarifying follow-up `Q` left unanswered or still ambiguous in Round N+1), leave the original block or action untouched as `pending`: do not record the ambiguous reply, do not create a new `Status: pending` follow-up block, and record nothing inferred. Summarize the verified findings in the Step 4 chat report only. Skipped/unanswered items and clear declines stay untouched.
7. **Post-save reconciliation:** immediately after saving Round N's changes (and before presenting Round N+1's newly raised follow-up `Q`s), read and follow [`reconcile-work-items`](../reconcile-work-items/SKILL.md) on the affected items and their linked pairs to:
   - resolve any routine newly raised follow-up questions in place as `Status: resolved-by-agent` and mark any outdated/waived requests `Status: obsolete` or `Action state: obsolete` (filtering them out before Round N+1);
   - verify newly reported-done operator steps read-only (`Action state: done` only on verified evidence; otherwise keep `Action state: pending` and `needs-operator` and record the gap); when read-only evidence positively contradicts a completion report (distinct from missing or inconclusive evidence), queue one verification-contradiction follow-up `Q` for that contradicted step per run at top priority in Round N+1 within `Q` + `S` ≤ 5, keeping the original action record as the single record with `Action state: pending` and no new `Status: pending` block, while missing or inconclusive evidence keeps the present behavior (pending, recorded gap, shown in Round N+1 recap);
   - maintain issues (close fully satisfied items with no open live checks or remaining gates, rewrite partly outdated bodies, tick/annotate verified ordinary checklists);
   - recompute workflow labels (`ready-for-agent` when a part is startable, omitted when nothing can start, plus cause labels `needs-operator`, `approved-action-pending` when an approval is `Result: approved` with no follow-up gating its scope, `waiting-on-issue`, `waiting-for-deployment` — never clear `waiting-for-deployment` from `list-operator-decisions`) with evidence comments.
8. **Processed gate and multi-batch loop:** once no Round N+1 prompts remain in the current batch, verify every item in the batch is reconciled, verified, labeled, closed if satisfied, or parked with updated labels and recorded gates if skipped/declined/unverified. Only then:
   - In **targeted `#<id>` mode:** proceed to the next claimed chunk of up to 4 (if any), else Step 4.
   - In **queue mode (`count` omitted, or `count > 4` and `total_claimed < count`):** if the batch made durable progress (at least one answer/report saved, routine resolution, obsolescence mark, verified step, closure, body rewrite, checklist tick, or label change — unchanged pending items with no replies are not durable progress), keep all earlier batch claims held and return to Step 1 to re-scan unclaimed open items for the next batch of up to 4 (or `min(4, remaining)`). Otherwise stop and proceed to Step 4.
9. If the operator does not reply to Round N+1 (or sends a clear stop message), do not start another batch: leave Rounds 1..N's saved answers, post-save label/maintenance updates, and clear-answer `Status: pending` follow-up blocks persisted on GitHub, leave any unanswered clarifying follow-up `Q`'s original block untouched with verified findings for Step 4 chat only, and proceed directly to Step 4.

## 4. Release claims and report

Run **once** at the end of the invocation across all batches and rounds:

1. **Single final claim release:** run `python3 sandboxes/scripts/pending_work_claims release-own --repo <owner/name> --issues <n,...> --prs <n,...>`, passing every claimed item's number under `--issues` or `--prs` by its `kind`, plus its `linked_issues` under `--issues` and `linked_prs` under `--prs` from every `claim-ids` JSON output in this run. Report any item the helper keeps or fails to release.
2. **Report:**
   - the repository and selection mode (`all`, `count`, or `#<id>`);
   - batches run, claimed items, held/skipped items (without inspecting bodies), and any failing/refused IDs with reasons;
   - open items scanned and matched;
   - requests presented (questions, approvals, and operator steps, with item links) and rounds held;
   - reconciled requests (`Status: resolved-by-agent`, `Status: obsolete`, `Action state: obsolete`), and operator steps verified `done` vs kept `pending`, distinguishing evidence that contradicts the report from missing or inconclusive evidence (with read-only evidence or recorded gaps);
   - answers, approval results, step reports, and newly saved follow-up blocks left open or ambiguous;
   - verification-contradiction follow-up `Q`s queued per contradicted step, their saved decision/waiver notes, and any unresolved after the single clarification bound;
   - verified findings from in-session investigation for any ambiguous, uncertain, or factual-premise reply left unresolved or unanswered after clarification (chat only, not written to GitHub);
   - closed items, rewritten bodies, checklist items ticked/annotated, and state/cause label changes (including linked pairs and evidence comments);
   - released claims (and any item kept or failed to release);
   - confirmation that no repository files, code, branches, PRs, merges, deploys, bug issues, decision issues, conflict checks, approved actions, or manual operator steps were performed.

Then stop. The operator's next `complete-pending-work` run consumes settled outcomes, implements startable work, and (with `deploy`) runs approved actions and deployment verification.
