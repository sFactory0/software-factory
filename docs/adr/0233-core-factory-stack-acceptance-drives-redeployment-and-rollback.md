# ADR 0233: Core Factory Stack Acceptance Drives Redeployment and Rollback

**Status**: Accepted (operator decisions Q1–Q8, 2026-12-21); implemented by the `deploy-core-factory-stack` skill, the batch wiring (now in `complete-pending-work` deploy mode, [ADR 0242](0242-complete-live-verification-deploys-and-verifies.md), [ADR 0252](0252-merge-complete-live-verification-into-complete-pending-work.md)), and the accepted-deployment record and rollback in the Deployment Backend. Amends [ADR 0230](0230-complete-pending-work-batches-live-verification.md) for the checklist-triggered redeployment loop and [ADR 0199](0199-manual-external-data-refresh-and-direct-bulk-transfers.md) for the status-call authorization that loop uses. Builds on [ADR 0215](0215-one-click-deploys-the-whole-factory-stack.md), [ADR 0219](0219-github-organization-connection-replaces-runtime-pats.md), and [ADR 0220](0220-live-verification-runs-from-factory-repository-sandboxes-through-the-factory-host.md). Amended by [ADR 0242](0242-complete-live-verification-deploys-and-verifies.md): the caller became the separate verification skill. Amended by [ADR 0244](0244-operator-actions-are-approved-once-and-blocked-means-nothing-can-start.md): for that caller a deployment bug redeploys even without a checklist result, and a transient deployment failure may be resubmitted unchanged. **Amended by** [ADR 0247](0247-remove-the-core-deployment-stack.md) (Core Deployment Stack removal). **Amended by** [ADR 0252](0252-merge-complete-live-verification-into-complete-pending-work.md): the caller is `complete-pending-work` deploy mode. **Amended by [ADR 0248](0248-factory-backend-host-service.md)**: host-service active/previous release state is not an accepted-deployment record or waiting checkpoint; the retired accepted-deployment record and automatic rollback remain retired. **Amended 2026-12-31**: streamlines Core Factory Stack deployment verification (decisions 1 and 4 — see amendment below).

## Context

A Core Factory Stack deployment is operationally ready only when a fresh default sandbox launches and can reach GitHub and the Factory Host. Those live checks fail for two different reasons: a software defect that a fix can resolve, or a credential, authorization, or provider condition that only an operator can resolve. Complete Pending Work previously allowed one rollout per invocation and left repaired bugs for a later invocation (ADR 0230). Operators need one deployment workflow that repairs and redeploys until the checks pass or an operator action is required, and that restores a verified release when a release regression leaves the Factory broken.

## Decision

