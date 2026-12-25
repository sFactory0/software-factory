# Pending Work

Shared handoff, decision, labeling, acceptance, and merge policy for `align-design`, `create-pending-work`, `complete-pending-work`, `complete-live-verification`, `implement-work`, and `create-issue` ([ADR 0237](../adr/0237-pending-work-counts-bound-the-queue-and-labels-are-the-handoff.md), [ADR 0242](../adr/0242-complete-live-verification-deploys-and-verifies.md)). Queue selection applies only to the two pending-work entry points; only `complete-live-verification` deploys or verifies live.

- `create-pending-work` records decisions. It takes the newest `count` PRs and issues, `blocked`, unlabeled or `ready-for-agent`, resolves [conflicts](#conflict-check) among them, settles routine engineering choices, asks every answerable reserved operator decision, records clear answers, and flips each record nothing still blocks to `ready-for-agent`. It writes issues, and only labels and one evidence comment on PRs; it changes no repository files or branches and never merges.
- `complete-pending-work` coordinates delivery. It takes the newest `count` `ready-for-agent` PRs and issues, checks them for [conflicts](#conflict-check) with every open ready item, uses `implement-work` for implementation and repair through merging, files an issue for every bug found, moves pending post-merge checks into one [Live Verification Issue](#live-verification), and records newly discovered reserved decisions in one pending-question issue per run. It never deploys, verifies live, or asks the operator questions.
- `complete-live-verification` runs only when the operator invokes it. It claims every free Live Verification Issue, deploys pinned `main` once, runs the pending checks, and files a bug for each failure. It writes no fix.

Resolve the target GitHub repository from the checkout with `git remote`/`gh repo view` as described in [`issue-tracker.md`](issue-tracker.md). Each invocation touches only that repository. Invocations may overlap in one sandbox, because each claims its work items before doing anything else ([work claims](#work-claims)).

## Skill handoffs

Each procedure has one owner; callers supply scope and authority rather than copying its steps:

| Skill | Responsibility | Handoff |
| --- | --- | --- |
| [align-design](https://github.com/YoungMahesh/software-factory/blob/main/.agents/skills/align-design/SKILL.md) | Discuss and confirm the design; obtain the next-action choice | Pass the confirmed design to `create-issue` or `implement-work` |
| [create-pending-work](https://github.com/YoungMahesh/software-factory/blob/main/.agents/skills/create-pending-work/SKILL.md) | Select blocked work, classify, resolve decisions, record answers, and update readiness | Use `create-issue` for required new decision issues or ordinary PR-origin routine-choice records; update existing records in place |
| [complete-pending-work](https://github.com/YoungMahesh/software-factory/blob/main/.agents/skills/complete-pending-work/SKILL.md) | Select ready work, coordinate delivery, move pending live checks into a Live Verification Issue, and maintain final records | Use `implement-work` for delivery and bounded repairs; use `create-issue` for bug, decision and Live Verification Issues |
| [complete-live-verification](https://github.com/YoungMahesh/software-factory/blob/main/.agents/skills/complete-live-verification/SKILL.md) | Deploy, run pending live checks, and record results | Follow `deploy-core-factory-stack` for the rollout; use `create-issue` for bug and decision issues |
| [implement-work](https://github.com/YoungMahesh/software-factory/blob/main/.agents/skills/implement-work/SKILL.md) | Implement or repair, check, review, and merge assigned settled work | Use `pr` and follow `save-changes`; return evidence and remaining work to the caller |
| [create-issue](https://github.com/YoungMahesh/software-factory/blob/main/.agents/skills/create-issue/SKILL.md) | Deduplicate and publish ordinary, decision or Live Verification Issues with the appropriate schema and labels | Return the created or matching issue and its state; leave existing-record maintenance to the caller |

**Inputs.** A handoff carries the verified target repository, agreed scope, accepted decisions and their evidence, relevant code/ADRs, observable acceptance criteria, dependencies, and known live gates. Include an existing issue/PR and branch when present. Delivery also carries the caller/run identity, assigned change sets, writing-child versus coordinator role, repair and retry limits, and who owns final records and feedback. A confirmed design is a valid delivery input without first creating an issue. Missing discoverable facts are investigated; missing operator decisions are returned as such.

**Authorization.** Design confirmation establishes the requested behavior, not permission to publish or implement. After confirmation, Align Design offers **Create GitHub issue** or **Implement now** and waits for the choice; the operator may end at agreement. Honor an already explicit action request without asking again. Issue creation authorizes publication of the agreed work, not implementation. Implement now authorizes implementation through reviewed, gated merging, not deployment or unrelated issue publication. A shared-skill call inherits only the caller's authorized scope, access, roles and limits; it never starts a fresh queue run or resets a repair, retry or deployment budget.

**Execution roles.** The outer coordinator owns delegation, ADR numbering, independent review, sequential merges and final records. Writing children receive only the preparation portion of `implement-work`: implement, check, commit, sync, push, and prepare/update the assigned PR. They never start nested children, merge, edit issues, or submit feedback. The coordinator completes the review/merge portion of the same procedure. Prepare independent changes in parallel; merge one at a time through the [merge gate](#merge-gate). Submit `save-changes` feedback once after the run's final merge, including bounded repairs, not once per child or PR.

**Outputs and failures.** Return branch, issue/PR URLs and head/merge commits, check verdicts and on-demand timing, review findings, routine choices with rationale, bugs, reserved decisions, external blockers, and remaining acceptance work. Distinguish merged implementation from satisfied live acceptance. Stop dependent work on a failed gate or missing decision/prerequisite and continue independently safe settled work within the original limits. Helpers return decisions to the caller: Align Design resumes discussion for a design decision; Complete Pending Work and Complete Live Verification record pending decisions without asking in chat. Report missing prerequisites as blockers, not design questions. Issue publication still needs the caller's authority.

**Repeatability.** Reuse a matching issue or canonical decision block, preserve actual answers and evidence, and repair an existing PR on its own branch. If a request may already have published an artifact, reconcile it before retrying. Deduplication is a targeted lookup of the same finding or work, not permission to classify or relabel unrelated queue items. A rerun never implies another rollout or clears a live gate from merge evidence.

**Supporting skills.** [detailed-questions](https://github.com/YoungMahesh/software-factory/blob/main/.agents/skills/detailed-questions/SKILL.md) owns decision-question formatting and answer interpretation; callers own which decisions may be asked, design agreement, and action authorization. [pr](https://github.com/YoungMahesh/software-factory/blob/main/.agents/skills/pr/SKILL.md) owns PR descriptions/evidence, and [save-changes](https://github.com/YoungMahesh/software-factory/blob/main/.agents/skills/save-changes/SKILL.md) owns commit/sync/check/PR/merge mechanics. [deploy-core-factory-stack](https://github.com/YoungMahesh/software-factory/blob/main/.agents/skills/deploy-core-factory-stack/SKILL.md) retains deployment authority, budgets and acceptance. Consult `codebase-design` or `domain-modeling` for module design or terminology/ADR work when needed.

### Issue handoff content

An ordinary design issue carries the problem and desired behavior, scope and exclusions, agreed decisions with truthful confirmation evidence, final Mermaid diagram, relevant code/ADR links, unchecked observable acceptance criteria, and deferred details/dependencies/live gates. A design agreement is settled scope; do not invent an operator quotation or add the decision-issue follow-up marker to an ordinary issue. New bug issues carry the [bug evidence](#bugs-found-during-the-run). Decision issues use the existing [pending-question](#pending-question-issues) or [answer-recording](#answer-recording) schema, including its hidden marker, status and explicit origins.

`create-issue` applies [labels and live gates](#labels-and-live-gates) at publication, using the label mapping in `triage-labels.md`: ordinary unblocked agreed work is `ready-for-agent`; an unresolved consequential decision or external prerequisite makes it `blocked` with its cause. Required live gates are recorded in the body with their evidence. Publish only to the verified target repository with the authorized caller's content. The publisher never invents answers, ticks acceptance, closes work, or changes unrelated records. Existing issue-body, checklist and label maintenance stays with the authorized caller under the sections below.

## Decision authority

[ADR 0236](../adr/0236-routine-engineering-decisions-belong-to-agents.md) assigns routine engineering decisions to agents within authorized work. Investigate the code, evidence, repository conventions, accepted ADRs, and recorded operator decisions first; choose a compatible default, using sound engineering practice where these leave details open. Missing documentation, uncertainty, or several reasonable implementations require investigation, not automatic escalation. Orchestrators and children may settle behavior-preserving cleanup or refactoring, validation and error details, tests, and established safeguards when those choices stay within this boundary. Record the chosen outcome with a compact rationale and evidence in the work record; do not request approval merely to document an already approved decision or ADR.

Reserve consequential product, public-contract, or architecture choices for the operator, along with substantive amendment or reversal of accepted ADRs, overriding a recorded operator choice, significant new cost, data, security, or recovery risk, irreversible actions beyond existing authorization, and expressly reserved approvals. Every operator question must identify the concrete consequence or cited rule requiring operator judgment. A routine implementation detail does not become reserved merely because it was previously phrased as a question. Preserve real operator answers and rejections; never relabel them as agent choices or silently override them.

Missing credentials, authorization, infrastructure, or required live evidence remain non-decision blockers. This authority changes neither task scope nor operational safety, checks, review and merge gates, attempt limits, budgets, or role permissions. `create-pending-work` still only triages and writes issues; `complete-pending-work` implements agent-settled work, including reasonable discoveries during writing or repair, in the same invocation under its existing limits. When a run discovers a reserved decision or external prerequisite in a selected work item, independently safe settled slices still proceed and dependent work waits; no implementation or merge may assume missing approval. A work item already known to need one stays `blocked` until `create-pending-work` clears it.

Terminating a sandbox the run did not launch is an irreversible action beyond existing authorization, so it is reserved to the operator. An agent terminates only the sandboxes its own run launched and reports any other sandbox instead of closing it ([ADR 0238](../adr/0238-agents-never-terminate-sandboxes-they-did-not-create.md)).

## Selection

`count` is a hard limit on the newest work items (PRs and issues), never a count of qualifying work. Build one list of open non-draft PRs targeting `main` and open issues, leaving out [Live Verification Issues](#live-verification-issues), ordered newest `createdAt` first with no group priority, then apply each skill's label filter and take the first `count`:

- `create-pending-work` keeps every work item: `blocked`, unlabeled and `ready-for-agent`. An unlabeled item is new and needs triage, and a ready one can conflict with another selected item.
- `complete-pending-work` keeps `ready-for-agent` work items only.

Claimed items are removed from the candidate list before the first `count` is taken, so they take no slot ([work claims](#work-claims)). The selection is fixed once claimed, before any inspection. Every selected work item counts toward `count`, including one that turns out to be fixed, outdated, duplicate, already settled, or blocked by something found later, and no older item replaces it. Never search, reconcile labels for, classify, or update work items outside the selection. Exceptions:

- **Conflict check.** [The conflict check](#conflict-check) lets `complete-pending-work` read every open ready item and maintain the ones that conflict with a claimed item.

- **Linked context.** Read an older work item directly linked from a selected one (a decision issue, origin, or blocker) only as needed for context. Do not search from it, classify it, or update it.
- **Answered origins.** `create-pending-work` may change only the labels, with an evidence comment, of the direct origin of a block it answers or resolves, even outside the selection ([Labels](#labels-and-live-gates)).
- **One work item.** A decision issue and its open origin PR or issue are one work item, ordered by the newer of the two. An issue referenced by a selected PR's title or body as the whole reference `#<n>` is still its own work item; handle it together with that PR, which carries the implementation. A decision issue whose origin is a Live Verification Issue is a work item of its own. [Skill-created decision issues](#recorded-answers-pending-questions-and-routing) carry the hidden body marker `<!-- complete-pending-work:follow-up -->`.
- **Closed origin.** A decision issue whose origin is closed or absent is a work item of its own.

Reconcile existing pending blocks first, per [decision reconciliation](#recorded-answers-pending-questions-and-routing), for the selected records and their linked origins only. A stale `blocked` label outside the selection stays until a larger `count` reaches it.

## Recorded answers, pending questions, and routing

Read and reconcile decision state before queue exclusions, routing, selection, labels, or asking:

- the `Recorded operator decisions` section marked by `<!-- complete-pending-work:recorded-answer -->` in an issue body; those answers apply to that issue;
- compact agent-choice records in the originating or normal work issue body; those choices are settled work, with their recorded rationale/evidence and remaining outcomes;
- open decision issues, whose blocks each state `Status: pending`, `Status: answered`, or `Status: resolved-by-agent`. A legacy block without a status is treated as answered; preserve its actual answer.

Both skills investigate existing pending blocks under [decision authority](#decision-authority), including their linked open PRs and issues even when normal queue exclusions or prior pending routing would skip them. Resolve genuinely routine questions in place before routing. Preserve the original question, origin fields, history, and every real operator answer or rejection. Set `Status: resolved-by-agent` and add the chosen outcome, resolving agent/run attribution and date, brief rationale/evidence, and required remaining outcomes. Do not use `answered`, invent an operator answer, or infer that implementation or acceptance is complete. Questions still reserved to the operator stay `pending` and retain their canonical question record. If evidence cannot establish a compatible choice, investigate further or record the actual blocker; uncertainty alone does not establish operator ownership.

For new routine choices, persist only the compact outcome, agent attribution, rationale/evidence, and remaining work in the originating or normal work issue body; for queue PR-origin work reuse a linked normal issue, or create an ordinary work issue through `create-issue` if none exists. Direct design delivery without an issue records these choices in the PR and returns them to Align Design; it does not require publishing a new issue. Never create an extra decision issue for a new routine choice. Existing pending blocks keep their decision-issue location when resolved in place. Decision reconciliation adds only the decision records and linked origins it touches to the run's updates, never other work items.

Each decision-issue block has an explicit `Originating PR: #<n>` or `Originating issue: #<n>` field with links. An answered block contains the complete numbered question (with recommended answer, consequences, and Mermaid diagram), origin, unambiguous operator answer, and required outcomes: ADR change, implementation change, both, revert/cleanup, or rejection. A resolved-by-agent block retains that question material and origin plus the agent-resolution fields above. A pending block contains the same question material and origin without an answer; `create-pending-work` asks it, and `complete-pending-work` never asks it in chat or creates a duplicate.

A recorded operator answer or agent resolution is settled and is never asked again. Convert it to its required outcomes. Leave decision records intact when rewriting an issue body; removing a decision gate never satisfies remaining implementation, checks, or live acceptance. Keep the issue open until those outcomes are verified, including on `main` for implementation and against the live environment for a live gate.

Routing:

- A block whose `Originating PR` or `Originating issue` names an open work item belongs to that item (a Live Verification Issue is not a work item). Pass `answered` and `resolved-by-agent` blocks into its classification as settled; a `pending` block keeps the item `blocked`. The decision issue and its open origin are one work item under [Selection](#selection), so neither is asked or implemented twice.
- `create-pending-work` asks and updates the canonical block in the decision issue, never a duplicate from the origin.
- A decision issue whose origin is closed, absent or a Live Verification Issue is its own work item, and `complete-pending-work` applies its settled blocks. `complete-live-verification` also reads the settled blocks of the issues it claimed.
- Existing open follow-up decision issues created under earlier routing remain valid and follow these rules.

`complete-pending-work` consumes agent-resolved outcomes in the same invocation when the originating work item is selected, within its normal count and scope. It never asks settled blocks again.

## Conflict check

Work items **conflict** when their requested outcomes cannot both hold, one duplicates or replaces another, or one must land before another. Touching the same file is not a conflict. Both queue skills check after selection and before recording answers or implementing: one read-only child compares titles and bodies, reading linked records and code only to confirm a suspected conflict. Every run checks again; no "already checked" marker is kept.

- **Scope.** `create-pending-work` compares its selected items with each other, so a `count` of `1` compares nothing. `complete-pending-work` compares its claimed items with each other and with every other open `ready-for-agent` PR and issue, listed with `gh issue list` and `gh pr list --label ready-for-agent`. Live Verification Issues are never compared.
- **Routine conflicts** are settled by the agent under [decision authority](#decision-authority): close a duplicate or replaced item, narrow its scope per [issue maintenance](#issue-maintenance), or set an order. Record the outcome, rationale and evidence in each affected item. When an item must wait for one this run does not deliver, add the native blocker or `Blocked by:` line and label it `blocked`.
- **Conflicts that need the operator** are never guessed. Each affected item becomes `blocked` with `needs-decision` and links to the question, and no affected item is implemented or merged. Each conflict gets **its own decision issue**, using the [pending-question](#pending-question-issues) schema with one `Originating PR:` or `Originating issue:` line per affected item; this is the exception to one pending-question issue per run. Reuse an existing block for the same conflict. `complete-pending-work` files the issue and continues with every unaffected item. `create-pending-work` asks in its question round and records a clear answer in one affected issue body, linked from the others (PR-only conflicts follow [answer recording](#answer-recording)); an unanswered conflict gets the decision issue.
- **Items outside the selection** are claimed with `pending_work_claims claim` before any write and released with the run's other claims. They are maintained only for the conflict, never implemented, and take no `count` slot. An item held by another run is read and reported, never edited.

## Classification brief

Dispatch one read-only subagent per item, splitting a large item across read-only children when useful. Each returns a compact triage report and changes no files:

- **Settled items:** work fixed by accepted ADRs, [`domain.md`](domain.md), [`GLOSSARY.md`](../reference/glossary.md), docs, current code, a recorded operator answer, or a compatible agent choice under [decision authority](#decision-authority). Cite supporting files and affected paths, and give a compact rationale/evidence for new agent choices. Convert each settled decision to its required outcomes; distinguish independent slices from dependent work.
- **Operator decisions:** only choices reserved by [decision authority](#decision-authority). For each, return the origin facts: what the agent wants to do, the steps or actions and results that led there with links to the item or PR, the concrete consequence or cited rule requiring operator judgment, and a recommended answer.
- **Blockers:** non-decision blockers such as open native blockers (per [`issue-tracker.md`](issue-tracker.md)), dependency issues, unavailable infrastructure, credentials that cannot be supplied in chat, or an externally required check. Report every live gate (see [Labels and live gates](#labels-and-live-gates)) with its gate record; a pending post-merge check is not a blocker. Report blockers; never turn them into questions.

For a PR, classify failing required checks, mergeability and conflicts, unresolved review comments, PR body evidence, and settled decisions routed to it, and judge whether repair stays within the PR's settled scope. For an ordinary issue, classify each requested behavior against current `main` and accepted ADR amendments as already fixed, outdated, remaining and needing implementation, remaining and needing an operator decision, or blocked by a non-decision blocker. Cite evidence for completed and outdated parts and state the remaining scope for a partial body rewrite. For a decision issue, reassess pending blocks first; route settled blocks to open origins and classify their remaining outcomes separately only when the origin is closed or absent. Children investigate and choose within decision authority; only genuinely reserved decisions or actual non-decision blockers return as such.

A triage report with settled work, recorded answers, agent resolutions, or non-decision blockers yields no question: persist routine choices, leave implementation or merge to `complete-pending-work`, and report blockers. The work item still counts toward `count`.

## Issue maintenance

Apply these rules in both skills, using current `main`, accepted ADR amendments, and settled decision records as evidence. A decision record establishes the chosen outcome, not its delivery. Ordinary code classification verifies against `main` only: never scan merged PRs. Live-gate acceptance separately requires the evidence described under [Running live verification](#running-live-verification). Never close or rewrite from an uncertain verdict.

- **Fully fixed or outdated:** post one comment citing the evidence (merged PR, current code or docs, or accepted ADR amendment), then close the issue per [`issue-tracker.md`](issue-tracker.md). Do not rewrite the body first. An issue with an open live gate is not fully fixed: leave it open with the gate recorded, even when the merged code is complete, until `complete-pending-work` [moves the check](#moving-checks).
- **Partly fixed or outdated:** rewrite the active body to the remaining requested behavior, with a short `Completed / outdated` section listing each finished or obsolete part and its evidence or link. Preserve still-relevant rationale and every recorded-decision block. Leave the issue open for the remainder.
- **Checklist reconciliation:** only the `complete-pending-work` orchestrator, in its single final update pass (step 7), may reconcile an ordinary implementation checklist on a selected issue. It may tick a `- [ ]` item to `- [x]` or append a `(merged #<PR>, <sha>)` annotation only when `origin/main` verifies that item and it can cite the merged PR and delivering commit. No merge ticks a live checklist item; [moving a check](#moving-checks) leaves it unticked. These limited edits preserve all other author text and never treat a follow-up decision body or PR body as an issue checklist. A body rewrite covers only scope a checklist cannot express. `create-pending-work` never ticks or annotates, and writing children stay forbidden from editing issues.
- **Scope and reversions:** apply these rules only to the [selected work items](#selection), their linked decision issues and origins, items in a [conflict](#conflict-check), bug and Live Verification Issues the run files or updates, and [re-pointed dependencies](#moving-checks). Decision reconciliation permits only decision and label updates outside the usual implementation scope. Leave every other issue untouched. Already-merged work is never reverted automatically.

## Asking operator questions

Of the two queue skills, only `create-pending-work` asks the operator. Use [detailed-questions](https://github.com/YoungMahesh/software-factory/blob/main/.agents/skills/detailed-questions/SKILL.md) for question formatting, the answerable frontier, and interpretation of replies. Align Design also uses that helper for design decisions while retaining its own agreement and next-action flow. `complete-pending-work` and `complete-live-verification` never ask; they record unanswered decisions through pending-question issues and skip the affected work. Shared helpers and writing children return new decisions to their caller rather than starting a conversation.

Operator questions follow the channel and format of [detailed-questions](https://github.com/YoungMahesh/software-factory/blob/main/.agents/skills/detailed-questions/SKILL.md).

Only operator-owned decisions under [decision authority](#decision-authority) go to the operator; look up every fact the environment or codebase can answer. Identify the concrete consequence or rule requiring judgment in each question. Record only unambiguous answers. Never turn external blockers or credentials that cannot be supplied in chat into questions.

## Pending-question issues

When `complete-pending-work` or `complete-live-verification` encounters an unanswered operator decision and no open decision issue already has a pending block for it, it collects the question for the run ([conflicts](#conflict-check) get one issue each). At the end of the run it creates **one pending-question issue** in the target repository containing all newly collected questions, or creates no issue when there are none. Never duplicate a question already recorded in an open decision issue; report that block instead.

Publish through `create-issue` with a concise title naming the questions, the hidden marker `<!-- complete-pending-work:follow-up -->`, and one block per question separated by a horizontal rule (`---`). Each block has `Status: pending`, the complete numbered question with origin, Mermaid diagram, recommended answer, consequences, and links, and its explicit `Originating PR: #<n>` or `Originating issue: #<n>` field. Include no secrets or private project details; omit sensitive material and report the omission. The publisher applies `blocked` and `needs-decision` to the new issue; the caller applies them to each open origin, per [Labels and live gates](#labels-and-live-gates).

Leave the affected PR or issue open and stop only dependent work; the run never asks the operator. A later `create-pending-work` run reconciles authority first, asks each remaining operator-owned pending block, and updates that same block to `Status: answered` only for an unambiguous operator answer. Leave unanswered or ambiguous operator-owned blocks `Status: pending`. Either skill can resolve a routine pending block as `Status: resolved-by-agent` under the reconciliation rules. Close a decision issue only once no block is pending and every outcome from `answered` or `resolved-by-agent` blocks has merged, verified, or is rejected with nothing left.

## Answer recording

`create-pending-work` records only clear operator answers from the current run; if no answer is clear, make no operator-answer edits and create no answer issue. This does not undo or prohibit earlier routine decision reconciliation, issue maintenance, or label updates.

- **Existing pending block:** update the block in the decision issue in place to `Status: answered`, adding the complete question if needed, unambiguous answer, required outcomes, and links. Never create a second decision issue for an answer recorded in an existing one.
- **New issue-origin answer:** update the originating issue body directly. Add or extend a `Recorded operator decisions` section introduced by the hidden marker `<!-- complete-pending-work:recorded-answer -->`, with each complete numbered question (including recommended answer, consequences, and Mermaid diagram), origin, unambiguous answer, required outcomes, and links. Separate blocks with `---`. Do not create a decision issue when no pending block already exists.
- **New PR-origin answer:** publish through `create-issue` one decision issue in the target repository containing all clear new PR-origin answers from the run. Give it a concise title, the hidden marker `<!-- complete-pending-work:follow-up -->`, and for each answer a `Status: answered` block with the complete numbered question (including recommended answer, consequences, and Mermaid diagram), origin, unambiguous answer, required outcomes, and explicit `Originating PR: #<n>` field with links. Separate blocks with `---`. Create no issue when there are no clear new PR-origin answers.

A mixed run updates existing pending blocks in place, writes new issue-origin answers in their issue bodies, and batches only new PR-origin answers in one decision issue. The issue body or decision issue is the durable record; do not write answers to repository files or the Factory State Store, and create no duplicates. `create-pending-work` never implements operator answers or agent resolutions. A later `complete-pending-work` run applies them; agent choices settled within a completion run need no intervening question run. After recording, relabel per [Labels and live gates](#labels-and-live-gates): a work item whose decisions are all answered or agent-resolved and that has no external prerequisite becomes `ready-for-agent`; otherwise it stays `blocked`.

## Labels and live gates

The labels and gates come from [`triage-labels.md`](triage-labels.md), and [ADR 0237](../adr/0237-pending-work-counts-bound-the-queue-and-labels-are-the-handoff.md) amends [ADR 0228](../adr/0228-blocked-issues-carry-a-blocked-label.md) to record the contract. The issue or PR body is the source of truth: pending questions, the gate record, blocker links, and the checklist explain a label; labels mirror them. Record each change in a comment with its evidence. Labels apply to PRs and issues alike.

- **Exactly one state.** Every open PR and issue carries `blocked` or `ready-for-agent`, never both. An unlabeled item is new and awaiting triage by `create-pending-work`. Whoever opens an issue or PR applies one at creation.
- **Claim marker.** `claimed` is a process marker, not a state. It sits beside the state label, never changes `blocked` or `ready-for-agent`, and is not described by the body. Its claim comment names the holding thread ([work claims](#work-claims)).
- **Live Verification Issue.** `only-live-verification` marks the kind, not a state. It sits beside the state label under [Live Verification Issues](#live-verification-issues).
- **Linked pair.** A PR and an issue it references as the whole `#<n>`, other than a Live Verification Issue, share one state: both are `blocked` if either is, and both flip to `ready-for-agent` together once nothing blocks either. Apply each change to both, even when one is outside the selection.
- **`ready-for-agent`** means an agent can safely proceed now: no unanswered operator decision and no external prerequisite remains. For a PR it does not mean ready to merge; checks, review and ADR alignment still gate the merge. A pending post-merge live check does not block; `complete-pending-work` [moves it](#moving-checks) once the merge is done.
- **`blocked`** means something external prevents progress or acceptance: an unanswered operator decision or pending block, a missing credential, authorization or infrastructure, an open native blocker or remaining scope routed to an open issue (per [`issue-tracker.md`](issue-tracker.md), including the `Blocked by:` fallback), a required operator action only an operator can take, or a live gate that cannot run and stays on the item. A live check that a PR needs before it is safe to merge is one of its checks: a run that cannot run it without deploying leaves the item `blocked`. A deployment that `deploy-core-factory-stack` can perform from a factory-repository Development Sandbox through the Factory Host (ADR 0220) is not an operator action; reclassify an issue body that says it is. Name the cause with a cause label and record it in the body.
- **`needs-decision`** marks a blocked item with at least one unanswered operator decision, including the open origin of a pending block (its body links to the decision issue). Clear it once every decision is `answered`, `resolved-by-agent`, or obsolete. These states clear only the decision gate.
- **Live gates** have no label. Each gate is recorded in the body: the remaining check, target environment and revision, expected result and clearing evidence, blocker, and required operator action or none. A live gate is never an operator decision.

Who changes labels:

- `create-issue` applies labels at creation for its caller. `implement-work` prepares PR labels and returns discovered state changes; the coordinator updates the handled records within the caller's scope. Direct design delivery uses the same state and live-gate meanings without selecting queue work or modifying unrelated records.
- `create-pending-work` labels each selected work item, and changes only the labels of the direct origin of a block it answers or resolves, even outside the selection. It flips a work item to `ready-for-agent` and removes `blocked` and `needs-decision` when nothing remains that blocks an agent; otherwise it keeps or applies `blocked` with its cause labels.
- `complete-pending-work` labels what it creates and handles. It opens PRs and bug issues as `ready-for-agent`, and a Live Verification Issue with the state its tasks give. It flips a handled item to `blocked` with a cause label when it finds a reserved decision or external prerequisite, and a decision issue and each open origin of a new pending block carry `blocked` and `needs-decision`. Independently safe settled slices of that item still proceed. It never relabels outside the selection, except for items in a [conflict](#conflict-check).
- `complete-live-verification` labels the Live Verification Issues it claimed and the bug and decision issues it files. It relabels nothing else.
- A `blocked` item outside every selection keeps its label until a run with a larger `count` reaches it.

**Clearing a live gate** needs recorded evidence that satisfies it, or a finding that the requirement is obsolete. Merged code and offline tests never clear a required live check. A failed live check becomes repair work, and the gate stays open with the new evidence. **Merge:** a live gate blocks a PR only when the PR's own change needs that check before it is safe to merge; a gate that covers only post-merge acceptance does not block the PR. **Checklists:** merge alone never ticks a live acceptance item.

## Live verification

[ADR 0242](../adr/0242-complete-live-verification-deploys-and-verifies.md) splits delivery from verification: `complete-pending-work` implements, checks and merges; `complete-live-verification` deploys and verifies, only when the operator invokes it. No scheduler, Dashboard surface, automatic workflow or state store is added: issue bodies hold the tasks, results and retry conditions, and existing deployment records hold rollout checkpoints.

```mermaid
flowchart TD
    A[complete-pending-work] --> B[Implement, check, merge]
    B --> C[Create one only-live-verification issue]
    C --> D[Close originals with nothing else left]
    C --> E[Operator runs complete-live-verification]
    E --> F[Deploy pinned main and run pending checks]
    F -->|All pass| G[Close verification issue]
    F -->|Blocked| H[Task stays in the issue with its blocker]
    F -->|Fail| I[File ready bug issue and block the task on it]
    I --> A
```

### Live Verification Issues

A Live Verification Issue carries `only-live-verification` beside its state label: `ready-for-agent` when at least one task can run, else `blocked`, plus `needs-decision` only when it is blocked and a decision issue holds one of its tasks. The queue skills never select, claim, conflict-check or implement it, and a PR naming it as `#<n>` does not link it.

It holds only post-merge checks of merged code. Destructive or operator operations (purges, secret cutovers), unmerged work, and live gates a PR needs before merge stay on ordinary work items, `blocked` with the gate in the body when they cannot run.

The body starts with the hidden marker `<!-- complete-pending-work:live-verification -->` and holds one record per task. A **task** is one check in one environment with one expected result; several commands can belong to one task, and several origins can share it.

```markdown
### Task <k>: <check name>

- Origin: #<n> (PR #<p>)
- Check: <steps and what to observe>
- Environment: <target environment>
- Required revision: <merged SHA or component identity>
- Expected result: <observable outcome>
- Clearing evidence: <what a pass must record>
- Blocker: <cause or #<bug>, or none>
- Operator action: <action, or none>
- Status: pending
```

`Status` is `pending`, `blocked`, `deferred`, `passed` or `obsolete`, and task numbers never change. A verification run adds `Result:` (`passed`, `failed`, `blocked` or `deferred`, with timestamp, deployed revision and component identity, expected and observed result, and evidence links) and `Retry when:`. If a task cannot observe a live identity, record it as unavailable, never guessed.

Only `complete-pending-work` creates these issues, through `create-issue`, at most one per run and none without checks. A task already pending in an open Live Verification Issue is linked, not repeated; the run never edits an older one.

### Moving checks

`complete-pending-work` moves an item's checks only when everything else the item asks for is done. A selected item whose only remaining work is a live check counts toward `count` and moves the same way. An item with remaining work stays open and keeps its checks.

1. Create the Live Verification Issue, or find the open one that already holds each task.
2. Before closing an original that other open issues are blocked by (native `blocked_by` or `Blocked by: #<n>`), re-point the dependency to the issue that holds the check. This edit is permitted outside the selection and changes no labels. A task's own blocker inside a Live Verification Issue is not re-pointed: closing that bug clears it.
3. Close each original with a comment linking the Live Verification Issue. A merge alone never passes a check.

### Running live verification

`complete-live-verification` claims every free open Live Verification Issue, ready or blocked, because blockers may have cleared. With none it reports held items and stops without deploying. Read-only children classify every task as runnable, blocked or deferred, with its required targets and prerequisites, reading the settled blocks of decision issues that originate from a claimed issue. One pending check is enough to deploy. A blocker that names an issue clears when that issue closes, and the required revision then includes its merged fix. Never repeat an unchanged failed check: retry only after a relevant fix merged, a recorded blocker cleared, or an explicit retest request. Unanswered decisions, missing credentials or authentication, destructive prerequisites and required operator actions remain blockers. If no task can run, record the blockers and do not deploy.

**One pinned rollout.** Once something can run, pin the latest remote `main` once and record its full SHA; later movement of `main` never changes it. Declare a finite elapsed-time deadline and provider-request budget before execution. Allow at most one coordinated rollout per invocation, through [`deploy-core-factory-stack`](https://github.com/YoungMahesh/software-factory/blob/main/.agents/skills/deploy-core-factory-stack/SKILL.md); its checklist-triggered redeployments are the only later deployments ([ADR 0233](../adr/0233-core-factory-stack-acceptance-drives-redeployment-and-rollback.md)). Deploy only the targets the runnable tasks require, each stack action once per attempt in dependency order (**Core Deployment Stack first when needed**, then the **Core Factory Stack**). Reuse healthy matching deployments and resume waiting checkpoints instead of resubmitting; a checkpoint that cannot continue at the pin is a blocker, not permission to supersede it. Do not deploy unrelated projects or change a release channel. If the channel cannot deploy the pin, record the blocker. Follow [ADR 0215 and its amendments](../adr/0215-one-click-deploys-the-whole-factory-stack.md) and the [Deployment Backend guide](../guides/deployment-backend.md) for locks, reservations, maintenance gates, preflight, checkpoints, rollback and downgrade protection.

The operator's invocation authorizes this rollout and the provider status calls needed to complete it and the selected tasks, the [ADR 0199](../adr/0199-manual-external-data-refresh-and-direct-bulk-transfers.md) exception. It authorizes no background polling or unrelated refresh. On failure, a wait that cannot finish in budget, or exhaustion, keep the checkpoint, pin, observed state and next permitted action in the issue and report it; never extend the budget.

**Verify and record.** Dependent checks wait for a healthy, verified deployment; independent ones proceed only with truthful evidence for their actual live revision. Record the pinned release separately from component identities: reused images or unchanged Vercel releases can legitimately have older source commits, so verify their fingerprints and digests and never retag them. Privileged verification and deployment run on the Factory Host, or from a factory-repository Development Sandbox through strict host-key-checked SSH ([ADR 0220](../adr/0220-live-verification-runs-from-factory-repository-sandboxes-through-the-factory-host.md)); host credentials stay on the host. Browser checks **must use the T3 Code shared `preview_*` browser**: call `preview_status` first, use an automatable tab or `preview_open`, and prefer snapshot locators. Obtain dashboard authentication with `modal-sandbox agent-session start`, open the one-time `login_url` there, and end it with `modal-sandbox agent-session end <workflow_id>`; never ask for or print `WEB_UI_PASSWORD` ([ADR 0232](../adr/0232-agent-sessions-for-autonomous-factory-dashboard-testing.md)). A missing browser, Host access or session is a recorded blocker, never a silent substitute. CLI/API checks remain fine where the task calls for them. Terminate only the sandboxes this run launched ([ADR 0238](../adr/0238-agents-never-terminate-sandboxes-they-did-not-create.md)). A check passes only on evidence from its environment.

**Failures.** The run writes no fix. For a failed check, file a `ready-for-agent` [bug issue](#bugs-found-during-the-run), or reuse the matching one, and set the task `blocked` with `Blocker: #<bug>`, in the record rather than as a native dependency so other tasks stay runnable. `complete-pending-work` fixes it. The one exception: `deploy-core-factory-stack` may repair a Core Factory Stack Acceptance Checklist failure and redeploy within ADR 0233's budgets and attempt limits.

**Close or rewrite.** Close a Live Verification Issue only when every task has passed, or is obsolete with evidence. Otherwise rewrite it to the remaining tasks, move finished ones with their evidence to a short `Completed / outdated` section, keep every other record, and relabel. A task that an issue linking to this one ties to a merge outside the pinned revision stays pending.

### Bugs found during the run

Both delivery skills file every distinct bug they find: one ordinary issue through `create-issue`, or an update to the matching one, even if nothing merged. Include origin or task links, expected and observed behavior, reproduction steps and evidence, the fix PR plus merged SHA or the remaining blocker, and for a live bug the exact deployed SHA, component identity and pending retest. Label it `ready-for-agent`, or `blocked` with its cause when something external prevents progress. Do not duplicate these via the [Agent Feedback API (ADR 0222)](../adr/0222-agent-feedback-api-files-github-issues.md); other Agent Feedback keeps its path.

- `complete-pending-work` covers bugs found while implementing or testing. It fixes settled ones in **one bounded repair pass** through `implement-work` and the [merge gate](#merge-gate); repairs do not count toward `count` or authorize unrelated work. A bug whose fix merged and only needs a live retest [moves](#moving-checks): the retest goes into the run's Live Verification Issue, unless a task already holds it, and the bug issue closes. Unfixed bugs stay ordinary open issues.
- `complete-live-verification` files its failures and any other bug it sees, and fixes none. A checklist failure that `deploy-core-factory-stack` repaired and then passed needs no issue; its ledger and PR record it.

## Work claims

Claims let parallel runs in one sandbox take disjoint work ([ADR 0237](../adr/0237-pending-work-counts-bound-the-queue-and-labels-are-the-handoff.md), work-claims amendment). The helper is `sandboxes/scripts/pending_work_claims`, and [`release-claims`](https://github.com/YoungMahesh/software-factory/blob/main/.agents/skills/release-claims/SKILL.md) is the operator's release request.

- **Record.** A claim is the `claimed` label on a PR or issue, plus one claim comment that names the holding T3 thread and the claim time. The label is the held state. The comment names the holder.
- **Claim.** `walk --select only-live-verification` claims every free open Live Verification Issue with no count; the other selections skip them. A run claims under the sandbox claim lock, an exclusive `flock` on an empty file in `~/.config/software-factory/`. Selection reads labels only: a labeled item is held and is not inspected further. A claim writes the label first and the comment second, and a failed step undoes its own writes. A PR claims the open issues its title or body names as a whole `#<n>`, and a group is claimed all or nothing.
- **Release.** A thread releases only claims whose comment names its own thread. It deletes the comment first and the label last, under the claim lock. Nothing else releases a claim: no agent scans for, checks, or prunes another thread's claim. The operator can release named items, or every claim with `all`. `all` keeps any claim whose owner thread is running or waiting, whose status cannot be read, or that has no recorded owner.
- **Crashes.** Because the label is written first and removed last, a crash never frees a held item. A stale claim stays until the operator asks for its release.
- **Merge lock.** Every merge made by [`save-changes`](https://github.com/YoungMahesh/software-factory/blob/main/.agents/skills/save-changes/SKILL.md) step 5 (a typed `save-changes`, a queue run or an Align Design delivery) runs under a second empty lock file, `pending-work-merge.lock`, so two merges in one sandbox cannot overlap. That step alone takes the lock and no caller wraps it, because a `flock` is not re-entrant. Under the lock it only confirms that the PR head contains the latest `main` and merges; sync, verification and review run outside it.
- **Rollouts.** Not claimed. The Factory Host's target lock and reservations already serialize deployments ([deploy-core-factory-stack](https://github.com/YoungMahesh/software-factory/blob/main/.agents/skills/deploy-core-factory-stack/SKILL.md)).

## Merge gate

`implement-work` owns delivery through merging for Complete Pending Work, an authorized Align Design implementation, and checklist repairs during live verification. The caller's coordinator performs that procedure's review and merge portion; writing children only prepare PRs. Create Pending Work never merges. Merge one at a time, newest by `createdAt` first unless a [resolved conflict](#conflict-check) sets another order, following [`save-changes`](https://github.com/YoungMahesh/software-factory/blob/main/.agents/skills/save-changes/SKILL.md) step 5, which runs `gh pr merge --merge` under the [merge lock](#work-claims), once the coordinator has reviewed the actual diff against its agreed scope and ADRs, required checks pass, unresolved review findings are addressed, and no pending operator decision affects the change. Repeat the sync-and-retry rule once when `main` moved, and reassess affected evidence after changes.

Apply [decision authority](#decision-authority) to sync conflicts: resolve compatible choices within authorized scope and accepted requirements; abort a merge requiring a reserved decision and return it to the caller per [skill handoffs](#skill-handoffs), never a direct question from a child. Never ask the user once the merge gate passes. Leave a PR open and report the gap when checks are failed/incomplete, an ADR or semantic conflict needs an operator answer, a review finding is unresolved, or an external blocker remains. Complete Pending Work and Complete Live Verification collect new questions per [Pending-question issues](#pending-question-issues); Align Design resumes discussion without assuming publication authority. A live gate blocks the merge only as [Labels and live gates](#labels-and-live-gates) states. After the run's final merge, including bounded repairs, follow `save-changes` step 6 once; do not submit ordinary queue bugs again through Agent Feedback.
