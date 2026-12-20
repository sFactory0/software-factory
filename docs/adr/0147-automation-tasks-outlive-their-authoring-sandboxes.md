# Automation Tasks Outlive Their Authoring Sandboxes

**Status**: Accepted; implementation present, live provider authentication verification pending. Extended by [ADR 0176](0176-one-issues-browser-and-shared-repository-settings.md), which retires label-selected issue batches and separates shared repository settings from Saved tasks. Extends [ADR 0111](0111-factory-host-backend-and-sqlite-state.md). Automation-specific model fallback is separate from the Writing Model selected by [ADR 0115](0115-unified-writing-model-and-default-repository.md). Extended by [ADR 0170](0170-issue-verification-sessions-precede-reviewed-actions.md) for the Issue Workspace, the completion comment, and comment-only publication recovery. **Superseded by [ADR 0225](0225-retire-automations-and-testing-from-the-core-factory-stack.md)**

The operator authors Automation Tasks during everyday work in Development Sandboxes and closes those sandboxes before scheduled work begins. The Factory Backend saves task definitions and schedules in SQLite on the Factory Host, where scheduled execution also takes place. Once registration succeeds, task discovery and execution must work with the authoring sandbox terminated. Keeping the schedule or its required instructions only in that sandbox would defeat the overnight workflow.

## Agreed constraints

- The operator can create multiple saved tasks directly in the Factory Dashboard and manually run a selected task. New dashboard tasks default to manual execution; saving a task does not start it or activate a schedule. Recurring scheduling is optional.
- The Factory worker owns schedule dispatch, the run deadline, quota detection, and fallback order in SQLite. T3 Code runs the selected Provider/model for each attempt. A quota-exhausted model is not responsible for requesting its own replacement.
- Every Automation Run executes in an isolated container on the Factory Host with a dedicated checkout, resource limits, and the access needed for the task. Required-tool checks target that execution runtime.
- A factory-maintained base image contains T3 Code and common tools; task-specific Dockerfile extensions add dependencies. Registration builds and checks the image on the Factory Host. A successful task revision records its exact image digest, which overnight runs use; missing tools are resolved by updating and rebuilding the image.
- Each task declares its required tools and versions. Creation checks these in the actual execution environment on the Factory Host; every run checks again. An incomplete task can be saved as a draft, but activation requires passing checks, with missing tools and failed checks reported.
- Registration saves a versioned copy of the prompt, invoked skill, and task-specific supporting instructions, and rejects unresolved references to files that exist only in the authoring sandbox. Editing creates a new revision; an active run retains its starting revision.
- A sandbox's task-creation credential is scoped to explicitly allowed Target Repositories and grants registration and checks. Schedule activation and Provider Sign-in management remain in the Factory Dashboard; the dashboard administrator credential is not delivered to the sandbox.
- Codex and Claude use dedicated Factory Host Sign-ins, managed under Providers with a Factory Host scope and stored privately on the host. Automation attempts reserve these credentials, use isolated runtime homes, and save refreshed credentials back under the reservation. Existing Modal-backed A/B/C Sign-ins retain their current roles. Antigravity reuses its existing host-managed Sign-ins. A separate Sign-in does not create additional quota for the same Provider Account.
- Each task has a primary Provider/model and an explicitly ordered fallback list that may cross Providers. Each entry also identifies a saved Sign-in, preselected for convenience, so fallback can cross Provider Accounts. The worker respects existing reservations and skips choices whose shared quota is already known to be exhausted. Confirmed quota exhaustion advances to the next selection; coding errors and failed tests do not trigger model fallback. Every switch is recorded.
- Same-thread continuation after a Provider/model switch must be verified against the host's T3 Code runtime. A portable work checkpoint supports continuation in a new session when needed.
- All model attempts share one overall run deadline. If every configured selection exhausts its quota before that deadline, the run becomes Quota blocked and retains its work for explicit resume. An unfinished change is not published as a PR.
- The first release executes one Automation Run at a time on the Factory Host. Other due tasks queue within a configurable grace period, initially 30 minutes. An occurrence beyond that grace period is recorded as Missed, and the scheduler waits for the next scheduled occurrence instead of executing a backlog.
- The first release supports daily schedules only, using Asia/Kolkata (Indian Standard Time). Weekday selection and additional timezones are outside the first release.
- Enabling a task authorizes autonomous implementation within its saved instructions, with at most one PR per run after required checks pass. Product decisions or changes outside that scope are recorded as Needs decision; a run can also succeed with No change.
- A task has at most one open automation PR for its Target Repository. While it is open, subsequent occurrences skip implementation and show that PR's link. Merging or closing the PR permits future work; proposals closed without merging are remembered to avoid repeated submissions.
- After a worker restart, it reconnects to a surviving run container. If the container is lost, the run becomes Interrupted and retains its workspace for explicit resume. Pending branch pushes and PR creation are reconciled before publication is retried.
- Recurring Automation Task definitions, schedules, and execution state stay in SQLite. Labeled GitHub Issues are an optional source of work, using the existing ready-for-agent role and an automation-specific label when needed. Tasks can also inspect a repository and identify improvements without a pre-existing issue. Issue labels do not replace dashboard activation.

