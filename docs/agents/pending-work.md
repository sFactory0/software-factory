# Pending Work

Shared handoff, decision, labeling, acceptance, and merge policy for `align-design`, `create-pending-work`, `complete-pending-work`, `complete-live-verification`, `implement-work`, and `create-issue` ([ADR 0237](../adr/0237-pending-work-counts-bound-the-queue-and-labels-are-the-handoff.md), [ADR 0242](../adr/0242-complete-live-verification-deploys-and-verifies.md), [ADR 0244](../adr/0244-operator-actions-are-approved-once-and-blocked-means-nothing-can-start.md)).

- Backlog selection applies only to the two pending-work entry points.
- Only `complete-live-verification` deploys or verifies live.

**Contents**

- [Repeat rules](#repeat-rules)
- [Skill handoffs](#skill-handoffs)
    - [Issue handoff content](#issue-handoff-content)
    - [Progress report](#progress-report)
- [Decision authority](#decision-authority)
- [Operator actions](#operator-actions)
- [Selection](#selection)
- [Recorded answers, pending questions, and routing](#recorded-answers-pending-questions-and-routing)
- [Conflict check](#conflict-check)
- [Classification brief](#classification-brief)
- [Issue maintenance](#issue-maintenance)
- [Asking operator questions](#asking-operator-questions)
- [Pending-question issues](#pending-question-issues)
- [Answer recording](#answer-recording)
- [Labels and live gates](#labels-and-live-gates)
- [Live verification](#live-verification)
    - [Live Verification Issues](#live-verification-issues)
    - [Post-merge checks](#post-merge-checks)
    - [Running live verification](#running-live-verification)
    - [Approvals and action execution](#approvals-and-action-execution)
    - [Bugs found during the run](#bugs-found-during-the-run)
- [Work claims](#work-claims)
- [Merge gate](#merge-gate)

The three backlog skills:

- **`create-pending-work` records decisions.**
    - It takes the newest `count` PRs and issues, `blocked`, unlabeled or `ready-for-agent`, or every currently free eligible one when `count` is omitted.
    - With `count` omitted it repeats only its own procedure when a pass created or freed new free work it can make progress on now ([repeat rules](#repeat-rules)); it never re-asks an unanswered or declined question or re-handles an unchanged item within the same invocation. An explicit `count` is one bounded pass.
    - It resolves [conflicts](#conflict-check) among them, settles routine engineering choices, asks every answerable operator decision, including each approval of an action an agent can perform, records clear answers, records each [operator action](#operator-actions) and its approval, and labels each item by whether [an agent can start any part of it](#labels-and-live-gates).
    - It writes issues, and only labels and one evidence comment on PRs; it changes no repository files or branches and never merges.
- **`complete-pending-work` coordinates delivery.**
    - It claims up to `count` oldest `ready-for-agent` PRs and issues (FIFO) through bounded claim rounds, each claiming the oldest free ready items up to the remaining capacity when `count` is given or every currently free ready item when `count` is omitted, and checks each round's newly claimed items for [conflicts](#conflict-check) with every open ready item.
    - It uses `implement-work` for implementation and repair through merging, handles bugs under [Bugs found during the run](#bugs-found-during-the-run), keeps every post-merge live check on its origin issue in its `## Live checks` section and runs each [post-merge check](#post-merge-checks) it can, and records newly discovered operator decisions in one pending decision issue per run.
    - After each round's merges and closures it labels directly [unblocked items](#selection) and releases relabel-only claims before another round claims remaining capacity, or before the next omitted-count round. With `count` omitted, another claim round runs in the same invocation before the final report, feedback and claim release only when the pass made durable progress — final work-item updates or closures directly unblocked, freed or created new ready work, or a walk claimed at least one item — and free ready work exists; a full pass that makes no durable progress stops even if a failed walk left a free ready item, reporting failed and held items. An explicit `count` stops at its cap ([repeat rules](#repeat-rules)). Run-level outcomes stay singular across all rounds: one final report, at most one new pending decision issue batch, one Agent Feedback submission after the final merge, and one final claim release. It never deploys or asks the operator questions.
- **`complete-live-verification` runs only when the operator invokes it.**
    - Every invocation is argument-free and claims every free legacy Live Verification Issue, every free issue labeled `waiting-for-deployment`, and every other free item labeled `needs-operator-action` or `approved-action-pending`. It repeats only its own procedure while another free item in those four claim sets can make progress now, within one coordinated rollout and its declared budgets; a pass whose remaining items only wait on operator steps, open bug fixes, missing prerequisites or exhausted budgets stops and reports them ([repeat rules](#repeat-rules)). It asks nothing, because `create-pending-work` records every approval. It runs the approved [operator actions](#operator-actions), deploys pinned `main` when a check or action needs it, runs the pending checks, and files an individual ready-for-agent bug issue for each failed check; each failed-check bug issue waits for a later `complete-pending-work` run, not the same invocation.
    - The only fix it writes is for a [deployment bug](#approvals-and-action-execution).

Target repository and overlap:

- Resolve the target GitHub repository from the checkout with `git remote`/`gh repo view` as described in [`issue-tracker.md`](issue-tracker.md).
- Each invocation touches only that repository.
- Invocations may overlap in one sandbox, because each claims its work items before doing anything else ([work claims](#work-claims)).

## Repeat rules

When `count` is omitted (`create-pending-work` and `complete-pending-work` with no `count`, and every `complete-live-verification` invocation, which takes no arguments), each skill repeats only its own procedure until no GitHub work item it can make progress on remains. Repeat passes have no cross-skill handoff: no skill starts another skill's procedure or reads and follows another skill's procedure as a repeat pass; a later run is a separate invocation. A repeat pass belongs to the same invocation and never resets run-level limits or budgets.

- **One run, repeated passes.** A repeat pass is part of the same run. It never resets run-level limits or budgets or repeats a run-level outcome: the at most two consolidated repair and focused re-review rounds per PR, the single coordinated rollout and its declared deadline, request and retry budgets, one final report, at most one pending-decision issue batch, one Agent Feedback submission after the final merge, and one final claim release stay singular across passes.
- **Claims stay held.** Selected-item and conflict-check claims stay held across repeat passes and release once at the final claim release. A claim made only to relabel a directly unblocked item still releases after relabeling and before the next walk.
- **No waiting.** Never wait, sleep or poll for future work. A pass that makes no durable progress ends the run.
- **`create-pending-work`.** One pass already claims every free eligible work item when `count` is omitted. It starts another pass only when the previous pass created or freed new free work this skill can make progress on now, such as by recording an answer or resolution, settling a routine choice or conflict, or closing an issue. Within one invocation it never re-asks an unanswered or declined operator decision and never re-handles an unchanged item; remaining unanswered or declined operator decisions, operator steps and blockers end that item and are reported. A pass with no new progress ends the run. An explicit `count` is one bounded pass capped at `count`.
- **`complete-pending-work`.** Existing bounded claim rounds stay. With `count` omitted, another claim round runs in the same invocation before the final report, feedback and claim release only when the pass made durable progress — final work-item updates or closures directly unblocked, freed or created new ready work, or a walk claimed at least one item — and free ready work exists. A full pass that makes no durable progress stops even if a failed walk left a free ready item; it never repeats merely because an unclaimable free ready item remains, and reports failed and held items. An explicit `count` keeps its bounded claim rounds under the run-wide hard cap and starts no repeat pass beyond the cap or after a walk claims nothing.
- **`complete-live-verification`.** The skill takes no arguments, so every operator invocation uses its no-count behavior and repeats its own procedure while another free item in its four claim sets can make progress now. A pass whose remaining items only wait on operator steps, open bug fixes, missing prerequisites or exhausted budgets stops and reports them. It asks nothing, fixes only deployment bugs, and its one coordinated rollout and declared deadline, request and retry budgets cover the whole invocation across repeat passes. A failed check's `ready-for-agent` bug issue waits for a later `complete-pending-work` run, not the same invocation.

## Skill handoffs

Each procedure has one owner; callers supply scope and authority rather than copying its steps:

| Skill | Responsibility | Handoff |
| --- | --- | --- |
| [align-design](https://github.com/YoungMahesh/software-factory/blob/main/.agents/skills/align-design/SKILL.md) | Discuss and confirm the design; obtain the next-action choice | Pass the confirmed design to `create-issue` or `implement-work` |
| [create-pending-work](https://github.com/YoungMahesh/software-factory/blob/main/.agents/skills/create-pending-work/SKILL.md) | Select work items, classify, resolve decisions, record answers, and update readiness | Use `create-issue` for required new decision issues or ordinary PR-origin routine-choice records; update existing records in place |
| [complete-pending-work](https://github.com/YoungMahesh/software-factory/blob/main/.agents/skills/complete-pending-work/SKILL.md) | Select ready work in bounded claim rounds, coordinate delivery, keep post-merge checks on their origin issues and run the checks it can, and maintain final records and the labels of items its merges or closures unblock | Use `implement-work` for delivery and bounded repairs; use `create-issue` for accepted bugs and decisions |
| [complete-live-verification](https://github.com/YoungMahesh/software-factory/blob/main/.agents/skills/complete-live-verification/SKILL.md) | Run approved operator actions, deploy, run pending live checks, and record results | Follow `deploy-core-factory-stack` for the rollout; use `implement-work` for deployment bug fixes and `create-issue` for bug and decision issues |
| [implement-work](https://github.com/YoungMahesh/software-factory/blob/main/.agents/skills/implement-work/SKILL.md) | Implement or repair, check, review, and merge assigned settled work | Use `pr` and follow `save-changes`; return evidence and remaining work to the caller |
| [create-issue](https://github.com/YoungMahesh/software-factory/blob/main/.agents/skills/create-issue/SKILL.md) | Deduplicate and publish ordinary or decision issues with the appropriate schema and labels | Return the created or matching issue and its state; leave existing-record maintenance to the caller |

**Inputs.**

- A handoff carries the verified target repository, agreed scope, accepted decisions and their evidence, relevant code/ADRs, observable acceptance criteria, dependencies, and known live checks. Include an existing issue/PR and branch when present.
- Delivery also carries the caller/run identity, assigned change sets, writing-subagent versus coordinator role, repair and retry limits, and who owns final records and feedback.
- A confirmed design is a valid delivery input without first creating an issue.
- Missing discoverable facts are investigated; missing operator decisions are returned as such.

**Authorization.**

- Design confirmation establishes the requested behavior, not permission to publish or implement.
- After confirmation, Align Design offers **Create GitHub issue** or **Implement now** and waits for the choice; the operator may end at agreement. Honor an already explicit action request without asking again.
- Issue creation authorizes publication of the agreed work; it does not by itself authorize implementation. An item carrying `ready-for-agent` is the explicit implementation request: the label satisfies an "explicit implementation request" gate in the item's body, and a `blocked` item does not.
- Implement now authorizes implementation through reviewed, gated merging, not deployment or unrelated issue publication.
- A shared-skill call inherits only the caller's authorized scope, access, roles and limits; it never starts a fresh backlog run or resets a repair, retry or deployment budget.

**Execution roles.**

- The coordinator owns delegation, ADR numbering, independent review, sequential merges and final records.
- Writing subagents receive only the preparation portion of `implement-work`: implement, check, commit, sync, push, and prepare/update the assigned PR. They never merge, edit issues, or submit feedback. Nested delegation is opt-in only when the brief explicitly authorizes it for a major task: max depth coordinator -> child -> grandchild; grandchildren never delegate, merge, edit issues, open PRs, or submit feedback, default to read-only research, review or tests, and write only in separate isolated worktrees that their first-level child integrates into its branch. Keep one PR owner per branch and at most 3 active grandchildren per parent; the parent verifies their results before using them.
- The coordinator completes the review/merge portion of the same procedure.
- Prepare independent changes in parallel; merge one at a time through the [merge gate](#merge-gate).
- Submit `save-changes` feedback once after the run's final merge, including bounded repairs, not once per subagent or PR.

**Outputs and failures.**

- Return branch, issue/PR URLs and head/merge commits, check verdicts and on-demand timing, review findings, routine choices with rationale, classified defect findings, operator decisions, external blockers, and remaining acceptance work. Complete Pending Work also returns its [progress report](#progress-report).
- Distinguish merged implementation from satisfied live checks.
- Stop dependent work on a failed gate or missing decision/prerequisite, and continue independently safe settled work within the original limits.
- Helpers return decisions to the caller: Align Design resumes discussion for a design decision; Complete Pending Work and Complete Live Verification record pending decisions without asking in chat. Complete Live Verification asks nothing; approvals are asked by `create-pending-work` ([operator actions](#operator-actions)).
- Report missing prerequisites as blockers, not design questions.
- Issue publication still needs the caller's authority.

**Repeatability.**

- Reuse a matching issue or canonical decision block, preserve actual answers and evidence, and repair an existing PR on its own branch; never open a replacement PR.
- If a request may already have published an artifact, reconcile it before retrying.
- Deduplication is a targeted lookup of the same finding or work, not permission to classify or relabel unrelated backlog items.
- A repeat pass belongs to the same invocation under [repeat rules](#repeat-rules); a rerun is a separate invocation and never implies another rollout or clears a required live check from merge evidence.

**Supporting skills.**

- [detailed-questions](https://github.com/YoungMahesh/software-factory/blob/main/.agents/skills/detailed-questions/SKILL.md) owns decision-question formatting and answer interpretation; callers own which decisions may be asked, design agreement, and action authorization.
- [pr](https://github.com/YoungMahesh/software-factory/blob/main/.agents/skills/pr/SKILL.md) owns PR descriptions/evidence.
- [save-changes](https://github.com/YoungMahesh/software-factory/blob/main/.agents/skills/save-changes/SKILL.md) owns commit/sync/check/PR/merge mechanics.
- [deploy-core-factory-stack](https://github.com/YoungMahesh/software-factory/blob/main/.agents/skills/deploy-core-factory-stack/SKILL.md) retains deployment authority, budgets and acceptance.
- Consult `codebase-design` or `domain-modeling` for module design or terminology/ADR work when needed.

### Issue handoff content

- **Ordinary design issue:** the problem and desired behavior, scope and exclusions, agreed decisions with truthful confirmation evidence, final Mermaid diagram, relevant code/ADR links, unchecked observable acceptance criteria, and deferred details/dependencies/live checks. A design agreement is settled scope; do not invent an operator quotation or add the decision-issue follow-up marker to an ordinary issue.
- **New bug issue:** carries the [bug evidence](#bugs-found-during-the-run).
- **Decision issue:** uses the existing [pending decision issue](#pending-question-issues) or [answer-recording](#answer-recording) schema, including its hidden marker, status and explicit origins.

Publication by `create-issue`:

- It applies [labels and live checks](#labels-and-live-gates) at publication, using the label mapping in `triage-labels.md`: ordinary unblocked agreed work is `ready-for-agent`; an unresolved operator decision or external prerequisite makes it `blocked` with its cause.
- Required live checks are recorded in the body with their evidence.
- It publishes only to the verified target repository with the authorized caller's content.
- The publisher never invents answers, ticks acceptance, closes work, or changes unrelated records.
- Existing issue-body, checklist and label maintenance stays with the authorized caller under the sections below.

### Progress report

`complete-pending-work`'s final report covers all claimed items, claim rounds and repeat passes and also states:

- pre-existing work items closed by the run;
- follow-up issues filed by the run by kind: bug, decision;
- net issue change attributable to the run: issues closed minus issues opened by the run, including follow-ups;
- current open counts by label: ready (`ready-for-agent`), blocked (`blocked`), operator decision (`needs-operator-decision`), and legacy Live Verification Issues (`only-live-verification`), across open PRs and issues.

Obtain the current open counts with read-only label counts only; never inspect or update work items outside the scope the run handles to produce them.

## Decision authority

[ADR 0236](../adr/0236-routine-engineering-decisions-belong-to-agents.md) assigns routine engineering decisions to agents within authorized work.

**Routine choices (agents decide):**

- Investigate the code, evidence, repository conventions, accepted ADRs, and recorded operator decisions first; choose a compatible default, using sound engineering practice where these leave details open.
- Missing documentation, uncertainty, or several reasonable implementations require investigation, not automatic escalation.
- Coordinators and subagents may settle behavior-preserving cleanup or refactoring, validation and error details, tests, and established safeguards when those choices stay within this boundary.
- Record the chosen outcome with a compact rationale and evidence in the work record; do not request approval merely to document an already approved decision or ADR.

**Operator decisions (reserved for the operator):**

- Consequential product, public-contract, or architecture choices.
- Substantive amendment or reversal of accepted ADRs.
- Overriding a recorded operator choice.
- Significant new cost, data, security, or recovery risk.
- Irreversible actions beyond existing authorization.
- Expressly reserved approvals.

Approving a step whose outcome is already settled, such as an authorized irreversible operation, is an approval of an [operator action](#operator-actions), recorded as an operator decision until answered ([ADR 0250](../adr/0250-approvals-are-decisions-and-operator-steps-are-the-only-operator-actions.md)).

**Limits:**

- Every operator question must identify the concrete consequence or cited rule requiring operator judgment.
- A routine implementation detail does not become an operator decision merely because it was previously phrased as a question.
- Preserve real operator answers and rejections; never relabel them as agent choices or silently override them.
- Missing credentials, authorization, infrastructure, or required live evidence remain non-decision blockers.
- This authority changes neither task scope nor operational safety, checks, review and merge gates, attempt limits, budgets, or role permissions.
- `create-pending-work` still only triages and writes issues.
- `complete-pending-work` implements agent-settled work, including reasonable discoveries during writing or repair, in the same invocation under its existing limits.
- When a run discovers an operator decision or external prerequisite in a selected work item, independently safe settled slices still proceed and dependent work waits; no implementation or merge may assume missing approval.
- A work item already known to need one is still `ready-for-agent` while an agent can start another part of it ([Labels](#labels-and-live-gates)); only that part is delivered.

**Sandboxes:**

- Terminating a sandbox the run did not launch is an irreversible action beyond existing authorization, so it is reserved to the operator.
- An agent terminates only the sandboxes its own run launched, or a sandbox an approval names ([ADR 0250](../adr/0250-approvals-are-decisions-and-operator-steps-are-the-only-operator-actions.md), amending [ADR 0238](../adr/0238-agents-never-terminate-sandboxes-they-did-not-create.md)). It reports any other sandbox instead of closing it.

## Operator actions

An **operator action** is a step that needs the operator's approval or the operator's own hands before agent work or acceptance can proceed. It differs from an operator decision, which chooses between outcomes: an action carries out a settled outcome, and the operator's approval of it is an operator decision until answered ([ADR 0250](../adr/0250-approvals-are-decisions-and-operator-steps-are-the-only-operator-actions.md)). While a choice is open, record the [decision](#pending-question-issues); record the action once it is answered.

- **Approval:** an agent runs the commands after the operator approves them, such as a purge or a secret cutover. The approval is an operator decision (`needs-operator-decision`) that `create-pending-work` asks and records; a yes adds `approved-action-pending` ([ADR 0250](../adr/0250-approvals-are-decisions-and-operator-steps-are-the-only-operator-actions.md)).
- **Operator steps:** only the operator can perform them, such as an OAuth sign-in or saving a credential. They carry `needs-operator-action`. A step an agent could perform is an approval, not an operator step: terminating a sandbox the run did not launch needs an approval that names that sandbox ([ADR 0250](../adr/0250-approvals-are-decisions-and-operator-steps-are-the-only-operator-actions.md), amending [ADR 0238](../adr/0238-agents-never-terminate-sandboxes-they-did-not-create.md)).
- **Not an action:** work an agent is already authorized to do. The only deployment in it is `complete-live-verification`'s own [rollout](#running-live-verification), which the invocation authorizes.
- **Other deployments and production records:** any deployment outside that rollout, such as of a recorded commit, and any production record edit, is an action that needs approval. Such a deployment is not operator-only: after approval an agent runs it through the Factory Host ([ADR 0220](../adr/0220-live-verification-runs-from-factory-repository-sandboxes-through-the-factory-host.md)). Reclassify an issue body that says it is.

Record each action in the body of the item it gates. Label the item `needs-operator-decision` while an approval is open, `approved-action-pending` once it is approved, and `needs-operator-action` for an operator step:

```markdown
### Action <k>: <action name>

- Target: <exact resource and environment>
- Commands: <exact commands an agent runs once approved, or none>
- Operator steps: <instructions for what only the operator can do, or none>
- Preconditions: <read-only checks that must hold just before it runs>
- Effect: <what changes>
- Undo: <how to undo it, or "Irreversible: cannot be undone">
- Unblocks: <items, parts or checks that wait on it>
- Action state: pending
```

- `Action state` is `pending`, `done` or `obsolete`. Action numbers never change.
- A run adds `Result:` with the date and evidence: approved, declined, unanswered, skipped, failed or done. A declined, unanswered, skipped or failed action stays `pending`.
- Find exact targets and commands from the code and environment before recording them; say what is still unknown, never guess. A record lives in an issue or PR body, so it holds no secret value and no private project or operator detail ([VISION](https://github.com/YoungMahesh/software-factory/blob/main/VISION.md) principle 1); use a placeholder or configuration name instead.
- `create-pending-work` asks for approval of an [operator action](#operator-actions) as an operator decision; `complete-live-verification` asks nothing and runs the approved actions.

## Selection

When given, `count` is a hard limit on the selected work items (PRs and issues), never a count of qualifying work. When `count` is omitted, every currently free eligible work item is selected. With an explicit `count` no repeat pass runs beyond the cap; omitted-count repeats follow [repeat rules](#repeat-rules).

1. Build one list of open non-draft PRs targeting `main` and open issues, leaving out [Live Verification Issues](#live-verification-issues).
2. Order it per skill, with no group priority:
    - `create-pending-work` orders newest `createdAt` first for triage.
    - `complete-pending-work` orders oldest `createdAt` first (FIFO, `walk --order oldest`), so newly filed items cannot preempt older ready backlog.
3. Apply each skill's label filter:
    - `create-pending-work` keeps every work item: `blocked`, unlabeled and `ready-for-agent`. An unlabeled item is new and needs triage, and a ready one can conflict with another selected item.
    - `complete-pending-work` keeps `ready-for-agent` work items only.
4. `create-pending-work` takes the first `count`, or every free eligible item when `count` is omitted. `complete-pending-work` claims in bounded rounds: with an explicit `count`, each round takes the first `remaining` free items, where `remaining` is `count` minus the selected work items already claimed in earlier rounds; when `count` is omitted, each round takes every currently free item. Claimed items are removed from the candidate list before the count is taken, so they take no slot ([work claims](#work-claims)).

The selection is fixed per claim round:

- Each round's selection is fixed once claimed, before any inspection; all rounds' selected items are the run's selection.
- With an explicit `count`, every selected work item counts toward `count`, including one that turns out to be fixed, outdated, duplicate, already settled, or blocked by something found later, and no other item replaces it. A later round claims only remaining capacity; it never replaces an item selected in an earlier round. When `count` is omitted, each round selects every currently free eligible item instead.
- Never search, reconcile labels for, classify, or update work items outside the selection, apart from the exceptions below.
- After a round's merges, closures and unblocked-item relabeling, `complete-pending-work` starts another claim round in the same pass while a free `ready-for-agent` item exists and either `count` is omitted or total claimed is below `count`; it uses the remaining capacity when `count` is given. A walk that returns no claimed items ends the claim rounds for the pass and is not durable progress, even if it lists free ready items in `failed`; the walk claims nothing when no free `ready-for-agent` item exists. When `count` is omitted, another claim round runs in the same invocation before the final report, feedback and claim release only when the pass made durable progress — final work-item updates or closures directly unblocked, freed or created new ready work, or a claim round claimed at least one item — and free ready work exists. A full pass that makes no durable progress stops even if a failed walk left a free ready item; report failed and held items. With an explicit `count`, the run stops at `count` total claimed or when a walk claims nothing and starts no repeat pass beyond the cap. It never waits, sleeps or polls for future ready items. Each claiming round adds at least one claimed item, so a run makes finitely many rounds. Held or failed items take no count slot and are never inspected; report them.

Exceptions:

- **Conflict check.** [The conflict check](#conflict-check) lets `complete-pending-work` read every open ready item and maintain the ones that conflict with a claimed item.
- **Linked context.** Read a work item directly linked from a selected one (a decision issue, origin, or blocker) only as needed for context. Do not search from it, classify it, or update it.
- **Answered origins.** `create-pending-work` may change only the labels, with an evidence comment, of the direct origin of a block it answers or resolves, even outside the selection ([Labels](#labels-and-live-gates)).
- **Unblocked items.** After a round's merges and closures, `complete-pending-work` may change only the labels, with an evidence comment, of the open items those merges or closures directly unblocked: those whose recorded blocker (native `blocked_by`, `Blocked by: #<n>`, or a gate in the body) names a PR it merged or an item it closed in that round. It claims each one first and leaves one held by another run unchanged. It clears `waiting-on-issue` when no dependency or routed-scope gate remains, and applies `ready-for-agent` only when nothing else gates the item; otherwise it keeps or applies `blocked` with its remaining cause labels. It releases a claim made only to relabel the item after relabeling and before the next walk, so the same run can claim a newly ready item as work and other runs are not blocked; an item already claimed as selected work stays held across repeat passes until the run's single final release.

What counts as one work item:

- **One work item.** A decision issue and its open origin PR or issue are one work item, ordered by the newer of the two.
    - An issue referenced by a selected PR's title or body as the whole reference `#<n>` is still its own work item; handle it together with that PR, which carries the implementation.
    - A decision issue whose origin is a Live Verification Issue is a work item of its own.
    - [Skill-created decision issues](#recorded-answers-pending-questions-and-routing) carry the hidden body marker `<!-- complete-pending-work:follow-up -->`.
- **Closed origin.** A decision issue whose origin is closed or absent is a work item of its own.

Reconcile existing pending blocks first, per [decision reconciliation](#recorded-answers-pending-questions-and-routing), for the selected records and their linked origins only. A stale `blocked` label outside the selection stays until a later run's walk selects it.

## Recorded answers, pending questions, and routing

Read and reconcile decision state before backlog exclusions, routing, selection, labels, or asking. Decision state is:

- The `Recorded operator decisions` section marked by `<!-- complete-pending-work:recorded-answer -->` in an issue body; those answers apply to that issue.
- Compact agent-choice records in the originating or normal work issue body; those choices are settled work, with their recorded rationale/evidence and remaining outcomes.
- Open decision issues, whose blocks each state `Status: pending`, `Status: answered`, or `Status: resolved-by-agent`. A legacy block without a status is treated as answered; preserve its actual answer.

**Reconciling pending blocks** (both skills):

- Investigate existing pending blocks under [decision authority](#decision-authority), including their linked open PRs and issues even when normal backlog exclusions or prior pending routing would skip them.
- Resolve genuinely routine questions in place before routing:
    - Preserve the original question, origin fields, history, and every real operator answer or rejection.
    - Set `Status: resolved-by-agent` and add the chosen outcome, resolving agent/run attribution and date, brief rationale/evidence, and required remaining outcomes.
    - Do not use `answered`, invent an operator answer, or infer that implementation or acceptance is complete.
- Questions that are still operator decisions stay `pending` and retain their canonical question record.
- If evidence cannot establish a compatible choice, investigate further or record the actual blocker; uncertainty alone does not establish operator ownership.

**New routine choices:**

- Persist only the compact outcome, agent attribution, rationale/evidence, and remaining work in the originating or normal work issue body.
- For backlog PR-origin work, reuse a linked normal issue, or create an ordinary work issue through `create-issue` if none exists.
- Direct design delivery without an issue records these choices in the PR and returns them to Align Design; it does not require publishing a new issue.
- Never create an extra decision issue for a new routine choice.
- Existing pending blocks keep their decision-issue location when resolved in place.
- Decision reconciliation adds only the decision records and linked origins it touches to the run's updates, never other work items.

**Block contents:**

- Each decision-issue block has an explicit `Originating PR: #<n>` or `Originating issue: #<n>` field with links.
- An answered block contains the complete numbered question (with recommended answer, consequences, and Mermaid diagram), origin, unambiguous operator answer, and required outcomes: ADR change, implementation change, both, revert/cleanup, or rejection.
- A resolved-by-agent block retains that question material and origin, plus the agent-resolution fields above.
- A pending block contains the same question material and origin without an answer; `create-pending-work` asks it, and `complete-pending-work` never asks it in chat or creates a duplicate.

**Settled records:**

- A recorded operator answer or agent resolution is settled and is never asked again. Convert it to its required outcomes.
- Leave decision records intact when rewriting an issue body; removing a decision gate never satisfies remaining implementation, checks, or live checks.
- Keep the issue open until those outcomes are verified, including on `main` for implementation and against the live environment for a live check.
- For a recorded rejection, `complete-pending-work` opens no PR, and closes with a comment a PR that implements only rejected work.

**Routing:**

- A block whose `Originating PR` or `Originating issue` names an open work item belongs to that item (a Live Verification Issue is not a work item).
    - Pass `answered` and `resolved-by-agent` blocks into its classification as settled; a `pending` block gates the work that depends on it, and the item's state follows [Labels](#labels-and-live-gates).
    - The decision issue and its open origin are one work item under [Selection](#selection), so neither is asked or implemented twice.
- `create-pending-work` asks and updates the canonical block in the decision issue, never a duplicate from the origin.
- A decision issue whose origin is closed, absent or a Live Verification Issue is its own work item, and `complete-pending-work` applies its settled blocks. `complete-live-verification` also reads the settled blocks of the issues it claimed.
- Existing open follow-up decision issues created under earlier routing remain valid and follow these rules.

`complete-pending-work` consumes agent-resolved outcomes in the same invocation when the originating work item is selected, within its normal selection (the count cap when given, or every free item when omitted) and scope. It never asks settled blocks again.

## Conflict check

Work items **conflict** when their requested outcomes cannot both hold, one duplicates or replaces another, or one must land before another. Touching the same file is not a conflict.

**When and how:**

- Both backlog skills check after selection and before recording answers or implementing. `complete-pending-work` checks each claim round's newly claimed items after selection and before recording answers or implementing that round.
- One read-only subagent compares titles and bodies, reading linked records and code only to confirm a suspected conflict.
- Every run, every repeat pass and every `complete-pending-work` claim round checks again; no "already checked" marker is kept.

**Scope:**

- `create-pending-work` compares its selected items with each other, so a `count` of `1` compares nothing, and an omitted `count` compares every currently free item.
- `complete-pending-work` compares each round's newly claimed items with each other and with every other open `ready-for-agent` PR and issue, including items claimed in earlier rounds, listed with `gh issue list` and `gh pr list --label ready-for-agent`.
- Live Verification Issues are never compared.

**Routine conflicts** are settled by the agent under [decision authority](#decision-authority):

- Close a duplicate or replaced item, narrow its scope per [issue maintenance](#issue-maintenance), or set an order.
- Record the outcome, rationale and evidence in each affected item.
- When an item must wait for one this run does not deliver, add the native blocker or `Blocked by:` line and apply the [state label](#labels-and-live-gates) and the `waiting-on-issue` cause label, naming the blocking issue(s) in the body.

**Conflicts that need the operator** are never guessed:

- Each affected item gets `needs-operator-decision` and links to the question, and the conflicting work is neither implemented nor merged. Its [state label](#labels-and-live-gates) is `blocked` unless an agent can start a part the conflict does not touch.
- Each conflict gets **its own decision issue**, using the [pending decision issue](#pending-question-issues) schema with one `Originating PR:` or `Originating issue:` line per affected item. This is the exception to one pending decision issue per run.
- Reuse an existing block for the same conflict.
- `complete-pending-work` files the issue and continues with every unaffected item.
- `create-pending-work` asks in its question round and records a clear answer in one affected issue body, linked from the others (PR-only conflicts follow [answer recording](#answer-recording)); an unanswered conflict gets the decision issue.

**Items outside the selection:**

- They are claimed with `pending_work_claims claim` before any write and released with the run's other claims.
- They are maintained only for the conflict, never implemented, and take no `count` slot when a `count` is given.
- An item held by another run is read and reported, never edited.

## Classification brief

Dispatch one read-only subagent per item, splitting a large item across read-only subagents when useful. Each returns a compact triage report and changes no files.

**The report:**

- **State:** whether an agent can start any part of the item now, and which part ([Labels](#labels-and-live-gates)).
- **Operator actions:** each [operator action](#operator-actions) the item or a check on it waits for, with the fields of its record.
- **Settled items:** work fixed by accepted ADRs, [`domain.md`](domain.md), [`GLOSSARY.md`](../reference/glossary.md), docs, current code, a recorded operator answer, or a compatible agent choice under [decision authority](#decision-authority). Cite supporting files and affected paths, and give a compact rationale/evidence for new agent choices. Convert each settled decision to its required outcomes; distinguish independent slices from dependent work.
- **Operator decisions:** only choices reserved by [decision authority](#decision-authority). For each, return the origin facts: what the agent wants to do, the steps or actions and results that led there with links to the item or PR, the concrete consequence or cited rule requiring operator judgment, and a recommended answer.
- **Blockers:** non-decision blockers such as open native blockers (per [`issue-tracker.md`](issue-tracker.md)), dependency issues, unavailable infrastructure, credentials that cannot be supplied in chat, or an externally required check. Report every live check (see [Labels and live gates](#labels-and-live-gates)) with its live check record; a pending post-merge live check does not block a merge; it stays on its issue with the cause that gates it. Report blockers; never turn them into questions.
- **Defects:** classify each defect found under [Bugs found during the run](#bugs-found-during-the-run), with expected and observed behavior, reproduction or evidence, origin, and whether the fix is settled and within the item's scope.

**By record type:**

- **PR:** classify failing required checks, mergeability and conflicts, unresolved review comments, PR body evidence, and settled decisions routed to it, and judge whether repair stays within the PR's settled scope.
- **Ordinary issue:** classify each requested behavior against current `main` and accepted ADR amendments as already fixed, outdated, remaining and needing implementation, remaining and needing an operator decision, or blocked by a non-decision blocker. Cite evidence for completed and outdated parts and state the remaining scope for a partial body rewrite.
- **Decision issue:** reassess pending blocks first; route settled blocks to open origins, and classify their remaining outcomes separately only when the origin is closed or absent.

**Sandbox existence:** `Sandbox.from_id` does no existence check: it returns a handle with no server-side validation or status inspection ([Modal SDK reference](https://github.com/YoungMahesh/software-factory/blob/main/.agents/skills/modal/references/api/Sandbox.md)). Existence needs `poll()`, which asks Modal. Only `modal.exception.NotFoundError` from `poll()` means the sandbox is absent; any other error is inconclusive. `_probe_profile` in `sandboxes/sandbox/_sandbox_lookup.py` implements this rule. Live confirmation that Modal raises `NotFoundError` for a missing ID is pending on the live check in #810.

Subagents investigate and choose within decision authority; only genuine operator decisions or actual non-decision blockers return as such.

A triage report with settled work, recorded answers, agent resolutions, or non-decision blockers yields no question: persist routine choices, leave implementation or merge to `complete-pending-work`, and report blockers. The work item still counts toward `count` when one is given.

## Issue maintenance

**Evidence:**

- Apply these rules in both skills, using current `main`, accepted ADR amendments, and settled decision records as evidence.
- A decision record establishes the chosen outcome, not its delivery.
- Ordinary code classification verifies against `main` only: never scan merged PRs.
- Accepting a live check separately requires the evidence described under [Running live verification](#running-live-verification).
- Never close or rewrite from an uncertain verdict.

**Outcomes:**

- **Fully fixed or outdated:** post one comment citing the evidence (merged PR, current code or docs, or accepted ADR amendment), then close the issue per [`issue-tracker.md`](issue-tracker.md). Do not rewrite the body first. An issue with an open live check is not fully fixed: leave it open with the check recorded, even when the merged code is complete, until its checks pass or are obsolete ([post-merge checks](#post-merge-checks)).
- **Partly fixed or outdated:** rewrite the active body to the remaining requested behavior, with a short `Completed / outdated` section listing each finished or obsolete part and its evidence or link. Preserve still-relevant rationale and every recorded-decision block. Leave the issue open for the remainder.
- **Closing in `complete-pending-work`:** close a work item only when all its requirements, decisions, required live checks and blockers are satisfied, or its remaining checks are passed or obsolete ([post-merge checks](#post-merge-checks)); otherwise keep it open with its remaining scope.

**Checklist reconciliation:**

- Only the `complete-pending-work` coordinator, in its work-item update pass (step 7) for the items it handled, may reconcile an ordinary implementation checklist on a selected issue. It reconciles each selected issue once, after the last claim round that handled it and before the run's final report.
- It may tick a `- [ ]` item to `- [x]` or append a `(merged #<PR>, <sha>)` annotation only when `origin/main` verifies that item and it can cite the merged PR and delivering commit.
- No merge ticks a live checklist item; a [post-merge check](#post-merge-checks) stays unticked until it passes.
- These limited edits preserve all other author text and never treat a follow-up decision body or PR body as an issue checklist.
- A body rewrite covers only scope a checklist cannot express.
- `create-pending-work` never ticks or annotates, and writing subagents stay forbidden from editing issues.

**Scope and reversions:**

- Apply these rules only to the [selected work items](#selection) from every claim round and repeat pass, their linked decision issues and origins, items in a [conflict](#conflict-check), bug issues the run files or updates, items a live verification run claimed, and the labels of [unblocked items](#selection).
- Decision reconciliation permits only decision and label updates outside the usual implementation scope.
- Leave every other issue untouched.
- Already-merged work is never reverted automatically.

## Asking operator questions

**Who asks:**

- Of the two backlog skills, only `create-pending-work` asks the operator.
- `complete-pending-work` and `complete-live-verification` never ask; `create-pending-work` asks each operator decision and [approval](#approvals-and-action-execution). Complete Pending Work and Complete Live Verification record unanswered decisions through pending decision issues and skip the affected work.
- Align Design also uses the question helper for design decisions while retaining its own agreement and next-action flow.
- Shared helpers and writing subagents return new decisions to their caller rather than starting a conversation.

**How to ask:**

- Use [detailed-questions](https://github.com/YoungMahesh/software-factory/blob/main/.agents/skills/detailed-questions/SKILL.md) for question channel and formatting, the answerable frontier, and interpretation of replies.

**What to ask:**

- Only operator decisions under [decision authority](#decision-authority) go to the operator; look up every fact the environment or codebase can answer.
- Identify the concrete consequence or rule requiring judgment in each question.
- Record only unambiguous answers.
- Never turn external blockers or credentials that cannot be supplied in chat into questions.

## Pending-question issues

**Collecting questions:**

- When `complete-pending-work` or `complete-live-verification` encounters an unanswered operator decision and no open decision issue already has a pending block for it, it collects the question for the run ([conflicts](#conflict-check) get one issue each).
- At the end of the run, after all repeat passes, it creates **one pending decision issue** in the target repository containing all newly collected questions, or creates no issue when there are none.
- Never duplicate a question already recorded in an open decision issue; report that block instead.

**Publishing:**

- Publish through `create-issue` with a concise title naming the questions, the hidden marker `<!-- complete-pending-work:follow-up -->`, and one block per question separated by a horizontal rule (`---`).
- Each block has `Status: pending`, the complete numbered question with origin, Mermaid diagram, recommended answer, consequences, and links, and its explicit `Originating PR: #<n>` or `Originating issue: #<n>` field.
- The caller supplies the complete canonical question records, origins, required outcomes, relevant deduplication context and labels, and maintains existing canonical records in place.
- Include no secrets or private project details; omit sensitive material and report the omission.
- The publisher applies `blocked` and `needs-operator-decision` to the new issue; the caller applies `needs-operator-decision` and the correct state label to each open origin, per [Labels and live gates](#labels-and-live-gates).

**Afterwards:**

- Leave the affected PR or issue open and stop only dependent work; the run never asks the operator.
- A live check that can never run is such a decision: waive the check, or build a way to run it. `complete-live-verification` collects it.
- A later `create-pending-work` run reconciles authority first, asks each remaining operator-decision pending block, and updates that same block to `Status: answered` only for an unambiguous operator answer.
- Leave unanswered or ambiguous operator-decision blocks `Status: pending`.
- Either skill can resolve a routine pending block as `Status: resolved-by-agent` under the reconciliation rules.
- Close a decision issue only once no block is pending and every outcome from `answered` or `resolved-by-agent` blocks has merged, verified, or is rejected with nothing left.

## Answer recording

`create-pending-work` records only clear operator answers from the current run. If no answer is clear, make no operator-answer edits and create no answer issue. This does not undo or prohibit earlier routine decision reconciliation, issue maintenance, or label updates.

**Where each answer goes:**

- **Existing pending block:** update the block in the decision issue in place to `Status: answered`, adding the complete question if needed, unambiguous answer, required outcomes, and links. Never create a second decision issue for an answer recorded in an existing one.
- **New issue-origin answer:** update the originating issue body directly. Add or extend a `Recorded operator decisions` section introduced by the hidden marker `<!-- complete-pending-work:recorded-answer -->`, with each complete numbered question (including recommended answer, consequences, and Mermaid diagram), origin, unambiguous answer, required outcomes, and links. Separate blocks with `---`. Do not create a decision issue when no pending block already exists.
- **New PR-origin answer:** publish through `create-issue` one decision issue in the target repository containing all clear new PR-origin answers from the run. Give it a concise title, the hidden marker `<!-- complete-pending-work:follow-up -->`, and for each answer a `Status: answered` block with the complete numbered question (including recommended answer, consequences, and Mermaid diagram), origin, unambiguous answer, required outcomes, and explicit `Originating PR: #<n>` field with links. Separate blocks with `---`. Create no issue when there are no clear new PR-origin answers.

**Rules:**

- A mixed run updates existing pending blocks in place, writes new issue-origin answers in their issue bodies, and batches only new PR-origin answers in one decision issue.
- The issue body or decision issue is the durable record; do not write answers to repository files or the Factory State Store, and create no duplicates.
- `create-pending-work` never implements operator answers or agent resolutions. A later `complete-pending-work` run applies them; agent choices settled within a completion run need no intervening question run.
- After recording, relabel per [Labels and live gates](#labels-and-live-gates).

## Labels and live gates

The labels and live check rules come from [`triage-labels.md`](triage-labels.md), and [ADR 0237](../adr/0237-pending-work-counts-bound-the-queue-and-labels-are-the-handoff.md) amends [ADR 0228](../adr/0228-blocked-issues-carry-a-blocked-label.md) to record the contract; [ADR 0244](../adr/0244-operator-actions-are-approved-once-and-blocked-means-nothing-can-start.md) (amended 2026-12-27) owns startable work, operator actions and the cause-label names, and [ADR 0249](../adr/0249-post-merge-checks-stay-on-their-issues-and-labels-have-categories.md) adds `waiting-for-deployment`, the four label categories and checks kept on their issues.

- The issue or PR body is the source of truth: pending questions, the live check record, blocker links, and the checklist explain a label; labels mirror them.
- Record each change in a comment with its evidence.
- Labels apply to PRs and issues alike.

**The labels:**

- **Exactly one state.** Every open PR and issue carries `blocked` or `ready-for-agent`, never both. An unlabeled item is new and awaiting triage by `create-pending-work`. Whoever opens an issue or PR applies one at creation.
- **`ready-for-agent`** means an agent can start at least one part of the item now: implement, repair or merge settled work, or run a [post-merge check](#post-merge-checks). Gates on its other parts stay recorded in the body.
    - For a PR it does not mean ready to merge; checks, review and ADR alignment still gate the merge.
    - A pending post-merge check does not block the merge; `complete-pending-work` runs it when it can, and otherwise it stays on its issue with the cause that gates it ([post-merge checks](#post-merge-checks)).
- **`blocked`** means no agent can start any part of the item. What gates a part, and therefore blocks an item with no other part to start: an unanswered operator decision or pending block, a missing credential, authorization or infrastructure, an open native blocker or remaining scope routed to an open issue (per [`issue-tracker.md`](issue-tracker.md), including the `Blocked by:` fallback), an operator step, or an approved [operator action](#operator-actions) that only `complete-live-verification` runs, a deployment that only `complete-live-verification` performs, or a required live check that cannot run and stays on the item.
    - A live check that a PR needs before it is safe to merge is one of its checks and still gates that merge: a run that cannot run it without deploying does not merge the PR.
    - Name the cause with a cause label and record it in the body.
- **Linked pair.** A PR and an issue it references as the whole `#<n>`, other than a Live Verification Issue, share one state: both are `blocked` only when no agent can start any part of either, and otherwise both are `ready-for-agent`, so a waiting PR never blocks its own prerequisite. Apply each change to both, even when one is outside the selection.
- **Cause labels** may sit beside either state label; an item can carry more than one. Each gate that holds a part back carries its label, on a blocked or a ready item, and a blocked item carries at least one:
    - **`needs-operator-decision`:** at least one unanswered operator decision, including the open origin of a pending block (its body links to the decision issue) and an approval of an action an agent can perform that is not yet answered. Clear it once every decision is `answered`, `resolved-by-agent`, or obsolete. These states clear only the decision gate.
    - **`needs-operator-action`:** an operator step waits on the operator's own hands, a step no agent can perform even when asked, such as a sign-in. The body records the step. Clear it when no operator step is pending.
    - **`approved-action-pending`:** an approved [operator action](#operator-actions) has not run yet. Only `complete-live-verification` runs it, so the item is `blocked` while it holds the label. Clear it when the action is `done` or `obsolete`; a failed action keeps it for a retry.
    - **`waiting-on-issue`:** an open native blocker (`blocked_by` or `Blocked by: #<n>`) or remaining scope routed to an open origin issue gates any required part of the item. The body names the blocking issue(s). Apply it in both skills' label reconciliation and whenever a [conflict check](#conflict-check) adds a native blocker or `Blocked by:` line; clear it when no dependency or routed-scope gate remains.
    - **`waiting-for-deployment`:** a required part of an issue waits for a deployment that only `complete-live-verification` performs. Triage and `complete-pending-work` add it. That run clears it once its rollout has finished, or once the rollout has failed and its blocker is recorded, and then sets the status. A pull request never carries it, because a deployment of `main` cannot test a pre-merge check.
- **Claim marker.** `claimed` is a process marker, not a state. It sits beside the state label, never changes `blocked` or `ready-for-agent`, and is not described by the body. Its claim comment names the holding thread ([work claims](#work-claims)).
- **Kind.** A GitHub issue type (`Bug`, `Feature` or `Task`) names what an item is, and it is optional. `only-live-verification` is a legacy kind label: it marks a [Live Verification Issue](#live-verification-issues) created before ADR 0249, and it marks the kind, not a state.
- **Live checks** have no label.
    - Each live check is recorded in the body: the remaining check, target environment and revision, expected result and clearing evidence, blocker, and operator action or none.
    - A live check is never an operator decision.
    - A post-merge check sits in its origin issue's `## Live checks` section ([post-merge checks](#post-merge-checks)).

**Who changes labels:**

- `create-issue` applies labels at creation for its caller.
- `implement-work` prepares PR labels and returns discovered state changes; the coordinator updates the handled records within the caller's scope.
- Direct design delivery uses the same state and live check meanings without selecting backlog work or modifying unrelated records.
- `create-pending-work` labels each selected work item from its current facts, and changes only the labels of the direct origin of a block it answers or resolves, even outside the selection. It applies `ready-for-agent` when an agent can start any part, otherwise `blocked`, and adds or removes each cause label. It asks and records each approval as `needs-operator-decision`, and applies `approved-action-pending` when an approval is answered yes. It applies `waiting-on-issue` when an open native blocker or remaining scope routed to an open origin issue gates any required part, and clears it when no dependency or routed-scope gate remains.
- `complete-pending-work` labels what it creates and handles.
    - It opens PRs and accepted bug issues as `ready-for-agent` (a bug issue is `blocked` when no agent can start it).
    - It applies the cause label matching each gate it records or confirms: a decision issue carries `blocked` and `needs-operator-decision`, each open origin of a new pending block carries `needs-operator-decision`, an item waiting on an operator step carries `needs-operator-action`, an approval it records carries `needs-operator-decision`, an issue whose check waits on a deployment carries `waiting-for-deployment`, and an item gated by an open native blocker or remaining scope routed to an open origin issue carries `waiting-on-issue` with the blocking issue(s) named in the body. It clears each cause label when its gate is gone, including `waiting-on-issue` when no dependency or routed-scope gate remains.
    - After handling an item, if nothing is left that an agent can start, it labels the item `blocked`, so a later run does not select it again.
    - It relabels outside the selection only for items in a [conflict](#conflict-check) and items its rounds' merges or closures [unblocked](#selection). For an unblocked item it clears `waiting-on-issue` when no dependency or routed-scope gate remains, applies `ready-for-agent` only when nothing else gates the item (otherwise `blocked` with remaining cause labels), records an evidence comment, and releases a relabel-only claim before the next walk.
- `complete-live-verification` labels the items it claimed, their linked pair (claiming an unclaimed partner first), and the bug and decision issues it files with their open origins. It clears `approved-action-pending` once an approved action is `done` or `obsolete`, and `needs-operator-action` when no operator step is pending. After its rollout it clears `waiting-for-deployment` from each claimed issue whose deployment has run or failed with its blocker recorded, and sets that item's status from what remains. It relabels nothing else.
- A `blocked` item outside every selection keeps its label until a later walk selects it, unless a merge or closure unblocks it.

**Clearing a required live check:**

- It needs recorded evidence that satisfies it, or a finding that the requirement is obsolete.
- Merged code and offline tests never clear a required live check.
- A failed live check becomes repair work, and the check stays open with the new evidence.
- **Merge:** a live check blocks a PR only when the PR's own change needs that check before it is safe to merge; a live check that covers only post-merge acceptance does not block the PR.
- **Checklists:** merge alone never ticks a live check item.

## Live verification

[ADR 0242](../adr/0242-complete-live-verification-deploys-and-verifies.md) splits delivery from verification, and [ADR 0249](../adr/0249-post-merge-checks-stay-on-their-issues-and-labels-have-categories.md) keeps post-merge checks on their issues:

- `complete-pending-work` implements, checks and merges, then runs each post-merge check it can run without a deployment or an operator action.
- `complete-live-verification` runs operator actions, deploys when a check needs it, and runs the checks that need the deployment, only when the operator invokes it.
- Repeat passes of `complete-live-verification` stay within the invocation's one coordinated rollout and its declared deadline, request and retry budgets, ask nothing and never hand off to another skill's procedure ([repeat rules](#repeat-rules)).
- No scheduler, Dashboard surface, automatic workflow or state store is added: issue bodies hold the tasks, results and retry conditions, and deployment evidence is recorded in the run report.

```mermaid
flowchart TD
    A[complete-pending-work] --> B[Implement, check, merge]
    B --> C[Run each post-merge check the sandbox can run without a deployment or an operator action]
    C -->|Passes| D[Record the pass; close the item when nothing else remains]
    C -->|Fails| E[File ready bug issue and block the check on it]
    C -->|Needs a deployment, an action or a decision| F[Check stays on its issue with its cause label]
    F --> G[Operator runs complete-live-verification]
    G --> S[Claim waiting-for-deployment issues, legacy verification issues, needs-operator-action and approved-action-pending items]
    S --> Q[Approvals already recorded by create-pending-work; ask nothing]
    Q --> R[Run approved actions]
    R --> H[Deploy pinned main when a check needs it, then run the checks that need it]
    H -->|Passes| J[Record the pass; clear waiting-for-deployment and set the status]
    H -->|Fails| I[File ready bug issue and block the check on it]
    H -->|Deployment bug| K[Fix, merge and redeploy] --> H
    I -->|Later run| A
```

### Live Verification Issues

**Labels and scope:**

- A legacy Live Verification Issue carries `only-live-verification` beside its state label: `ready-for-agent` when an agent can run at least one task now, else `blocked`, plus the [cause labels](#labels-and-live-gates) its tasks need.
- The backlog skills never select, claim, conflict-check or implement it, and a PR naming it as `#<n>` does not link it.
- It holds only post-merge live checks of merged code, including blocked ones and ones that need an operator action, with the [action records](#operator-actions) they need.
- Operations that change live state (purges, secret cutovers), unmerged work, and live checks a PR needs before merge stay on ordinary work items, with the check or action recorded in the body.

**Body format:**

- The body starts with the hidden marker `<!-- complete-pending-work:live-verification -->` and holds one record per task.
- A **task** is one check in one environment with one expected result; several commands can belong to one task, and several origins can share it.

```markdown
### Task <k>: <check name>

- Origin: #<n> (PR #<p>)
- Check: <steps and what to observe>
- Environment: <target environment>
- Required revision: <merged SHA or component identity>
- Expected result: <observable outcome>
- Clearing evidence: <what a pass must record>
- Blocker: <cause or #<bug>, or none>
- Operator action: <Action <k> recorded in this issue, or none>
- Status: pending
```

- `Status` is `pending`, `blocked`, `deferred`, `passed` or `obsolete`, and task numbers never change.
- A verification run adds `Result:` (`passed`, `failed`, `blocked` or `deferred`, with timestamp, deployed revision and component identity, expected and observed result, and evidence links) and `Retry when:`.
- If a task cannot observe a live identity, record it as unavailable, never guessed.

**No new issues:**

- [ADR 0249](../adr/0249-post-merge-checks-stay-on-their-issues-and-labels-have-categories.md) ends creation: `complete-pending-work` keeps each post-merge check in its origin issue's `## Live checks` section and creates no Live Verification Issue.
- An existing one keeps its tasks. It closes when every task has passed or is obsolete, and its label is deleted with the last one.

### Post-merge checks

`complete-pending-work` keeps each post-merge check of merged code in its origin issue's `## Live checks` section, one `### Task <k>` record per check, and runs the checks it can. An item closes only when every check is passed or obsolete and nothing else it asks for remains open ([ADR 0249](../adr/0249-post-merge-checks-stay-on-their-issues-and-labels-have-categories.md)).

- A selected item whose only remaining work is a live check counts toward `count` when one is given; its claim round runs the check when it can.
- An item with remaining work stays open and keeps its checks.

After each merge, for every check of the round's items:

1. Run each check whose required revision is merged and that needs no deployment, no operator action, no approval and no destructive or live-state change, from the sandbox's checkout of merged `main`. Record its `Result:` with the time, revision, evidence and expected result.
2. A passing check gets `Status: passed`. A failing check gets one individual `ready-for-agent` bug issue, or the matching one, and `Blocker: #<bug>`; the item carries `waiting-on-issue` while that bug is open.
3. Any other check stays `pending` with the cause that gates it: `needs-operator-action` for an operator step, `approved-action-pending` for an approved action, `waiting-for-deployment` for a deployment, `waiting-on-issue` for another open issue, and `needs-operator-decision` for an approval or decision the check cannot run without.
4. Keep the item open until every check is passed or obsolete. A merge alone never passes a check.

### Running live verification

**Claim and classify:**

- On each pass, `complete-live-verification` claims every free open legacy Live Verification Issue, every free open issue labeled `waiting-for-deployment`, and every other free open item labeled `needs-operator-action` or `approved-action-pending`, ready or blocked, because blockers may have cleared. Claims from earlier passes stay held. Each invocation repeats its own procedure while another free item in those four claim sets can make progress now; a pass whose remaining items only wait on operator steps, open bug fixes, missing prerequisites or exhausted budgets stops and reports them. It stops without deploying only when the claimed items hold neither a check nor an action, and reports held items.
- Read-only subagents classify every check and every action before anything runs, reading the settled blocks of decision issues that originate from a claimed item. A check is runnable, blocked or deferred, with its required targets and prerequisites.
- Deduplicate actions with the same target and commands or steps. Order operator steps first, then by how many items each action unblocks, most first; an action never runs before something it depends on, including the rollout.
- One pending check, or one approved action that depends on the rollout, is enough to deploy.
- A blocker that names an issue clears when that issue closes, and the required revision then includes its merged fix.
- Never repeat an unchanged failed check: retry only after a relevant fix merged, a recorded blocker cleared, or an explicit retest request.
- Unanswered decisions, missing credentials or authentication, and operator actions that are not approved or not done remain blockers.
- A check that can never run becomes a pending operator decision ([pending-question issues](#pending-question-issues)). Its task stays `blocked` and links it; a recorded waiver makes the task `obsolete`.
- If no task can run and no action is approved, record the blockers and do not deploy.

**One pinned rollout.**

- Once something can run, pin the latest remote `main` once and record its full SHA; later movement of `main` never changes it.
- Declare a finite elapsed-time deadline and provider-request budget before execution.
- Allow at most one coordinated rollout per invocation, including a rollout an approved action performs, through [`deploy-core-factory-stack`](https://github.com/YoungMahesh/software-factory/blob/main/.agents/skills/deploy-core-factory-stack/SKILL.md). The only later deployments are that skill's repair redeployments and transient-failure resubmissions, which belong to the same rollout ([ADR 0233](../adr/0233-core-factory-stack-acceptance-drives-redeployment-and-rollback.md), [ADR 0244](../adr/0244-operator-actions-are-approved-once-and-blocked-means-nothing-can-start.md)). The single coordinated rollout and the declared deadline, request and retry budgets cover every repeat pass of the invocation and are never reset for another pass.
- The rollout deploys the pin. An approved action's deployment instead passes the commit its approval showed, and is the run's one coordinated rollout. A repair redeployment pins latest `main` with the fix. A check the deployed revision cannot satisfy waits for the next run.
- Deploy only the targets the runnable tasks and approved actions require, each stack action once per attempt in dependency order (the **Core Factory Stack** and any other required retained stack).
- Reuse healthy matching deployments instead of redeploying; an incomplete or uncertain deployment outcome is a blocker to inspect, not permission to resubmit blindly.
- Do not deploy unrelated projects or change a release channel. If the channel cannot deploy the pin, record the blocker.
- Follow [ADR 0215 and its amendments](../adr/0215-one-click-deploys-the-whole-factory-stack.md), [ADR 0247](../adr/0247-remove-the-core-deployment-stack.md) and the [deployment guide](../guides/deployment-backend.md) for reservations, preflight and downgrade protection.

**Authorization.**

- The operator's invocation authorizes this rollout; each approval authorizes that action as shown. Both cover the provider status calls needed to complete them and the selected tasks, the [ADR 0199](../adr/0199-manual-external-data-refresh-and-direct-bulk-transfers.md) exception.
- It authorizes no background polling or unrelated refresh.
- On failure, a command that cannot finish in budget, or exhaustion, keep the pin, observed state and next permitted action in the issue and report it; never extend the budget.

**Verify and record.**

- Dependent checks wait for a healthy, verified deployment; independent ones proceed only with truthful evidence for their actual live revision.
- Record the pinned release separately from component identities: reused images or unchanged Vercel releases can legitimately have older source commits, so verify their fingerprints and digests and never retag them.
- Privileged verification and deployment run on the Factory Host, or from a factory-repository Development Sandbox through strict host-key-checked SSH ([ADR 0220](../adr/0220-live-verification-runs-from-factory-repository-sandboxes-through-the-factory-host.md)); host credentials stay on the host.
- Browser checks **must use the T3 Code shared `preview_*` browser**:
    - Call `preview_status` first, use an automatable tab or `preview_open`, and prefer snapshot locators.
    - Obtain dashboard authentication with `modal-sandbox agent-session start`, open the one-time `login_url` there, and end it with `modal-sandbox agent-session end <workflow_id>`; never ask for or print `WEB_UI_PASSWORD` ([ADR 0232](../adr/0232-agent-sessions-for-autonomous-factory-dashboard-testing.md)).
    - A missing browser, Host access or session is a recorded blocker, never a silent substitute.
- CLI/API checks remain fine where the task calls for them.
- Terminate only the sandboxes this run launched, or the sandbox an approval names ([ADR 0250](../adr/0250-approvals-are-decisions-and-operator-steps-are-the-only-operator-actions.md)).
- A check passes only on evidence from its environment.

**Failures.**

- For a failed check that is not a [deployment bug](#approvals-and-action-execution), file one individual `ready-for-agent` [bug issue](#bugs-found-during-the-run), or reuse the matching one, and set the task `blocked` with `Blocker: #<bug>`, in the record rather than as a native dependency so other tasks stay runnable. That bug issue waits for a later `complete-pending-work` run; this invocation does not start that skill's procedure or wait for the fix.

**Close or rewrite.**

- Close a Live Verification Issue only when every task has passed or is obsolete with evidence, and no action is pending.
- For each claimed issue labeled `waiting-for-deployment`, record each check's result. Remove the label once the rollout has run, or has failed with its blocker recorded, and set the status from what remains: `ready-for-agent` when an agent can start a part, else `blocked` with its cause labels. Close the issue only when every check is passed or obsolete.
- Close another claimed item only when every requirement it records is satisfied, with evidence.
- Otherwise rewrite it to the remaining tasks and actions, move finished ones with their evidence to a short `Completed / outdated` section, keep every other record, and relabel. The run implements none of the item's remaining work.
- Each pass records its updates and then checks the [repeat rules](#repeat-rules); the run's final report, pending decision issue batch, feedback and claim release happen once after the final pass.
- A task that an issue linking to this one ties to a merge outside the pinned revision stays pending.

### Approvals and action execution

**Approvals are decisions, asked before the run** ([ADR 0250](../adr/0250-approvals-are-decisions-and-operator-steps-are-the-only-operator-actions.md)):

- `create-pending-work` asks each approval on its item as an operator decision, one question per deduplicated action, in the [detailed-questions](https://github.com/YoungMahesh/software-factory/blob/main/.agents/skills/detailed-questions/SKILL.md) format. Each shows the target, exact commands, effect and how to undo it, and marks an irreversible action "Irreversible: cannot be undone". A question for a sandbox termination names that sandbox.
- Only a clear yes approves, and only that target and effect. A yes adds `approved-action-pending`. A no or an unanswered question keeps `needs-operator-decision`, and a later run asks again; unaffected work continues. There is no second confirmation.
- A question for an action that deploys shows the commit and says it may move forward to include deployment bug fixes.
- `complete-live-verification` asks nothing on every repeat pass. It runs the approved actions it claims, and verifies each operator step read-only once the operator reports it done.
- When nothing needs approval, nothing is asked. A need found later in the run, including a later repeat pass, is recorded for the next run.

This chat answer path is a stopgap until the Factory Dashboard can take approvals ([VISION](https://github.com/YoungMahesh/software-factory/blob/main/VISION.md) principle 11, [ADR 0244](../adr/0244-operator-actions-are-approved-once-and-blocked-means-nothing-can-start.md)).

**Execution:**

- Declare a finite retry limit and time budget before the first action. They cover every repeat pass of the invocation and are never reset.
- Just before an irreversible action, recheck its target and preconditions read-only. On a mismatch with what was approved, skip it and report why. This is a safeguard, not a confirmation.
- Retry a failed action without new approval only when the retry keeps the approved target and effect, within the declared budgets. A transient failure may be retried as is; any other retry needs the cause fixed first, by routine engineering ([ADR 0236](../adr/0236-routine-engineering-decisions-belong-to-agents.md)). A failed action stops the actions that depend on it. A deployment's retries follow the [deployment skill's caller contract](https://github.com/YoungMahesh/software-factory/blob/main/.agents/skills/deploy-core-factory-stack/SKILL.md#caller-contract).
- **Deployment bugs are the only new code.** A deployment bug is a defect that makes an approved deployment (the run's rollout or one an action performs) or its acceptance checklist fail. Fix it through `implement-work` (checks, review, merge) and redeploy under the [deployment skill's caller contract](https://github.com/YoungMahesh/software-factory/blob/main/.agents/skills/deploy-core-factory-stack/SKILL.md#caller-contract).
- No secret enters chat or the sandbox; privileged commands run on the Factory Host ([ADR 0220](../adr/0220-live-verification-runs-from-factory-repository-sandboxes-through-the-factory-host.md)).
- An approval may name a sandbox the run did not launch; the run terminates only that named sandbox, after its recheck ([ADR 0250](../adr/0250-approvals-are-decisions-and-operator-steps-are-the-only-operator-actions.md), amending [ADR 0238](../adr/0238-agents-never-terminate-sandboxes-they-did-not-create.md)).

### Bugs found during the run

`complete-pending-work` and `complete-live-verification` apply this bug-filing gate instead of filing every bug they notice:

- **Settled in-scope defect.** A settled, small defect within a selected item's scope is fixed in the current PR or within the run's bounded repair budget (`complete-pending-work` only); open no new issue for it. The budget is the review cap of at most two consolidated repair and focused re-review rounds per PR in the same run; bug repairs use those rounds and never add extra ones. Repeat passes are part of the same run and never reset these rounds. Repairs do not count toward `count` (when given) or authorize unrelated work.
- **Evidenced, actionable defect outside repair scope.** Publish one ordinary individual bug issue through `create-issue`, or update the matching one, even if nothing merged. Include origin or task links, expected and observed behavior, reproduction steps or evidence, fix status (remaining repair scope or blocker, with the fix PR and merged SHA when one exists), and the label: `ready-for-agent`, or `blocked` with its cause when something external prevents progress. Never batch bugs into one issue like a Live Verification Issue.
- **Observations.** Incidental, unconfirmed, not-reproduced, one-off flake or cleanup observations create no issue; record them on the origin issue or PR comment or in the run report.
- **Live verification failures.** Keep one individual `ready-for-agent` bug issue per failed check of `complete-pending-work` or `complete-live-verification`, or reuse the matching one, because the task records `Blocker: #<bug>`. A live bug includes the exact deployed SHA, component identity and pending retest. A deployment bug that was repaired and whose redeployment then passed needs no issue; the ledger and PR record it.
- **Batching.** Decision issues keep their at-most-one-per-run batch rule across all repeat passes; bugs are never batched; no new Live Verification Issues are created.
- **No duplicate feedback.** Do not duplicate published bugs through the [Agent Feedback API (ADR 0222)](../adr/0222-agent-feedback-api-files-github-issues.md); other Agent Feedback keeps its path.

Per skill:

- `complete-pending-work` covers defects found while classifying, implementing or testing. It fixes accepted in-scope defects in the current PR or within the run's bounded repair budget (at most two consolidated repair and focused re-review rounds per PR) through `implement-work` and the [merge gate](#merge-gate), and leaves accepted unfixed bugs as ordinary open issues. A selected bug issue whose fix merged and only needs a live retest keeps that retest as a check in its own `## Live checks` section ([post-merge checks](#post-merge-checks)); the bug issue closes only when that check passes.
- `complete-live-verification` files its failed-check bug issues and any other accepted evidenced defect individually, and fixes only [deployment bugs](#approvals-and-action-execution). Each failed-check bug issue waits for a later `complete-pending-work` run; this invocation does not start that skill's procedure, and a repeat pass of this skill does not fix it.

## Work claims

Claims let parallel runs in one sandbox take disjoint work ([ADR 0237](../adr/0237-pending-work-counts-bound-the-queue-and-labels-are-the-handoff.md), work-claims amendment). The helper is `sandboxes/scripts/pending_work_claims`, and [`release-claims`](https://github.com/YoungMahesh/software-factory/blob/main/.agents/skills/release-claims/SKILL.md) is the operator's release request.

- **Record.** A claim is the `claimed` label on a PR or issue, plus one claim comment that names the holding T3 thread and the claim time. The label is the held state. The comment names the holder.
- **Claim.**
    - `walk --select only-live-verification` claims every free open legacy Live Verification Issue with no count; the other selections skip them.
    - `walk --select waiting-for-deployment` claims every free open issue labeled `waiting-for-deployment`, ready or blocked, with no count.
    - `walk --select needs-operator-action` claims every other free open non-draft PR and issue labeled `needs-operator-action`, also with no count.
    - `walk --select approved-action-pending` claims every free open non-draft PR and issue labeled `approved-action-pending`, also with no count.
    - `walk --select open` and `walk --select ready-for-agent` claim every free match when `--count` is omitted; an explicit `--count` must be a positive integer and caps the selection at the newest or oldest matches.
    - `walk --order newest|oldest` selects the order (default `newest`); `complete-pending-work` passes `oldest` ([Selection](#selection)).
    - `complete-pending-work` runs bounded claim rounds. With an explicit `count`, it calls `walk --select ready-for-agent --count <remaining> --order oldest` once per round, where `remaining` is `count` minus the selected work items already claimed in earlier rounds, and stops at the cap. When `count` is omitted, it calls `walk --select ready-for-agent --order oldest` with no `--count`, claiming every currently free ready item each round and starting another round in the same invocation only when the pass made durable progress (updates or closures created or freed new ready work, or a walk claimed at least one item) and free ready work exists; a full pass that makes no durable progress stops even if a failed walk left a free ready item, reporting failed and held items ([repeat rules](#repeat-rules)).
    - A run claims under the sandbox claim lock, an exclusive `flock` on an empty file in `~/.config/software-factory/`.
    - Selection reads labels only: a labeled item is held and is not inspected further.
    - A claim writes the label first and the comment second, and any failure undoes the group's own writes; if rollback fails, the error names the item still labeled.
    - A PR and the open non-Live-Verification issues its title or body names as a whole `#<n>` form one group, and so do an open non-Live-Verification issue and the open non-draft `main`-targeting PRs that name it with their linked issues. A group is claimed all or nothing, and the walk summary reports other group issues in `linked_issues` and other group PRs in `linked_prs`.
- **Held claims across rounds and passes.** Selected-item and conflict-check claims from earlier rounds and repeat passes stay held while the run continues. A claim made only to relabel a directly [unblocked item](#selection) is released after relabeling and before the next walk; the run's single final release covers every claim still held, including selected-item and conflict-check claims, complete or not.
- **Release.**
    - A thread releases only claims whose comment names its own thread. It deletes the comment first and the label last, under the claim lock.
    - Nothing else releases a claim: no agent scans for, checks, or prunes another thread's claim.
    - The operator can release named items, or every claim with `all`, whatever their owners. `all` does not check whether an owner thread is still running.
- **Crashes.** Because the label is written first and removed last, a crash never frees a held item. A stale claim stays until the operator asks for its release.
- **Merge lock.**
    - Every merge made by [`save-changes`](https://github.com/YoungMahesh/software-factory/blob/main/.agents/skills/save-changes/SKILL.md) step 5 (a typed `save-changes`, a backlog run or an Align Design delivery) runs under a second empty lock file, `pending-work-merge.lock`, so two merges in one sandbox cannot overlap.
    - That step alone takes the lock and no caller wraps it, because a `flock` is not re-entrant.
    - Under the lock it only confirms that the PR head contains the latest `main` and merges; sync, verification and review run outside it.
- **Rollouts.** Not claimed. The Factory Reservation ledger already serializes guarded deployments ([deploy-core-factory-stack](https://github.com/YoungMahesh/software-factory/blob/main/.agents/skills/deploy-core-factory-stack/SKILL.md)).

## Merge gate

**Ownership:**

- `implement-work` owns delivery through merging for Complete Pending Work, an authorized Align Design implementation, and deployment bug fixes during live verification.
- The coordinator performs that procedure's review and merge portion; writing subagents only prepare PRs.
- The coordinator edits no code, branch or PR itself, so even a one-line review fix goes to a writing child's PREPARE.
- Create Pending Work never merges.
- Keep independent review required: one independent review round per PR (parallel slice reviewers count as one round), then at most two consolidated repair + focused re-review rounds per PR in the same Complete Pending Work or implementation run. Do not routinely defer work to another run.
- Only blocking findings require repair or re-review: correctness, security or privacy, data loss, an accepted ADR or recorded operator decision, or a required check or evidence gate. Record non-blocking findings (wording, style, optional test coverage, incidental cleanup) on the PR or issue; they never block merge or trigger another round.
- After the second repair/re-review round, remaining blocking findings leave the PR open as a rare exception with a concrete blocker; normal work finishes in the same run.

**Merging:**

- Merge one at a time, newest by `createdAt` first unless a [resolved conflict](#conflict-check) sets another order.
- Follow [`save-changes`](https://github.com/YoungMahesh/software-factory/blob/main/.agents/skills/save-changes/SKILL.md) step 5, which runs `gh pr merge --merge` under the [merge lock](#work-claims).
- Merge only once the coordinator has reviewed the actual diff against its agreed scope and ADRs, required checks pass, blocking review findings are addressed, and no pending operator decision affects the change.
- When `main` moved, a writing child repeats the sync-and-retry rule once as its PREPARE, outside the merge lock. A clean sync does not restart full review; a conflicting resolution that changes code gets a focused delta review from the coordinator, not a new full review round. Final required verification on the new head is affected `pnpm check` per [ADR 0187](../adr/0187-developer-checks-and-prepared-test-run-builds.md); `pnpm check --all` only when the change is broad or uncertain, shared configuration changes, or the check runner changes, never after every repair or clean sync. Reuse passing verification for a docs/screenshot-only follow-up that invalidates no code and run the affected docs check when needed. The coordinator checks that result before retrying the merge; it never syncs, resolves conflicts or commits the merge itself.

**Sync conflicts:**

- Apply [decision authority](#decision-authority): resolve compatible choices within authorized scope and accepted requirements.
- Abort a merge requiring an operator decision and return it to the caller per [skill handoffs](#skill-handoffs), never a direct question from a subagent.

**When the gate fails or passes:**

- Never ask the user once the merge gate passes.
- Leave a PR open and report the gap when checks are failed/incomplete, an ADR or semantic conflict needs an operator answer, a blocking review finding remains after the two repair/re-review rounds, or an external blocker remains.
- Complete Pending Work and Complete Live Verification collect new questions per [pending decision issues](#pending-question-issues); Align Design resumes discussion without assuming publication authority.
- A live check blocks the merge only as [Labels and live gates](#labels-and-live-gates) states.

**After the run's final merge,** including bounded repairs, follow `save-changes` step 6 once; do not submit ordinary backlog-run bugs again through Agent Feedback.
