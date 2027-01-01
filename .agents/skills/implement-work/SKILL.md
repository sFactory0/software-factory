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
    B --> S["Writer self-audit final checklist"]
    S -->|"In-scope gap: fix and re-audit"| B
    S -->|"Disclosed blocker"| D
    S -->|"Passes"| C["REVIEW: one independent focused reviewer; slice reviewers only for a large PR"]
    C -->|"Blocking findings: repair, then changed-hunks-only focused re-review within limits"| B
    C -->|"Unresolved"| D
    C -->|"Passes"| E["MERGE: coordinator, one PR at a time under the merge lock"]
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
- **Complete Pending Work Phase 1 (delivery):**
  - Consume each claim round's fixed selection and classification.
  - Return new operator decisions, approvals, and operator steps for recording in item bodies; never ask in chat or with a question tool.
  - The caller retains the run-wide `count`, per-round selection, the bounded review/repair budget (at most two consolidated repair + focused re-review rounds per PR in this run), post-merge checks on their origin issues, final issue maintenance, operator request recording, and every label change.
  - Phase 1 never deploys or verifies live and never performs an operator step; the caller verifies a reported-done operator step read-only and owns every state and cause label.
  - Repairs and newly found work do not start another invocation or replenish a limit; another claim round may fill only unclaimed capacity under the caller's `count` when one is given, capped at 4 grouped work items per round via `--count <batch>`, where `batch = min(4, remaining)` when `count` is given or `batch = 4` when `count` is omitted ([ADR 0237](../../../docs/adr/0237-pending-work-counts-bound-the-queue-and-labels-are-the-handoff.md), [ADR 0252](../../../docs/adr/0252-merge-complete-live-verification-into-complete-pending-work.md), [ADR 0254](../../../docs/adr/0254-merge-create-pending-work-into-complete-pending-work.md)).
