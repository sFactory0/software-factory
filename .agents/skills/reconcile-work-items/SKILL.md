---
name: reconcile-work-items
description: Reconcile caller-claimed GitHub work items and their linked pairs by investigating pending operator requests, verifying reported-done operator steps read-only, classifying against main, recording new requests in item bodies, maintaining issues and checklists, and recomputing state and cause labels.
---

# Reconcile Work Items

Single owner of the ordered per-item reconciliation procedure shared by [`list-operator-decisions`](../list-operator-decisions/SKILL.md) and [`complete-pending-work`](../complete-pending-work/SKILL.md) ([ADR 0243](../../../docs/adr/0243-one-owner-per-agent-skill-rule-and-mechanical-skill-checks.md)). Policy definitions live in the shared [pending-work contract](../../../docs/agents/pending-work.md); this skill links to them instead of duplicating them.

- Factory-repo only and model-invocable: no `agents/openai.yaml`, no `sandboxes/shared/skills/` mirror, and no `app-template/skills.json` entry.
- Scope is strictly the caller's already-claimed work items and their linked pairs (plus directly linked legacy decision issues or origins holding a canonical block). Never claim, scan the backlog, edit repository files or branches, open PRs, merge, deploy, file bug issues, perform operator steps, run approved actions, or ask the operator.
- Callers supply the verified target repository, claimed item IDs and linked pairs, current run context (including whether answers/reports were just saved, whether Phase 1 code failed to merge, or whether Phase 2 ran a rollout or action), and attribution for recorded resolutions.
- Preserve every original decision block, action record, and real operator answer or rejection. Never delete history, never write `Status: answered`, never infer an operator answer, and never override an accepted ADR.
- Include no secret values or private project/operator details; use placeholders or configuration names and report omissions ([VISION](../../../VISION.md) principle 1).

## Flow

```mermaid
flowchart TD
    A["Caller-claimed items and linked pairs"] --> B["1. Reconcile pending operator requests"]
    B --> C["2. Verify reported-done operator steps read-only"]
    C --> D["3. Classify against main (read-only subagent)"]
    D --> E["4. Record newly discovered operator requests in item bodies"]
    E --> F{"5. Issue maintenance verdict"}
    F -->|"All requirements, decisions, and checks satisfied or obsolete"| G["Comment evidence and close"]
    F -->|"Partly fixed or outdated"| H["Rewrite remaining scope + Completed / outdated; keep decision records"]
    F -->|"Checklist item verified on origin/main"| I["Tick - [x] with merged PR and SHA (never live checks)"]
    F -->|"Unchanged or uncertain"| J["Leave body intact"]
    G --> K["6. Recompute state and cause labels + evidence comment"]
    H --> K
    I --> K
    J --> K
    K --> L["Return structured reconciliation report to caller"]
```

## Procedure

Run steps 1–6 in order for each caller-claimed work item and its linked pair. When a caller re-runs this procedure immediately after saving chat replies (`list-operator-decisions`), focus on updated request blocks, newly reported steps, new follow-up blocks, and resulting maintenance and label changes without redoing unaffected classification.

### 1. Reconcile pending operator requests