1. **Core Factory Stack Acceptance Checklist.** The standard checklist has three items: Core Deployment Stack readiness (upgraded and verified when required), a fresh default Modal Development Sandbox launched from the Factory Dashboard's Sandboxes page with its displayed defaults, and that sandbox's access to GitHub and the Factory Host. Git and `gh` reads, a reversible push and delete of a uniquely named temporary branch, and strict host-key-checked Factory Host SSH are part of the access item. The `deploy-core-factory-stack` skill owns the exact commands. Every check records its result, timestamp, target revision, and evidence, and each verification sandbox is terminated afterwards.
2. **Only checklist failures authorize a deployment.** The `deploy-core-factory-stack` skill redeploys the Core Factory Stack only after a checklist failure. Failures of Pending Work Verification Batch tasks, bug retests, and other live findings never authorize a deployment, a rollout, or a verification phase.
3. **Attempt limit.** One run makes one initial forward rollout and at most four repair-driven redeployments. Stopping on success or a blocker ends the run earlier. Resuming a run preserves its count. Checkpoint Refresh calls do not consume an attempt.
4. **Declared budgets and resumption.** Before starting, each run declares a finite elapsed-time deadline and a provider-request budget and records them with its first evidence. Exhausting either records the waiting checkpoint and stops; the same run never extends the budget. Resumption reuses existing job IDs and saved checkpoints and never submits a duplicate deployment or build. The explicit invocation of the skill authorizes the bounded provider status calls for its own deployments only, as the narrow exception in ADR 0199 describes.
5. **Repair pass after each checklist-triggered deployment.** When Complete Pending Work calls the skill, it runs the eligible tasks of its Pending Work Verification Batch after each checklist-triggered deployment, whether the checklist passed or failed. A task whose prerequisite failed stays blocked. Newly found bugs get one bounded repair pass whose settled fixes go through the normal check, review, and merge gate. A checklist repair and the batch's settled fixes can share that pass. The next forward deployment pins the repaired latest `main`, which may include fixes that are not yet live-tested; they become retest tasks, and no batch failure starts a deployment by itself.
6. **Accepted deployment record.** When the checklist passes, the skill records an Accepted Core Factory Stack Deployment in the Deployment Backend: the deployment job, requested commit, each component's identity and digest, its configuration snapshot, the factory database schema fingerprint, the Factory Dashboard source fingerprint, and the checklist evidence. The most recent accepted record is the only rollback target. Acceptance is never inferred from a deployment's status alone.
7. **Code-backed rollback after a release regression.** When a checklist failure is caused by the candidate release and a compatible Accepted Core Factory Stack Deployment exists, the Deployment Backend restores that deployment on the Factory Host and verifies it before the repair pass continues. The restore reuses the accepted commit's artifacts and configuration snapshot. It keeps bug-fix commits in `main`, does not restore database backups, and does not mark the failed candidate accepted. A refusal, such as no accepted target or a compatibility fingerprint mismatch, changes nothing: the candidate keeps serving and the run stops with recovery required. A restore that starts and then fails also records recovery required for the operator. Restores are bounded separately: one restore attempt per failed candidate, and a rollback does not consume a forward attempt.
8. **Operator stops.** Credentials, missing authorization, unsafe recovery, and provider outages that cannot finish within the declared budget record a blocker and the required operator action. The loop does not retry around them.

## Trade-offs

- The redeploy trigger stays narrow, so a passing deployment is never repeated for unrelated bug fixes. Bugs found after acceptance wait for a later qualifying run.
- Rollback restores a verified release quickly, but it cannot repair data written by a newer release. Schema or data changes that an older release cannot read therefore stop the restore.
- The attempt counter and budgets make progress visible and bounded. They do not guarantee that a defect is fixed within four repairs.
- These are workflow instructions plus recorded deployment state. They add no scheduler, polling service, or Factory state store beyond the accepted-deployment record.

```mermaid
flowchart TD
    C[Complete Pending Work] --> T{At least five pending verification tasks?}
    T -->|No| W[Report pending tasks]
    T -->|Yes| S[deploy-core-factory-stack]
    I[Direct skill invocation] --> S
    S --> R[Core Deployment Stack ready]
    R --> D[Core Factory Stack deployment]
    D --> V[Core Factory Stack Acceptance Checklist]
    V -->|Pass| A[Record Accepted Core Factory Stack Deployment]
    A --> P[Return to caller]
    P -->|Complete Pending Work caller| B[Pending Work Verification Batch]
    V -->|Fail: release regression and accepted target| K[Restore and verify accepted deployment]
    K -->|Restored| X[Diagnose and repair]
    V -->|Fail: software defect| X
    V -->|Fail: operator action| O[Record blocker and stop]
    X -->|Attempts remain| F[Check, review, merge repair]
    F --> R
    X -->|Attempts exhausted| O
```

## Amendment: the batch caller (ADR 0242, ADR 0252)

[ADR 0242](0242-complete-live-verification-deploys-and-verifies.md) originally replaced Complete Pending Work with a separate verification skill as the batch caller; [ADR 0252](0252-merge-complete-live-verification-into-complete-pending-work.md) merges that procedure into `complete-pending-work` deploy mode. In decision 5, the repair pass is limited to checklist repairs: a failed batch check gets a bug issue for a later `complete-pending-work` delivery run. The five-task condition in the diagram no longer applies. Triggers, attempt limits, budgets, acceptance and rollback are unchanged.

