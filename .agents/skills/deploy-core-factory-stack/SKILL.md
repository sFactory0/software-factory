---
name: deploy-core-factory-stack
description: Deploy the Core Factory Stack at a pinned main commit with the modal-sandbox infra CLI, verify its Core Factory Stack Acceptance Checklist, repair checklist failures, and redeploy within a bounded attempt limit and deadline until the checklist passes or an operator action is required. Use directly or from complete-pending-work with deploy.
disable-model-invocation: true
---

# Deploy Core Factory Stack

This skill runs the CLI-only deployment and verification loop for the Core Factory Stack:

- pins one `main` commit and runs the retained `modal-sandbox infra` deployment commands;
- evaluates the [Core Factory Stack Acceptance Checklist](../../../GLOSSARY.md);
- repairs software defects through the normal writing-subagent, check, review, and merge process;
- reports the checklist evidence in the run report; no accepted-deployment record or automatic rollback is kept.

[ADR 0233](../../../docs/adr/0233-core-factory-stack-acceptance-drives-redeployment-and-rollback.md) and [ADR 0247](../../../docs/adr/0247-remove-the-core-deployment-stack.md) are the decision records; this file is the procedure.

## Where it runs

- From the Factory Host, or from an Admin Sandbox through the Factory Host ([ADR 0220](../../../docs/adr/0220-live-verification-runs-from-factory-repository-sandboxes-through-the-factory-host.md)). Any non-admin sandbox stops with a blocker. Host credentials stay on the host.
- Invoke it as `$deploy-core-factory-stack [--commit <40-character-sha>]`, or follow it from [complete-pending-work](../complete-pending-work/SKILL.md) Phase 2 (when invoked with `deploy`) with the commit its [rollout rules](../../../docs/agents/pending-work.md#running-live-verification) give. The default commit is the latest remote `main`, pinned once when the run starts (for `complete-pending-work` with `deploy`, after Phase 1's merges).
- Run one instance at a time per target repository and Factory Host.
- When called from [`complete-pending-work`](../complete-pending-work/SKILL.md) with `deploy`, that caller runs the read-only deployment preflight (runner eligibility and the host-managed sandbox SSH key check on the Factory Host) from step 1 early, after argument validation and before claiming any item or writing any issue; a failed `legacy` key preflight stops the invocation with a report-only chat message naming the failed check and exact operator fix, with no issue changes. The report is not a question and does not change the never-ask rule. The 40-character origin commit check and pinning `main` remain in Phase 2 at rollout, and this skill's own step 1 preflight still runs again before any deployment or launch.

## Flow

```mermaid
flowchart TD
    D["Run declaration"] --> P["1. Preflight"]
    P -->|"Blocker"| S["Stop: record blocker and incomplete outcome"]
    P --> C["2. Deploy Core Factory Stack with the CLI"]
    C -->|"Failure"| F["5. Recover or repair"]
    C -->|"Commands succeeded"| E["3. Evaluate the checklist"]
    E --> G{"4. Every item passes?"}
    G -->|Yes| Z["7. Report and clean up"]
    G -->|No| F
    F -->|"Release regression with a known-good commit"| R["Redeploy the known-good commit"]
    R --> C
    F -->|"Software defect"| I["Repair through implement-work"]
    F -->|"Transient failure, complete-pending-work deploy caller"| N["6. Retry or redeploy"]
    F -->|"Operator action, exhausted or uncertain"| S
    I -->|"Repair merged, attempts and deadline remain"| N
    I -->|"Otherwise"| S
    N -->|"Next attempt"| C
    S --> Z
```

## Run declaration

Before the first attempt, record these in the run ledger:

1. The pinned full commit SHA and the time it was pinned.
2. The attempt limit: one initial forward rollout plus at most four repair redeployments or transient retries, five forward attempts in total.
3. The elapsed-time deadline: 4 hours from the declaration, or a shorter caller deadline. (The separate 8-hour Agent Session workflow cap in [ADR 0232](../../../docs/adr/0232-agent-sessions-for-autonomous-factory-dashboard-testing.md) is unchanged.)
4. The target repository, the Factory Host, and, when a caller supplies one, its deploy claim set (`waiting-for-deployment` issues, `approved-action-pending` items, and their checks and actions).

Never extend the deadline or attempt limit within a run. When either is exhausted, record the incomplete outcome in the ledger and stop. There is no stored accepted-deployment record and no automatic Core Deployment Stack rollback.

## Run ledger and resumption

- The ledger is one machine-readable comment per run on the tracking issue the caller names:
  - for `complete-pending-work` with `deploy` (Phase 2), the oldest claimed item with a runnable check (waiting-for-deployment issues included) or an approved action, or else the oldest claimed item with one;
  - for a direct run, the issue the operator names.
- If no issue is named, the ledger is the run report, and the report says so.
- Each attempt row records its number, requested commit, command exit status, each checklist result with evidence, any known-good redeploy command, and the time.
- Before every attempt, read this run's ledger and any earlier one on that issue.
- Do not start a sixth forward attempt, and do not run an attempt while a previous deployment command's outcome is unknown; inspect the live state first.
- The Factory Reservation ledger is the host's mixed-work guard, not a job queue: a command acquires its scope, refuses a conflicting holder with exit status `3`, and releases on exit.

## Steps

1. **Preflight.**
   - This skill owns the deployment preflight and runs it again here before any deployment or launch; the early read-only runner eligibility and host-managed sandbox SSH key check that `complete-pending-work` with `deploy` runs before claims does not replace it or its pinned-commit check.
   - Confirm the pinned SHA is a full 40-character commit on origin.
   - A conflicting reservation holder (exit status `3` from a deploy command) is a blocker: never take it over without the operator.
   - Before any deployment or launch, run the read-only host-managed sandbox SSH key check on the Factory Host (from an Admin Sandbox, the command dispatches the same check over the existing strict host connection): `FACTORY_DATA_DIR=/opt/sandbox-dashboard/.data modal-sandbox sandbox-ssh --check --allow-missing`. It reports JSON `state`: `managed` passes; `missing` is allowed before the first deployment because the new backend generates the initial key pair on startup, and after deployment it must be `managed`; `legacy` means a manually saved public key has no generated private key and is an operator-action blocker — stop and ask the operator to open Factory Settings → Host Defaults and use **Rotate SSH key**. Never print, copy, or generate private key material, never reuse `FACTORY_HOST_SSH_KEY`, and never edit a sandbox's `authorized_keys`. The helper stores the private key only in Host Configuration and materializes a temporary `0600` file for one SSH command ([ADR 0261](../../../docs/adr/0261-factory-managed-sandbox-ssh-key.md)).

2. **Deploy Core Factory Stack.** From the Factory Host or an Admin Sandbox, run the retained CLI commands at the pinned commit:
   - `modal-sandbox infra dashboard --commit <sha>` deploys the Factory Backend and host API/Caddy routes to `/opt/sandbox-dashboard`. It verifies SSH, Docker, GHCR image availability (or builds via `--local-build`), container health, public T3 usage routing, and authenticated `GET /api/version` matching the pinned commit. The new backend generates the initial host-managed sandbox SSH key pair on startup when no key exists, without returning the private key.
   - `modal-sandbox infra dashboards --deploy --commit <sha>` submits the single Factory Dashboard Vercel project (`FACTORY_DASHBOARD_VERCEL_PROJECT_ID`) from the pinned source. The release runs on the Factory Host using the saved host-side Vercel connection; no host credential enters a sandbox. Then run `modal-sandbox infra dashboards --refresh` and require the saved release to report verified at the pinned commit. Use `--recover` only after confirming the previous Vercel submission outcome.
   - A failed command is a failure for the current attempt; classify it in step 5.

3. **Evaluate the checklist** only after both deployment commands succeeded and `infra dashboards --refresh` reports verified at the pinned commit. Otherwise skip evaluation, record the command error, and go to step 5.

4. **Decide.** When every item passes, go to step 7. When any item fails, record the failing evidence, classify the failure, and go to step 5.

5. **Recover or repair.**
   - **Release regression with a known-good commit:** redeploy that known-good commit with the same `modal-sandbox infra dashboard --commit <good-sha>` and `modal-sandbox infra dashboards --deploy --commit <good-sha>` commands, then repeat the checklist. If the commands refuse or fail, stop with recovery required. Diagnose and repair the regression as a software defect.
   - **Software defect after a checklist failure:** hand settled checklist repairs to [`implement-work`](../implement-work/SKILL.md) under the shared [skill handoffs](../../../docs/agents/pending-work.md#skill-handoffs).
     - Only PREPARE runs in isolated writing-subagent worktrees; the coordinator owns independent review and gated sequential merges.
     - Preserve this run's authorization, repair-pass limits, deadline, and attempt count; return new decisions or blockers to the caller.
     - Then go to step 6 only after the required repair merges.
   - **Software defect with no checklist result** (a failed command, or any other defect before the checklist is evaluated): hand the settled repair to [`implement-work`](../implement-work/SKILL.md) under the same handoff and preservation rules.
     - Direct invocation: stop with an incomplete outcome, record the merged PR and SHA in the ledger and go to step 7. Never go to step 6 from this branch; a redeploy belongs to a new run that declares fresh bounds and pins the repaired `main`.
     - complete-pending-work deploy caller only: once the repair merges, go to step 6 within this run's attempt limit and deadline ([ADR 0244](../../../docs/adr/0244-operator-actions-are-approved-once-and-blocked-means-nothing-can-start.md)).
   - **Transient failure, complete-pending-work deploy caller only:** go to step 6 and rerun the failed CLI command at the same commit without new approval ([ADR 0244](../../../docs/adr/0244-operator-actions-are-approved-once-and-blocked-means-nothing-can-start.md)).
   - **Operator action or credentials required:** stop with the blocker and the required action. Do not retry.
   - **Attempts or deadline exhausted:** stop with an incomplete outcome.

6. **Retry or redeploy.** Only when step 5 allows it, attempts remain, and time remains before the deadline.
   - After a merged repair, pin the repaired latest `main` as the new commit and return to step 2 with the next attempt number.
   - After a transient failure, keep the commit, take the next attempt number, and rerun the failed CLI command at step 2.

7. **Report and clean up.**
   - Terminate every verification sandbox this run launched, or a sandbox an approval names after re-checking that exact target immediately before termination, and confirm it is gone ([ADR 0250](../../../docs/adr/0250-approvals-are-decisions-and-operator-steps-are-the-only-operator-actions.md), amending [ADR 0238](../../../docs/adr/0238-agents-never-terminate-sandboxes-they-did-not-create.md)).
   - End any Agent Workflow started for the checklist with `modal-sandbox agent-session end <workflow_id>`.
   - On a passing checklist, record acceptance evidence: the pinned commit, command results, checklist results with timestamps and evidence links, and confirmation that the Factory Dashboard refresh reported verified. No separate accept command or stored accepted-deployment record exists.
   - Report the ledger, each attempt's commit and command results, each checklist outcome, any known-good redeploy, and the acceptance evidence or the blocker and required operator action.

## Core Factory Stack Acceptance Checklist

The two items below are the authoritative Core Factory Stack Acceptance Checklist; [GLOSSARY.md](../../../GLOSSARY.md) summarizes them. Run the items in order. Each records its result, timestamp, target revision, expected and observed result, and evidence. An item whose prerequisite failed is `blocked`, not failed.

1. **Default Modal launch.** Mandatory on every Core Factory Stack deploy.
   - Issue a temporary Agent Session with `modal-sandbox agent-session start` and open its one-time `login_url` in the T3 Code shared browser; never ask for or enter `WEB_UI_PASSWORD` ([ADR 0232](../../../docs/adr/0232-agent-sessions-for-autonomous-factory-dashboard-testing.md)).
   - Call `preview_status` first, then open the Factory Dashboard's Sandboxes section and launch a fresh Modal Development Sandbox with the displayed defaults unchanged. The default repository is the seeded `<owner>/software-factory` unless the operator saved another.
   - Pass when the sandbox reaches ready and T3 opens or its pairing URL is issued. Changing a setting to make the launch pass is a failure.

2. **Sandbox access.** Run these inside the launched sandbox, from its factory checkout, through the launch-response SSH target using the Factory Host helper:
   - The step 1 host-managed key check reports `managed` after deployment. A `missing` key is a deployment defect, and a `legacy` key is an operator-action blocker whose operator step is **Rotate SSH key** in Factory Settings → Host Defaults. Never create or copy a key or edit the sandbox's `authorized_keys` to make this item pass.
   - From the Factory Host, or from an Admin Sandbox (which dispatches the helper over the strict host connection), run each command with `FACTORY_DATA_DIR=/opt/sandbox-dashboard/.data modal-sandbox sandbox-ssh --host <launch-response host> --port <launch-response port> -- <command...>`. The helper reads the stored host-managed key, writes a temporary `0600` file for that SSH command, and deletes it; the runner needs no `~/.ssh/modal-sandbox` file.
   - `check-sf --context` names `<owner>/software-factory` and the launch commit.
   - GitHub read succeeds: `gh api repos/<owner>/software-factory --jq .full_name`.
   - GitHub write (conditional): only when GitHub authentication, credential delivery, or sandbox access code changed, push a uniquely named temporary branch such as `verify/core-factory-<run-id>-<attempt>` from HEAD and delete it with `git push origin --delete`, relying on `git push` exit status. A failed deletion is an explicit unresolved cleanup, recorded as a blocker.
   - Factory Host access works: `modal-sandbox reservation status` succeeds from the sandbox over the strict host-key-checked SSH path. A host-key mismatch or missing pin is a blocker; never trust a new key automatically.

   Then terminate the verification sandbox this run launched in item 1 from the Factory Dashboard's Sandboxes section (or `POST /api/sandboxes/{sandbox_id}/terminate`) and confirm it is absent from `GET /api/sandboxes`.

## Failure classification

- **Release regression:** the item passed on the known-good deployment and fails on the candidate, and the component identities differ. Redeploy the known-good commit with the CLI. There is no stored accepted deployment or automatic rollback.
- **Software defect:** the failure does not depend on the candidate change, or no known-good commit exists. Repair through step 5. The run stops once the repair merges, except that a checklist failure goes on to step 6. A failed command with no checklist result redeploys in the same run only for a complete-pending-work deploy caller.
- **Transient failure:** a deployment failed for a known cause that can clear without a change, such as a network timeout or a provider 5xx. It is not transient when the cause is unknown, a deployment is still running or its outcome is uncertain, or an operator action or credential is required.
- **Operator action or credentials:** any of these:
  - a missing token or authorization;
  - a failed Agent Session start when the preview browser cannot authenticate;
  - a `legacy` Host Defaults sandbox SSH public key with no generated host-managed key pair (operator-action credential blocker: ask the operator to open Factory Settings → Host Defaults and use **Rotate SSH key**);
  - a host-key mismatch;
  - a reservation conflict;
  - a provider outage that cannot finish before the deadline;
  - any blocker in the [pending-work contract](../../../docs/agents/pending-work.md).

  Stop and record the blocker, required operator action, and browser tab. When called by `complete-pending-work` with `deploy` (Phase 2), return them to that caller without asking a chat question; a direct invocation uses [`detailed-questions`](../detailed-questions/SKILL.md) for any operator decision.
- **Uncertain classification:** do not redeploy on a guess. Record recovery required and stop.

## Caller contract

- `complete-pending-work` with `deploy` (Phase 2) follows this procedure at most once per run, for a runnable check or an approved operator action that needs a deployment ([ADR 0242](../../../docs/adr/0242-complete-live-verification-deploys-and-verifies.md), [ADR 0252](../../../docs/adr/0252-merge-complete-live-verification-into-complete-pending-work.md)).
- After each deployment that reaches the checklist, whether it passed or failed, the caller runs the eligible checks of its claimed deploy-set items against the revision actually deployed and updates bug records.
- The only repairs are [deployment bug fixes](../../../docs/agents/pending-work.md#approvals-and-action-execution) (step 5); the caller fixes no other failed check.
- For this caller, a deployment bug redeploys within ADR 0233's attempt limit and deadline even when it produced no checklist result, and a transient failure is retried (step 5). A deployment an approved action performs counts as the run's rollout, and its redeployments and retries count against the same limits.
- A dependent check waits for its passing prerequisite.
- A failed check never starts a deployment, and the claimed deploy set never extends this skill's attempt limit.
- A direct invocation runs no claimed deploy set and stops after acceptance evidence or a blocker.

## Evidence

The ledger, evidence files, and reports never contain host credentials, tokens, or key material. Record references instead: CLI commands and exit statuses, Vercel deployment IDs and release records, sandbox IDs, PR numbers, and commit SHAs.
