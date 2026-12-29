---
name: complete-live-verification
description: Run this for work that needs a deployment or an approved action. Run the approved actions that create-pending-work recorded, deploy pinned main once when a check needs it, run the checks that need it within the invocation's one rollout and budgets, repeat only its own procedure while a free claimed item can make progress now, and file a bug for each failed check.
disable-model-invocation: true
---

# Complete Live Verification

Handle the steps that wait on the operator, then deploy and verify the merged work that [`complete-pending-work`](../complete-pending-work/SKILL.md) recorded on its issues: legacy Live Verification Issues, and issues labeled `waiting-for-deployment`.

- Only the operator invokes this skill.
- Every invocation is argument-free and repeats only its own procedure under the [repeat rules](../../../docs/agents/pending-work.md#repeat-rules) while another free item in its four claim sets can make progress now. A pass whose remaining items only wait on operator steps, open bug fixes, missing prerequisites or exhausted budgets stops and reports them. It never starts another skill's procedure, and a failed check's ready bug issue waits for a later `complete-pending-work` run, not the same invocation.
- It writes and merges code only for [deployment bug fixes](../../../docs/agents/pending-work.md#approvals-and-action-execution); it implements no other work.
- The shared [live verification contract](../../../docs/agents/pending-work.md#live-verification) owns the task records, [approval and execution rules](../../../docs/agents/pending-work.md#approvals-and-action-execution) ([ADR 0242](../../../docs/adr/0242-complete-live-verification-deploys-and-verifies.md), [ADR 0244](../../../docs/adr/0244-operator-actions-are-approved-once-and-blocked-means-nothing-can-start.md), [ADR 0250](../../../docs/adr/0250-approvals-are-decisions-and-operator-steps-are-the-only-operator-actions.md)); [operator actions](../../../docs/agents/pending-work.md#operator-actions) owns the action record.
- Follow the delegation rules in [`AGENTS.md`](../../../AGENTS.md): classify with read-only subagents, name ADRs and an exit criterion in every brief, and allow nested delegation only when a brief explicitly authorizes it for a major task.
- Settle routine choices under [decision authority](../../../docs/agents/pending-work.md#decision-authority).
- It asks the operator nothing on any repeat pass. `create-pending-work` records every approval, and operator steps are reported for the operator to perform; collect new operator decisions for step 9's one batch.
- Run-level outcomes stay singular across repeat passes: the invocation's one coordinated rollout and declared deadline, request and retry budgets, one pending decision issue batch, one Agent Feedback submission after the final repair merge, and one final claim release. Selected-item claims stay held across passes.

## Invocation

`$complete-live-verification` takes no arguments, so every operator invocation uses its no-count behavior and repeats its own procedure while another free item in its four claim sets can make progress now, within one coordinated rollout and its declared deadline, request and retry budgets. On any argument print `Usage: complete-live-verification` and change nothing.

## Flow

```mermaid
flowchart TD
    A{"Any argument?"} -->|Yes| U["Print usage, change nothing"]
    A -->|No| B["1. Claim legacy verification issues, waiting-for-deployment, needs-operator-action and approved-action-pending items"]
    B -->|"No check and no action"| J["9. Record run outcomes, release, report once"]
    B --> C["2. Classify every check and action, deduplicate, order"]
    C --> P["3. Pin main when needed, read recorded approvals, ask nothing"]
    P -->|"Approved actions and finished operator steps"| D["4. Run actions, rechecking before irreversible ones"]
    P -->|"Declined or unanswered: stays recorded"| D
    D -->|"Deployment bug"| R["Fix, merge, redeploy or retry"]
    R --> D
    D -->|"A task can run, or an approved action depends on the rollout"| E["5. Deploy, one rollout for the invocation"]
    D -->|"Neither"| H["7. File failures, approvals and decisions"]
    E -->|"Deployment bug"| R2["Fix, merge, redeploy"]
    R2 --> E
    E --> E2["5. Run approved actions that depend on the rollout"]
    E2 --> F["6. Verify"]
    F --> H
    H --> I["8. Update items and check for another pass"]
    I -->|"Another free item in the four claim sets can make progress now"| B
    I -->|"Remaining items only wait; no progress"| J
```

## 1. Claim

1. Resolve the repository with `gh repo view --json nameWithOwner --jq .nameWithOwner`.
2. Claim with the helper, all four selections ([work claims](../../../docs/agents/pending-work.md#work-claims)); a repeat pass claims newly free items while earlier claims stay held:
   - `python3 sandboxes/scripts/pending_work_claims walk --repo <owner/name> --select only-live-verification` claims every free open legacy Live Verification Issue.
   - `python3 sandboxes/scripts/pending_work_claims walk --repo <owner/name> --select needs-operator-action` claims every other free open PR and issue labeled `needs-operator-action`.
   - `python3 sandboxes/scripts/pending_work_claims walk --repo <owner/name> --select waiting-for-deployment` claims every free open issue labeled `waiting-for-deployment`, ready or blocked.
   - `python3 sandboxes/scripts/pending_work_claims walk --repo <owner/name> --select approved-action-pending` claims every free open PR and issue labeled `approved-action-pending`.
3. If the items claimed in this invocation hold neither a check nor an action, continue to step 9 to release claims, report the held and failed ones and stop without deploying.

## 2. Classify

- A read-only subagent per claimed item classifies every check and action under [running live verification](../../../docs/agents/pending-work.md#running-live-verification), with targets, commands or operator steps, prerequisites, dependencies and retry condition.
- Run a task shared by several issues once.
- Deduplicate and order the actions as that section states.

## 3. Read approvals

1. When a check or action needs a deployment or a commit, pin the latest remote `main` once for the invocation; repeat passes keep the same pin.
2. Ask nothing on any pass. Read each claimed action's recorded `Result:`: only an approved one runs, and a declined or unanswered one stays recorded for `create-pending-work` to ask again.
3. For each operator step the operator reports done, verify it read-only; otherwise report it as still waiting.

## 4. Run actions

- Declare the deadline, request budget, retry limit and time budget once for the invocation; every repeat pass shares them and never resets them.
- Run the approved actions that do not depend on the rollout, in order, under the [execution rules](../../../docs/agents/pending-work.md#approvals-and-action-execution), and verify finished operator steps read-only. Terminate a sandbox an approval names only after re-checking that named target.
- An approved action that deploys follows step 5's procedure and is the invocation's rollout.
- Record each result on its action.

## 5. Deploy

1. When a runnable task needs a deployment that no action already performed, or an approved action depends on the rollout, read and follow [`deploy-core-factory-stack`](../deploy-core-factory-stack/SKILL.md) for the invocation's one coordinated CLI rollout, with the commit the [rollout rules](../../../docs/agents/pending-work.md#running-live-verification) give. Repeat passes reuse that rollout and its budgets and never start another rollout.
2. Deploy only what the tasks and actions require and reuse healthy matching deployments.
3. Handle a failed deployment under that skill's [caller contract](../deploy-core-factory-stack/SKILL.md#caller-contract).
4. Right after the rollout and before step 6, run the approved actions that depend on it, under step 4's rules.

## 6. Verify

- Run each runnable task against its live environment and record its result, actual revision and evidence in its item, per [running live verification](../../../docs/agents/pending-work.md#running-live-verification).
- End every Agent Workflow the run started and terminate only the sandboxes it launched or the sandbox an approval names.

## 7. File failures, approvals and decisions

- **Bugs.** For each failed check, use [`create-issue`](../create-issue/SKILL.md) to publish one individual `ready-for-agent` [bug issue](../../../docs/agents/pending-work.md#bugs-found-during-the-run), or reuse the matching one, and set the task `blocked` with `Blocker: #<bug>`. For any other defect, apply the shared [bug-filing gate](../../../docs/agents/pending-work.md#bugs-found-during-the-run). A deployment bug fixed in this run follows that gate's no-issue rule. A failed check's bug issue waits for a later `complete-pending-work` run; this invocation does not start that skill's procedure.
- **Decisions.** Collect the invocation's new operator decisions, including each check that can never run, for step 9's one [pending decision issue](../../../docs/agents/pending-work.md#pending-question-issues) batch; record each on its item and apply its labels to its open origins when the batch is published.
- **New approvals and operator steps.** Record a need for an approval as an operator decision on its item, for `create-pending-work` to ask, and a new operator step as an [action](../../../docs/agents/pending-work.md#operator-actions), for the next run.
- **Blockers.** Record the missing prerequisite, required operator action and retry condition on the task.

## 8. Update items and check for another pass

1. [Close or rewrite](../../../docs/agents/pending-work.md#running-live-verification) each claimed item this pass handled, then apply [Labels](../../../docs/agents/pending-work.md#labels-and-live-gates): `needs-operator-action` comes off when no operator step is pending, `approved-action-pending` comes off when its action is `done` or `obsolete`, `waiting-on-issue` comes off when no dependency or routed-scope gate remains, and `waiting-for-deployment` comes off once its rollout has run or failed with a recorded blocker. Keep every claim held.
2. Repeat the procedure in the same invocation at step 1 while another free item in the four claim sets can make progress now. Earlier claims stay held; never wait, sleep or poll for future work.
3. A pass whose remaining items only wait on operator steps, open bug fixes, missing prerequisites or exhausted budgets stops and continues to step 9, reporting them. Never start another skill's procedure: a failed check's ready bug issue waits for a later `complete-pending-work` run, not this invocation.

## 9. Record run outcomes, release, report (once after the final pass)

1. **Decisions.** Publish at most one [pending decision issue](../../../docs/agents/pending-work.md#pending-question-issues) through [`create-issue`](../create-issue/SKILL.md) for the invocation's collected new operator decisions, including each check that can never run, and apply its labels to it and its open origins.
2. **Feedback.** After the invocation's final repair merge across all passes, follow [`save-changes`](../save-changes/SKILL.md) step 6 once. Submit no empty batch and do not duplicate bug issues.
3. **Release.** Release every claim this invocation made across every pass once: `python3 sandboxes/scripts/pending_work_claims release-own --repo <owner/name> --issues <n,...> --prs <n,...>`, passing each claimed item's number under `--issues` or `--prs` by its `kind`, plus its `linked_issues` under `--issues` and its `linked_prs` under `--prs` from the walk output.

**Report:**

- claimed and held items across all passes;
- actions approved, declined, unanswered, skipped, failed and done, and approvals or actions recorded for the next run;
- passed, failed, blocked and deferred tasks;
- the pinned commit, deployments and budget used, or none;
- actual component commits;
- deployment bug PRs and merge commits, bug and decision issue URLs;
- closed, rewritten and relabeled items;
- blockers with required operator actions;
- released claims.

Then stop; the invocation starts no other skill's procedure, waits for no future work and starts no new invocation.