- **Complete Pending Work Phase 2 (with `deploy`):** only [deployment bug fixes](../../../docs/agents/pending-work.md#approvals-and-action-execution) reach this procedure, within that run's one coordinated rollout, attempt limit, deadline and request limits ([ADR 0233](../../../docs/adr/0233-core-factory-stack-acceptance-drives-redeployment-and-rollback.md), [ADR 0244](../../../docs/adr/0244-operator-actions-are-approved-once-and-blocked-means-nothing-can-start.md), [ADR 0252](../../../docs/adr/0252-merge-complete-live-verification-into-complete-pending-work.md)).
- **Direct request:** carry the user's authorized scope through the same gates.
  - Return any operator decision that exceeds it for discussion using [detailed-questions](../detailed-questions/SKILL.md).
  - Do not adopt a backlog skill's publication authority, or Complete Pending Work's Phase 2 deployment authority when invoked with `deploy`, merely by reading this procedure.

## PREPARE — writing child

The coordinator:

- groups settled work into independently reviewable changes;
- delegates parallel preparations to writing subagents in isolated worktrees;
- names in each brief the relevant ADRs, assigned paths, acceptance criteria, exit criterion, limits and the caller context;
- owns ADR numbering and reserved domain documents under repository ownership rules.

Subagents inherit the caller's model unless an explicit task/run selection overrides it ([ADR 0155](../../../docs/adr/0155-the-orchestration-spec-declares-how-agents-and-subagents-work.md)).

A writing subagent may read and execute **this PREPARE portion only** as its assigned procedure. It must not invoke the full skill, merge, submit feedback, or edit issues. Nested delegation is opt-in only when its brief explicitly authorizes it for a major task, following [`AGENTS.md`](../../../AGENTS.md): max depth coordinator -> child -> grandchild; grandchildren never delegate, default to read-only research, review or tests, and write only in separate isolated worktrees that their first-level child integrates into its branch; keep one PR owner per branch and at most 3 active grandchildren per parent; the parent verifies their results before using them. The coordinator completes REVIEW, MERGE and final feedback as the remainder of this same procedure; do not create a nested implementation run.

1. Inspect the assigned code, callers and evidence; implement only the settled scope.
   - Repair an existing PR on its branch and reuse it.
   - Preserve unrelated work and existing decision records.
   - Record routine choices and concise rationale/evidence.
2. Run focused tests or affected `pnpm check` during implementation and repairs; final required verification on the PR's final reviewed and synced head is affected `pnpm check` per [ADR 0187](../../../docs/adr/0187-developer-checks-and-prepared-test-run-builds.md); fix failures caused by the change within scope.
   - `--all` criteria and docs-only reuse follow [`testing.md#verify-and-report`](../../../testing.md#verify-and-report).
   - Report failed, skipped or unavailable evidence accurately.
   - Stop dependent work on an operator decision, external prerequisite, or exhausted limit; return the facts and recommendation without asking the operator. Independent safe slices may continue.
3. Read and follow [save-changes](../save-changes/SKILL.md) steps 1–4 for commit, synchronization, verification and PR mechanics, and use [pr](../pr/SKILL.md) for evidence.
   - Reuse passing verification when no intervening change invalidates it.
   - The shared decision-authority and merge contracts govern conflict handling and decision routing, in place of a subagent asking questions.
   - Push and create/update the PR only within the caller's authorization; a commit-only brief stops at its requested artifact.
4. Reference issues with `Refs #<n>`, never automatic closing keywords.
   - Apply the state label from [triage policy](../../../docs/agents/triage-labels.md), disclosing blockers in the PR.
   - Do not claim acceptance from an offline pass.
5. Run the **writer self-audit** final PREPARE checklist before handoff; fix any in-scope gap or disclose why it cannot be fixed and return the affected work open:
   - **Settled scope:** only the assigned settled scope changed; unrelated work and existing decision records remain intact, and an existing PR stays on its own branch.
   - **Affected checks and truthful evidence:** focused tests and affected `pnpm check` ran on the final head; report exact commands, pass/fail/skip counts, each on-demand check's result/time and the exact `On-demand tests:` line, any selection widening, and failed, skipped or unavailable evidence truthfully.
   - **PR body, references and state label:** the PR body has every [pr](../pr/SKILL.md) evidence section, references issues with `Refs #<n>` and never automatic closing keywords, and carries the [triage policy](../../../docs/agents/triage-labels.md) state and cause label(s) with blockers disclosed.
   - **ADR and recorded-decision compliance:** relevant ADRs and recorded operator decisions are satisfied; no accepted decision is overridden.
   - **Routine choices:** each routine choice is recorded with concise rationale and evidence.
   - **Complete delivery result:** return branch, commit/head SHA, PR URL when present, evidence and missing evidence, routine choices, defects classified for the caller's [bug-filing gate](../../../docs/agents/pending-work.md#bugs-found-during-the-run), new decisions, blockers and remaining live checks.
   - **Result location and review independence:** the self-audit result stays in the handoff delivery result, not a new PR-body section; independent review remains required, and the self-audit does not replace it or consume a review round.
   - A coordinator dispatches review only after the writer's self-audit passes or the writer discloses a blocker; a disclosed blocker leaves the affected work open for the caller instead of starting review.

## REVIEW — caller coordinator

- Dispatch review only after the writer's self-audit passes or discloses a blocker; a disclosed blocker leaves the affected work open for the caller instead of starting review.
- Review each preparation against the actual diff, agreed scope, acceptance criteria, relevant ADRs and recorded decisions, check evidence, and the blocking-finding definition; the coordinator still owns the actual-diff review and merges.
- Keep independent review required. The default is one independent focused reviewer who receives the actual diff, agreed scope, acceptance criteria, relevant ADRs and recorded decisions, check evidence, and the blocking-finding definition. Use parallel slice reviewers only for a large PR — multiple independently reviewable slices/subsystems or a diff too large for one reviewer's context — and their reports still form one review round. Use one initial independent review round per PR, then allow at most two consolidated repair + focused re-review rounds per PR in the same Complete Pending Work or implementation run. Do not routinely defer work to another run ([ADR 0256](../../../docs/adr/0256-bound-complete-pending-work-delivery-and-review-cost.md)).
- Only blocking findings require repair or re-review: issues affecting correctness, security or privacy, data loss, an accepted ADR or recorded operator decision, or a required check or evidence gate. Record non-blocking findings (wording, style, optional test coverage, incidental cleanup) on the PR or issue; they never block merge or trigger another round.
- Use independent review subagents where repository instructions call for them. Nested delegation follows the opt-in rule in [`AGENTS.md`](../../../AGENTS.md).
- After a repair or a code-changing sync conflict, focused re-review is changed-hunks-only: check the prior blocking findings and their resolutions, `git diff <last-reviewed-head>..<new-head>`, directly affected callers and tests, and required checks and evidence on the new head. Untouched hunks keep their prior verdict, and a clean sync needs no review. This keeps the one-initial-review and at-most-two consolidated repair + focused re-review round caps, the blocking-only rule and the rare-exception stop unchanged.
- Repair failing required checks, compatible sync conflicts and in-scope blocking findings through the same preparation procedure and existing limits; recheck affected changes.
- After the second repair/re-review round, remaining blocking findings leave the PR open as a rare exception with a concrete blocker; normal work finishes in the same run.
- Do not replace the original PR to bypass review history.
- Record a review verdict.
- Operator decisions, incompatible ADR changes, unresolved checks, external blockers or exhausted limits keep the affected work open.
- Route new decisions to the caller: Align Design discussion, or Complete Pending Work's operator request recording in item bodies.
- Never infer approval from a routine-choice record or from a PR label.

## MERGE — caller coordinator

- Merge sequentially, newest PR `createdAt` first, through the shared [merge gate](../../../docs/agents/pending-work.md#merge-gate), following [`save-changes`](../save-changes/SKILL.md) step 5. At most two independent delivery lanes may prepare and review PRs in parallel; merges stay one at a time through the shared merge gate and merge lock.
- Required checks, review and ADR alignment must pass and no pending decision may affect the change.
- Final required verification on each PR's final reviewed and synced head before merge is affected `pnpm check` per [ADR 0187](../../../docs/adr/0187-developer-checks-and-prepared-test-run-builds.md); `--all` criteria and docs-only reuse follow [`testing.md#verify-and-report`](../../../testing.md#verify-and-report).
- When `main` moves, a writing child applies the gate's bounded sync-and-retry rule as its PREPARE. A clean sync needs no review; a conflicting resolution that changes code gets changed-hunks-only focused re-review from the coordinator under REVIEW, not a new full review round, and final required verification runs on the new head. The coordinator checks that result and only then merges.
- Record head and merge SHAs.
- Leave an unmergeable PR open with the concrete gap; do not ask for another approval after the authorized merge gate passes.
- Merge is delivery evidence, not issue closure or a passed live check. Preserve every required live check: an explicitly pre-merge live check remains binding, while a post-merge live check leaves acceptance work open.
- Return findings to the caller for its authorized issue maintenance and label reconciliation.

## Final feedback and result — caller coordinator

Feedback:

- Keep findings with the caller's run, including bounded repairs within the same run.
- Follow [`save-changes`](../save-changes/SKILL.md) step 6 **exactly once after that run's final confirmed merge, including repair merges**. Preparations and intermediate merges never submit feedback.
- Submit no empty batch and do not blindly resend a possibly partial submission.
- Complete Pending Work in either phase publishes bugs accepted by the shared [bug-filing gate](../../../docs/agents/pending-work.md#bugs-found-during-the-run) through the target repository path, so exclude those from Agent Feedback; retain the established path for other feedback.
- Report submission failures without undoing a merge.

Return the common handoff result:

- branch and PR URLs, head and merge SHAs;
- check and review verdicts;
- each on-demand check's result/time and the exact `On-demand tests:` line;
- routine choices with rationale/evidence;
- defects classified for the caller's [bug-filing gate](../../../docs/agents/pending-work.md#bugs-found-during-the-run), blockers, new decisions, and remaining live checks.

State absent artifacts as none. Report any selection widening or missing evidence. The caller completes its own reporting and authorized issue maintenance; no result automatically starts deployment, another run, or unrelated work.