## Amendment: deployment bugs under Complete Pending Work deploy mode (ADR 0244, ADR 0252)

[ADR 0244](0244-operator-actions-are-approved-once-and-blocked-means-nothing-can-start.md) amends decision 2 for the `complete-pending-work` deploy mode caller only: a defect that makes an approved deployment or its checklist fail is repaired and redeployed, including when the deployment produced no checklist result. Attempt limits, budgets, acceptance and rollback are unchanged, and a direct invocation still stops after such a repair. Other live-check failures still authorize no deployment.

It also amends decisions 2 and 3 for that caller: a deployment that failed for a transient cause may be resubmitted unchanged, without new approval. Each resubmission uses one of the same four later forward attempts.


## Amendment (2026-12-27, #880): host-service release state is not acceptance state

[ADR 0248](0248-factory-backend-host-service.md) keeps the retirement of the Accepted Core Factory Stack Deployment record, automatic rollback, deployment jobs and waiting checkpoints from [ADR 0247](0247-remove-the-core-deployment-stack.md). The host-service installer's `<root>/<role>/state.json` records only which verified release is active and which previous release is retained for explicit `rollback`; it is not acceptance evidence, a deployment record, or a checklist trigger, and checklist failures do not automatically deploy or roll back. Cutover and live acceptance remain deferred to Preview/Production acceptance, #723/#901 and explicit operator authorization.

## Amendment (2026-12-31): streamlined Core Factory Stack deployment verification

Decisions 1 and 4 are amended as follows; decision 2, decision 3's 5-forward-attempt limit (1 initial + up to 4 repair/transient retries), the retired accepted-deployment record/automatic rollback (ADR 0247), and the separate 8-hour Agent Session workflow cap ([ADR 0232](0232-agent-sessions-for-autonomous-factory-dashboard-testing.md)) are unchanged:

- **Decision 1 (checklist and CLI verification):** **Deployment readiness** is retired as a separate checklist item. `modal-sandbox infra dashboard --commit <sha>` now verifies authenticated `GET {origin}/api/version` reports `commit == full_commit` (same 3s retry/deadline pattern as the public T3 usage canary, failing before legacy cleanup on mismatch, invalid/non-object/missing JSON, HTTP error, transport error, or missing/`"unknown"` expected commit), alongside SSH, Docker, GHCR image availability (or `--local-build`), container health, and public T3 usage routing; `modal-sandbox infra dashboards --refresh` verifies the Vercel release. Preflight keeps only the 40-char `origin` commit check (dropping `modal-sandbox reservation status` and `modal-sandbox infra dashboards --status`; a conflicting reservation holder exiting `3` remains a blocker). The checklist has two items:
  1. **Default Modal launch** — browser UI with an Agent Session and displayed defaults unchanged, mandatory on every Core Factory Stack deploy (Q4).
  2. **Sandbox access** — `check-sf --context` (replacing `modal-sandbox workstation --json` and static `access.factory_host` / `access.github` flags) confirms `<owner>/software-factory` and launch commit; GitHub read runs `gh api repos/<owner>/software-factory --jq .full_name` (dropping `git ls-remote origin HEAD`); GitHub write is conditional (Q1): only when GitHub authentication, credential delivery, or sandbox access code changed, push a uniquely named temporary branch from HEAD and delete it with `git push origin --delete`, relying on `git push` exit status (dropping both extra `git ls-remote` confirmations; failed deletion stays a blocker); Factory Host access runs `modal-sandbox reservation status` over strict host-key-checked SSH; then terminate the verification sandbox and confirm absence from `GET /api/sandboxes`.
- **Decision 4 (deadline and retired request budget):** The manual **300 provider-request budget** is retired. The rollout elapsed-time deadline shortens from **8 hours** to **4 hours** (or a shorter caller deadline), keeping the 5-attempt limit. Duplicate reporting steps in `deploy-core-factory-stack` consolidate into one final **Report and clean up** step.
