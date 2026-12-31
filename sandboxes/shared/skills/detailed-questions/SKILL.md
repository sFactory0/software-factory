---
name: detailed-questions
description: Ask the operator clear decision questions with their origin, a diagram, a recommended answer, and the consequences of each choice.
---

# Detailed Questions

Own the formatting of operator decision questions and interpretation of their answers for the skills that ask them.

- The caller owns decision authority, task scope, discussion diagram rules, action approval, and recording or implementing answers.
- This helper does not create authorization or expand the caller's scope.
- Standalone, apply the repository's decision-authority rule where it documents one.

In each round:

- Ask only decisions the operator owns; investigate facts the codebase or environment can answer.
- Ask up to 5 questions whose prerequisites are settled per chat round, defer remaining settled and dependent questions to later rounds, and wait for answers before the next round. There is no upper cap on chat rounds.
- Question diagrams below are required for each question; any wider discussion diagrams follow the caller's rules.

## How to ask

- Ask operator questions in plain chat text, in the format below.
- Never use the AskUserQuestion tool or any other multiple-choice question tool: the operator cannot read its dialog in the mobile app, so the question is lost.

## Format every question

Use this order for every question. Separate question blocks with `---`, only between blocks.

1. **Origin:** briefly describe the task, problem, proposed change, relevant actions/results, and the rule or missing choice requiring operator judgment. Put supporting links after the explanation.
2. **Mermaid diagram:** a compact `flowchart TD` showing the relevant flow, blocked step and options; label the recommendation. Use solid edges for observed actions and dotted edges for proposed or unresolved paths. For design questions, show the proposed behavior or module relationships.
3. **Q1 — Descriptive title:** state the choices, followed by **Recommended answer** with a brief reason. Phrase the recommendation as an outcome so `Yes` or `Qn, yes` accepts it exactly, including when recommending the status quo.
4. **If the recommended answer is accepted:** explain what changes, what stays, and material costs, risks and follow-up work.
5. **If the alternative is accepted:** explain the same for the main alternative; use the status quo if no other option is named.

Writing rules:

- Use meaningful descriptions in prose, titles and diagram labels; issue IDs and ADR numbers are supporting references.
- Name the actual changes instead of phrases such as "slices become ready."
- Number questions `Q1`, `Q2`, etc., keeping numbering unique across rounds (continue `Q6`, `Q7`, ... in later rounds rather than restarting at `Q1`).
- For permissions, state who may act, on which resources, under what conditions, and whether instructions or software enforce the restriction.
- Distinguish recording an answer now from later implementation, deployment and label updates; accepting a decision does not complete that work.
- Keep each question concise and understandable without opening its links.
- Before asking, check that the operator can identify the proposed change and the concrete effect of each answer.

## Reading answers

- `Yes` or `Qn, yes` accepts the recommendation as worded.
- `Yes, but …` accepts it with the stated change; restate the adjusted decision.
- Other clear replies are custom answers. Ambiguous or partial replies leave the affected question open; never infer consent.
- Carry settled decisions forward and ask the next round (up to 5 questions, deferring remaining settled and dependent questions) when its prerequisites are settled.
- Follow the calling skill's rules for recording or implementing confirmed answers; do not extend approval beyond the accepted choice.
