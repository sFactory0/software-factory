---
name: plan
description: "Plan a change before coding, with Before/After Mermaid diagrams."
---

# Plan

Plan before editing; change no code until approved.

1. Explore the relevant code, tests, ADRs, and glossary. Look up facts yourself; ask only open decisions, numbered with a recommended answer.
2. Correct false premises. When the request rests on a mistaken belief about how the codebase currently works, say so plainly before planning: state the actual behaviour, cite the files and tests that show it, and explain what that means for the requested change. Plan against the real code, not the imagined one.
3. Write the plan — goal, scope, steps, verification, risks — with a **Before** Mermaid diagram of the current flow and an **After** diagram of the proposed flow. Keep unchanged nodes identical so the difference stands out.
4. Present the plan and both diagrams; stop until approved. Re-plan if a later fact invalidates it.
