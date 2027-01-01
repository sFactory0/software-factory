---
name: list-operator-decisions
description: List pending operator questions, approvals, and operator steps from open work items (all, oldest count, or explicit #<id> items), collect answers in multi-round detailed-questions chat with per-round saving in item bodies, and keep all non-editing limits.
disable-model-invocation: true
---

# List Operator Decisions

Scan the open work items in one repository (all matching items, the oldest `count` matching items, or explicitly named `#<id>` items), present pending operator questions, approval requests, and operator steps across multi-round [`detailed-questions`](../detailed-questions/SKILL.md) chat, and save clear answers, step reports, and newly raised follow-up questions in the item bodies after each round. The next [`complete-pending-work`](https://github.com/YoungMahesh/software-factory/blob/main/.agents/skills/complete-pending-work/SKILL.md) run verifies reported-done operator steps, updates labels, and continues the work.

The shared [pending-work contract](../../../docs/agents/pending-work.md) owns request records, routing, labels, and decision authority; this file holds the invocation, the steps, and this skill's own limits.

## Limits

- This skill is the only operator-facing pending-work skill for answering requests. It asks in multi-round [`detailed-questions`](../detailed-questions/SKILL.md) chat (which owns unique `Q1`–`Qn` numbering, plain-chat rule, question format, and answer interpretation) and presents pending operator steps via [`detailed-operator-steps`](../detailed-operator-steps/SKILL.md) (which owns unique `S1`–`Sn` numbering, operator-step confirmation formatting, the once-per-round report-only intro, and reply interpretation), coordinating one shared 5-prompt-per-round cap (`Q` + `S` ≤ 5) with no upper cap on rounds across both helpers (`detailed-questions` and its sandbox mirror stay unchanged), and records clear answers and reports in the item bodies after each round (plus newly raised follow-up `Status: pending` blocks in the same originating item body).
- It changes no labels, verifies nothing, implements nothing, runs no action, creates or closes nothing, ticks no checklists, opens no pull requests, changes no repository files or branches, and never merges or deploys.
- It records only clear operator answers or reports from the current run (including an unambiguous conditional answer once in-session investigation confirms its condition; never infer an answer, resolve a routine question as `Status: resolved-by-agent`, mark an `Sn` step `Action state: done` or `obsolete`, or override an accepted ADR). Unresolved ambiguous, uncertain, or partial replies leave the affected request pending and unchanged.
- Routine questions are not operator requests. Report any routine pending question (including any routine follow-up surfaced during chat) for `complete-pending-work` to resolve; do not ask it.
- It is claim-free: it never calls `pending_work_claims` or holds claims while waiting on chat replies.
- Follow the delegation rules in [`AGENTS.md`](../../../AGENTS.md). Read open items and bodies; do not change code or labels.

## Invocation

- `$list-operator-decisions [count | #<id> ...]` accepts either an optional positive integer `count` OR one or more explicit `#<positive-integer>` GitHub IDs (mutually exclusive).
- On invalid input (non-integer or non-positive `count`, mixed `count` and `#<id>`, duplicate IDs, malformed IDs such as `#0` or `#abc`, repeated `count`, or unknown flags such as `deploy`), print exactly `Usage: list-operator-decisions [count | #<id> ...]` and change nothing.
- This skill stays claim-free: it never calls `pending_work_claims` or holds claims while waiting on chat replies.
- It resolves the target repository from the checkout with `git remote`/`gh repo view` as described in [`issue-tracker.md`](../../../docs/agents/issue-tracker.md) and scans only that repository.
- Every invocation is one bounded pass: a single bounded initial scan of open issues and open non-draft pull requests targeting `main`, followed by multi-round chat for that fixed initial selection. It never repeats automatically: no GitHub re-scan, no polling, no waiting or sleeping, and no re-asking skipped/unanswered items or clear declines in the same run (ambiguous, uncertain, or factual-premise replies trigger one in-session investigation and at most one clarifying follow-up round).

## Flow

```mermaid
flowchart TD
    A{"Valid args?"} -->|No| U["Print Usage: list-operator-decisions [count | #<id> ...], change nothing"]
    A -->|"Yes: #<id> ..."| T["Pre-check every requested ID (fail-all)"]
    T -->|Any fails| F["Ask nothing, write nothing; report failing IDs"]
    T -->|All valid| B["1. Read selected open items and extract pending requests"]
    A -->|"Yes: count or omitted"| Q["Single read-only scan; filter pending, then oldest count or all"]
    Q --> B
    B --> S["2. Present Round N (shared cap Q + S <= 5 across detailed-questions and detailed-operator-steps; Round 2+ recaps earlier answers and step reports)"]
    S -->|"No reply"| E["4. Report saved, pending, follow-up, routine items, and unresolved findings; stop"]
    S -->|"Reply received"| R{"Reply type?"}
    R -->|"Clear answer or report"| D["3. Save clear answers, reports, and new pending follow-up blocks in place"]
    R -->|"Skipped/unanswered or clear decline"| K["Leave original block pending; do not re-ask this run"]
    R -->|"Ambiguous, uncertain, or factual premise"| I{"Already clarified once this run?"}
    I -->|Yes| K
    I -->|No| V["Investigate in session (code, ADRs, docs, git history)"]
    V -->|"Confirmed unambiguous conditional reply"| D
    V -->|"Otherwise"| C["Queue clarifying follow-up Q with verified findings (front of Round N+1, no issue write)"]
    C --> P
    D --> P{"Follow-ups or queued items left?"}
    K --> P
    P -->|"Yes (routine follow-ups filtered out)"| S
    P -->|"No"| E
```

## 1. Collect pending operator requests

1. Resolve the repository with `gh repo view --json nameWithOwner --jq .nameWithOwner`.
2. Apply the selection mode before asking or writing anything:
   - **Targeted `#<id> ...`:** run a fail-all pre-check across every requested ID before asking or writing anything. If any ID is missing, closed, a draft PR, or a non-`main` PR, ask nothing, write nothing, and report each failing ID with its reason. Include any directly linked open origin or legacy decision issue holding a canonical block for a named item as read-only context only.
   - **Queue (`count` or omitted):** perform a single read-only scan of open issues, open non-draft pull requests targeting `main`, and existing open decision issues (including bodies and labels). Filter to open work items with at least one pending operator question, approval request, or operator step first — skipping routine-only pending items and listing them in the final report for `complete-pending-work`. Then take the oldest `count` matching work items (a legacy decision issue plus its open origin counts as 1 work item) when `count` is given, or all matching items when omitted. `count` limits work items, never questions.
3. Extract only the pending [operator requests](../../../docs/agents/pending-work.md#operator-requests-and-list-operator-decisions):
   - **Operator questions:** decision blocks with `Status: pending` that are reserved to the operator under [decision authority](../../../docs/agents/pending-work.md#decision-authority). Leave questions settled as `answered` or `resolved-by-agent` alone.
   - **Approval requests:** pending [operator actions](../../../docs/agents/pending-work.md#operator-actions) that an agent carries out only after the operator approves, where no clear `approved` result is recorded. Show the target, exact commands, effect, and how to undo it; mark an irreversible action "Irreversible: cannot be undone". A declined approval stays pending so it is shown again on the next run.
   - **Operator steps:** pending actions only the operator can perform by hand, such as a sign-in or saving a credential. Include the exact instructions and preconditions.
4. Skip routine choices, already answered decisions, approved actions waiting for `complete-pending-work`, and completed or obsolete actions. If a pending question is actually routine, do not ask it; list it in the final report for `complete-pending-work`.
5. Deduplicate questions shared by several items: present the canonical block once and name the linked items.

## 2. Ask the operator

- Ask in multi-round [`detailed-questions`](../detailed-questions/SKILL.md) chat. [`detailed-questions`](../detailed-questions/SKILL.md) is the single owner of unique `Q1`–`Qn` numbering across rounds, no upper cap on rounds, plain-chat rule, question format, and answer interpretation; do not duplicate its formatting rules here ([ADR 0243](../../../docs/adr/0243-one-owner-per-agent-skill-rule-and-mechanical-skill-checks.md)).
- Read and follow [`detailed-operator-steps`](../detailed-operator-steps/SKILL.md) for all pending operator steps of the selected items; it is the single owner of `S1`–`Sn` numbering, operator-step confirmation formatting, the once-per-round report-only intro, and reply interpretation. Do not duplicate its formatting rules here ([ADR 0243](../../../docs/adr/0243-one-owner-per-agent-skill-rule-and-mechanical-skill-checks.md)).
- Coordinate one shared 5-prompt-per-round cap (`Q` + `S` ≤ 5) across `detailed-questions` and `detailed-operator-steps`, with no upper cap on chat rounds and continuous unique `Q1`–`Qn` and `S1`–`Sn` numbering across rounds. Operator steps fill remaining round slots and continue into Round 2+ rather than being restricted to one round. `detailed-questions` (and its sandbox mirror `sandboxes/shared/skills/detailed-questions/SKILL.md`) stay unchanged.
- Open Round 2+ with a brief recap of settled answers and step reports from earlier rounds. Follow-up questions follow `detailed-questions`' per-question compact Mermaid diagram (solid settled choice leading into dotted new options), with no combined cross-issue diagram and no extra final confirmation round ([ADR 0250](../../../docs/adr/0250-approvals-are-decisions-and-operator-steps-are-the-only-operator-actions.md)).
- **In-session investigation of ambiguous, uncertain, or factual-premise replies:**
  - Before writing to GitHub or ending the round, investigate any ambiguous, uncertain, or factual-premise reply to a pending `Q` or `S` against the codebase, accepted ADRs, docs, and git history (the same grounding step as `align-design`), rather than silently leaving it untouched for `complete-pending-work`.
  - **Narrow direct-write rule:** proceed to Step 3 directly only when the operator's reply already stated an unambiguous outcome conditional on a discoverable fact and investigation confirms that condition (quote both the operator's conditional reply and the verified repo/ADR/doc evidence). Never mark an `Sn` step `Action state: done` or `obsolete`, never settle a routine question as `Status: resolved-by-agent`, and never override an accepted ADR.
  - **Clarifying follow-up `Q`:** otherwise leave the original `Q`/`S` untouched as `pending` (write no new `Status: pending` block to GitHub) and ask one clarifying follow-up `Q` carrying the verified findings in Round N+1 using `detailed-questions` format.
  - **Single clarification bound:** each ambiguous reply gets at most one clarifying follow-up round in the same run. If Round N+1 is still ambiguous or unanswered, leave the original `Q`/`S` untouched as `pending`, do not loop again on that item, and report the verified findings in Step 4 chat only.
  - **Clarified `Sn` step:** keep `Action state: pending` in all cases (`complete-pending-work` remains sole verifier and label owner per [ADR 0250](../../../docs/adr/0250-approvals-are-decisions-and-operator-steps-are-the-only-operator-actions.md) and [ADR 0254](../../../docs/adr/0254-merge-create-pending-work-into-complete-pending-work.md)). If Round N+1 confirms keeping the step pending, leave it untouched and note it in Step 4; if it clearly answers a waiver/obsolescence `Q`, save that decision note with date and exact quote while leaving `Action state: pending` for `complete-pending-work`.
- Before asking Round N+1, investigate discoverable facts and filter out routine follow-up questions under [decision authority](../../../docs/agents/pending-work.md#decision-authority) ([ADR 0236](../../../docs/adr/0236-routine-engineering-decisions-belong-to-agents.md)); note them in the final report for `complete-pending-work`.
- Order prompts in each round up to the shared 5-prompt-per-round cap (`Q` + `S` ≤ 5): follow-up `Q`s (clarifying follow-up `Q`s from ambiguous replies and newly raised follow-up `Q`s from clear answers) first, then remaining unasked queued `Q`s from the initial scan (oldest first), then remaining unasked queued `S`s (oldest first).
- Never re-ask items already answered, clearly declined, skipped/unanswered, or already given one clarifying follow-up round in an earlier round of this run. Wait for the operator's reply after each round; if the operator does not reply to Round N+1, proceed directly to Step 4.
- Include no secret value or private project detail. Use a placeholder or configuration name instead; omit sensitive material and report the omission.

## 3. Record answers, reports, and follow-up blocks

Immediately after Round N's reply and before presenting Round N+1:

1. For each clear operator answer to an operator question, update its canonical decision block in place in the item body (or existing decision issue):
   - Change `Status: pending` to `Status: answered`.
   - Preserve the numbered question, origin, Mermaid diagram, recommended answer, consequences, and links.
   - Record the unambiguous answer (or, for a confirmed unambiguous conditional reply, quote both the operator's conditional reply and the verified repo/ADR/doc evidence), the date, and its required outcomes: ADR change, implementation change, both, revert/cleanup, or rejection. Never settle a routine question as `Status: resolved-by-agent` or override an accepted ADR.
   - Never create a separate answer issue.
2. For each clear approval or rejection of an approval request, update its action record in the item body:
   - Add `Result: approved` or `Result: declined`, with the date and the operator's exact scope (target and effect).
   - Keep `Action state: pending`; only the next `complete-pending-work` run sets `approved-action-pending` or executes the action.
   - Approval covers only the named target and effect. If an approval's final target or effect still depends on a follow-up question, keep the approval `pending` until that follow-up is settled.
3. For each operator report that a step is done, add the operator's report, date, and observed evidence to the action record in the item body while keeping `Action state: pending`. Never mark `Action state: done` or `obsolete`; `complete-pending-work` verifies the report read-only and records completion. Follow `detailed-operator-steps`' reply rules: restate any `Yes, but …` note or variation, record any missing required non-secret evidence explicitly without inventing it, and leave ambiguous or partial replies pending. For a clarified `Sn` step, keep `Action state: pending` in all cases: if Round N+1 confirms keeping it pending, leave it untouched and note it in Step 4; if it clearly answers a waiver/obsolescence `Q`, save that decision note with date and exact quote while leaving `Action state: pending` for `complete-pending-work`.
4. **Follow-up question blocks (narrow exception to "never create a second record"):** record each newly raised follow-up operator question from Round N's **clear** answers (whether about to be asked in Round N+1 or left unanswered/ambiguous after its round) as a new `Status: pending` canonical decision block in the **same originating item body**, linked to its parent question. Never create a new decision issue. Update that follow-up block in place to `Status: answered` if clearly answered in a later round. (By contrast, do not write a new `Status: pending` block for a clarifying follow-up `Q` raised by an ambiguous reply; see item 5.)
5. For unconfirmed ambiguous, uncertain, partial, or missing replies (including a clarifying follow-up `Q` left unanswered or still ambiguous in Round N+1), leave the original block or action untouched as `pending`: do not record the ambiguous reply, do not create a new `Status: pending` follow-up block, and record nothing inferred. Summarize the verified findings in the Step 4 chat report only. Skipped/unanswered items and clear declines stay untouched.
6. Change no labels, other comments (other than the updated body blocks), checklist items, or unrelated text.
7. If the operator does not reply to Round N+1, proceed directly to Step 4: Rounds 1..N's clear answers (and confirmed conditional answers) and all clear-answer `Status: pending` follow-up blocks remain saved on GitHub so `complete-pending-work` can act on any unblocked partial work while keeping `needs-operator-decision` for pending blocks; any unanswered clarifying follow-up `Q` leaves its original block untouched as `pending` with its verified findings reported in Step 4.

## 4. Report

Report:
- the repository and selection mode (`all`, `count`, or `#<id>`);
- open items scanned and matched (plus any failing targeted IDs and reasons when refused);
- requests presented (questions, approvals, and operator steps, with item links) and rounds held;
- answers and reports saved;
- pending and newly saved follow-up blocks left open or ambiguous;
- verified findings from in-session investigation for any ambiguous, uncertain, or factual-premise reply left unresolved or unanswered after clarification (chat only, not written to GitHub);
- routine pending questions (including routine follow-ups) returned for `complete-pending-work`;
- confirmation that no labels, code, actions, or verification changed.

Then stop. The operator's next `complete-pending-work` run consumes the recorded answers, verifies reported-done operator steps read-only, recomputes labels, and continues the work.
