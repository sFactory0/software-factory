---
name: align-design
description: Refine an idea with the user into an agreed design through concise explanations, evolving Mermaid diagrams, and codebase, glossary, and ADR checks. Use when the user wants to reach shared understanding before implementation planning.
---

# Align Design

Build a shared understanding of the problem, desired behavior, and design before implementation planning. Start with the user's idea, investigate the relevant codebase, and iterate until the user explicitly confirms that the latest design captures what they want.

Keep the discussion in the conversation. This skill authorizes investigation and design discussion; it does not itself authorize implementation, repository edits, issue publication, commits, or deployment. Honor any separately authorized actions, but do not interpret agreement with the design as a request to execute it.

## Ground the discussion

Read repository instructions and `VISION.md` when present. Consult the root `GLOSSARY.md`, or the relevant glossaries identified by `GLOSSARY-MAP.md`, and ADRs relevant to the idea. Follow context-specific domain documentation where it exists. Missing domain documents are not a reason to stop or propose creating them upfront.

Inspect the code paths, callers, interfaces, and existing tests needed to verify claims about current behavior. Look up discoverable facts yourself. Keep investigation proportional to the decision; revisit affected areas when the idea changes rather than repeatedly surveying the whole repository.

Distinguish **verified current behavior**, **assumptions or unknowns**, and **proposed behavior**. Cite concrete files and relevant ADRs for claims that affect a decision. If code and documentation disagree, report both; do not silently treat either as resolving the discrepancy.

## Run each round

### 1. Explain the current understanding

Use as few paragraphs as possible, normally one or two. State the problem and intended outcome in the user's terms, refined with the repository's canonical vocabulary. Cover scope, constraints, and non-goals only where they change the decision. Use a concrete success example or observable acceptance criterion to make ambiguous behavior precise.

After the first round, briefly identify what changed and carry forward settled decisions. Keep unresolved choices visible; do not quietly replace an accepted decision with a new recommendation.

### 2. Correct false premises

When the user's understanding of the current codebase is mistaken, give concise paired bullets before relying on it in the design:

- **Assumption:** What the user appears to believe about current behavior.
- **Verified behavior:** What the code actually does, with evidence, and what that means for the idea.

Separate a misunderstanding of existing behavior from a request to change that behavior. If the evidence is incomplete, label the claim unverified and investigate; do not present a guess as a correction. Omit this block when there is no correction.

### 3. Evaluate implementation fit and alternatives

Check whether the desired behavior can reuse an existing module or interface. Look for duplicated responsibilities that could be consolidated, or an oversized module whose distinct responsibilities could be decomposed. Consider cohesion, coupling, ownership, interface complexity, and compatibility with existing callers. Follow repository size limits without turning decomposition into shallow forwarding modules.

When a materially better approach exists, explain it through paired bullets:

- **Requested approach:** The user's proposed mechanism and the outcome it serves.
- **Recommended alternative:** A concrete reuse, consolidation, decomposition, or other design improvement, with its benefit and main trade-off.

Preserve the intended outcome. Cite the modules that make the recommendation plausible; distinguish required changes from optional refactoring. Similar-looking code alone does not prove shared responsibility, and file size alone does not determine a good module seam. Do not invent architectural work to fill this block.

When module design needs deeper analysis, consult [codebase-design](../codebase-design/SKILL.md) for interface depth, seams, and testability.

### 4. Keep terminology and architectural decisions aligned

Use established glossary terms consistently in prose and diagram labels. If the user uses a term differently from its definition, explain the mismatch. When a recurring domain concept lacks a precise name, suggest a **candidate term**, a short domain definition, and its distinction from nearby concepts. Mark it provisional until accepted; avoid inventing synonyms for terms that already exist.

Check relevant ADRs as the design evolves, including their status and amendments. Call out a conflict by ADR identifier, explain the trade-off being reopened, and leave the decision visible. Do not silently override an accepted ADR or mistake a superseded decision for current policy.

Suggest an ADR only for a consequential decision with real alternatives, meaningful reversal cost, and rationale a future reader will need. Keep candidate terms and ADR proposals in the conversation. If recording them is requested, follow [domain-modeling](../domain-modeling/SKILL.md) and repository ownership rules; do not promote provisional ideas into authoritative docs.

### 5. Update the Mermaid diagram

Include the complete, current Mermaid diagram in **every round**, with a short explanation of how to read it. Choose a flowchart, sequence diagram, or state diagram according to the decision being discussed. Model the proposed system behavior or module relationships, not this skill's interview loop.

Keep node identifiers and unchanged labels stable so revisions are easy to compare. Clearly distinguish existing behavior from proposed changes and unresolved choices using labels or a small legend. If a recommendation is unaccepted, show it as an option rather than as settled design. When a round changes only wording or an acceptance example, show the diagram again and state that its structure is unchanged.

Add a separate current-state diagram when comparing existing and proposed behavior resolves a misconception or architectural trade-off. Keep diagrams at decision-relevant detail, use valid Mermaid syntax, and ensure the diagram and prose describe the same design.

### 6. Ask for the next decisions

Ask only decisions the user can resolve now; defer questions that depend on unanswered choices. Keep each round small enough to answer comfortably. Number and title every open question, and give a recommended answer with its rationale, worded so that "yes" accepts it. For example:

> **Q1 — Reuse the existing module?** I recommend extending its current interface because it already owns this responsibility. Shall we use that approach?

Wait for the user's response before resolving those choices. Incorporate corrections, recheck affected facts and ADRs, and update the understanding and diagram in the next round. Silence, partial answers, and agreement with one recommendation do not confirm the entire design.

## Finish with explicit agreement

When there are no unresolved decisions blocking a coherent design, ask whether the latest summary and diagram capture what the user wants. Accept an unambiguous confirmation such as "this is what I want"; do not require exact wording or ask again if the user has already confirmed that version.

On confirmation, give a concise agreed-design recap: outcome and scope, key decisions, observable acceptance criteria, and any explicitly deferred details or uncertainties. Include the final Mermaid diagram and any accepted terminology or ADR implications. If later feedback changes the design, resume iteration on the changed parts.

Finish at agreement. Save a design brief, publish a specification, or proceed to implementation only when requested; preserve the agreed design and its unresolved details in any authorized handoff.