## Issue-backed runs

[ADR 0160](0160-manually-selected-github-issues-drive-automation-runs.md) extends this design with a manually fetched, repository-scoped Automation Inbox, issue-specific execution and publication guards, and durable T3-backed operator input. Its issue-backed rules supersede the per-task open-PR guard and terminal input-request handling for that workflow; recurring tasks retain the behavior described above unless explicitly extended there.

## Issue Workspace extension

[ADR 0170](0170-issue-verification-sessions-precede-reviewed-actions.md) adds the Issue Verification Session, the internal Issue Workspace, and a reviewed implementation path without replacing this runtime. Its analysis and implementation reuse the worker, T3 control adapter, Factory Host Sign-in handling, credential staging, checkpoints, leases, fencing, container recovery, and durable lifecycle described here. There is still one host scheduler and one automation runtime; the issue page does not start a second worker or a browser-owned process.

Verification runs in its own isolated host container with a dedicated latest-main checkout. It is analysis-only and never publishes. Implementation creates a normal Automation Run linked to the session, with the reviewed brief, answers, findings, baseline, and both model selections in its snapshot. Both paths prepare repository dependencies through the shared `repo-bootstrap` declaration; Development Sandbox startup keeps the Python `.venv`/`requirements.txt` install gated on `ENABLE_MODAL=1` while host verification requests it explicitly. The Automation Runtime image declares the same Node, pnpm, Python, and bootstrap tooling versions as the shared sandbox image. That is development-tooling and dependency-setup parity, not a claim that the host container equals every optional VM or desktop sandbox service.

Issue-page publication runs repository-owned required checks declared in the repository automation settings, not the coding agent's own commands. A missing declaration blocks Implement, and a resumed publication keeps the original branch, PR marker, and receipts through its saved publication identity.

For issue-page runs, publication keeps the Issue open: the PR body uses `Refs #<n>` rather than `Closes #<n>`, and after a confirmed PR the trusted publisher posts one Issue completion comment with the implementation summary, required-check results, and PR link. A run is successful only when both the PR and the comment receipts are confirmed. If the PR is confirmed and the comment is not, the run is `partial`, retains the PR link, and Resume posts only the missing comment; it does not rerun implementation or create another PR or comment. Uncertain responses are reconciled against stable publication markers before any retry, preserving the existing no-duplicate-PR contract and extending it to the completion comment.

## Implementation record

