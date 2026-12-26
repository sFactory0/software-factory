---
name: deploy-core-factory-stack
description: Deploy the Core Factory Stack at a pinned main commit, verify its Core Factory Stack Acceptance Checklist, repair checklist failures, and redeploy within a bounded attempt budget until the checklist passes or an operator action is required. Use directly or from complete-live-verification.
disable-model-invocation: true
---

# Deploy Core Factory Stack

This skill runs the deployment and verification loop for the Core Factory Stack:

- checks the Core Deployment Stack prerequisite;
- submits one Core Factory Stack deployment per attempt;
- evaluates the [Core Factory Stack Acceptance Checklist](../../../GLOSSARY.md);
- repairs software defects through the normal writing-subagent, check, review, and merge process;
- records an [Accepted Core Factory Stack Deployment](../../../GLOSSARY.md) when the checklist passes.

[ADR 0233](../../../docs/adr/0233-core-factory-stack-acceptance-drives-redeployment-and-rollback.md) is the decision record; this file is the procedure.

## Where it runs

- From the Factory Host, or from a factory-repository Development Sandbox through the Factory Host ([ADR 0220](../../../docs/adr/0220-live-verification-runs-from-factory-repository-sandboxes-through-the-factory-host.md)). Any other sandbox stops with a blocker. Host credentials stay on the host.
- Invoke it as `$deploy-core-factory-stack [--commit <40-character-sha>]`, or follow it from [complete-live-verification](../complete-live-verification/SKILL.md) with the commit its [rollout rules](../../../docs/agents/pending-work.md#running-live-verification) give. The default commit is the latest remote `main`, pinned once when the run starts.
- Run one instance at a time per target repository and Factory Host.

## Flow

```mermaid
flowchart TD
    D["Run declaration"] --> P["1. Preflight"]
    P -->|"Blocker"| S["Stop: record blocker, incomplete outcome or recovery required"]
    P --> R["2. Core Deployment Stack readiness"]
    R -->|"Fails: checklist failure"| F["7. Recover or repair"]
    R --> C["3. Submit the job"]
    C --> W["4. Wait"]
    W -->|"Deadline or budget reached"| S
    W -->|"failed or partial"| F
    W -->|"ready"| E["5. Evaluate the checklist"]
    E --> G{"6. Every item passes?"}
    G -->|Yes| A["8. Accept"]
    G -->|No| F
    F -->|"Release regression with accepted target"| B["Roll back and repeat item 1"]
    F -->|"Software defect after a checklist failure"| I["Repair through implement-work"]
    F -->|"Software defect with no checklist result"| Q["Repair through implement-work"]
    Q -->|"Repair merged, Complete Live Verification caller, attempts and budget remain"| N
    F -->|"Transient failure, Complete Live Verification caller, attempts and budget remain"| N
    F -->|"Operator action, exhausted or uncertain"| S
    B -->|"Refused or failed"| S
    B -->|"Restored (ADR 0233)"| I
    I -->|"Checklist repair merged, attempts and budget remain"| N["9. Redeploy or resubmit"]
    I -->|"Otherwise"| S
    Q -->|"Repair merged, direct invocation"| T["Stop: record merged PR and SHA in the ledger"]
    Q -->|"Otherwise"| S
    N -->|"Next attempt"| C
    N -->|"Transient Core Deployment Stack failure"| R
    A --> Z["10. Report and clean up"]
    S --> Z
    T --> Z
```

## Run declaration

Before the first submission, record these in the run ledger:

1. The pinned full commit SHA and the time it was pinned.
2. The attempt limit: one initial forward rollout plus at most four repair redeployments or transient resubmissions, five forward rollouts in total.
3. The elapsed-time deadline: eight hours from the declaration, or a shorter caller deadline.
4. The provider-request budget: 300 calls to GitHub, Vercel, Modal, and Factory Host endpoints, or a smaller caller budget. Count every call, including reads.
5. The target repository, the Factory Host, and, when a caller supplies one, its Pending Work Verification Batch (the Live Verification Issues and tasks).

Never extend the deadline or budget within a run. When either is exhausted, record the checkpoint and stop with an incomplete outcome.

## Run ledger and resumption

- The ledger is one machine-readable comment per run on the tracking issue the caller names:
  - for Complete Live Verification, the oldest claimed Live Verification Issue with a runnable task, or else the oldest claimed item with one;
  - for a direct run, the issue the operator names.
- If no issue is named, the ledger is the run report, and the report says so.
- Each attempt row records its number, deploy ID, requested commit, job status, each checklist result with evidence, any rollback result, the budget used, and the time.
- Before every submission, read this run's ledger and any earlier one on that issue.
- Do not submit when this run records five forward attempts or when any attempt has no terminal result. Resume that attempt by its deploy ID instead of submitting a duplicate.

## Steps

1. **Preflight.**
   - Confirm the pinned SHA is a full 40-character commit on origin.
   - Run `modal-sandbox deployment status` and `modal-sandbox reservation status`.
   - A conflicting reservation holder is a blocker: never take it over without the operator.

2. **Core Deployment Stack readiness** (checklist item 1). When the Core Deployment Stack is not healthy at a commit compatible with the target, run the Core Deployment Stack action for the pinned commit:
   - Use the Factory Dashboard's **Deploy Core Deployment Stack** button, or its API `POST /api/deployment-stack/deploy` with `{"commit": "<sha>"}` on the Factory Backend. The action upgrades the Deployment Backend and releases the Vercel Deployment Dashboard with its `deployer` fingerprint marker.
   - Refresh build status with `POST /api/deployment-stack/{run_id}/refresh` (`{"action": "build"}`) once the images are built, then refresh deployment status once (`{"action": "deployment"}`) after the Vercel build completes.
   - `modal-sandbox infra deployment-backend upgrade --commit <sha>` is the CLI equivalent: it replaces the Deployment Backend, submits the Vercel Deployment Dashboard (`deployer`), and records its marker, refusing before any replacement if the marker cannot be resolved. It does not verify the release, so run `modal-sandbox infra dashboards --refresh` until the deployer reports verified; the preflight keeps refusing until then.
   - Never submit the `deployer` kind through `POST /api/vercel/dashboards/deploy`: that route accepts no input marker and clears the saved `deployer` marker when it submits the kind.
   - Verify with `modal-sandbox deployment status`.
   - A failure here is a checklist failure, never a reason to skip the item.

3. **Submit the Core Factory Stack job** for the current attempt.
   - Submit once, through the Deployment Backend API on the Factory Host's loopback listener, over the strict host-key-checked SSH path: `POST http://127.0.0.1:18001/api/dashboard/deploy` with body `{"commit": "<sha>"}` and the host's Deployment Backend Basic credentials read on the host, never printed.
   - Write the returned `deploy_id` into the ledger before waiting.
   - A `409` names the holder or the conflicting job: resume that job instead of resubmitting.

4. **Wait without polling providers.**
   - Read the job with `GET /api/dashboard/deploy/<deploy_id>`, which reads Factory-owned progress only.
   - When the job is `waiting`, run `modal-sandbox deployment refresh dashboard <deploy_id> --action build` or `--action deployment` once for that checkpoint. Checkpoint refreshes do not consume an attempt.
   - Stop at the deadline or budget.

5. **Evaluate the checklist** only when the job is `ready`. A `failed` or `partial` job skips evaluation: classify its error (step 7) and record it.

6. **Decide.** When every item passes, go to step 8. When any item fails, record the failing evidence, classify the failure, and go to step 7.

7. **Recover or repair.**
   - **Release regression with an accepted target:** run `modal-sandbox deployment rollback dashboard <candidate-deploy-id>`, then repeat checklist item 1 on the restored deployment. A refused or failed rollback stops the run with recovery required. After a verified restore, diagnose and repair as for a software defect ([ADR 0233](../../../docs/adr/0233-core-factory-stack-acceptance-drives-redeployment-and-rollback.md) decision 7).
   - **Software defect after a checklist failure:** hand settled checklist repairs to [`implement-work`](../implement-work/SKILL.md) under the shared [skill handoffs](../../../docs/agents/pending-work.md#skill-handoffs).
     - Only PREPARE runs in isolated writing-subagent worktrees; the coordinator owns independent review and gated sequential merges.
     - Preserve this run's authorization, repair-pass limits, deadline, request budget, and attempt count; return new decisions or blockers to the caller.
     - Then go to step 9 only after the required repair merges.
   - **Software defect with no checklist result** (a `failed` or `partial` job, or any other defect before the checklist is evaluated): hand the settled repair to [`implement-work`](../implement-work/SKILL.md) under the same handoff and preservation rules.
     - Direct invocation: stop with an incomplete outcome, record the merged PR and SHA in the ledger and go to step 10. Never go to step 9 from this branch; a redeploy belongs to a new run that declares fresh bounds and pins the repaired `main`.
     - Complete Live Verification caller only: once the repair merges, go to step 9 within this run's attempts, deadline and budgets ([ADR 0244](../../../docs/adr/0244-operator-actions-are-approved-once-and-blocked-means-nothing-can-start.md)).
   - **Transient failure, Complete Live Verification caller only:** go to step 9 and resubmit the failed deployment unchanged, without new approval ([ADR 0244](../../../docs/adr/0244-operator-actions-are-approved-once-and-blocked-means-nothing-can-start.md)).
   - **Operator action or credentials required:** stop with the blocker and the required action. Do not retry.
   - **Attempts or budget exhausted:** stop with an incomplete outcome.

8. **Accept.** For a passing checklist on a `ready` job, write the evidence JSON to a file and run `modal-sandbox deployment accept dashboard <deploy_id> --evidence <file>`. The file has this shape, and the command refuses any item that is not `passed`:

   ```json
   {"run": "<ledger reference or run ID>", "checklist": {"deployment_readiness": "passed", "default_launch": "passed", "sandbox_access": "passed"}, "evidence": {"timestamps": {}, "links": [], "sandbox_id": "<terminated sandbox ID>"}}
   ```

   Record the acceptance in the ledger. Then go to step 10.

9. **Redeploy or resubmit.** Only when step 7 allows it, attempts remain, and the budget remains. Batch findings never reach this step.
   - After a merged repair, pin the repaired latest `main` as the new commit and return to step 3 with the next attempt number.
   - After a transient failure, keep the commit, take the next attempt number and repeat the failed submission (step 2 or 3). Reservation, lock and checkpoint rules still apply: resume a saved checkpoint instead of resubmitting.

10. **Report and clean up.**
    - Terminate every verification sandbox this run launched and confirm it is gone ([ADR 0238](../../../docs/adr/0238-agents-never-terminate-sandboxes-they-did-not-create.md)).
    - End any Agent Workflow started for the checklist with `modal-sandbox agent-session end <workflow_id>`.
    - Report the ledger, each attempt's deploy ID and commit, each checklist outcome, each rollback, the accepted deployment or the blocker, the required operator action, and the budget used.

## Core Factory Stack Acceptance Checklist

Run the items in order. Each records its result, timestamp, target revision, expected and observed result, and evidence. An item whose prerequisite failed is `blocked`, not failed.

1. **Deployment readiness.** `modal-sandbox deployment status` reports the Core Deployment Stack healthy at a commit compatible with the target, after step 2 when an upgrade was required.

2. **Default Modal launch.**
   - Issue a temporary Agent Session with `modal-sandbox agent-session start` and open its one-time `login_url` in the T3 Code shared browser; never ask for or enter `WEB_UI_PASSWORD` ([ADR 0232](../../../docs/adr/0232-agent-sessions-for-autonomous-factory-dashboard-testing.md)).
   - Call `preview_status` first, then open the Factory Dashboard's Sandboxes section and launch a fresh Modal Development Sandbox with the displayed defaults unchanged. The default repository is the seeded `<owner>/software-factory` unless the operator saved another.
   - Pass when the sandbox reaches ready and T3 opens or its pairing URL is issued. Changing a setting to make the launch pass is a failure.

3. **Sandbox access.** Run these inside the launched sandbox, from its factory checkout, through the SSH command in its launch response:
   - `modal-sandbox workstation --json` reports `access.factory_host` and `access.github`, and `check-sf --context` names `<owner>/software-factory` and the launch commit.
   - GitHub reads succeed: `gh api repos/<owner>/software-factory --jq .full_name` and `git ls-remote origin HEAD`.
   - GitHub write succeeds: push a uniquely named temporary branch such as `verify/core-factory-<run-id>-<attempt>` from HEAD, confirm it with `git ls-remote`, then delete it with `git push origin --delete` and confirm it is gone. A failed deletion is an explicit unresolved cleanup, recorded as a blocker.
   - Factory Host access works: `modal-sandbox deployment status` succeeds from the sandbox over the strict host-key-checked path. A host-key mismatch or missing pin is a blocker; never trust a new key automatically.

   Then terminate the verification sandbox this run launched in item 2 from the Factory Dashboard's Sandboxes section (or `POST /api/sandboxes/{sandbox_id}/terminate`) and confirm it is absent from `GET /api/sandboxes`.

## Failure classification

- **Release regression:** the item passed on the accepted deployment and fails on the candidate, and the component identities differ. Rollback is allowed when an accepted target exists.
- **Software defect:** the failure does not depend on the candidate change, or no accepted target exists. Repair through step 7. The run stops once the repair merges, except that a checklist failure goes on to step 9. A `failed` or `partial` job with no checklist result redeploys in the same run only for a Complete Live Verification caller.
- **Transient failure:** a deployment failed for a known cause that can clear without a change, such as a network timeout or a provider 5xx. It is not transient when the cause is unknown, a deployment is still running or its outcome is uncertain, or an operator action or credential is required.
- **Operator action or credentials:** any of these:
  - a missing token or authorization;
  - a failed Agent Session start when the preview browser cannot authenticate;
  - a host-key mismatch;
  - a reservation conflict;
  - a provider outage that cannot finish within the budget;
  - any blocker in the [pending-work contract](../../../docs/agents/pending-work.md).

  Stop and record the blocker, required operator action, and browser tab. When called by Complete Live Verification, return them to that caller without asking a chat question; a direct invocation uses [`detailed-questions`](../detailed-questions/SKILL.md) for any operator decision.
- **Uncertain classification:** do not roll back on a guess. Record recovery required and stop.

## Caller contract

- Complete Live Verification follows this procedure at most once per run, for a runnable task or an approved operator action that needs a deployment ([ADR 0242](../../../docs/adr/0242-complete-live-verification-deploys-and-verifies.md)).
- After each deployment that reaches the checklist, whether it passed or failed, the caller runs the eligible tasks of its Pending Work Verification Batch against the revision actually deployed and updates bug records.
- The only repairs are [deployment bug fixes](../../../docs/agents/pending-work.md#approval-session-and-action-execution) (step 7); the caller fixes no other failed task.
- For this caller, a deployment bug redeploys within ADR 0233's attempt and time budgets even when it produced no checklist result, and a transient failure is resubmitted (step 7). A deployment an approved action performs counts as the run's rollout, and its redeployments and resubmissions count against the same budgets.
- A dependent task waits for its passing prerequisite.
- A failed batch task never submits a deployment, and the batch never extends this skill's attempt limit.
- A direct invocation runs no batch and stops after acceptance or a blocker.

## Evidence

The ledger, evidence files, and reports never contain host credentials, tokens, or key material. Record references instead: deploy IDs, run URLs, sandbox IDs, PR numbers, and commit SHAs.
