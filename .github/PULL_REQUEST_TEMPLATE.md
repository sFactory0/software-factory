## Description

Briefly describe the change, its rationale, and what issue or feature it resolves.

## Type of Change

- [ ] Bug fix (non-breaking change which fixes an issue)
- [ ] New feature (non-breaking change which adds functionality)
- [ ] Breaking change (fix or feature that would cause existing functionality to not work as expected)
- [ ] Documentation update
- [ ] Architecture refactor / deep module decomposition

## Code logic flow

<!-- Explain the changed code logic briefly. Include separate Before and After
Mermaid flowcharts in fenced mermaid blocks, focused on affected control flow,
data flow, and decision points. For new logic, show the previous behavior or
absence of that flow in Before.
If code logic is unchanged (e.g. docs or styling only), replace the Before/After
subsections with "No logic-flow change" and explain why. -->

### Before

<!-- Insert the Before Mermaid flowchart, or disclose a missing diagram below. -->

### After

<!-- Insert the After Mermaid flowchart, or disclose a missing diagram below. -->

## UI screenshots

<!-- For every materially changed UI screen/state, embed labeled Desktop and
Mobile screenshots of the final implementation. Include appearance and behavior
changes such as styling, copy, and interactions in any subsystem. Before
screenshots are optional when helpful. State "No UI change" when applicable.
Disclose any missing screenshots below. -->

## Missing evidence

<!-- State "None", or identify the missing desktop/mobile screenshots, Before/After
diagrams, or both, including the affected screens/states. Give the reason when
known. Missing evidence does not block PR readiness or merging.
Full policy: .agents/skills/pr/SKILL.md#pr-evidence-policy -->

## Checklist

- [ ] My code follows the repository's coding standards.
- [ ] Universal File Line Budget (ADR 0057 / AGENTS.md): No modified or added Python file exceeds 500 lines.
- [ ] I have executed `pytest sandboxes/tests/test_standards.py` and all line budgets pass.
- [ ] I have run the full hermetic test suite with `pytest` and all unit tests pass cleanly.
- [ ] I have updated relevant documentation (`readme.md`, `GLOSSARY.md`, ADRs) if applicable.
- [ ] I have completed the Code logic flow, UI screenshots, and Missing evidence sections, including unchanged-scope explanations and known reasons for missing evidence where applicable.
