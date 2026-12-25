---
name: complete-pending-work
description: Implement, repair, merge and verify the newest ready-for-agent PRs and issues, file bugs found along the way, and record new reserved decisions.
disable-model-invocation: true
---

# Complete Pending Work

Implement the newest `count` `ready-for-agent` work items (PRs and issues) in one repository, including the decisions [`create-pending-work`](../create-pending-work/SKILL.md) recorded. Follow the delegation rules in [`AGENTS.md`](../../../AGENTS.md): keep orchestrator context to metadata, triage reports, PR links, check results and decisions; run independent work in parallel; give writing children isolated worktrees; name ADRs and an exit criterion in every brief; children start no nested subagents. Every rule below is detailed in the shared [pending-work contract](../../../docs/agents/pending-work.md).

Agents settle routine engineering choices themselves under [decision authority](../../../docs/agents/pending-work.md#decision-authority) and implement them in this run. Never ask the operator a question, in chat or with the AskUserQuestion tool or any other question tool; record only reserved decisions, in step 7.

## Invocation

`$complete-pending-work [count]` takes one optional positive integer, default `1`. On any other argument print `Usage: complete-pending-work [count]` and change nothing. Runs may overlap in one sandbox: each claims its work items before doing anything else, so no two runs take the same item ([work claims](../../../docs/agents/pending-work.md#work-claims)). Code changes only through writing-subagent worktrees.

## 1. Select and claim

Claim with the helper, never by listing items yourself. Resolve the repository with `gh repo view --json nameWithOwner --jq .nameWithOwner`, then run `python3 sandboxes/scripts/pending_work_claims walk --repo <owner/name> --select ready-for-agent --count <count>`. The helper takes the sandbox claim lock and lists open non-draft PRs targeting `main` and open issues, newest `createdAt` first. It skips every item labeled `claimed` without reading anything else, and claims the first `count` free `ready-for-agent` items, plus any open issue a claimed PR names as a whole `#<n>`. It prints JSON with `claimed`, `held` and `failed`. Claimed items take no slot. That selection is fixed once claimed: every claimed work item counts toward `count`, even if it proves already fixed or newly blocked, and no older item replaces it. Do not inspect held items; report their numbers. A decision issue and its open origin are one work item; an issue referenced by a claimed PR is handled with that PR. An older work item directly linked may be read for context only. See [Selection](../../../docs/agents/pending-work.md#selection) and [work claims](../../../docs/agents/pending-work.md#work-claims).

## 2. Classify

A read-only child per selected work item applies the shared [classification brief](../../../docs/agents/pending-work.md#classification-brief) against `main` and returns a triage report: settled work with evidence, routine choices, reserved decisions, bugs found, and external blockers. Never ask a settled decision again.

Then run the [conflict check](../../../docs/agents/pending-work.md#conflict-check): claimed items against each other and every other open `ready-for-agent` item. Settle routine conflicts. For each one that needs the operator, do not ask: publish its own decision issue with `create-issue`, label the affected items `blocked` and `needs-decision`, and leave them out of steps 3–4. Continue with every unaffected item.

## 3. Implement

Group settled work into independently reviewable change sets and invoke [`implement-work`](../implement-work/SKILL.md) using the shared [skill handoffs](../../../docs/agents/pending-work.md#skill-handoffs). Supply assigned settled scope, evidence and recorded decisions, relevant ADRs and coordinator-assigned ADR numbers, acceptance criteria and live gates, the existing PR branch when repairing one, and this run's limits. Repair a selected PR on its own branch; never open a replacement. Require the PR evidence policy and issue references `Refs #<n>`, never `Closes`, so acceptance and issue closure remain with this caller. A recorded rejection produces no PR; close a PR implementing only rejected work with a comment.

Dispatch only the helper's **PREPARE** portion to each writing child in an isolated worktree. The helper owns implementation, repairs, `pnpm check`, and PR preparation; children never nest, merge, edit issues, or ask questions. Require its delivery result: branch and PR URL, check evidence and missing evidence, routine choices with rationale, and any reserved decision or blocker. Continue independently safe settled work; return dependent work to this caller for step 7 without asking the operator.

## 4. Review and merge

Run `implement-work`'s **REVIEW/MERGE** portion as the caller coordinator, obtaining independent review and merging sequentially, newest first, through the shared [merge gate](../../../docs/agents/pending-work.md#merge-gate). This caller owns ADR numbers and merges; a writing child cannot run this portion. Run each sync-and-merge command under the merge lock: `python3 sandboxes/scripts/pending_work_claims with-merge-lock -- <command>`. Review runs outside the lock. Leave a PR open and report any unmet gate. Defer feedback until the final merge of the invocation, including repairs, in step 7.

## 5. Verify live

Follow [batched live verification](../../../docs/agents/pending-work.md#batched-live-verification). Count distinct pending live tasks only on the selected work items. Below five, report the count and skip the live phase, then complete ordinary issue maintenance and reporting; at five or more, run one pinned rollout through [`deploy-core-factory-stack`](../deploy-core-factory-stack/SKILL.md) and verify the batch under [ADR 0230](../../../docs/adr/0230-complete-pending-work-batches-live-verification.md) and [ADR 0233](../../../docs/adr/0233-core-factory-stack-acceptance-drives-redeployment-and-rollback.md).

## 6. File bugs

For every distinct bug found while implementing, testing or verifying, use [`create-issue`](../create-issue/SKILL.md) to publish one new ordinary issue after relevant deduplication, or update the matching issue yourself. Supply reproduction, origins, expected/observed behavior and evidence, the fix PR and merged SHA or remaining blocker, live provenance and a pending retest where needed, and state/cause labels per [Bugs](../../../docs/agents/pending-work.md#bugs-found-during-the-run). This caller owns issue content, authorization, and existing issue maintenance. Fix settled bugs in one bounded repair pass through `implement-work` in steps 3–4; do not redeploy them outside the checklist exception of ADR 0233. Label each new issue `ready-for-agent`, or `blocked` with its cause when something external prevents progress. Do not duplicate these bugs through Agent Feedback.

## 7. Update, record, report

- **Work items.** Comment completed work and live outcomes. Close a work item only when all its requirements, decisions, gates and blockers are satisfied; otherwise keep it open with its remaining scope per [issue maintenance](../../../docs/agents/pending-work.md#issue-maintenance). Tick checklists only from `origin/main` or live evidence.
- **Labels.** Keep each handled work item, and the issue or PR paired with it, labeled `ready-for-agent` or `blocked`, never both. A newly found external prerequisite or reserved decision flips it to `blocked` with its cause label and evidence; independently safe slices still proceed.
- **Decisions.** Apart from the per-conflict issues of step 2, use `create-issue` to publish at most one new pending-question issue for the run holding every other new reserved decision as `Status: pending` blocks ([contract](../../../docs/agents/pending-work.md#pending-question-issues)). Supply complete canonical question records, origins, required outcomes, relevant deduplication context, and labels `blocked` and `needs-decision`; apply those labels to each open origin yourself. Maintain existing canonical records in place and never duplicate a recorded question. Neither helper asks new chat questions; decisions and blockers return here for recording and a later decision discussion.
- **Feedback.** After the final merge, including checklist and batch repairs, complete [`save-changes`](../save-changes/SKILL.md) step 6 once for the coordinated run. No child or individual PR submits a separate batch; submit no empty batch and do not duplicate bug issues.
- **Claims.** After the final work-item updates, release every claim this run made, including conflict-check claims, complete or not: `python3 sandboxes/scripts/pending_work_claims release-own --repo <owner/name> --issues <n,...> --prs <n,...>`, passing each claimed item and its `linked_issues` from the walk output. Only a claim whose comment names this thread is removed. Report any item the helper keeps or fails to release. A claim left by a crash stays until the operator asks for its release.

Report the claimed work items, held items, merged PRs, open items with reasons, closed and updated items, agent choices, live task count and outcomes, rollout identity or none, bug issue URLs, blockers, released claims, and the pending-question issue URL or none. Then stop; a run never starts another.
