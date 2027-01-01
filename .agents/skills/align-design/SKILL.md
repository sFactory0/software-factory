---
name: align-design
description: Refine an idea into an agreed design with Mermaid diagrams and codebase, glossary, and ADR checks, then hand off one or more explicitly chosen GitHub issues or an implementation action.
---

# Align Design

Build a shared understanding of the problem, desired behavior, and design. Start with the user's idea, investigate the relevant codebase, and iterate until no unresolved decisions block a coherent design, then present the recap directly with the numbered next-action choice.

- Keep the discussion in the conversation.
- Design discussion authorizes investigation, not publication or implementation.
- Honor prior explicit action authorization without asking again; silence or agreement with a design without choosing an action authorizes neither publication nor implementation.
- Follow the shared [skill handoffs](../../../docs/agents/pending-work.md#skill-handoffs) when an action is authorized.
- No handoff adds deployment, access, or unrelated-work authority.

## Flow

```mermaid
flowchart TD
    A["Ground the discussion"] --> B["Run a round"]
    B --> C{"Unresolved decisions block a coherent design?"}
    C -->|Yes| D["Wait for answers, then recheck"]
    D --> B
    C -->|No| F["Design recap"]
    F -->|"Single cohesive change"| M1["Offer: 1 Create GitHub issue, 2 Implement now"]
    F -->|"Multiple independently deliverable items"| P["List N proposed issues: title, scope, expected state, dependencies"]
    P --> M2["Offer: 1 Create N GitHub issues, 2 Implement now"]
    M1 --> G{"Which action is authorized?"}
    M2 --> G
    G -->|"1 — single issue"| H["create-issue once"]
    G -->|"1 — multiple issues"| MP["create-issue per item in dependency order"]
    MP --> D2["Add blocked-by / waiting-on-issue where dependent; skip edges to failed items; no blind retry"]
    M2 -->|"Free text: request one combined issue or edit the split"| E2{"One issue or edited split?"}
    E2 -->|"One combined issue"| H
    E2 -->|"Edited split"| P
    G -->|"2 or Implement now"| I["implement-work"]
    G -->|"Design feedback or changes"| B
    G -->|"None or silence"| J["Leave the recap and stop"]
    H --> O["Return issue URL(s), GitHub Issue type, labels, dependencies and created/reused/blocked outcomes"]
    D2 --> O
    I -->|"New design operator decision"| B
```

## Ground the discussion

- Read repository instructions and `VISION.md` when present.
- Consult the root `GLOSSARY.md`, or the relevant glossaries identified by `GLOSSARY-MAP.md`, and ADRs relevant to the idea.
- Follow context-specific domain documentation where it exists. Missing domain documents are not a reason to stop or propose creating them upfront.
- Inspect the code paths, callers, interfaces, and existing tests needed to verify claims about current behavior.
- Look up discoverable facts yourself.
- Keep investigation proportional to the decision; revisit affected areas when the idea changes rather than repeatedly surveying the whole repository.
- Distinguish **verified current behavior**, **assumptions or unknowns**, and **proposed behavior**.
- Cite concrete files and relevant ADRs for claims that affect a decision.
- If code and documentation disagree, report both; do not silently treat either as resolving the discrepancy.

## Run each round

### 1. Explain the current understanding

- Use as few paragraphs as possible, normally one or two.
- State the problem and intended outcome in the user's terms, refined with the repository's canonical vocabulary.
- Cover scope, constraints, and non-goals only where they change the decision.
- Use a concrete success example or observable acceptance criterion to make ambiguous behavior precise.
- After the first round, briefly identify what changed and carry forward settled decisions.
- Keep unresolved choices visible; do not quietly replace an accepted decision with a new recommendation.

### 2. Correct false premises

When the user's understanding of the current codebase is mistaken, give concise paired bullets before relying on it in the design:

- **Assumption:** What the user appears to believe about current behavior.
- **Verified behavior:** What the code actually does, with evidence, and what that means for the idea.

Rules:

- Separate a misunderstanding of existing behavior from a request to change that behavior.
- If the evidence is incomplete, label the claim unverified and investigate; do not present a guess as a correction.
- Omit this block when there is no correction.

### 3. Evaluate implementation fit and alternatives

- Check whether the desired behavior can reuse an existing module or interface.
- Look for duplicated responsibilities that could be consolidated, or an oversized module whose distinct responsibilities could be decomposed.
- Consider cohesion, coupling, ownership, interface complexity, and compatibility with existing callers.
- Follow repository size limits without turning decomposition into shallow forwarding modules.

When a materially better approach exists, explain it through paired bullets:

- **Requested approach:** The user's proposed mechanism and the outcome it serves.
- **Recommended alternative:** A concrete reuse, consolidation, decomposition, or other design improvement, with its benefit and main trade-off.

Rules:

- Preserve the intended outcome.
- Cite the modules that make the recommendation plausible; distinguish required changes from optional refactoring.
- Similar-looking code alone does not prove shared responsibility, and file size alone does not determine a good module seam.
- Do not invent architectural work to fill this block.
- When module design needs deeper analysis, consult [codebase-design](../codebase-design/SKILL.md) for interface depth, seams, and testability.

### 4. Keep terminology and architectural decisions aligned

Terminology:

- Use established glossary terms consistently in prose and diagram labels.
- If the user uses a term differently from its definition, explain the mismatch.
- When a recurring domain concept lacks a precise name, suggest a **candidate term**, a short domain definition, and its distinction from nearby concepts. Mark it provisional until accepted; avoid inventing synonyms for terms that already exist.

ADRs:

- Check relevant ADRs as the design evolves, including their status and amendments.
- Call out a conflict by ADR identifier, explain the trade-off being reopened, and leave the decision visible.
- Do not silently override an accepted ADR or mistake a superseded decision for current policy.
- Suggest an ADR only for a consequential decision with real alternatives, meaningful reversal cost, and rationale a future reader will need.
- Keep candidate terms and ADR proposals in the conversation.
- If recording them is requested, follow [domain-modeling](../domain-modeling/SKILL.md) and repository ownership rules; do not promote provisional ideas into authoritative docs.

### 5. Update the Mermaid diagram

Include the complete, current Mermaid diagram in **every round**, with a short explanation of how to read it.

- Choose a flowchart, sequence diagram, or state diagram according to the decision being discussed.
- Model the proposed system behavior or module relationships, not this skill's interview loop.
- Keep node identifiers and unchanged labels stable so revisions are easy to compare.
- Show existing behavior with solid boxes and solid arrows (`-->` / `->>`).
- Show proposed changes and unresolved options with dotted boxes and dotted arrows, explained in a short legend:
  - flowcharts: `classDef proposed stroke-dasharray: 5 5`, applied via `class ... proposed` or `:::proposed` on proposed nodes/subgraphs, and `-.->` / `-. label .->` on proposed edges;
  - sequence diagrams: `-->>` for proposed messages.
- If a recommendation is unaccepted, show it as an option rather than as settled design.
- When a round changes only wording or an acceptance example, show the diagram again and state that its structure is unchanged.
- Add a separate current-state diagram when comparing existing and proposed behavior resolves a misconception or architectural trade-off.
- Keep diagrams at decision-relevant detail, use valid Mermaid syntax, and ensure the diagram and prose describe the same design.

### 6. Ask for the next decisions

- Channel and question format follow [`detailed-questions`](../detailed-questions/SKILL.md).
- Settle routine engineering choices under [decision authority](../../../docs/agents/pending-work.md#decision-authority), with concise rationale and evidence.
- Ask only decisions the user owns and can resolve now; defer questions that depend on unanswered choices.
- Use [detailed-questions](../detailed-questions/SKILL.md) for question format and answer interpretation rather than defining a second protocol here. Its question diagrams supplement the complete current design diagram required in every round.
- Wait for answers before resolving operator decisions.
- Carry settled decisions forward, incorporate corrections, recheck affected facts and ADRs, and update the understanding and diagram.
- Silence, partial answers, and agreement with one recommendation do not confirm the design or authorize an action.

## Present the recap and next actions

- When there are no unresolved decisions blocking a coherent design, skip any separate "does this look right?" confirmation round and immediately present a concise design recap:
  - outcome and scope;
  - key decisions;
  - observable acceptance criteria;
  - any explicitly deferred details or uncertainties;
  - the final Mermaid diagram and any accepted terminology or ADR implications.
- Detect whether the design is a single cohesive change or a multi-item design under the split rule in [Choose the next action](#choose-the-next-action); a multi-item design lists its proposed issue breakdown before the choice.
- Directly follow the recap with the numbered next-action choice unless the user already explicitly authorized an action.
- If the user replies with feedback or design changes instead of selecting an action, resume iteration on the changed parts.

## Choose the next action

Split the design only when its items are independently implementable, reviewable or mergeable, or have different readiness states or blockers. Keep one issue for a single cohesive change. For a multi-item design, list each proposed issue before the numbered menu: title, concise scope, expected labels (`ready-for-agent`, or applicable cause label(s) when nothing can start), and dependencies.

Once no unresolved decisions remain, directly offer the actions as a numbered choice, asking for `1` or `2`, unless the user already explicitly authorized one:

- Single cohesive change: `1. Create GitHub issue` / `2. Implement now`.
- Multi-item design of `<N>` proposed issues: `1. Create <N> GitHub issues` / `2. Implement now`.

A reply of `1` confirms the presented design and selects **Create GitHub issue** or, on a multi-item design, **Create `<N>` GitHub issues**; a reply of `2` confirms the presented design and selects **Implement now**. Any other reply must identify the action unambiguously; bare agreement without choosing an action or silence selects neither. If no action is selected, leave the recap in the conversation and stop.

On a multi-item design, a free-text reply may request one combined issue or edit the proposed split:

- A request for one combined issue creates one issue through [create-issue](../create-issue/SKILL.md), without offering the menu again.
- An edited split is restated as the revised breakdown before publication; publish nothing until the operator explicitly chooses `1` for the revised split.

- **Create GitHub issue:** use [create-issue](../create-issue/SKILL.md).
  - Pass the agreed outcome, scope, decisions, acceptance criteria, final diagram, relevant code/ADR links, deferred details, dependencies and publication authorization.
  - Return its issue URL and created/reused/blocked outcome.
  - Creating the issue publishes the agreed work; it does not itself start implementation. An item carrying `ready-for-agent` is the explicit implementation request that satisfies any "explicit implementation request" gate in its body; an item without `ready-for-agent` is not authorized.
- **Create `<N>` GitHub issues:** publish each proposed work item as its own issue through [create-issue](../create-issue/SKILL.md), once per item in dependency order (blockers first). `align-design` hands publication to `create-issue` rather than duplicating its publication and deduplication rules ([ADR 0243](../../../docs/adr/0243-one-owner-per-agent-skill-rule-and-mechanical-skill-checks.md)).
  - Pass each item's agreed title, scope, expected state and cause, decisions, acceptance criteria, final diagram, relevant code/ADR links, deferred details, dependencies and publication authorization, plus the verified target repository.
  - Each item carries `ready-for-agent` when a part is startable, or its applicable cause labels when nothing can start. Add native `blocked-by` edges and `waiting-on-issue` only where an item depends on another. Create no parent tracking issue unless the operator explicitly requests one, and never auto-create a separate Live Verification Issue ([ADR 0249](../../../docs/adr/0249-post-merge-checks-stay-on-their-issues-and-labels-have-categories.md)).
  - Return one summary with every item's URL, GitHub Issue type, labels, dependencies and `created`/`reused`/`blocked` outcome.
  - GitHub issue creation is not atomic ([ADR 0222](../../../docs/adr/0222-agent-feedback-api-files-github-issues.md)). On partial failure, report every item, add no dependency edge targeting a failed issue, and never blindly retry an uncertain creation; inspect existing records before any retry.
  - Publishing the issues publishes the agreed work; it does not itself start implementation. An item carrying `ready-for-agent` is the explicit implementation request that satisfies any "explicit implementation request" gate in its body; an item without `ready-for-agent` is not authorized.
- **Implement now:** use [implement-work](../implement-work/SKILL.md).
  - Pass the agreed design and acceptance criteria, relevant evidence, explicit implementation authorization, and this caller's run context.
  - The coordinator delegates preparation and completes review, merge and final feedback through the shared [merge gate](../../../docs/agents/pending-work.md#merge-gate).
  - When the agreed work targets an existing issue or PR, claim it first with `python3 sandboxes/scripts/pending_work_claims claim-ids --repo <owner/name> --select open --ids <n,...>`. If it exits `2` (`refused`, including held items or held linked partners) or exits `1` (`failed` with nothing claimed), stop and report each failing/held ID and reason instead of implementing. Keep the JSON output and pass every claimed item (by its `kind`) plus every `linked_issues` and `linked_prs` entry to `release-own` when the run finishes, as [work claims](../../../docs/agents/pending-work.md#work-claims) describes. A new issue needs no claim.
  - Return merged PRs and evidence, or open PRs and their blockers.
  - Do not deploy automatically.

If implementation discovers a new design operator decision:

- Return it to this design discussion using `detailed-questions`.
- Continue independently safe work and resume the changed design rounds.
- Routine choices do not reopen agreement.
- Preserve the accepted design in the handoff and do not publish a duplicate issue or PR merely to move between skills.
