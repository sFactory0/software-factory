# Each Agent-Skill Rule Has One Owner, and Skill Checks Are Mechanical

**Status**: Accepted (operator design confirmation, 2026-12-25); implemented in the skills and `docs:agent-skills`. Amends [ADR 0187](0187-developer-checks-and-prepared-test-run-builds.md) (the agent-skill check's scope). Builds on [ADR 0087](0087-app-template-and-scaffolder-integration.md), [ADR 0237](0237-pending-work-counts-bound-the-queue-and-labels-are-the-handoff.md), [ADR 0242](0242-complete-live-verification-deploys-and-verifies.md) and [ADR 0252](0252-merge-complete-live-verification-into-complete-pending-work.md). **Amended by** [ADR 0254](0254-merge-create-pending-work-into-complete-pending-work.md): the lifecycle skill inventory swaps `create-pending-work` for the user-only `list-operator-decisions`. **Amended 2026-12-31**: adds `detailed-operator-steps` as the single owner of manual operator-step confirmation (11 -> 12 **Work-Item Lifecycle Skills**), factory-repo only, with a compact per-step `flowchart TD`. **Amended 2027-01-01** (`Q5`): adds `reconcile-work-items` as the single owner of the ordered per-item reconciliation procedure shared by `list-operator-decisions` and `complete-pending-work` (12 -> 13 **Work-Item Lifecycle Skills**), factory-repo only and model-invocable.

Skill rules were copied between files and drifted apart. Some skills told the agent to invoke a skill that only the user may invoke, which Claude refuses. Codex ignored Claude's user-only flag, and links broke in the copies shipped to generated apps and sandboxes.

## Decisions

1. **One owner per rule.** Each agent-skill rule is written in one skill or shared contract; the others link to it. A skill that must work where the owner's directory is absent gets a byte-identical, drift-tested copy (the sandbox `detailed-questions`).
2. **User-only means both agents.** Such a skill declares `disable-model-invocation: true` (Claude) and `policy.allow_implicit_invocation: false` in `agents/openai.yaml` (Codex). Another skill that needs its procedure says "read and follow" the file.
3. **Three mechanical checks** in `docs:agent-skills`, over `.agents/skills/` and `sandboxes/shared/skills/`: the two flags agree; no skill tells the agent to invoke a user-only skill; relative links resolve in the generated-app skill bundle (derived from `app-template/skills.json`) and in the sandbox skill bundle. The check runs when any of these inputs changes.
4. **One merge lock holder.** `save-changes` step 5 takes the merge lock for every merge.
5. **`plan` and `merge-prs` are retired.** `align-design` is the planning path; `implement-work` and the merge gate are the delivery path. A directly typed `save-changes` stays an operator shortcut that merges without independent review.
6. **Ownership of copied skills.** `codebase-design`, `domain-modeling`, `grill-with-docs` and the generated `modal` skill stay unmodified. `pr` is factory-owned.
7. **Authoring standard for owned skills.** Bullets over paragraphs; a Mermaid diagram only where a flow branches, with the diagram showing the path and the list holding the rules; standard software-engineering terms ([VISION](https://github.com/YoungMahesh/software-factory/blob/main/VISION.md) principle 13).

## Limits

- The checks cannot find rules that contradict each other in prose.
- The invocation check matches `invoke`, `call`, `use` and `run` before a skill's name or link. Other phrasings pass.
- The link checks read Markdown links, not paths written in code spans.

## Amendment: add detailed-operator-steps as single owner of operator-step confirmation (2026-12-31)

Operator confirmation through Align Design (`Q1`–`Q4` yes, 2026-12-31) adds [`detailed-operator-steps`](https://github.com/YoungMahesh/software-factory/blob/main/.agents/skills/detailed-operator-steps/SKILL.md) as the twelfth member of the **Work-Item Lifecycle Skills** (11 -> 12):

- **One owner for operator-step confirmation.** `detailed-operator-steps` is the single owner of `S1`–`Sn` numbering (unique across rounds, separate from `detailed-questions`' `Q1`–`Qn` numbering), operator-step confirmation formatting, and reply interpretation. It references `detailed-questions` for the plain-chat channel rule rather than restating it.
- **Factory-repo only.** It lives only at `.agents/skills/detailed-operator-steps/SKILL.md` (model-invocable), with no `sandboxes/shared/skills/` mirror and no `app-template/skills.json` entry yet.
- **Per-step Mermaid convention.** Extending decision 7 for operator-step confirmations, each step uses a compact `flowchart TD` that branches into `yes` (exact next agent action) vs `not done yet` (stays pending and blocked), with solid edges for observed or existing state and dotted edges for proposed or unresolved paths.

## Amendment: add reconcile-work-items as single owner of per-item reconciliation (2027-01-01)

Operator confirmation through Align Design (`Q5`, 2027-01-01) adds [`reconcile-work-items`](https://github.com/YoungMahesh/software-factory/blob/main/.agents/skills/reconcile-work-items/SKILL.md) as the thirteenth member of the **Work-Item Lifecycle Skills** (12 -> 13):

- **One owner for per-item reconciliation.** `reconcile-work-items` is the single owner of the ordered six-step per-item procedure shared by `list-operator-decisions` and `complete-pending-work`: reconcile all three pending request kinds (`Status: resolved-by-agent` for routine questions, `Status: obsolete` / `Action state: obsolete` for outdated/waived requests), verify reported-done operator steps read-only, classify against `main` via read-only subagents, record newly discovered requests in item bodies, maintain issues and verified ordinary checklists, and recompute state and cause labels with evidence comments. Policy definitions remain in [`docs/agents/pending-work.md`](../agents/pending-work.md).
- **Factory-repo only and model-invocable.** It lives only at `.agents/skills/reconcile-work-items/SKILL.md` with no `disable-model-invocation`, no `agents/openai.yaml`, no `sandboxes/shared/skills/` mirror, and no `app-template/skills.json` entry.
- **Formatting.** Follows decision 7 with bullets over paragraphs, standard industry terms, and a compact branching `flowchart TD`.
