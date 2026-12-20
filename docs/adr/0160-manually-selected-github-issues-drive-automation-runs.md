# Manually Selected GitHub Issues Drive Automation Runs

**Status**: Accepted; implementation delivered; live Provider authentication and hosted PR publication verification pending. Amended by [ADR 0176](0176-one-issues-browser-and-shared-repository-settings.md): its direct Inbox Run path is retired and the retained graph and Inbox list become one Issues snapshot; the Issue Workspace review and authorization rules remain. Amended 2026-12-19: the `to-spec` skill was removed with the other unused Matt Pocock skills; no Factory workflow depends on it. Extends [ADR 0147](0147-automation-tasks-outlive-their-authoring-sandboxes.md), [ADR 0119](0119-dashboard-domain-modules.md), and [ADR 0123](0123-scratchpad-issue-selection-and-work-on-issues-template.md). Uses the configured Default Repository of [ADR 0115](0115-unified-writing-model-and-default-repository.md). Extended by [ADR 0170](0170-issue-verification-sessions-precede-reviewed-actions.md) for explicit issue-page Implement authorization without `ready-for-agent` and pre-implementation clarification; the Inbox rules below are unchanged. **Superseded by [ADR 0225](0225-retire-automations-and-testing-from-the-core-factory-stack.md)**

The operator already uses repository skills and multi-round conversations in a Development Sandbox to prepare work. Rebuilding that authoring experience in Automations would duplicate it. The first delivery instead uses the existing `to-spec` skill to publish the agreed work as a GitHub Issue, and the Factory Dashboard to choose and execute it. GitHub owns the work brief; Factory state owns execution settings, run snapshots, questions, answers, and outcomes.

## Decisions

1. **A repository-scoped, manually fetched inbox.** Automations initially selects the configured Default Repository, currently Software Factory. The operator chooses exactly one Repository Catalog repository; there is no aggregate view. Only Fetch issues, Refresh issues, or an explicit pagination action reads the issue list from GitHub. Page entry, reload, repository changes, run-state polling, and settings saves do not fetch it. Repository changes clear the visible list and reject late responses for the previous repository.
2. **Issues are inputs; PRs are results.** The inbox lists open Issues labeled `ready-for-agent`, excluding PRs, without a mandatory additional label. There is no new conversation-to-issue skill. Dashboard task authoring with an inline `$` skill picker and PR-maintenance input workflows are deferred. Each run handles exactly the selected Issue, rather than choosing from a batch of eligible Issues.
3. **Settings are reusable; work is specific.** Each repository has explicit saved execution settings backed by a versioned Automation Task: branch, Provider/model and Sign-in selections, runtime requirements and image, and execution deadline. Missing settings require setup; later runs reuse them. Saving does not start work or enable a schedule. The run records the selected Issue and settings revision so later edits do not silently change active work.
4. **Run revalidates the selected work.** Clicking Run authorizes a targeted GitHub recheck. A closed Issue or missing readiness label blocks execution. A changed specification is presented for review before another Run action. Explicitly recorded unresolved blocking dependencies keep the Issue visible as Blocked, with blocker links and Run disabled. The worker uses recorded relationships, not guessed dependencies from prose.
5. **Duplicate protection follows the Issue.** A durable claim covers the repository and Issue across tasks and settings revisions. Queued, executing, and Awaiting Input work prevents another implementation of the same Issue. An open automation PR offers Open PR instead of a new Run. Unlike ADR 0147's per-task PR guard, an open PR for one Issue does not block unrelated Issues using the same task or repository. The backend enforces the guard atomically; button state alone is insufficient.
6. **T3 Code remains the conversation engine.** A focused dashboard UI shows the run's conversation and structured questions. When a Provider requests operator input, the run becomes nonterminal Awaiting Input; the answer continues the same semantic run and preserved workspace. Questions and answers survive dashboard reloads. This replaces terminal Needs decision handling for answerable runtime questions; a final Needs decision outcome still represents work that stops for review. The exact answer-and-continue protocol must be verified against the pinned T3 Code version.
7. **Waiting does not consume execution time or monopolize the worker.** One run executes at a time. Additional requested runs queue. Awaiting Input saves the remaining execution budget, pauses that budget, and releases the worker slot for other queued work. Answering makes the waiting run eligible for continuation without giving it a fresh full deadline. The operator can return later to answer or cancel. Workspace retention and credential release/reservation must remain correct across pauses and worker restarts.
8. **Live progress does not imply live GitHub list fetching.** Run statuses, questions, and PR links update automatically from saved Factory state. Issue-list refresh stays manual. Execution performs the GitHub reads and writes needed to revalidate, check out work, reconcile publication, and publish the result. Runs open PRs after required checks; they do not automatically merge or deploy.

