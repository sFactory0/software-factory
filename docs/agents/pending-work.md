# Pending Work

Shared handoff, decision, labeling, acceptance, and merge policy for the pending-work workflow within the eleven **Work-Item Lifecycle Skills** defined in [`GLOSSARY.md`](../reference/glossary.md) — specifically `align-design`, `create-pending-work`, `complete-pending-work`, `implement-work`, and `create-issue` ([ADR 0237](../adr/0237-pending-work-counts-bound-the-queue-and-labels-are-the-handoff.md), [ADR 0242](../adr/0242-complete-live-verification-deploys-and-verifies.md), [ADR 0244](../adr/0244-operator-actions-are-approved-once-and-blocked-means-nothing-can-start.md), [ADR 0252](../adr/0252-merge-complete-live-verification-into-complete-pending-work.md)).

- Backlog selection applies only to the two pending-work entry points.
- Only `complete-pending-work` with `deploy` deploys or verifies live; its default delivery mode never does.
- Only `create-pending-work` asks the operator and owns the lifecycle of `needs-operator-decision` and `needs-operator-action`; both `complete-pending-work` modes never ask, verify or perform operator steps, or clear those labels.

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
    - [Post-merge checks](#post-merge-checks)
    - [Running live verification](#running-live-verification)
    - [Approvals and action execution](#approvals-and-action-execution)
    - [Bugs found during the run](#bugs-found-during-the-run)
- [Work claims](#work-claims)
- [Merge gate](#merge-gate)

The two pending-work skills (distinct from the full eleven-skill **Work-Item Lifecycle Skills** group defined in [`GLOSSARY.md`](../reference/glossary.md)):

- **`create-pending-work` records decisions, approvals and operator steps.**
    - `$create-pending-work [count | #<id> ...]` takes either an optional positive integer `count` OR one or more explicit `#<positive-integer>` GitHub IDs (mutually exclusive); invalid, mixed, duplicate, or malformed (`#0`, `#abc`) input prints exactly `Usage: create-pending-work [count | #<id> ...]` and changes nothing. It takes the newest `count` PRs and issues, the exact named `#<id>` items, or every currently free eligible one when `count` is omitted, whether `blocked`, unlabeled or `ready-for-agent`.
    - With `count` omitted and no `#<id>` given it repeats only its own procedure when a pass created or freed new free work it can make progress on now ([repeat rules](#repeat-rules)); it never re-asks an unanswered or declined question or re-handles an unchanged item within the same invocation. An explicit `count` or `#<id> ...` is one bounded pass.
    - It is the only operator-facing pending-work skill. It resolves [conflicts](#conflict-check) among its selected items, settles routine engineering choices, asks every answerable operator decision, including each approval of an action an agent can perform, records clear answers, records each [operator action](#operator-actions) and its approval, verifies an operator-reported-done operator step read-only, and owns the lifecycle of `needs-operator-decision` and `needs-operator-action`: it applies them while their gate holds and clears them when the gate is gone. It applies `approved-action-pending` when an approval is answered yes and leaves clearing it to `complete-pending-work` deploy mode. It labels each item by whether [an agent can start any part of it](#labels-and-live-gates).
    - It writes issues, and only labels and one evidence comment on PRs; it changes no repository files or branches, runs no approved action and never merges.
- **`complete-pending-work` coordinates delivery and live verification.**
    - **Default delivery mode (no `deploy`).** It claims up to `count` oldest `ready-for-agent` PRs and issues (FIFO) through bounded claim rounds, each claiming the oldest free ready items up to the remaining capacity when `count` is given or every currently free ready item when `count` is omitted, or the exact named `#<id>` items (one bounded round, no refill and no repeat pass) after fail-all label gating that redirects ineligible items to `$create-pending-work #<id> ...` first, and checks each round's newly claimed items for [conflicts](#conflict-check) with every open ready item. It uses `implement-work` for implementation and repair through merging, handles bugs under [Bugs found during the run](#bugs-found-during-the-run), keeps every post-merge live check on its origin issue in its `## Live checks` section and runs each [post-merge check](#post-merge-checks) it can without a deployment or an operator action, and records newly discovered operator decisions and actions in one pending decision issue batch and action records for `create-pending-work`. It never deploys or verifies live, never asks, verifies or performs operator steps, and never clears `needs-operator-decision` or `needs-operator-action`.
    - After each round's merges and closures it labels directly [unblocked items](#selection) and releases relabel-only claims before another round claims remaining capacity, or before the next omitted-count round. With `count` omitted, another claim round runs in the same invocation before the final report, feedback and claim release only when the pass made durable progress — final work-item updates or closures directly unblocked, freed or created new ready work, or a walk claimed at least one item — and free ready work exists; a full pass that makes no durable progress stops even if a failed walk left a free ready item, reporting failed and held items. An explicit `count` stops at its cap, and targeted `#<id> ...` runs one bounded round with no refill or repeat pass ([repeat rules](#repeat-rules)). Run-level outcomes stay singular across all rounds and passes: one final report, at most one new pending decision issue batch, one Agent Feedback submission after the final merge, and one final claim release.
    - **Deploy mode (`deploy`).** `$complete-pending-work [count | #<id> ...] [deploy]` accepts either the optional positive integer `count` OR one or more explicit `#<positive-integer>` GitHub IDs (mutually exclusive) and optional flag `deploy` in either order; invalid, mixed, duplicate, malformed (`#0`, `#abc`), or repeated `count` or `deploy` input prints exactly `Usage: complete-pending-work [count | #<id> ...] [deploy]` and changes nothing. It claims only the combined deploy claim set of free open issues labeled `waiting-for-deployment` and free open PRs and issues labeled `approved-action-pending`, ready or blocked, through bounded claim rounds (or exact named `#<id>` items in one bounded round after fail-all gating that redirects ineligible items to `$create-pending-work #<id> ...` first). It runs the approved [operator actions](#operator-actions) with a read-only recheck before any irreversible one, pins the latest remote `main` once, runs the invocation's one coordinated rollout through `deploy-core-factory-stack` with shared deadline, request and retry budgets, runs the pending live checks, and fixes only [deployment bugs](#approvals-and-action-execution) through `implement-work`. It files one individual `ready-for-agent` bug issue for each failed check, whose retest waits for a later `complete-pending-work` run, not the same invocation. It collects new operator decisions for at most one pending decision issue batch, submits Agent Feedback once after the final repair merge, releases all claims once and reports once. With `count`, each round claims at most the remaining capacity across the combined deploy set, stops at the cap or when a walk claims nothing, and starts no repeat beyond the cap. With `count` omitted, it repeats its own procedure while another free item in its deploy claim sets can make progress now, within the one rollout and its budgets; a pass whose remaining items only wait on operator steps, open bug fixes, missing prerequisites or exhausted budgets stops and reports them ([repeat rules](#repeat-rules)). It clears `approved-action-pending` when its action is `done` or `obsolete` and `waiting-for-deployment` after its rollout or a failed rollout with its blocker recorded. It never asks the operator, never verifies or performs operator steps, never applies `approved-action-pending` itself, and never clears `needs-operator-decision` or `needs-operator-action`; it may apply cause labels as handoff.

Target repository and overlap:

- Resolve the target GitHub repository from the checkout with `git remote`/`gh repo view` as described in [`issue-tracker.md`](issue-tracker.md).
- Each invocation touches only that repository.
- Invocations may overlap in one sandbox, because each claims its work items before doing anything else ([work claims](#work-claims)).

## Repeat rules

When `count` is omitted and no `#<id>` is given (`create-pending-work` and either mode of `complete-pending-work` with no `count` and no `#<id>`), each skill repeats only its own procedure until no GitHub work item it can make progress on remains. Targeted `#<id> ...` invocations run one bounded pass/round with no backlog refill and no repeat pass. Repeat passes have no cross-skill handoff: no skill starts another skill's procedure or reads and follows another skill's procedure as a repeat pass; a later run is a separate invocation. A repeat pass belongs to the same invocation and never resets run-level limits or budgets.

- **One run, repeated passes.** A repeat pass is part of the same run. It never resets run-level limits or budgets or repeats a run-level outcome: the at most two consolidated repair and focused re-review rounds per PR, the single coordinated rollout and its declared deadline, request and retry budgets, one final report, at most one pending-decision issue batch, one Agent Feedback submission after the final merge, and one final claim release stay singular across passes.
- **Claims stay held.** Selected-item and conflict-check claims stay held across repeat passes and release once at the final claim release. A claim made only to relabel a directly unblocked item still releases after relabeling and before the next walk.
- **No waiting.** Never wait, sleep or poll for future work. A pass that makes no durable progress ends the run.
- **`create-pending-work`.** One pass already claims every free eligible work item when `count` is omitted. It starts another pass only when the previous pass created or freed new free work this skill can make progress on now, such as by recording an answer or resolution, settling a routine choice or conflict, or closing an issue. Within one invocation it never re-asks an unanswered or declined operator decision and never re-handles an unchanged item; remaining unanswered or declined operator decisions, operator steps and blockers end that item and are reported. A pass with no new progress ends the run. An explicit `count` is one bounded pass capped at `count`.
- **`complete-pending-work` default delivery mode.** Existing bounded claim rounds stay. With `count` omitted, another claim round runs in the same invocation before the final report, feedback and claim release only when the pass made durable progress — final work-item updates or closures directly unblocked, freed or created new ready work, or a walk claimed at least one item — and free ready work exists. A full pass that makes no durable progress stops even if a failed walk left a free ready item; it never repeats merely because an unclaimable free ready item remains, and reports failed and held items. An explicit `count` keeps its bounded claim rounds under the run-wide hard cap and starts no repeat pass beyond the cap or after a walk claims nothing.
- **`complete-pending-work` deploy mode.** With `count` omitted, it repeats its own procedure while another free item in its deploy claim sets can make progress now, within the invocation's one coordinated rollout and its declared deadline, request and retry budgets. A pass whose remaining items only wait on operator steps, open bug fixes, missing prerequisites or exhausted budgets stops and reports them. It asks nothing, never verifies or performs operator steps and never clears `needs-operator-decision` or `needs-operator-action`, fixes only deployment bugs, and its one coordinated rollout and declared deadline, request and retry budgets cover the whole invocation across repeat passes. A failed check's `ready-for-agent` bug issue waits for a later `complete-pending-work` run, not the same invocation. An explicit `count` stops at its cap or when a walk claims nothing and starts no repeat beyond the cap.

## Skill handoffs

Each procedure has one owner; callers supply scope and authority rather than copying its steps:

| Skill | Responsibility | Handoff |
| --- | --- | --- |
| [align-design](https://github.com/YoungMahesh/software-factory/blob/main/.agents/skills/align-design/SKILL.md) | Discuss and confirm the design; obtain the next-action choice | Pass the confirmed design to `create-issue` or `implement-work` |
| [create-pending-work](https://github.com/YoungMahesh/software-factory/blob/main/.agents/skills/create-pending-work/SKILL.md) | Select work items, classify, resolve decisions, record answers, and update readiness | Use `create-issue` for required new decision issues or ordinary PR-origin routine-choice records; update existing records in place |
| [complete-pending-work](https://github.com/YoungMahesh/software-factory/blob/main/.agents/skills/complete-pending-work/SKILL.md) | Default mode selects ready work in bounded claim rounds, coordinates delivery, keeps post-merge checks on their origin issues, runs the checks it can and maintains final records and the labels of items its merges or closures unblock; deploy mode selects the combined deploy claim set, runs approved actions, deploys pinned `main` once, runs live checks and records results | Use `implement-work` for delivery, repairs and deployment bug fixes; use `create-issue` for accepted bugs and decisions; follow `deploy-core-factory-stack` for the deploy-mode rollout |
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
- Helpers return decisions to the caller: Align Design resumes discussion for a design decision; `complete-pending-work` in either mode records pending decisions without asking in chat. Only `create-pending-work` asks decisions and approvals; both `complete-pending-work` modes ask nothing and leave operator steps to `create-pending-work` ([operator actions](#operator-actions)).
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

`complete-pending-work`'s final report in either mode covers all claimed items, claim rounds and repeat passes and also states:

- pre-existing work items closed by the run;
- follow-up issues filed by the run by kind: bug, decision;
- net issue change attributable to the run: issues closed minus issues opened by the run, including follow-ups;
- current open counts by workflow label: ready (`ready-for-agent`), blocked (`blocked`), operator decision (`needs-operator-decision`), operator action (`needs-operator-action`), approved action (`approved-action-pending`), waiting on issue (`waiting-on-issue`), and waiting for deployment (`waiting-for-deployment`), across open PRs and issues.

Deploy mode also reports its actions, checks, pinned commit, deployments, budgets and actual component commits. Obtain the current open counts with read-only label counts only; never inspect or update work items outside the scope the run handles to produce them.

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
- **Not an action:** work an agent is already authorized to do. The only deployment in it is `complete-pending-work` deploy mode's own [rollout](#running-live-verification), which the operator's `deploy` invocation authorizes.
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
- `create-pending-work` asks for approval of an [operator action](#operator-actions) as an operator decision and applies `approved-action-pending` when the answer is yes; `complete-pending-work` deploy mode asks nothing and runs the approved actions it claims. Both `complete-pending-work` modes never verify or perform operator steps, and only `create-pending-work` verifies reported-done operator steps read-only and clears `needs-operator-decision` and `needs-operator-action`.

## Selection

When given, `count` is a hard limit on the selected work items (PRs and issues), never a count of qualifying work. When `count` is omitted, every currently free eligible work item is selected. With an explicit `count` no repeat pass runs beyond the cap; omitted-count repeats follow [repeat rules](#repeat-rules).

**Targeted `#<id>` selection:** both pending-work skills also accept one or more explicit `#<positive-integer>` GitHub IDs instead of `count` (`count` and `#<id>` are mutually exclusive). A targeted run claims through `pending_work_claims claim-ids --select open|ready-for-agent|deploy --ids <n,...>` with a fail-all pre-claim check across every requested ID before any write: missing, closed, draft PR, non-`main` PR, already-claimed, claimed-linked-partner, or ineligible items refuse the whole request with zero writes.

- `create-pending-work #<id> ...` uses `--select open` (accepts `blocked`, unlabeled, or `ready-for-agent`) and runs one bounded pass.
- `complete-pending-work #<id> ...` uses `--select ready-for-agent` (requires `ready-for-agent`); `complete-pending-work #<id> ... deploy` uses `--select deploy` (requires a `waiting-for-deployment` issue or `approved-action-pending` issue/PR, ready or blocked). Any ineligible ID refuses the whole request and directs the operator to run `$create-pending-work #<id> ...` first. Eligible targeted runs execute **one bounded round** on only those named items and their open linked groups, with no backlog refill and no repeat pass.

1. Build one list of open non-draft PRs targeting `main` and open issues.
2. Order it per skill and mode:
    - `create-pending-work` orders newest `createdAt` first for triage.
    - `complete-pending-work` default delivery mode orders oldest `createdAt` first (FIFO, `walk --order oldest`), so newly filed items cannot preempt older ready backlog.
    - `complete-pending-work` deploy mode orders the combined deploy claim set newest `createdAt` first (`--order newest`, the default), with PRs before issues so a labeled linked issue joins its PR's group.
3. Apply each skill's mode label filter:
    - `create-pending-work` keeps every work item: `blocked`, unlabeled and `ready-for-agent`. An unlabeled item is new and needs triage, and a ready one can conflict with another selected item.
    - `complete-pending-work` default delivery mode keeps `ready-for-agent` work items only.
    - `complete-pending-work` deploy mode keeps the combined deploy claim set: open issues labeled `waiting-for-deployment` and open PRs and issues labeled `approved-action-pending`, ready or blocked.
4. `create-pending-work` takes the first `count`, or every free eligible item when `count` is omitted. `complete-pending-work` claims in bounded rounds in either mode: with an explicit `count`, each round takes the first `remaining` free items from its mode's claim set, where `remaining` is `count` minus the selected work items already claimed in earlier rounds; when `count` is omitted, each round takes every currently free item in that set. Claimed items are removed from the candidate list before the count is taken, so they take no slot ([work claims](#work-claims)). A linked group claimed together counts as one selected work item for `count`, and every member travels with it.

The selection is fixed per claim round:

- Each round's selection is fixed once claimed, before any inspection; all rounds' selected items are the run's selection.
- With an explicit `count`, every selected work item counts toward `count`, including one that turns out to be fixed, outdated, duplicate, already settled, or blocked by something found later, and no other item replaces it. A later round claims only remaining capacity; it never replaces an item selected in an earlier round. When `count` is omitted, each round selects every currently free eligible item instead.
- Never search, reconcile labels for, classify, or update work items outside the selection, apart from the exceptions below.
- After a round's merges, closures and unblocked-item relabeling, `complete-pending-work` default delivery mode starts another claim round in the same pass while a free `ready-for-agent` item exists and either `count` is omitted or total claimed is below `count`; it uses the remaining capacity when `count` is given. A walk that returns no claimed items ends the claim rounds for the pass and is not durable progress, even if it lists free ready items in `failed`; the walk claims nothing when no free `ready-for-agent` item exists. When `count` is omitted, another claim round runs in the same invocation before the final report, feedback and claim release only when the pass made durable progress — final work-item updates or closures directly unblocked, freed or created new ready work, or a claim round claimed at least one item — and free ready work exists. A full pass that makes no durable progress stops even if a failed walk left a free ready item; report failed and held items. With an explicit `count`, the run stops at `count` total claimed or when a walk claims nothing and starts no repeat pass beyond the cap. `complete-pending-work` deploy mode starts another claim round while a free deploy-set item exists and either `count` is omitted or total claimed is below `count`, adding only the remaining capacity when `count` is given; with `count` omitted it repeats only while another free item in its deploy claim sets can make progress now, within one coordinated rollout and its budgets, and stops when remaining items only wait on operator steps, open bug fixes, missing prerequisites or exhausted budgets. A walk claiming nothing ends its claim rounds and is not progress. It never waits, sleeps or polls for future ready items in either mode. Each claiming round adds at least one claimed item, so a run makes finitely many rounds. Held or failed items take no count slot and are never inspected; report them.

Exceptions:

- **Conflict check.** [The conflict check](#conflict-check) lets `complete-pending-work` default delivery mode read every open ready item and maintain the ones that conflict with a claimed item.
- **Linked context.** Read a work item directly linked from a selected one (a decision issue, origin, or blocker) only as needed for context. Do not search from it, classify it, or update it.
- **Answered origins.** `create-pending-work` may change only the labels, with an evidence comment, of the direct origin of a block it answers or resolves, even outside the selection ([Labels](#labels-and-live-gates)).
- **Unblocked items.** After a round's merges and closures, `complete-pending-work` default delivery mode may change only the labels, with an evidence comment, of the open items those merges or closures directly unblocked: those whose recorded blocker (native `blocked_by`, `Blocked by: #<n>`, or a gate in the body) names a PR it merged or an item it closed in that round. It claims each one first and leaves one held by another run unchanged. It clears `waiting-on-issue` when no dependency or routed-scope gate remains, and applies `ready-for-agent` only when nothing else gates the item; otherwise it keeps or applies `blocked` with its remaining cause labels. It releases a claim made only to relabel the item after relabeling and before the next walk, so the same run can claim a newly ready item as work and other runs are not blocked; an item already claimed as selected work stays held across repeat passes until the run's single final release.

What counts as one work item:

- **One work item.** A decision issue and its open origin PR or issue are one work item, ordered by the newer of the two.
    - An issue referenced by a selected PR's title or body as the whole reference `#<n>` is still its own work item; handle it together with that PR, which carries the implementation.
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

- A block whose `Originating PR` or `Originating issue` names an open work item belongs to that item.
    - Pass `answered` and `resolved-by-agent` blocks into its classification as settled; a `pending` block gates the work that depends on it, and the item's state follows [Labels](#labels-and-live-gates).
    - The decision issue and its open origin are one work item under [Selection](#selection), so neither is asked or implemented twice.
- `create-pending-work` asks and updates the canonical block in the decision issue, never a duplicate from the origin.
- A decision issue whose origin is closed or absent is its own work item, and `complete-pending-work` applies its settled blocks. In deploy mode it also reads the settled blocks of the issues it claimed.
- Existing open follow-up decision issues created under earlier routing remain valid and follow these rules.

`complete-pending-work` consumes agent-resolved outcomes in the same invocation when the originating work item is selected, within its normal selection (the count cap when given, or every free item when omitted) and scope. It never asks settled blocks again.

## Conflict check

Work items **conflict** when their requested outcomes cannot both hold, one duplicates or replaces another, or one must land before another. Touching the same file is not a conflict.

**When and how:**

- `create-pending-work` and `complete-pending-work` default delivery mode check after selection and before recording answers or implementing. `complete-pending-work` default mode checks each claim round's newly claimed items after selection and before recording answers or implementing that round. Deploy mode does not run the conflict check: it handles deferred actions and checks, not new implementation work.
- One read-only subagent compares titles and bodies, reading linked records and code only to confirm a suspected conflict.
- Every run, every repeat pass and every `complete-pending-work` default-mode claim round checks again; no "already checked" marker is kept.

**Scope:**

- `create-pending-work` compares its selected items with each other, so a `count` of `1` (or a single targeted `#<id>`) compares nothing, and an omitted `count` compares every currently free item.
- `complete-pending-work` default delivery mode compares each round's newly claimed items (including targeted `#<id>` items) with each other and with every other open `ready-for-agent` PR and issue, including items claimed in earlier rounds, listed with `gh issue list` and `gh pr list --label ready-for-agent`.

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

- Only the `complete-pending-work` coordinator, in default delivery mode's work-item update pass (step 7) for the items it handled, may reconcile an ordinary implementation checklist on a selected issue. It reconciles each selected issue once, after the last claim round that handled it and before the run's final report.
- It may tick a `- [ ]` item to `- [x]` or append a `(merged #<PR>, <sha>)` annotation only when `origin/main` verifies that item and it can cite the merged PR and delivering commit.
- No merge ticks a live checklist item; a [post-merge check](#post-merge-checks) stays unticked until it passes.
- These limited edits preserve all other author text and never treat a follow-up decision body or PR body as an issue checklist.
- A body rewrite covers only scope a checklist cannot express.
- `create-pending-work` never ticks or annotates, and writing subagents stay forbidden from editing issues.

**Scope and reversions:**

- Apply these rules only to the [selected work items](#selection) from every claim round and repeat pass, their linked decision issues and origins, items in a [conflict](#conflict-check), bug issues the run files or updates, items a `complete-pending-work` deploy mode run claimed, and the labels of [unblocked items](#selection).
- Decision reconciliation permits only decision and label updates outside the usual implementation scope.
- Leave every other issue untouched.
- Already-merged work is never reverted automatically.

## Asking operator questions

**Who asks:**

- Of the two pending-work skills, only `create-pending-work` asks the operator.
- `complete-pending-work` in either mode never asks; only `create-pending-work` asks each operator decision and [approval](#approvals-and-action-execution), verifies reported-done operator steps read-only, and owns clearing `needs-operator-decision` and `needs-operator-action`. `complete-pending-work` records unanswered decisions through pending decision issues and new operator actions with handoff cause labels, and skips the affected work.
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

- When `complete-pending-work` in either mode encounters an unanswered operator decision and no open decision issue already has a pending block for it, it collects the question for the run ([conflicts](#conflict-check) get one issue each).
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
- A live check that can never run is such a decision: waive the check, or build a way to run it. `complete-pending-work` deploy mode collects it.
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

The labels and live check rules come from [`triage-labels.md`](triage-labels.md), and [ADR 0237](../adr/0237-pending-work-counts-bound-the-queue-and-labels-are-the-handoff.md) amends [ADR 0228](../adr/0228-blocked-issues-carry-a-blocked-label.md) to record the contract; [ADR 0244](../adr/0244-operator-actions-are-approved-once-and-blocked-means-nothing-can-start.md) (amended 2026-12-27) owns startable work, operator actions and the cause-label names, [ADR 0249](../adr/0249-post-merge-checks-stay-on-their-issues-and-labels-have-categories.md) adds `waiting-for-deployment`, the four label categories and checks kept on their issues, and [ADR 0252](../adr/0252-merge-complete-live-verification-into-complete-pending-work.md) merges live verification into `complete-pending-work` deploy mode and retires legacy verification issues and their label.

- The issue or PR body is the source of truth: pending questions, the live check record, blocker links, and the checklist explain a label; labels mirror them.
- Record each change in a comment with its evidence.
- Labels apply to PRs and issues alike.

**The labels:**

- **Exactly one state.** Every open PR and issue carries `blocked` or `ready-for-agent`, never both. An unlabeled item is new and awaiting triage by `create-pending-work`. Whoever opens an issue or PR applies one at creation.
- **`ready-for-agent`** means an agent can start at least one part of the item now: implement, repair or merge settled work, run a [post-merge check](#post-merge-checks), or in deploy mode run an approved action or live check.
    - For a PR it does not mean ready to merge; checks, review and ADR alignment still gate the merge.
    - A pending post-merge check does not block the merge; `complete-pending-work` runs it when it can, and otherwise it stays on its issue with the cause that gates it ([post-merge checks](#post-merge-checks)).
- **`blocked`** means no agent can start any part of the item. What gates a part, and therefore blocks an item with no other part to start: an unanswered operator decision or pending block, a missing credential, authorization or infrastructure, an open native blocker or remaining scope routed to an open issue (per [`issue-tracker.md`](issue-tracker.md), including the `Blocked by:` fallback), an operator step, or an approved [operator action](#operator-actions) that only `complete-pending-work` deploy mode runs, a deployment that only `complete-pending-work` deploy mode performs, or a required live check that cannot run and stays on the item.
    - A live check that a PR needs before it is safe to merge is one of its checks and still gates that merge: a run that cannot run it without deploying does not merge the PR.
    - Name the cause with a cause label and record it in the body.
- **Linked pair.** A PR and an issue it references as the whole `#<n>` share one state: both are `blocked` only when no agent can start any part of either, and otherwise both are `ready-for-agent`, so a waiting PR never blocks its own prerequisite. Apply each change to both, even when one is outside the selection.
- **Cause labels** may sit beside either state label; an item can carry more than one. Each gate that holds a part back carries its label, on a blocked or a ready item, and a blocked item carries at least one:
    - **`needs-operator-decision`:** at least one unanswered operator decision, including the open origin of a pending block (its body links to the decision issue) and an approval of an action an agent can perform that is not yet answered. `create-pending-work` asks and records each decision and owns this label's lifecycle: it applies the label while a decision is open and clears it once every decision is `answered`, `resolved-by-agent`, or obsolete. `complete-pending-work` may apply it as handoff for a newly recorded decision and never clears it. These states clear only the decision gate.
    - **`needs-operator-action`:** an operator step waits on the operator's own hands, a step no agent can perform even when asked, such as a sign-in. The body records the step. `create-pending-work` records it, verifies an operator-reported-done step read-only, and clears the label when no operator step is pending; `complete-pending-work` may apply it as handoff for a newly recorded step and never verifies, performs or clears it.
    - **`approved-action-pending`:** an approved [operator action](#operator-actions) has not run yet. `create-pending-work` applies it when an approval is answered yes; only `complete-pending-work` deploy mode runs the action and clears the label when the action is `done` or `obsolete`, so the item is `blocked` while it holds the label. A failed action keeps the label for a retry. Neither `complete-pending-work` mode applies it.
    - **`waiting-on-issue`:** an open native blocker (`blocked_by` or `Blocked by: #<n>`) or remaining scope routed to an open origin issue gates any required part of the item. The body names the blocking issue(s). Apply it in both skills' label reconciliation and whenever a [conflict check](#conflict-check) adds a native blocker or `Blocked by:` line; clear it when no dependency or routed-scope gate remains.
    - **`waiting-for-deployment`:** a required part of an issue waits for a deployment that only `complete-pending-work` deploy mode performs. Triage and `complete-pending-work` default delivery mode add it. Deploy mode claims the issue and clears the label once its rollout has finished, or once the rollout has failed and its blocker is recorded, and then sets the status. A pull request never carries it, because a deployment of `main` cannot test a pre-merge check.
- **Claim marker.** `claimed` is a process marker, not a state. It sits beside the state label, never changes `blocked` or `ready-for-agent`, and is not described by the body. Its claim comment names the holding thread ([work claims](#work-claims)).
- **Kind.** A GitHub issue type (`Bug`, `Feature` or `Task`) names what an item is, and it is optional.
- **Live checks** have no label.
    - Each live check is recorded in the body: the remaining check, target environment and revision, expected result and clearing evidence, blocker, and operator action or none.
    - A live check is never an operator decision.
    - A post-merge check sits in its origin issue's `## Live checks` section ([post-merge checks](#post-merge-checks)).

**Who changes labels:**

- `create-issue` applies labels at creation for its caller.
- `implement-work` prepares PR labels and returns discovered state changes; the coordinator updates the handled records within the caller's scope.
- Direct design delivery uses the same state and live check meanings without selecting backlog work or modifying unrelated records.
- `create-pending-work` labels each selected work item from its current facts, and changes only the labels of the direct origin of a block it answers or resolves, even outside the selection. It applies `ready-for-agent` when an agent can start any part, otherwise `blocked`, and adds or removes each cause label. It asks and records each approval as `needs-operator-decision`, applies `approved-action-pending` when an approval is answered yes, and never clears `approved-action-pending`. It owns the lifecycle of `needs-operator-decision` and `needs-operator-action`: it applies each while its gate holds, verifies an operator-reported-done step read-only, and clears it when its gate is gone. It applies `waiting-on-issue` when an open native blocker or remaining scope routed to an open origin issue gates any required part, and clears it when no dependency or routed-scope gate remains.
- `complete-pending-work` labels what it creates and handles.
    - **Default delivery mode:** It opens PRs and accepted bug issues as `ready-for-agent` (a bug issue is `blocked` when no agent can start it). It applies the cause label matching each gate it records or confirms: a decision issue carries `blocked` and `needs-operator-decision`, each open origin of a new pending block carries `needs-operator-decision`, an item waiting on an operator step carries `needs-operator-action`, an issue whose check waits on a deployment carries `waiting-for-deployment`, and an item gated by an open native blocker or remaining scope routed to an open origin issue carries `waiting-on-issue` with the blocking issue(s) named in the body. It clears `waiting-on-issue` when no dependency or routed-scope gate remains and may clear `waiting-for-deployment` when its gate is gone, but it never clears `needs-operator-decision`, `needs-operator-action` or `approved-action-pending`, which other owners clear. After handling an item, if nothing is left that an agent can start, it labels the item `blocked`, so a later run does not select it again. It relabels outside the selection only for items in a [conflict](#conflict-check) and items its rounds' merges or closures [unblocked](#selection). For an unblocked item it clears `waiting-on-issue` when no dependency or routed-scope gate remains, applies `ready-for-agent` only when nothing else gates the item (otherwise `blocked` with remaining cause labels), records an evidence comment, and releases a relabel-only claim before the next walk.
    - **Deploy mode:** It labels the items it claimed, their linked pair (claiming an unclaimed partner first), and the bug and decision issues it files with their open origins. It may apply `needs-operator-decision` or `needs-operator-action` as handoff for a newly recorded decision or operator step, but never clears either label and never applies `approved-action-pending`. It clears `approved-action-pending` once an approved action is `done` or `obsolete`; clears `waiting-for-deployment` from each claimed issue after the rollout has run or failed with its blocker recorded; clears `waiting-on-issue` when no dependency or routed-scope gate remains; and sets each claimed item's status from what remains. It relabels nothing else.
- A `blocked` item outside every selection keeps its label until a later walk selects it, unless a merge or closure unblocks it, or deploy mode clears a waiting label after handling it.

**Clearing a required live check:**

- It needs recorded evidence that satisfies it, or a finding that the requirement is obsolete.
- Merged code and offline tests never clear a required live check.
- A failed live check becomes repair work, and the check stays open with the new evidence.
- **Merge:** a live check blocks a PR only when the PR's own change needs that check before it is safe to merge; a live check that covers only post-merge acceptance does not block the PR.
- **Checklists:** merge alone never ticks a live check item.

## Live verification

[ADR 0242](../adr/0242-complete-live-verification-deploys-and-verifies.md) split delivery from verification, [ADR 0249](../adr/0249-post-merge-checks-stay-on-their-issues-and-labels-have-categories.md) keeps post-merge checks on their issues, and [ADR 0252](../adr/0252-merge-complete-live-verification-into-complete-pending-work.md) merges that operator-invoked verification procedure into `complete-pending-work` deploy mode and retires the separate verification issue and its label:

- `complete-pending-work` default delivery mode implements, checks and merges, then runs each post-merge check it can run without a deployment or an operator action.
- `complete-pending-work` deploy mode runs approved operator actions, deploys when a check needs it, and runs the checks that need the deployment, only when the operator invokes it with `deploy`.
- Repeat passes of deploy mode stay within the invocation's one coordinated rollout and its declared deadline, request and retry budgets, ask nothing, never verify or perform operator steps, and never hand off to another skill's procedure ([repeat rules](#repeat-rules)).
- No scheduler, Dashboard surface, automatic workflow or state store is added: issue bodies hold the tasks, results and retry conditions, and deployment evidence is recorded in the run report.

```mermaid
flowchart TD
    A[complete-pending-work default delivery mode] --> B[Implement, check, merge]
    B --> C[Run each post-merge check that needs no deployment, action or decision]
    C -->|Passes| D[Record the pass; close the item when nothing else remains]
    C -->|Fails| E[File ready bug issue and block the check on it]
    C -->|Needs a deployment, an action or a decision| F[Check stays on its issue with its cause label]
    F --> G[Operator runs complete-pending-work with deploy]
    G --> S[Claim waiting-for-deployment issues and approved-action-pending items]
    S --> Q[Approvals already recorded by create-pending-work; ask nothing]
    Q --> R[Run approved actions; never verify or perform operator steps]
    R --> H[Deploy pinned main when a check needs it, then run the checks that need it]
    H -->|Passes| J[Record the pass; clear waiting-for-deployment and set the status]
    H -->|Fails| I[File ready bug issue and block the check on it]
    H -->|Deployment bug| K[Fix, merge and redeploy] --> H
    I -->|Later run| A
```

### Post-merge checks

`complete-pending-work` keeps each post-merge check of merged code in its origin issue's `## Live checks` section, one `### Task <k>` record per check, and runs the checks it can. An item closes only when every check is passed or obsolete and nothing else it asks for remains open ([ADR 0249](../adr/0249-post-merge-checks-stay-on-their-issues-and-labels-have-categories.md)).

Task record:

```markdown
### Task <k>: <check name>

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
- If a check cannot observe a live identity, record it as unavailable, never guessed.
- When several issues share one check, the record may name `Origin: #<n> (PR #<p>)`; no separate issue or marker is used.

- A selected item whose only remaining work is a live check counts toward `count` when one is given; its claim round runs the check when it can.
- An item with remaining work stays open and keeps its checks.

After each merge, for every check of the round's items:

1. Run each check whose required revision is merged and that needs no deployment, no operator action, no approval and no destructive or live-state change, from the sandbox's checkout of merged `main`. Record its `Result:` with the time, revision, evidence and expected result.
2. A passing check gets `Status: passed`. A failing check gets one individual `ready-for-agent` bug issue, or the matching one, and `Blocker: #<bug>`; the item carries `waiting-on-issue` while that bug is open.
3. Any other check stays `pending` with the cause that gates it: `needs-operator-action` for an operator step, `approved-action-pending` for an approved action, `waiting-for-deployment` for a deployment, `waiting-on-issue` for another open issue, and `needs-operator-decision` for an approval or decision the check cannot run without.
4. Keep the item open until every check is passed or obsolete. A merge alone never passes a check.

### Running live verification

**Claim and classify:**

- On each pass, `complete-pending-work` deploy mode claims every free open issue labeled `waiting-for-deployment` and every free open PR and issue labeled `approved-action-pending`, ready or blocked, because blockers may have cleared. It does not claim an item carrying only `needs-operator-decision` or `needs-operator-action`. Claims from earlier passes stay held. With an explicit `count`, bounded claim rounds share one run-wide cap across the combined deploy set, each claiming at most the remaining capacity; the run stops at the cap or when a walk claims nothing and starts no repeat pass beyond the cap. With `count` omitted, it repeats its own procedure while another free item in those deploy claim sets can make progress now, within the invocation's one coordinated rollout and its budgets; a pass whose remaining items only wait on operator steps, open bug fixes, missing prerequisites or exhausted budgets stops and reports them. It stops without deploying only when the claimed items hold neither a check nor an action, after updating their labels and items, and reports held items.
- Read-only subagents classify every check and every action before anything runs, reading the settled blocks of decision issues that originate from a claimed item. A check is runnable, blocked or deferred, with its required targets and prerequisites.
- Deduplicate actions with the same target and commands or steps. Order approved actions by how many items each unblocks, most first; an action never runs before something it depends on, including the rollout and any required operator step. Operator steps are never performed or verified by deploy mode; they stay recorded for `create-pending-work`.
- One pending check, or one approved action that depends on the rollout, is enough to deploy.
- A blocker that names an issue clears when that issue closes, and the required revision then includes its merged fix.
- Never repeat an unchanged failed check: retry only after a relevant fix merged, a recorded blocker cleared, or an explicit retest request.
- Unanswered decisions, missing credentials or authentication, pending operator steps, and actions that are not approved remain blockers.
- A check that can never run becomes a pending operator decision ([pending-question issues](#pending-question-issues)). Its record stays `blocked` and links it; a recorded waiver makes it `obsolete`.
- If no check can run and no action is approved, record the blockers and do not deploy.

**One pinned rollout.**

- Once something can run, pin the latest remote `main` once and record its full SHA; later movement of `main` never changes it.
- Declare a finite elapsed-time deadline and provider-request budget before execution.
- Allow at most one coordinated rollout per invocation, including a rollout an approved action performs, through [`deploy-core-factory-stack`](https://github.com/YoungMahesh/software-factory/blob/main/.agents/skills/deploy-core-factory-stack/SKILL.md). The only later deployments are that skill's repair redeployments and transient-failure resubmissions, which belong to the same rollout ([ADR 0233](../adr/0233-core-factory-stack-acceptance-drives-redeployment-and-rollback.md), [ADR 0244](../adr/0244-operator-actions-are-approved-once-and-blocked-means-nothing-can-start.md), [ADR 0252](../adr/0252-merge-complete-live-verification-into-complete-pending-work.md)). The single coordinated rollout and the declared deadline, request and retry budgets cover every repeat pass of the invocation and are never reset for another pass.
- The rollout deploys the pin. An approved action's deployment instead passes the commit its approval showed, and is the run's one coordinated rollout. A repair redeployment pins latest `main` with the fix. A check the deployed revision cannot satisfy waits for the next run.
- Deploy only the targets the runnable checks and approved actions require, each stack action once per attempt in dependency order (the **Core Factory Stack** and any other required retained stack).
- Reuse healthy matching deployments instead of redeploying; an incomplete or uncertain deployment outcome is a blocker to inspect, not permission to resubmit blindly.
- Do not deploy unrelated projects or change a release channel. If the channel cannot deploy the pin, record the blocker.
- Follow [ADR 0215 and its amendments](../adr/0215-one-click-deploys-the-whole-factory-stack.md), [ADR 0247](../adr/0247-remove-the-core-deployment-stack.md) and the [deployment guide](../guides/deployment-backend.md) for reservations, preflight and downgrade protection.

**Authorization.**

- The operator's `deploy` invocation authorizes this rollout; each approval authorizes that action as shown. Both cover the provider status calls needed to complete them and the selected checks and actions, the [ADR 0199](../adr/0199-manual-external-data-refresh-and-direct-bulk-transfers.md) exception.
- It authorizes no background polling or unrelated refresh.
- On failure, a command that cannot finish in budget, or exhaustion, keep the pin, observed state and next permitted action in the issue and report it; never extend the budget.

**Verify and record.**

- Dependent checks wait for a healthy, verified deployment; independent ones proceed only with truthful evidence for their actual live revision.
- Record the pinned release separately from component identities: reused images or unchanged Vercel releases can legitimately have older source commits, so verify their fingerprints and digests and never retag them.
- Privileged verification and deployment run on the Factory Host, or from an Admin Sandbox through strict host-key-checked SSH ([ADR 0220](../adr/0220-live-verification-runs-from-factory-repository-sandboxes-through-the-factory-host.md)); host credentials stay on the host.
- Browser checks **must use the T3 Code shared `preview_*` browser**:
    - Call `preview_status` first, use an automatable tab or `preview_open`, and prefer snapshot locators.
    - Obtain dashboard authentication with `modal-sandbox agent-session start`, open the one-time `login_url` there, and end it with `modal-sandbox agent-session end <workflow_id>`; never ask for or print `WEB_UI_PASSWORD` ([ADR 0232](../adr/0232-agent-sessions-for-autonomous-factory-dashboard-testing.md)).
    - A missing browser, Host access or session is a recorded blocker, never a silent substitute.
- CLI/API checks remain fine where the check calls for them.
- Terminate only the sandboxes this run launched, or the sandbox an approval names ([ADR 0250](../adr/0250-approvals-are-decisions-and-operator-steps-are-the-only-operator-actions.md)).
- A check passes only on evidence from its environment.

**Failures.**

- For a failed check that is not a [deployment bug](#approvals-and-action-execution), file one individual `ready-for-agent` [bug issue](#bugs-found-during-the-run), or reuse the matching one, and set the check `blocked` with `Blocker: #<bug>`, in the record rather than as a native dependency so other checks stay runnable. That bug issue waits for a later `complete-pending-work` run; this invocation does not start that run or wait for the fix.

**Close or rewrite.**

- For each claimed issue labeled `waiting-for-deployment`, record each check's result. Remove the label once the rollout has run, or has failed with its blocker recorded, and set the status from what remains: `ready-for-agent` when an agent can start a part, else `blocked` with its cause labels. Close the issue only when every check is passed or obsolete.
- Close another claimed item only when every requirement it records is satisfied, with evidence.
- Otherwise rewrite it to the remaining checks and actions, move finished ones with their evidence to a short `Completed / outdated` section, keep every other record, and relabel. The run implements none of the item's remaining work, and never clears `needs-operator-decision` or `needs-operator-action`.
- Each pass records its updates and then checks the [repeat rules](#repeat-rules); the run's final report, pending decision issue batch, feedback and claim release happen once after the final pass.
- A check that an issue linking to this one ties to a merge outside the pinned revision stays pending.

### Approvals and action execution

**Approvals are decisions, asked before the run** ([ADR 0250](../adr/0250-approvals-are-decisions-and-operator-steps-are-the-only-operator-actions.md)):

- `create-pending-work` asks each approval on its item as an operator decision, one question per deduplicated action, in the [detailed-questions](https://github.com/YoungMahesh/software-factory/blob/main/.agents/skills/detailed-questions/SKILL.md) format. Each shows the target, exact commands, effect and how to undo it, and marks an irreversible action "Irreversible: cannot be undone". A question for a sandbox termination names that sandbox.
- Only a clear yes approves, and only that target and effect. `create-pending-work` applies `approved-action-pending` on a yes. A no or an unanswered question keeps `needs-operator-decision`, and a later `create-pending-work` run asks again; unaffected work continues. There is no second confirmation.
- A question for an action that deploys shows the commit and says it may move forward to include deployment bug fixes.
- `complete-pending-work` asks nothing on every repeat pass in either mode. Deploy mode runs the approved actions it claims. Neither mode verifies or performs an operator step; `create-pending-work` verifies each reported-done operator step read-only and clears `needs-operator-action` when no operator step remains.
- When nothing needs approval, nothing is asked. A need found later in the run, including a later repeat pass, is recorded with its handoff cause label for a later `create-pending-work` run.

This chat answer path is a stopgap until the Factory Dashboard can take approvals ([VISION](https://github.com/YoungMahesh/software-factory/blob/main/VISION.md) principle 11, [ADR 0244](../adr/0244-operator-actions-are-approved-once-and-blocked-means-nothing-can-start.md)).

**Execution:**

- In deploy mode, declare a finite retry limit and time budget before the first action. They cover every repeat pass of the invocation and are never reset.
- Just before an irreversible action, recheck its target and preconditions read-only. On a mismatch with what was approved, skip it and report why. This is a safeguard, not a confirmation.
- Retry a failed action without new approval only when the retry keeps the approved target and effect, within the declared budgets. A transient failure may be retried as is; any other retry needs the cause fixed first, by routine engineering ([ADR 0236](../adr/0236-routine-engineering-decisions-belong-to-agents.md)). A failed action stops the actions that depend on it. A deployment's retries follow the [deployment skill's caller contract](https://github.com/YoungMahesh/software-factory/blob/main/.agents/skills/deploy-core-factory-stack/SKILL.md#caller-contract).
- **Deployment bugs are the only new code.** A deployment bug is a defect that makes an approved deployment (the run's rollout or one an action performs) or its acceptance checklist fail. Deploy mode fixes it through `implement-work` (checks, review, merge) and redeploys under the [deployment skill's caller contract](https://github.com/YoungMahesh/software-factory/blob/main/.agents/skills/deploy-core-factory-stack/SKILL.md#caller-contract). Default delivery mode never deploys.
- No secret enters chat or the sandbox; privileged commands run on the Factory Host ([ADR 0220](../adr/0220-live-verification-runs-from-factory-repository-sandboxes-through-the-factory-host.md)).
- An approval may name a sandbox the run did not launch; deploy mode terminates only that named sandbox, after its recheck ([ADR 0250](../adr/0250-approvals-are-decisions-and-operator-steps-are-the-only-operator-actions.md), amending [ADR 0238](../adr/0238-agents-never-terminate-sandboxes-they-did-not-create.md)).

### Bugs found during the run

`complete-pending-work` applies this bug-filing gate in both modes instead of filing every bug it notices:

- **Settled in-scope defect.** A settled, small defect within a selected item's scope is fixed in the current PR or within the run's bounded repair budget (`complete-pending-work` default delivery mode only); open no new issue for it. The budget is the review cap of at most two consolidated repair and focused re-review rounds per PR in the same run; bug repairs use those rounds and never add extra ones. Repeat passes are part of the same run and never reset these rounds. Repairs do not count toward `count` (when given) or authorize unrelated work.
- **Evidenced, actionable defect outside repair scope.** Publish one ordinary individual bug issue through `create-issue`, or update the matching one, even if nothing merged. Include origin or check links, expected and observed behavior, reproduction steps or evidence, fix status (remaining repair scope or blocker, with the fix PR and merged SHA when one exists), and the label: `ready-for-agent`, or `blocked` with its cause when something external prevents progress. Never batch bugs into one issue.
- **Observations.** Incidental, unconfirmed, not-reproduced, one-off flake or cleanup observations create no issue; record them on the origin issue or PR comment or in the run report.
- **Failed live checks.** Keep one individual `ready-for-agent` bug issue per failed check of `complete-pending-work` in either mode, or reuse the matching one, because the check records `Blocker: #<bug>`. A live bug includes the exact deployed SHA, component identity and pending retest. A deployment bug that was repaired and whose redeployment then passed needs no issue; the ledger and PR record it.
- **Batching.** Decision issues keep their at-most-one-per-run batch rule across all repeat passes; bugs are never batched.
- **No duplicate feedback.** Do not duplicate published bugs through the [Agent Feedback API (ADR 0222)](../adr/0222-agent-feedback-api-files-github-issues.md); other Agent Feedback keeps its path.

Per mode:

- **`complete-pending-work` default delivery mode** covers defects found while classifying, implementing or testing. It fixes accepted in-scope defects in the current PR or within the run's bounded repair budget (at most two consolidated repair and focused re-review rounds per PR) through `implement-work` and the [merge gate](#merge-gate), and leaves accepted unfixed bugs as ordinary open issues. A selected bug issue whose fix merged and only needs a live retest keeps that retest as a check in its own `## Live checks` section ([post-merge checks](#post-merge-checks)); the bug issue closes only when that check passes.
- **`complete-pending-work` deploy mode** files its failed-check bug issues and any other accepted evidenced defect individually, and fixes only [deployment bugs](#approvals-and-action-execution). Each failed-check bug issue waits for a later `complete-pending-work` run; this invocation does not start that run, and a repeat pass of deploy mode does not fix it.

## Work claims

Claims let parallel runs in one sandbox take disjoint work ([ADR 0237](../adr/0237-pending-work-counts-bound-the-queue-and-labels-are-the-handoff.md), work-claims amendment). The helper is `sandboxes/scripts/pending_work_claims`, and [`release-claims`](https://github.com/YoungMahesh/software-factory/blob/main/.agents/skills/release-claims/SKILL.md) is the operator's release request.

- **Record.** A claim is the `claimed` label on a PR or issue, plus one claim comment that names the holding T3 thread and the claim time. The label is the held state. The comment names the holder.
- **Claim.**
    - `walk --select deploy` claims the combined deploy claim set: every free open issue labeled `waiting-for-deployment` and every free open non-draft `main`-targeting PR and issue labeled `approved-action-pending`, ready or blocked. It never selects an item carrying only `needs-operator-decision` or `needs-operator-action`. `--order` picks `newest` (the default) or `oldest`, with PRs before issues so a labeled linked issue joins its PR's group; an explicit `--count` must be a positive integer and caps the selected grouped work items.
    - `walk --select open` and `walk --select ready-for-agent` claim every free match when `--count` is omitted; an explicit `--count` must be a positive integer and caps the selection at the newest or oldest matches.
    - `claim-ids --repo <owner/name> --select open|ready-for-agent|deploy --ids <n,...>` validates non-empty unique comma-separated positive integers, runs a fail-all pre-claim check across every requested ID under the claim lock before any write (checking existence, open state, PR non-draft/`main` base, claim status, mode label eligibility, and linked-partner claim status), and claims each eligible linked group in request order while deduplicating overlapping requested IDs in the same group. It prints JSON with `select`, `ids`, `claimed` (each with `linked_issues` and `linked_prs`), `held`, `failed` and `refused`, and exits `0` on success, `1` on claim failure, or `2` on usage error or refusal (zero writes). For `ready-for-agent` and `deploy`, ineligible reasons redirect to `$create-pending-work #<id> first`.
    - `walk --order newest|oldest` selects the order (default `newest`); `complete-pending-work` default delivery mode passes `oldest`, and deploy mode uses `newest` ([Selection](#selection)).
    - `complete-pending-work` default delivery mode runs bounded claim rounds. With an explicit `count`, it calls `walk --select ready-for-agent --count <remaining> --order oldest` once per round, where `remaining` is `count` minus the selected work items already claimed in earlier rounds, and stops at the cap. When `count` is omitted, it calls `walk --select ready-for-agent --order oldest` with no `--count`, claiming every currently free ready item each round and starting another round in the same invocation only when the pass made durable progress (updates or closures created or freed new ready work, or a walk claimed at least one item) and free ready work exists; a full pass that makes no durable progress stops even if a failed walk left a free ready item, reporting failed and held items ([repeat rules](#repeat-rules)).
    - `complete-pending-work` deploy mode runs bounded claim rounds over the combined deploy set. With an explicit `count`, it calls `walk --select deploy --count <remaining>` once per round, where `remaining` is `count` minus the deploy work items already claimed in earlier rounds, and stops at the cap or when a walk claims nothing and starts no repeat pass beyond the cap. When `count` is omitted, it calls `walk --select deploy` with no `--count`, claiming every currently free deploy-set item each round and repeating in the same invocation while another free item in those claim sets can make progress now, within one coordinated rollout and its declared deadline, request and retry budgets; a pass whose remaining items only wait on operator steps, open bug fixes, missing prerequisites or exhausted budgets stops and reports them ([repeat rules](#repeat-rules)).
    - A run claims under the sandbox claim lock, an exclusive `flock` on an empty file in `~/.config/software-factory/`.
    - Selection reads labels only: a labeled item is held and is not inspected further.
    - A claim writes the label first and the comment second, and any failure undoes the group's own writes; if rollback fails, the error names the item still labeled.
    - A PR and the open issues its title or body names as a whole `#<n>` form one group, and so do an open issue and the open non-draft `main`-targeting PRs that name it with their linked issues. A group is claimed all or nothing and counts as one selected grouped work item for `--count`, and the walk summary reports other group issues in `linked_issues` and other group PRs in `linked_prs`.
- **Held claims across rounds and passes.** Selected-item and conflict-check claims from earlier rounds and repeat passes stay held while the run continues. A claim made only to relabel a directly [unblocked item](#selection) is released after relabeling and before the next walk; the run's single final release covers every claim still held, including selected-item, deploy-set and conflict-check claims, complete or not.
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

- `implement-work` owns delivery through merging for Complete Pending Work in either mode, an authorized Align Design implementation, and deployment bug fixes during `complete-pending-work` deploy mode.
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
- `complete-pending-work` in either mode collects new questions per [pending decision issues](#pending-question-issues); Align Design resumes discussion without assuming publication authority.
- A live check blocks the merge only as [Labels and live gates](#labels-and-live-gates) states.

**After the run's final merge,** including bounded repairs, follow `save-changes` step 6 once; do not submit ordinary backlog-run bugs again through Agent Feedback.
