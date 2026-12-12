---
name: weed-out
description: Analyze dead code and low-value tests, then align on a removal plan.
disable-model-invocation: true
---

# Weed Out

Analyze dead code and low-value tests, align on a removal plan, and wait for a separate execution request before editing files.

## 1. Explore

- Analyze the user-named path or subsystem; if none is given, fan out read-only subagents across subsystems.
- Cross-check callers, entrypoints, package scripts, registries, `GLOSSARY.md`, `docs/adr/`, and `testing.md`.
- Split candidates into **High-Confidence** and **Uncertain / Dynamic-Wiring** (recommend keeping uncertain items unless verified safe).
- For every test candidate, cite a concrete `testing.md` reason and name the surviving coverage.

## 2. Align

Call the Skill tool with `"align-design"` to review candidates in subsystem or theme batches, modeling entrypoints, live callers, orphaned code, and test-to-contract edges in the Mermaid diagrams.

## 3. Output

Finish with the agreed removal plan: targets, rationale, surviving coverage, and `pnpm check` verification.
