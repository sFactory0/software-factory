---
name: complete-pending-work
description: Implement, repair, merge and verify the newest ready-for-agent PRs and issues, file bugs found along the way, and record new reserved decisions.
disable-model-invocation: true
---

# Complete Pending Work

Implement the newest `count` `ready-for-agent` work items (PRs and issues) in one repository, including the decisions [`create-pending-work`](../create-pending-work/SKILL.md) recorded. Follow the delegation rules in [`AGENTS.md`](../../../AGENTS.md): keep orchestrator context to metadata, triage reports, PR links, check results and decisions; run independent work in parallel; give writing children isolated worktrees; name ADRs and an exit criterion in every brief; children start no nested subagents. Every rule below is detailed in the shared [pending-work contract](../../../docs/agents/pending-work.md).

Agents settle routine engineering choices themselves under [decision authority](../../../docs/agents/pending-work.md#decision-authority) and implement them in this run. Never ask the operator a question; record only reserved decisions, in step 7.

## Invocation

`$complete-pending-work [count]` takes one optional positive integer, default `1`. On any other argument print `Usage: complete-pending-work [count]` and change nothing. Run one invocation at a time per target repository ([`issue-tracker.md`](../../../docs/agents/issue-tracker.md)). Code changes only through writing-subagent worktrees.

## 1. Select

Take open non-draft PRs targeting `main` and open issues as one list, newest `createdAt` first. Keep only `ready-for-agent` work items, then take the first `count`. That selection is fixed: every selected work item counts toward `count`, even if it proves already fixed or newly blocked, and no older item replaces it. A decision issue and its open origin are one work item; an issue referenced by a selected PR is handled with that PR. An older work item directly linked may be read for context only. See [Selection](../../../docs/agents/pending-work.md#selection).

## 2. Classify

A read-only child per selected work item applies the shared [classification brief](../../../docs/agents/pending-work.md#classification-brief) against `main` and returns a triage report: settled work with evidence, routine choices, reserved decisions, bugs found, and external blockers. Never ask a settled decision again.

## 3. Implement

Group settled work into independently reviewable change sets and dispatch each to a writing child in its own worktree. Repair a selected PR on its own branch; never open a replacement. The orchestrator owns ADR numbering; the child edits the ADR and its index entry in the same PR. Each child:

1. implements only its assigned settled work, choosing routine details and recording rationale;
2. runs `pnpm check`, commits, syncs with `origin/main`, pushes, opens a PR labeled `ready-for-agent` (or updates the existing PR body) per [`pr`](../pr/SKILL.md) and [`save-changes`](../save-changes/SKILL.md), and references issues with `Refs #<n>`, never `Closes`;
3. stops only dependent work on a reserved decision or actual blocker, never asks the operator, never edits issues, and returns its branch, PR URL, check verdict, choices with rationale, and any decision or blocker.

A recorded rejection produces no PR; close a PR implementing only rejected work with a comment.

## 4. Merge

Merge sequentially, newest first, through the shared [merge gate](../../../docs/agents/pending-work.md#merge-gate). Leave a PR open and report the gap when a check fails or a decision or blocker remains. Complete `save-changes` step 6 once after the last merge.

## 5. Verify live

Follow [batched live verification](../../../docs/agents/pending-work.md#batched-live-verification). Count distinct pending live tasks only on the selected work items. Below five, report the count and stop; at five or more, run one pinned rollout through [`deploy-core-factory-stack`](../deploy-core-factory-stack/SKILL.md) and verify the batch under [ADR 0230](../../../docs/adr/0230-complete-pending-work-batches-live-verification.md) and [ADR 0233](../../../docs/adr/0233-core-factory-stack-acceptance-drives-redeployment-and-rollback.md).

## 6. File bugs

For every distinct bug found while implementing, testing or verifying, create one ordinary issue, or update the matching one, with reproduction, evidence, the fix PR if any, and a pending live retest where one is needed ([Bugs](../../../docs/agents/pending-work.md#bugs-found-during-the-run)). Fix settled bugs in one bounded repair pass through steps 3–4; do not redeploy them. Label each new issue `ready-for-agent`, or `blocked` with its cause when something external prevents progress.

## 7. Update, record, report

- **Work items.** Comment completed work and live outcomes. Close a work item only when all its requirements, decisions, gates and blockers are satisfied; otherwise keep it open with its remaining scope per [issue maintenance](../../../docs/agents/pending-work.md#issue-maintenance). Tick checklists only from `origin/main` or live evidence.
- **Labels.** Keep each handled work item, and the issue or PR paired with it, labeled `ready-for-agent` or `blocked`, never both. A newly found external prerequisite or reserved decision flips it to `blocked` with its cause label and evidence; independently safe slices still proceed.
- **Decisions.** Create at most one pending-question issue for the run holding every new reserved decision as `Status: pending` blocks ([contract](../../../docs/agents/pending-work.md#pending-question-issues)), labeled `blocked` and `needs-decision`, as is each open origin. Never duplicate a recorded question.

Report the selected work items, merged PRs, open items with reasons, closed and updated items, agent choices, live task count and outcomes, rollout identity or none, bug issue URLs, blockers, and the pending-question issue URL or none. Then stop; a run never starts another.
