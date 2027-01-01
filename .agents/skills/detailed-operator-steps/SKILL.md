---
name: detailed-operator-steps
description: Confirm manual operator steps with their origin, purpose, compact Mermaid diagram, S1-Sn numbering, concrete verification next steps, shared round cap, and pending state.
---

# Detailed Operator Steps

Own the formatting of manual operator-step confirmations, `S1`–`Sn` numbering, and reply interpretation for the skills that present them.

- The calling skill owns persistence, read-only verification, and every label change.
- This helper grants no authorization, access, verification bypass, or label-editing power.
- Use the plain-chat channel rule owned by [detailed-questions](../detailed-questions/SKILL.md); do not restate that rule here.

## When and how to present

- Present only manual operator steps that satisfy the [ADR 0250](../../../docs/adr/0250-approvals-are-decisions-and-operator-steps-are-the-only-operator-actions.md) capability boundary (steps no agent can perform even when asked: credential entry, interactive sign-in, external account action, or host-only/out-of-band confirmation).
- When called by `list-operator-decisions` (or another multi-round flow), respect the caller's shared 5-prompt-per-round cap (`Q` + `S` ≤ 5) and continue remaining steps into Round 2+ with continuous `S1`–`Sn` numbering.
- Number steps `S1`, `S2`, ... keeping numbering unique across rounds and separate from [detailed-questions](../detailed-questions/SKILL.md)' `Q1`–`Qn` numbering.
- **Round intro:** emit the disclaimer **once** before the first `Sn` block in any round that presents operator steps — stating that replying `yes` saves the completion report with `Action state: pending` until the calling skill (`list-operator-decisions` or `complete-pending-work`) reads and follows [`reconcile-work-items`](../reconcile-work-items/SKILL.md) to verify the recorded evidence read-only (updating labels or closing items only on verified evidence), and that `list-operator-decisions` still implements nothing, merges nothing, and deploys nothing — rather than repeating it inside every step block.
- Follow crisp bullets over paragraphs and standard industry terms ([ADR 0243](../../../docs/adr/0243-one-owner-per-agent-skill-rule-and-mechanical-skill-checks.md) decision 7; [VISION](../../../VISION.md) principle 13).

## Format every operator step

Use this exact six-part order for every step. Separate step blocks with `---`, only between blocks.

1. **Origin:**
   - Name the task, work item, current state, blocking gate, and relevant actions or results.
   - Put supporting links after the explanation.
2. **Why:**
   - Explain why the underlying step itself matters — its purpose and the risk, safety property, or outcome it protects (for example, why an off-host recovery archive must be confirmed before deleting migration code).
   - Do not restate capability-boundary boilerplate inside `Why:` (such as "only the operator can perform this" or "no agent can inspect it"); the [ADR 0250](../../../docs/adr/0250-approvals-are-decisions-and-operator-steps-are-the-only-operator-actions.md) capability boundary is already enforced as the selection filter in `## When and how to present`.
3. **Mermaid diagram:**
   - Include a compact `flowchart TD` showing the observed state, the operator step, and its branch into `yes` (the calling skill's concrete read-only verification next steps via `reconcile-work-items`, matching `5. If you reply yes:`) vs staying pending otherwise.
   - Use solid edges for observed or existing state and dotted edges for proposed or unresolved paths.

   ```mermaid
   flowchart TD
       O["Observed state and blocking gate"] --> S["S1: Manual operator step"]
       S -.->|yes| C["reconcile-work-items (caller): check <target> read-only (or note no automated check)"]
       C -.->|verified| U["Mark Action state: done, update labels, unblock <item or PR>"]
       C -.->|blocked or missing| B["Keep Action state: pending and record gap"]
       S -.->|not done yet| P["Stays pending and blocked"]
   ```

4. **S1 — Descriptive title:**
   - Name the target, exact manual step, preconditions, and completing evidence (no secrets or private details).
   - Phrase the step so replying `yes` or `S1, yes` confirms completion.
5. **If you reply yes:**
   - List the exact, step-specific actions the calling skill (`list-operator-decisions` or `complete-pending-work`) will perform through [`reconcile-work-items`](../reconcile-work-items/SKILL.md) once the report is saved ([ADR 0250](../../../docs/adr/0250-approvals-are-decisions-and-operator-steps-are-the-only-operator-actions.md), [ADR 0254](../../../docs/adr/0254-merge-create-pending-work-into-complete-pending-work.md)):
     - what it checks read-only (honestly state when no automated check exists and it inspects only recorded evidence or the report — never invent commands);
     - which `Action state`, task status, and label updates follow when verified (or if blocked or missing);
     - which caller or phase handles any downstream action (`list-operator-decisions` verifies read-only, updates labels, and closes satisfied items without implementing or deploying; `complete-pending-work` continues `Phase 1` delivery or `Phase 2` with `deploy`);
     - what downstream work, PR, issue, or conditional branch it unblocks (including any prerequisite still gating it).
   - Do not repeat the round-intro disclaimer inside individual step blocks (`## Reading replies` owns keeping `Action state: pending` until read-only verification succeeds via `reconcile-work-items`).
6. **If not done yet / skipped:**
   - State what remains pending and blocked until the step is completed and verified.

## Reading replies

- **`Yes` or `Sn, yes`:** records the operator's completion report only (`Action state: pending`). It never overrides [ADR 0250](../../../docs/adr/0250-approvals-are-decisions-and-operator-steps-are-the-only-operator-actions.md) or [ADR 0254](../../../docs/adr/0254-merge-create-pending-work-into-complete-pending-work.md) and never marks a step verified or done until read-only verification succeeds via [`reconcile-work-items`](../reconcile-work-items/SKILL.md).
- **`Yes, but …`:** records completion with the stated note or variation; restate the note or variation explicitly and keep `Action state: pending`.
- **`Not yet` / `no`:** leaves the step pending and unchanged.
- **Ambiguous or partial reply:** leaves the step pending and unchanged; never infer completion or invent evidence.
- **Missing required evidence:** if a step names required non-secret evidence that a bare `yes` omitted, record the completion claim and explicitly note the missing evidence; never invent it.

## Privacy and secrets

- Include no secret value and no private project or operator detail ([VISION](../../../VISION.md) principle 1).
- Use placeholders or configuration names instead; omit sensitive material and report the omission.
