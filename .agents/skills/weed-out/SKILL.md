---
name: weed-out
description: Analyze dead code, low-value tests, unnecessary abstractions, and outdated or conflicting ADRs, then align on a cleanup plan.
disable-model-invocation: true
---

# Weed Out

Analyze removals and behavior-preserving consolidations, align on a cleanup plan, and wait for a separate execution request before editing files. Include ADR cleanup so agents receive consistent, useful architectural guidance.

## 1. Explore

- Analyze the user-named path or subsystem. If none is given, use recent commit history to prioritize repeatedly changed areas, then fan out read-only subagents across subsystems; include dormant paths when looking for dead code.
- Cross-check callers, entrypoints, package scripts, registries, `GLOSSARY.md`, `docs/adr/`, and `testing.md`.
- Include unused dependencies, flags, configuration, scripts, and stale documentation or skill references. Verify indirect consumers and dynamic registrations before recommending removal.
- For unnecessary wrappers, indirection, or fragmented and duplicated responsibilities, consult [codebase-design](../codebase-design/SKILL.md):
  - Apply its deletion test and show where surviving behavior belongs.
  - Recommend consolidation when it reduces complexity across callers; similar-looking code or a shallow module alone is insufficient evidence.
  - Keep broader interface redesign as a separately chosen architecture task.
- Split candidates into **High-Confidence** and **Uncertain / Dynamic-Wiring** (recommend keeping uncertain items unless verified safe).
- For every test candidate, cite a concrete `testing.md` reason and name the surviving coverage.
- Include duplicated test oracles: one characterization test pins the value; other layers derive it or use a synthetic fixture.

### ADR cleanup

- Audit ADRs relevant to the scope, following statuses, amendments, supersession links, and inbound references.
- Compare their guidance with the implementation; distinguish explicit supersession from genuine contradictions and implementation drift.
- For each conflict, cite the ADR identifiers and conflicting statements, then propose consistent surviving guidance based on accepted decisions and amendments.
- Resolve architectural choices with the user during alignment; neither the newest ADR number nor code alone determines authority.
- Plan to delete ADRs whose decisions have been fully replaced or retired. Preserve useful constraints and rationale in surviving ADRs first.
- Age, superseded status, or an accepted decision awaiting implementation alone does not establish that a record is useless.
- For partially outdated ADRs, preserve valid decisions and plan targeted amendments or consolidation.
- Identify references and indexes to update or remove so the surviving guidance is consistent and links resolve.
- When recording ADR changes is requested, follow [domain-modeling](../domain-modeling/SKILL.md) and repository ownership rules.

## 2. Align

- Use [align-design](../align-design/SKILL.md) to review candidates in subsystem or theme batches.
- Rank candidates by evidence, expected benefit, risk, and effort.
- For each, show affected paths, concrete evidence of disuse or maintenance cost, the proposed removal or consolidation, surviving behavior and coverage, and references needing updates.
- Model entrypoints, live callers, orphaned code, test-to-contract edges, and relevant ADR relationships in the Mermaid diagrams.
- Show before/after relationships for consolidations.
- Resolve every identified ADR conflict before agreeing the affected cleanup; keep unanswered choices visible until settled.

## 3. Output

Finish with the agreed cleanup plan:

- prioritized targets;
- evidence and rationale, confidence;
- surviving behavior and coverage;
- ADR resolutions and removals;
- reference updates;
- planned `pnpm check` verification.

Account for every identified conflict and obsolete ADR in scope, and specify checks for surviving entrypoints and documentation links. Execution remains a separate request.
