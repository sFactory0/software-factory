---
name: complete-live-verification
description: Deploy pinned main and run the pending checks of every free Live Verification Issue, filing a bug for each failure.
disable-model-invocation: true
---

# Complete Live Verification

Deploy and verify the merged work that [`complete-pending-work`](../complete-pending-work/SKILL.md) recorded in Live Verification Issues.

- Only the operator invokes this skill.
- It writes no fix and changes no repository files; the one exception is a checklist repair by `deploy-core-factory-stack`.
- The shared [live verification contract](../../../docs/agents/pending-work.md#live-verification) owns the task records and rules ([ADR 0242](../../../docs/adr/0242-complete-live-verification-deploys-and-verifies.md)).
- Follow the delegation rules in [`AGENTS.md`](../../../AGENTS.md): classify with read-only subagents, name ADRs and an exit criterion in every brief, and start no nested subagents.
- Settle routine choices under [decision authority](../../../docs/agents/pending-work.md#decision-authority).
- Never ask the operator a question, in chat or with any question tool; record operator decisions in step 5.

## Invocation

`$complete-live-verification` takes no arguments. On any argument print `Usage: complete-live-verification` and change nothing.

## Flow

```mermaid
flowchart TD
    A{"Any argument?"} -->|Yes| U["Print usage, change nothing"]
    A -->|No| B["1. Claim"]
    B -->|"Claims none"| Z["Report held and failed, stop without deploying"]
    B --> C["2. Classify"]
    C -->|"No task can run"| F["5. File failures and decisions"]
    C -->|"A task can run"| D["3. Deploy"]
    D --> E["4. Verify"]
    E --> F
    F --> G["6. Update, release, report"]
```

## 1. Claim

1. Resolve the repository with `gh repo view --json nameWithOwner --jq .nameWithOwner`.
2. Run `python3 sandboxes/scripts/pending_work_claims walk --repo <owner/name> --select only-live-verification`. It claims every free open Live Verification Issue, ready or blocked ([work claims](../../../docs/agents/pending-work.md#work-claims)).
3. If it claims none, report the held and failed ones and stop without deploying.

## 2. Classify

- A read-only subagent per claimed issue classifies every task as runnable, blocked or deferred under [running live verification](../../../docs/agents/pending-work.md#running-live-verification), with its targets, prerequisites and retry condition, reading blockers and the settled blocks of related decision issues.
- Run a task shared by several issues once.
- If no task can run, skip to step 5 and do not deploy.

## 3. Deploy

1. Declare the deadline and request budget.
2. Pin the latest remote `main` once.
3. When a runnable task needs a deployment, read and follow [`deploy-core-factory-stack`](../deploy-core-factory-stack/SKILL.md) with that commit for at most one coordinated rollout.
4. Deploy only what the tasks require and reuse healthy matching deployments.

## 4. Verify

- Run each runnable task against its live environment and record its result, actual revision and evidence in its issue, per [running live verification](../../../docs/agents/pending-work.md#running-live-verification).
- End every Agent Workflow the run started and terminate only the sandboxes it launched.

## 5. File failures and decisions

- **Bugs.** For each failed check, use [`create-issue`](../create-issue/SKILL.md) to publish one individual `ready-for-agent` [bug issue](../../../docs/agents/pending-work.md#bugs-found-during-the-run), or reuse the matching one, and set the task `blocked` with `Blocker: #<bug>`. For any other defect, apply the shared [bug-filing gate](../../../docs/agents/pending-work.md#bugs-found-during-the-run). Write no fix.
- **Decisions.** Publish at most one [pending decision issue](../../../docs/agents/pending-work.md#pending-question-issues) for the run's new operator decisions, labeled `blocked` and `needs-decision`.
- **Blockers.** Record the missing prerequisite, required operator action and retry condition on the task.

## 6. Update, release, report

1. [Close or rewrite](../../../docs/agents/pending-work.md#running-live-verification) each claimed issue and relabel it.
2. After any checklist repair merge, follow [`save-changes`](../save-changes/SKILL.md) step 6 once.
3. Release every claim this run made: `python3 sandboxes/scripts/pending_work_claims release-own --repo <owner/name> --issues <n,...>`.

**Report:**

- claimed and held issues;
- passed, failed, blocked and deferred tasks;
- the pinned commit, deployments and budget used, or none;
- actual component commits;
- bug and decision issue URLs;
- closed and rewritten issues;
- blockers with required operator actions;
- released claims.

Then stop; a run never starts another.
