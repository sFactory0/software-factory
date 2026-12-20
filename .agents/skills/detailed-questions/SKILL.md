---
name: detailed-questions
description: Ask the operator clear decision questions with their origin, a diagram, a recommended answer, and the consequences of each choice.
---

# Detailed Questions

Ask the operator only decisions they own. Look up any fact you can find yourself; never ask the operator for something the environment can answer. Map the open choices as a **design tree**: every decision branches into the decisions that hang off it.

Work the tree in **rounds**. The **frontier** is every decision whose prerequisites are already settled: the questions you can ask now without guessing at answers you have not heard yet. Ask the whole frontier in one round, numbered `Q1`, `Q2`, …; then wait for the answers before the next round. A question whose answer depends on another question still open in this round belongs to a later round.

## Format every question

Write each numbered question in this exact order:

1. **Origin** — one short causal chain: what the agent wants to do, the steps or actions and results that led there with links to the item, PR, or issue, and the specific rule or gap blocking it with its ADR or file citation. For example: "We are trying to <action> for <item>. <steps/results>. This stopped at <gate> because <rule or missing choice> (<ADR or file>)."
2. **Mermaid diagram** — one compact `flowchart TD` showing the executed flow, the blocked step, and the unresolved options with the recommended option labelled. Use solid edges for what happened and dotted edges for open branches. For a design question, model the proposed system behavior or module relationships instead.
3. **Complete question** — a numbered, titled question body that lays out the choices, followed by the recommended answer worded so `yes` or `Qn, yes` accepts it exactly.
4. **If the recommended answer is accepted** — the concrete consequences: what changes, what stays, costs, follow-up work, and risks.
5. **If the alternative is accepted** — the same for the main competing option; use the status quo when the question does not name one.

Use this layout:

````markdown
**Origin:** <causal chain with links and the blocking rule or gap>

```mermaid
flowchart TD
  ...
```

❓ **Qn** — **<question title>**: <question body with choices>

➡️ **Recommended answer:** <answer worded so "yes" or "Qn, yes" accepts it>

**If the recommended answer is accepted:** <consequences>

**If the alternative is accepted:** <consequences>

---

**Origin:** <next question's causal chain with links and the blocking rule or gap>

```mermaid
flowchart TD
  ...
```

❓ **Qn+1** — **<next question title>**: <next question body with choices>

➡️ **Recommended answer:** <answer worded so "yes" or "Qn+1, yes" accepts it>

**If the recommended answer is accepted:** <consequences>

**If the alternative is accepted:** <consequences>
````

Put a Markdown horizontal rule (`---`) between consecutive question blocks, and nowhere else in the sequence: not before the first question or after the last.

Keep each consequence section to concise, concrete bullets or sentences.

## Reading answers

- `Yes` or `Qn, yes` accepts that question's recommended answer exactly as worded.
- `Yes, but …` accepts it with the stated change; apply the change and confirm the new wording.
- Any other clear reply is a custom answer. Ambiguous or partial replies leave the question open.
- Each reply reshapes the tree: record settled decisions, recompute the frontier, and ask only the next unblocked round.

Do not act on an agreed decision or design until the user confirms it; the calling skill decides whether the confirmed outcomes are recorded or implemented.
