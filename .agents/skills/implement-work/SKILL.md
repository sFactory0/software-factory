---
name: implement-work
description: Implement an agreed design or selected issue or PR, repair and check it, and coordinate review and merge through the repository gates. Use directly or as the implementation procedure for align-design and complete-pending-work.
---

# Implement Work

Take settled work through implementation, repair, checks, review and merge. Accept an agreed design or an already selected issue/PR, and the caller's run context under [skill handoffs](../../../docs/agents/pending-work.md#skill-handoffs).

This procedure does not:

- select a backlog or enlarge scope;
- authorize issue publication or deployment;
- grant access;
- clear a required live check or other acceptance gate by merging.

Before starting:

- Read repository instructions, `VISION.md`, the applicable glossary and ADRs, [`domain.md`](../../../docs/agents/domain.md), and the shared [decision authority](../../../docs/agents/pending-work.md#decision-authority) and [merge gate](../../../docs/agents/pending-work.md#merge-gate).
- Follow [`testing.md`](../../../testing.md) for verification.
- Routine choices proceed with recorded rationale and evidence; accepted decisions and reserved approvals remain binding.

## Flow

```mermaid
flowchart TD
    A["Establish the caller context"] --> B["PREPARE: writing subagents"]
    B -->|"Operator decision, blocker or exhausted limit"| D["Affected work stays open"]
    B --> C["REVIEW: coordinator"]
    C -->|"Repairable within scope and limits"| B
    C -->|"Unresolved"| D
    C -->|"Passes"| E["MERGE: coordinator, one PR at a time"]
    E -->|"Unmergeable"| D
    E -->|"Next PR"| E
    E -->|"Run's final merge"| F["Final feedback"]
    F --> G["Return the result to the caller"]
    D -->|"Something merged"| F
    D -->|"Nothing merged"| G
```

## Establish the caller context

Carry these into every brief:

- target repository;
- agreed scope and acceptance criteria;
- selected work-item URLs or design;
- recorded decisions and relevant ADRs;
- authorization, role, and remaining run limits.

Also identify who coordinates, how new decisions return, and when the caller's final merge and feedback phase occurs. Infer context already established by the caller; do not ask for permission again or silently replace missing authority with a default.

By caller:

- **Align Design:** implement the explicitly authorized design, return new design operator decisions to its discussion, and return merged PRs/evidence or open PR blockers. No automatic deployment or issue publication.
- **Complete Pending Work:**
  - Consume its fixed selection and classification.
  - Return new operator decisions for its decision-issue recording; never ask in chat or with a question tool.
  - The caller retains `count`, selection, the one bounded repair pass, the Live Verification Issue, final issue maintenance, and publication of bugs and decisions.
  - It never deploys or verifies live.
  - Repairs and newly found work do not start another invocation or replenish a limit ([ADR 0237](../../../docs/adr/0237-pending-work-counts-bound-the-queue-and-labels-are-the-handoff.md), [ADR 0242](../../../docs/adr/0242-complete-live-verification-deploys-and-verifies.md)).
- **Complete Live Verification:** only [deployment bug fixes](../../../docs/agents/pending-work.md#approval-session-and-action-execution) reach this procedure, within that run's attempt, deadline and request limits ([ADR 0233](../../../docs/adr/0233-core-factory-stack-acceptance-drives-redeployment-and-rollback.md), [ADR 0244](../../../docs/adr/0244-operator-actions-are-approved-once-and-blocked-means-nothing-can-start.md)).
- **Direct request:** carry the user's authorized scope through the same gates.
  - Return any operator decision that exceeds it for discussion using [detailed-questions](../detailed-questions/SKILL.md).
  - Do not adopt a backlog skill's publication authority, or Complete Live Verification's deployment authority, merely by reading this procedure.

## PREPARE — writing child

The coordinator:

- groups settled work into independently reviewable changes;
- delegates parallel preparations to writing subagents in isolated worktrees;
- names in each brief the relevant ADRs, assigned paths, acceptance criteria, exit criterion, limits and the caller context;
- owns ADR numbering and reserved domain documents under repository ownership rules.

Subagents inherit the caller's model unless an explicit task/run selection overrides it ([ADR 0155](../../../docs/adr/0155-the-orchestration-spec-declares-how-agents-and-subagents-work.md)).

A writing subagent may read and execute **this PREPARE portion only** as its assigned procedure. It must not invoke the full skill, start subagents, merge, submit feedback, or edit issues. The coordinator completes REVIEW, MERGE and final feedback as the remainder of this same procedure; do not create a nested implementation run.

1. Inspect the assigned code, callers and evidence; implement only the settled scope.
   - Repair an existing PR on its branch and reuse it.
   - Preserve unrelated work and existing decision records.
   - Record routine choices and concise rationale/evidence.
2. Run the applicable checks, including `pnpm check`, and fix failures caused by the change within scope.
   - Report failed, skipped or unavailable evidence accurately.
   - Stop dependent work on an operator decision, external prerequisite, or exhausted limit; return the facts and recommendation without asking the operator. Independent safe slices may continue.
3. Read and follow [save-changes](../save-changes/SKILL.md) steps 1–4 for commit, synchronization, verification and PR mechanics, and use [pr](../pr/SKILL.md) for evidence.
   - Reuse passing verification when no intervening change invalidates it.
   - The shared decision-authority and merge contracts govern conflict handling and decision routing, in place of a subagent asking questions.
   - Push and create/update the PR only within the caller's authorization; a commit-only brief stops at its requested artifact.
4. Reference issues with `Refs #<n>`, never automatic closing keywords.
   - Apply the state label from [triage policy](../../../docs/agents/triage-labels.md), disclosing blockers in the PR.
   - Return branch, commit/head SHA, PR URL when present, evidence, routine choices, defects classified for the caller's [bug-filing gate](../../../docs/agents/pending-work.md#bugs-found-during-the-run), new decisions, blockers and remaining live checks.
   - Do not claim acceptance from an offline pass.

## REVIEW — caller coordinator

- Review each preparation against the actual diff, agreed scope, acceptance criteria, relevant ADRs and required evidence.
- Use independent review subagents where repository instructions call for them; give them the diff and contract, and keep writing subagents free of nested delegation.
- Resolve review findings within authorized scope and recheck affected changes.
- Repair failing required checks, compatible sync conflicts and in-scope review findings through the same preparation procedure and existing limits.
- Do not replace the original PR to bypass review history.
- Record a review verdict.
- Operator decisions, incompatible ADR changes, unresolved checks, external blockers or exhausted limits keep the affected work open.
- Route new decisions to the caller: Align Design discussion, or Complete Pending Work's decision-issue collection.
- Never infer approval from a routine-choice record or from a PR label.

## MERGE — caller coordinator

- Merge sequentially, newest PR `createdAt` first, through the shared [merge gate](../../../docs/agents/pending-work.md#merge-gate), following [`save-changes`](../save-changes/SKILL.md) step 5.
- Required checks, review and ADR alignment must pass and no pending decision may affect the change.
- When `main` moves, a writing child applies the gate's bounded sync-and-retry rule as its PREPARE; the coordinator re-reviews that result and only then merges.
- Record head and merge SHAs.
- Leave an unmergeable PR open with the concrete gap; do not ask for another approval after the authorized merge gate passes.
- Merge is delivery evidence, not issue closure or a passed live check. Preserve every required live check: an explicitly pre-merge live check remains binding, while a post-merge live check leaves acceptance work open.
- Return findings to the caller for its authorized issue maintenance and label reconciliation.

## Final feedback and result — caller coordinator

Feedback:

- Keep findings with the caller's run, including any later bounded repair pass.
- Follow [`save-changes`](../save-changes/SKILL.md) step 6 **exactly once after that run's final confirmed merge, including repair merges**. Preparations and intermediate merges never submit feedback.
- Submit no empty batch and do not blindly resend a possibly partial submission.
- Complete Pending Work and Complete Live Verification publish bugs accepted by the shared [bug-filing gate](../../../docs/agents/pending-work.md#bugs-found-during-the-run) through the target repository path, so exclude those from Agent Feedback; retain the established path for other feedback.
- Report submission failures without undoing a merge.

Return the common handoff result:

- branch and PR URLs, head and merge SHAs;
- check and review verdicts;
- each on-demand check's result/time and the exact `On-demand tests:` line;
- routine choices with rationale/evidence;
- defects classified for the caller's [bug-filing gate](../../../docs/agents/pending-work.md#bugs-found-during-the-run), blockers, new decisions, and remaining live checks.

State absent artifacts as none. Report any selection widening or missing evidence. The caller completes its own reporting and authorized issue maintenance; no result automatically starts deployment, another run, or unrelated work.
