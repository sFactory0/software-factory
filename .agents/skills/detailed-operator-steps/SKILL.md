---
name: detailed-operator-steps
description: Confirm manual operator steps that no agent can perform with their origin, capability boundary, compact Mermaid diagram, S1-Sn numbering, exact next actions, and pending state.
---

# Detailed Operator Steps

Own the formatting of manual operator-step confirmations, `S1`–`Sn` numbering, and reply interpretation for the skills that present them.

- The calling skill owns persistence, read-only verification, and every label change.
- This helper grants no authorization, access, verification bypass, or label-editing power.
- Use the plain-chat channel rule owned by [detailed-questions](../detailed-questions/SKILL.md); do not restate that rule here.

## When and how to present

- Present only manual operator steps that no agent can perform even when asked ([ADR 0250](../../../docs/adr/0250-approvals-are-decisions-and-operator-steps-are-the-only-operator-actions.md)).
- Present operator steps once in Round 1 when called by a multi-round flow, uncapped and outside [detailed-questions](../detailed-questions/SKILL.md)' 5-question cap.
- Number steps `S1`, `S2`, ... keeping numbering unique across rounds and separate from `detailed-questions`' `Q1`–`Qn` numbering.
- Follow crisp bullets over paragraphs and standard industry terms ([ADR 0243](../../../docs/adr/0243-one-owner-per-agent-skill-rule-and-mechanical-skill-checks.md) decision 7; [VISION](../../../VISION.md) principle 13).

## Format every operator step

Use this exact six-part order for every step. Separate step blocks with `---`, only between blocks.

1. **Origin:**
   - Name the task, work item, current state, blocking gate, and relevant actions or results.
   - Put supporting links after the explanation.
2. **Why:**
   - State why the operator specifically must perform this step.
   - State why no agent can perform it even when asked (for example, an [ADR 0250](../../../docs/adr/0250-approvals-are-decisions-and-operator-steps-are-the-only-operator-actions.md) capability boundary: credential entry, interactive sign-in, external account action, or host-only/out-of-band confirmation).
3. **Mermaid diagram:**
   - Include a compact `flowchart TD` showing the observed state, the operator step, and its branch into `yes` (the agent's exact next action) vs staying pending otherwise.
   - Use solid edges for observed or existing state and dotted edges for proposed or unresolved paths.

   ```mermaid
   flowchart TD
       O["Observed state and blocking gate"] --> S["S1: Manual operator step"]
       S -.->|yes| Y["Record completion report; Action state stays pending"]
       Y -.-> V["Later read-only verification and label update by owner"]
       S -.->|not done yet| P["Stays pending and blocked"]
   ```

4. **S1 — Descriptive title:**
   - Name the target, exact manual step, preconditions, and completing evidence (no secrets or private details).
   - Phrase the step so replying `yes` or `S1, yes` confirms completion.
5. **If you reply yes:**
   - List the exact further actions the agent will take next.
   - Explicitly distinguish recording the completion report now from later read-only verification, label updates, implementation, or deployment ([ADR 0250](../../../docs/adr/0250-approvals-are-decisions-and-operator-steps-are-the-only-operator-actions.md), [ADR 0254](../../../docs/adr/0254-merge-create-pending-work-into-complete-pending-work.md)).
6. **If not done yet / skipped:**
   - State what remains pending and blocked until the step is completed and verified.

## Reading replies

- **`Yes` or `Sn, yes`:** records the operator's completion report only (`Action state: pending`). It never overrides [ADR 0250](../../../docs/adr/0250-approvals-are-decisions-and-operator-steps-are-the-only-operator-actions.md) or [ADR 0254](../../../docs/adr/0254-merge-create-pending-work-into-complete-pending-work.md) and never marks a step verified or done without read-only verification.
- **`Yes, but …`:** records completion with the stated note or variation; restate the note or variation explicitly and keep `Action state: pending`.
- **`Not yet` / `no`:** leaves the step pending and unchanged.
- **Ambiguous or partial reply:** leaves the step pending and unchanged; never infer completion or invent evidence.
- **Missing required evidence:** if a step names required non-secret evidence that a bare `yes` omitted, record the completion claim and explicitly note the missing evidence; never invent it.

## Privacy and secrets

- Include no secret value and no private project or operator detail ([VISION](../../../VISION.md) principle 1).
- Use placeholders or configuration names instead; omit sensitive material and report the omission.
