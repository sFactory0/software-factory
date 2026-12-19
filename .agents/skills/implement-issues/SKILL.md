---
name: implement-issues
description: Implement and merge the settled parts of the latest GitHub issues, using an optional count argument (default 1).
disable-model-invocation: true
---

# Implement Issues

Act as the orchestrator for a batch of GitHub issues. Follow the delegation rules in [`AGENTS.md`](../../../AGENTS.md): keep orchestrator context to issue metadata, work ledgers, PR links, and check results; fan independent work out to parallel subagents; give writing children isolated worktrees; name ADRs and an exit criterion in every brief; children start no further subagents.

## Invocation

`$implement-issues [count]` accepts one optional positive integer. Default `count` to `1`. On any other argument, print `Usage: implement-issues [count]` and change nothing.

## 1. Select issues

Read open issues in the current repository with the commands in [`issue-tracker.md`](../../../docs/agents/issue-tracker.md), newest by `createdAt` first. Exclude `wontfix` issues and issues referenced by an open PR's title or body as the whole reference `#<n>`. Take the first `count` eligible issues, fetching more only when exclusions leave fewer than `count`; do not backfill. Name the picked issues.

## 2. Classify work in parallel

Dispatch one read-only subagent per picked issue in parallel. For a large issue, split it into independent areas across parallel read-only subagents. Each subagent returns a compact work ledger and changes no files:

- **Settled items:** work whose behavior and interface are fixed by accepted ADRs, [`domain.md`](../../../docs/agents/domain.md), [`GLOSSARY.md`](../../../GLOSSARY.md), docs, and current code. Cite the supporting files and affected paths.
- **Open decisions:** any conflicting ADR, missing product or contract choice, required operator approval or credential, destructive action, semantic ambiguity, or open native blocker (per `issue-tracker.md`). State each as a numbered question with a recommended answer.

A child that cannot settle an item places it under open decisions; it does not choose.

## 3. Implement settled work in parallel

Group settled items into independently reviewable, mergeable change sets (PRs). A change set may span picked issues, and one issue may need several change sets; split a large set when its slices are independent.

Dispatch each ready change set to a writing subagent in its own isolated worktree; run independent sets in parallel. Its brief names the settled items, ADR citations, and exit criterion. The child must:

1. Implement only its assigned settled items, then run `pnpm check` as [`save-changes`](../save-changes/SKILL.md) step 3 requires.
2. Commit only the change set's files, sync with `origin/main` per `save-changes` steps 2–3, push the branch, and open a PR against `main` per [`pr`](../pr/SKILL.md) and `save-changes` step 4. Reference each affected picked issue with `Refs #<n>`, never `Closes #<n>`.
3. Stop and return an open decision or semantic conflict instead of deciding it. Never merge, comment on or edit issues, or start subagents.
4. Return a compact result: branch, PR URL, touched files, check verdict, and any blocked item.

## 4. Review and merge sequentially

Run [`code-review`](../code-review/SKILL.md) on each PR's diff against `main`, with review subagents running in parallel. Send findings to the owning writing subagent and repeat until reviewed.

Merge PRs one at a time, oldest first, following `save-changes` step 5 (`gh pr merge --merge`) once required checks and review pass, including its sync-and-retry rule when `main` moved. Leave a PR open and report the gap when a check fails, review cannot be resolved, or a semantic conflict needs an operator answer. After the run's final merge, complete `save-changes` step 6 once.

## 5. Update picked issues and report

After all merges, make one update pass over only the picked issues. Comment on each picked issue with:

- its settled items completed in this run, each with its PR link;
- its remaining open decisions as numbered questions with recommendations;
- any other picked issue's item that the same merged PR settled, with its PR link.

Never comment on unpicked issues. Never close issues. Report at the end: picked issues, merged PRs, PRs left open and why, and all open decisions.