## Issue-page authorization extension

[ADR 0170](0170-issue-verification-sessions-precede-reviewed-actions.md) adds a second, explicit route to implementation that does not widen this Inbox contract.

- The internal issue page can verify an Issue and collect durable clarification **before** implementation. Its Issue Verification Session reads the Issue independently of the Inbox and does not require `ready-for-agent`. Clarification answers, findings, and the recorded Issue version and main commit are reviewed before the operator chooses Implement.
- **Implement** on the issue page is explicit authorization for one implementation run. It replaces only the `ready-for-agent` label requirement. The Issue must still be open; native blocking dependencies must be verified and resolved; the repository automation runtime must be ready; the per-Issue claim, active-run guard, and open-automation-PR guard still apply. A stale Issue version or changed main commit blocks dispatch and requires re-verification.
- The authorization distinction is carried in the run snapshot as `issue_authorized` together with `source_session_id`, and execution and publication rechecks preserve it. This prevents the Inbox label rule from being silently reintroduced for an issue-page run while leaving the Inbox path and its saved settings, readiness checks, claims, and PR behavior unchanged.
- The issue page presents the reviewed brief and answers to the selected orchestrator, then shows durable progress, questions, checks, and publication receipts. It does not change Inbox eligibility, fetch the Inbox, or refresh the retained graph.
- Publication for an issue-page run keeps the Issue open with `Refs #<n>` and adds the completion comment described in [ADR 0170](0170-issue-verification-sessions-precede-reviewed-actions.md). Closing the Issue remains a separate reviewed action, and PR merge remains manual.

## Flow

```mermaid
flowchart TD
    A[Sandbox conversation and to-spec] --> B[GitHub Issue: ready-for-agent]
    B -->|Explicit Fetch for selected repository| C[Automation Inbox]
    C -->|Run| D{Revalidate specification, readiness, blockers and duplicates}
    D -->|Changed or blocked| E[Review changes or show blocker / existing run / PR]
    D -->|Eligible| F[Snapshot Issue and saved settings; claim and queue]
    F --> G[Single worker: isolated checkout and T3 Code]
    G -->|Question| H[Awaiting Input: persist conversation, pause budget, release slot]
    H -->|Operator answer| F
    G -->|Required checks pass| I[Linked PR for review]
    G -->|Other outcome| J[Saved outcome and logs]
```

## Alternatives

- **Full dashboard authoring first:** deferred because the sandbox already supports skill discovery and multi-round planning. The run conversation remains in scope because execution can reveal new decisions.
- **Issue labels automatically start work:** rejected. Labels make work discoverable; the operator's Run action authorizes execution.
- **PRs as generic work requests:** deferred. Reviewing or continuing an existing branch is a distinct workflow from implementing a specification.
- **Automatic GitHub issue polling:** rejected to avoid unnecessary calls. Factory-state polling is independent.
- **One open PR blocks all work for a reusable task:** replaced for Issue-backed work, because unrelated Issues must remain executable.

## Verification boundary

Test explicit-fetch behavior and stale responses through the dashboard domain interface; test selected-Issue snapshots, claim races, revalidation, and publication through real isolated SQLite and controlled GitHub adapters. Verify pending-input handling, same-run continuation, paused deadlines, credential reservations, cancellation, queue progression, and restart behavior against the pinned T3 protocol and offline fixture Providers. Local browser evidence establishes the UI behavior it actually exercises; fixture execution does not establish live Provider authentication or hosted PR creation.

## Amendment: one Issues browser (ADR 0176)

[ADR 0176](0176-one-issues-browser-and-shared-repository-settings.md) retires the Inbox's separate fetch, pagination, direct **Run** endpoint, and label-based execution authorization. List and Dependencies render one retained repository snapshot with one explicit **Refresh Issues**; every Issue opens the Issue Workspace, where review and explicit implementation authorization replace the direct Run path. Shared repository settings are separate from Saved tasks and inherited by optional overrides. Durable per-Issue claims, active-run and open-PR guards, questions, paused budgets, and host-owned publication are unchanged.

## Amendment (2026-12-19): to-spec skill removed

The `to-spec` skill named in the context and Flow was removed from the repository with the other unused Matt Pocock skills. Publishing agreed work as a GitHub Issue from a sandbox conversation remains the authoring path; no Factory workflow depends on the removed skill files.