Apply [recorded answers, operator requests, and routing](../../../docs/agents/pending-work.md#recorded-answers-operator-requests-and-routing) and [decision authority](../../../docs/agents/pending-work.md#decision-authority) ([ADR 0236](../../../docs/adr/0236-routine-engineering-decisions-belong-to-agents.md)) to all three request kinds — questions, approvals, and operator steps — against current code, docs, accepted ADRs, git history, and linked records.

- **Routine questions:** resolve in place as `Status: resolved-by-agent` with the chosen outcome, resolving agent/run attribution, date, brief rationale/evidence, and remaining required outcomes. Never write `Status: answered`.
- **Outdated, no-longer-relevant, or waived requests:** mark in place with date, attribution, and verified evidence (or a recorded operator waiver quoting the answer):
  - questions -> `Status: obsolete`;
  - approvals and operator steps -> `Action state: obsolete`.
- **Real operator answers and rejections:** preserve unchanged and convert settled answers into required outcomes. For an approval whose final target and effect are settled, keep `Result: approved` or `Result: declined` with date and scope (keeping `pending` when an open follow-up still gates target or effect).
- **Uncertain or unverifiable requests:** leave `pending` and unchanged; never infer an operator answer, guess, or override an accepted ADR.
- **Deduplicate:** keep legacy decision issues and open origins aligned as one work item, reusing canonical blocks rather than duplicating them.

### 2. Verify reported-done operator steps read-only

Apply [operator actions](../../../docs/agents/pending-work.md#operator-actions) ([ADR 0250](../../../docs/adr/0250-approvals-are-decisions-and-operator-steps-are-the-only-operator-actions.md)).

- Inspect recorded evidence for each pending operator step with a completion report using read-only checks only. Never perform the step or mutate target state.
- Classify each reported-done step as verified, positively contradicted (read-only evidence shows the reported completion does not hold), missing evidence, or inconclusive; only verified evidence sets `Action state: done`.
- Mark `Action state: done` (with date, attribution, and verified evidence) **only** when read-only evidence confirms completion.
- When no automated check exists, or evidence is missing or inconclusive, keep `Action state: pending` and `needs-operator`, and record the exact gap without inventing commands or evidence.
- When read-only evidence positively contradicts the completion report (distinct from missing or inconclusive evidence), keep `Action state: pending` and `needs-operator`, record the exact contradiction and gap without inventing commands or evidence, and mark the step as contradicted in the report so `list-operator-decisions` can queue its one verification-contradiction follow-up `Q`.
- Keep `Action state: pending` for unreported steps and for steps whose only update is a note or partial reply.

### 3. Classify against `main`

Dispatch a read-only subagent per item following the shared [classification brief](../../../docs/agents/pending-work.md#classification-brief) and [`AGENTS.md`](../../../AGENTS.md) delegation rules.

- Verify ordinary code status against `main` only (never scan merged PRs for ordinary classification); include existing decision blocks, action records, and settled answers.
- Return a compact triage report naming: startable parts, settled work with evidence, routine choices with rationale/evidence, remaining operator decisions/approvals/steps, non-decision blockers, live checks, and classified defects for the caller's [bug-filing gate](../../../docs/agents/pending-work.md#bugs-found-during-the-run).
- Reuse an unchanged pending operator request's classification without redoing it when nothing relevant changed.

### 4. Record newly discovered operator requests

Apply [operator requests and list-operator-decisions](../../../docs/agents/pending-work.md#operator-requests-and-list-operator-decisions) and [operator actions](../../../docs/agents/pending-work.md#operator-actions).

- Record each newly discovered operator question, approval request, or operator step as a canonical `Status: pending` decision block or `### Action <k>` record (`Action state: pending`) in the body of the item it gates. Never create a new separate decision issue.
- Reuse an existing matching block or action record instead of duplicating it; preserve action and task numbers.
- Do not write a new `Status: pending` block for a clarifying follow-up question arising from an ambiguous chat reply (that rule stays owned by `list-operator-decisions`).
- For conflicts needing the operator (from `complete-pending-work`), record one canonical block in one affected item body with `Originating PR:`/`Originating issue:` fields and link to it from the other affected items.

### 5. Issue maintenance

Apply [issue maintenance](../../../docs/agents/pending-work.md#issue-maintenance) and [`issue-tracker.md`](../../../docs/agents/issue-tracker.md) ([ADR 0249](../../../docs/adr/0249-post-merge-checks-stay-on-their-issues-and-labels-have-categories.md)).

- **Fully fixed, outdated, or resolved:** post one comment citing verified evidence (current `main` code/docs, accepted ADR amendment, merged PR, or settled/obsolete records), then close the issue. Never rewrite the body first. Never close an item that still has open live checks, open required decisions/approvals/steps, or remaining unverified outcomes.
- **Partly fixed or outdated:** rewrite the active body to the remaining requested behavior with a short `Completed / outdated` section citing each finished or obsolete item and its evidence/link. Preserve still-relevant rationale and every recorded decision/action block. Leave the issue open.
- **Ordinary checklist reconciliation:** tick `- [ ]` to `- [x]` and annotate `(merged #<PR>, <sha>)` only when `origin/main` verifies the item with its merged PR and delivering commit SHA. Never tick a live checklist item from merge evidence alone, never treat a PR body or follow-up decision body as an issue checklist, and preserve all other author text.
- **Uncertain verdict:** never close, rewrite, or tick from uncertain evidence.
- **Existing decision issues:** close only once no block is `pending` and every `answered`/`resolved-by-agent` outcome has merged, verified, or been rejected with nothing remaining (`obsolete` blocks carry no remaining outcome).

### 6. Label reconciliation

Recompute labels on every affected item and its linked pair per [labels and live gates](../../../docs/agents/pending-work.md#labels-and-live-gates) and [`triage-labels.md`](../../../docs/agents/triage-labels.md).

- **Status label** (`ready-for-agent`), shared by linked PR/issue pairs: apply `ready-for-agent` whenever an agent can start at least one part of either item; omit it when nothing can start (leaving only the applicable cause label(s)).
- **Cause labels** (apply whenever the gate holds, clear once gone; may sit beside `ready-for-agent` or stand alone when nothing can start):
  - `needs-operator`: hold while any operator decision, unanswered/declined approval, or operator step (`Action state: pending`) remains open; clear only once every decision is `answered`, `resolved-by-agent`, or `obsolete` (with no open follow-up gating an approval's target/effect) and read-only verification leaves no pending operator step (all `done` or `obsolete`).
  - `approved-action-pending`: apply when an approval is recorded as `Result: approved` with `Action state: pending` and no open follow-up gates its scope; clear when the action is `done` or `obsolete`. A failed action keeps `approved-action-pending` for retry.
  - `waiting-on-issue`: hold while an open native blocker (`blocked_by` or `Blocked by: #<n>`) or remaining scope routed to an open origin issue gates any required part; clear when no dependency or routed-scope gate remains.
  - `waiting-for-deployment`: issues only; hold when a required part waits for a Phase 2 deployment (`complete-pending-work` with `deploy`) or when required Phase 1 code failed to merge; clear after the caller confirms Phase 2 rollout ran or failed with a recorded blocker (never clear it from `list-operator-decisions`).
- **Evidence comment:** post a concise evidence comment on each item whose labels change, citing the body state or verified evidence that drove the change.
- **Process marker:** never alter `claimed`; claim lifecycle stays with the caller.

## Output

Return a compact per-item report to the caller covering:

- resolved-by-agent questions, obsolete questions/actions/steps, and preserved operator answers/rejections;
- operator steps verified `done` vs kept `pending` (with exact read-only evidence or recorded gap), explicitly distinguishing contradicted reports from missing or inconclusive evidence;
- classification summary (startable parts, blockers, live checks, defects for caller's bug-filing gate, and newly recorded requests);
- closed items, rewritten bodies, checklist items ticked/annotated, and skipped/uncertain items;
- label additions/removals (with state, causes, linked-pair updates, and evidence comment links).