The Factory Backend now persists Automation Tasks, revisions, schedules, run attempts, and publication receipts in SQLite. The dashboard provides repository-scoped registration credentials, task checks and activation, Factory Host Sign-ins, and run control/history. A separate Docker-enabled host worker builds task-specific images and runs scheduled work; run workspaces and state persist under the Factory Host data directory. The `issue_labels` field filters open GitHub issues into task inputs for the agent; issue claims are not automated. Offline protocol verification is available through `python sandboxes/scripts/verify_automation_runtime.py --build`; it uses fixture Providers, no network access, and no live inference. See the [Automation runtime and recovery guide](../guides/deployment-backend.md#factory-host-state-and-backups) for host operations.

## Verification still required

The offline verification fixture establishes T3 protocol behavior, typed quota classification and same-thread continuation across Provider selections, workspace retention, restart handling, and cancellation only against fixture Providers. It does not establish live provider authentication, live quota reporting, or real hosted end-to-end PR creation. Preserve this distinction when reporting verification.

## Original implementation plan

### 1. Verify T3 Code host execution and continuation

Build a minimal disposable host-runtime image using the factory's pinned T3 Code and Provider tooling. Verify unattended execution for Codex, Claude, and Antigravity, explicit Provider/model selection, observable terminal outcomes, and cancellation. Simulate a quota failure after a file edit and prove continuation with the next configured selection using the same checkout and branch. Test same-thread continuation; if its contract is insufficient, prove continuation in a new session from a portable checkpoint. The worker must not require the exhausted model to produce a final handoff summary.

The existing Builder integration creates T3 worktree threads and sends prompts through local MCP or the T3 CLI (`sandboxes/sandbox/apps/_worktree_t3.py`). Orchestration tools available in the design environment are evidence for this investigation, not a guarantee that a deployed Factory Host exposes the same capabilities. Completion of this milestone establishes the supported host contract before scheduler implementation depends on it.

### 2. Add Factory Host Sign-ins

Reuse the Provider-specific Codex device-code and Claude OAuth procedures with host storage and reservations. Extend Providers with the Factory Host scope, named Sign-ins, readiness, Login/Re-login, and removal controls. Preserve credentials after a failed re-login. Test exclusion between login and execution, fenced credential refresh write-back, expiry, and restart recovery. Sign-in responses expose readiness and identity rather than credential material. Host automation must be able to authenticate without fetching Codex or Claude credentials from a Modal Volume.

### 3. Register versioned tasks and verified runtime images

Add an automation module under `sandboxes/sandbox/automations/`, with a small public interface for task registration, checks, scheduling, and run control. Persist tasks, immutable task revisions, schedules, runs, model attempts, and publication receipts through the existing Factory Backend SQLite transaction patterns. Persist workspace and checkpoint artifacts on host storage outside disposable containers, referenced by run records.

Provide a sandbox-facing task-registration client or skill using a revocable, repository-scoped credential. Registration captures instructions and supporting files, validates repository access and the declared requirements, builds the task's Dockerfile extension, and reports readiness. Runtime builds receive only their declared build context; Provider credentials, deployment credentials, and the Docker socket are excluded from agent access. Tool checks cover versions and relevant smoke tests in the actual execution image. A failed check leaves a draft, and a successful revision pins an image digest. Editing and checking a revision does not change an active run's snapshot.

### 4. Implement the durable scheduler and worker

Use a lightweight host scheduler to discover due SQLite schedules and atomically create one run per task occurrence. Execute long-running work in a separate worker process. Save the task revision, base commit, deadline, image digest, attempt history, and runtime identity before advancing execution. Use leases and heartbeats so stale workers cannot publish results or start a second writer for an existing run.

Implement daily Asia/Kolkata scheduling, one active run per host, the configurable grace period, and the open-PR guard. The worker checks tool readiness before starting agent work and follows the saved Sign-in/model chain on confirmed quota exhaustion. Distinguish quota exhaustion, unavailable credentials, coding failure, timeout, cancellation, and ambiguous publication. All attempts consume one run deadline. Stop or reconcile outstanding commands before a successor can edit the checkout. Reconnect to surviving containers after restart; preserve lost-container runs as Interrupted for explicit resume.

### 5. Implement repository work and recoverable PR publication

Fetch the selected repository and base branch into a dedicated checkout, then let the agent inspect, decide, implement, and verify within the task's instructions. Save the reasoning for No change or Needs decision outcomes. For the optional issue workflow, select work using the configured labels within the allowed repository, reusing the existing ready-for-agent role. Labels select work only within an enabled automation's scope.

The worker owns branch publication and PR creation after required repository checks pass. Save publication intent before external writes, use stable run identifiers and branches, and reconcile uncertain responses before retrying. Record the PR link, verification results, and proposal history. Enforce one open PR per task/repository and remember proposals closed without merging. The feature creates PRs for review; automatic merge and deployment are outside this plan.

### 6. Add the Automations dashboard area

Following [ADR 0119](0119-dashboard-domain-modules.md), add a framework-free Automations domain module under `dashboard/apps/web/lib/dashboard/` with a thin React layer and its own polling and mutation rules. Reuse the Repository Catalog and Provider/model metadata.

The task page shows the saved instructions and revision, selected repository/base branch, runtime image and tool-check report, daily IST execution time, primary Sign-in/model, ordered fallback entries and supported reasoning options, run deadline, and enabled status. Provide Check/Rebuild, Enable/Pause, Run now, Cancel, and explicit Resume where applicable. Run history shows decisions, attempts and fallback reasons, logs, verification, next execution time, and PR links, including Missed, Quota blocked, Interrupted, No change, and Needs decision outcomes.

### 7. Verify and document the full overnight workflow

Test through the module interfaces: repository-scoped registration, immutable revisions, image/tool readiness, credential reservations and refresh, concurrent schedule claims, IST day boundaries, queue grace expiry, quota-scope-aware fallback, deadline enforcement, cancellation, restart recovery, and uncertain GitHub publication. Use controlled quota-failure fixtures rather than spending allowance to exhaust a real account. Test the dashboard module with the repository's existing framework-free patterns.

The final end-to-end acceptance scenario registers and verifies a task from a Development Sandbox, enables its schedule through the Factory Dashboard, terminates the authoring sandbox, and observes host execution producing one verified PR or a recorded non-change outcome. A second scenario injects quota exhaustion after an edit and verifies that the next model continues the existing work. Recovery scenarios must prove that restarts and uncertain GitHub responses create no duplicate runs or PRs.

Update the root README, dashboard documentation, CLI guide for any added commands, and deployment/recovery instructions when the feature is implemented. Cover worker health, durable artifact storage and backups, and image availability after a host recovery. Run the full Python suite and line-budget checks, the applicable dashboard typecheck/lint/tests/build, documentation contracts, and the strict documentation build before release.
