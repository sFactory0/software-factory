# One Issues Browser, Shared Repository Settings, and OpenCode Execution

**Status**: Accepted and implemented on 2026-12-09 (issue #468). Amends [ADR 0149](0149-one-provider-registry.md), [ADR 0160](0160-manually-selected-github-issues-drive-automation-runs.md), [ADR 0164](0164-manually-refreshed-issue-dependency-graph.md), and [ADR 0170](0170-issue-verification-sessions-precede-reviewed-actions.md); extends [ADR 0147](0147-automation-tasks-outlive-their-authoring-sandboxes.md) and preserves [ADR 0155](0155-the-orchestration-spec-declares-how-agents-and-subagents-work.md) and [ADR 0175](0175-factory-db-has-one-owner.md). Applies principles 8, 11, and 12 of `VISION.md`. **Superseded by [ADR 0225](0225-retire-automations-and-testing-from-the-core-factory-stack.md)**

Automations had grown two ways to look at the same GitHub Issues and two ways to start implementation. The Automation Inbox fetched its own `ready-for-agent` list and offered a direct **Run**; the Issue Dependency Graph retained a separate snapshot and opened the Issue Workspace, where **Review issue** and **Implement** applied different authorization. Repository execution settings were stored as an Automation Task, so configuration and runnable work shared one presentation. OpenCode existed in the Provider Registry and host Sign-in management, but could not execute automation work.

The operator approved one issue workflow, shared repository configuration, separate Saved tasks, the agreed interface names, and OpenCode Go support using the existing host-held OpenCode Go Sign-in.

```mermaid
flowchart TD
    B["Issues: List or Dependencies"] --> P["Issue Workspace"]
    P --> R["Review issue"]
    R --> Q["Questions, when needed"]
    Q --> R
    R --> D{"Operator chooses"}
    D -->|"Confirm Update or Close"| H["Apply reviewed GitHub change"]
    D -->|"Start implementation"| I["Implementation"]
    I --> C["Required checks"]
    C -->|"Pass"| O["PR and completion comment"]
    I -->|"Needs input"| A["Questions on the same Issue page"]
    A --> I
    T["Saved tasks"] --> TR["Manual or scheduled execution"]
    S["Shared repository settings"] --> R
    S --> I
    S --> TR
    M["Model choices, including OpenCode Go DeepSeek"] --> S
```

## Decisions

1. **One retained repository snapshot serves both views.** `GET /api/automation-issue-snapshot` returns the saved snapshot and `POST /api/automation-issue-snapshot/refresh` replaces it only after a complete GitHub read. List and Dependencies render the same open Issues, labels, readiness, blocking state, cycles, and refresh timestamp. A failed refresh returns an error and keeps the previous complete snapshot; reading it never contacts GitHub. The old graph routes remain as read/refresh aliases over the same snapshot during transition. The previous Inbox fetch and pagination routes are retired.
2. **One issue implementation path.** Selecting an Issue in either view opens the Issue Workspace. The direct Inbox **Run** endpoint, its service method, its `ready-for-agent` authorization branch, and GitHub label-page and eligible-Issue batch methods are removed. `ready-for-agent` remains a List filter and a review aid; it no longer authorizes a separate execution path. New task payloads that request issue labels are refused.
3. **Repository settings are not a task.** Shared configuration (branch, runtime requirements/image readiness, required checks, execution deadline, and saved model/Sign-in defaults) is served by `/api/automation-repository-settings` with its own public shape and runtime-check action. It is hidden from the Saved tasks list and the scheduler. Internally it reuses the immutable Task revision storage the host runtime already snapshots, so no second database-owner or snapshot mechanism is introduced. Saved tasks inherit models, orchestrator/subagent roles, runtime requirements, and checks when they do not override them; a run keeps the snapshot it started with. A declared required check is repository-owned on every path: a Saved task runs those checks instead of the agent's `verification_commands`, and an Issue run without a declaration is refused.
4. **Saved tasks remain separate.** Reusable manual and scheduled non-Issue work keeps the existing Automation Task and run engine. Legacy tasks that used `issue_labels` to select a batch of Issues are migrated explicitly: their instructions, files, revisions, and history are preserved, the labels are cleared, the task is paused, and its readiness detail says the label workflow was retired and Issues belong to the Issues page. That removes the label-based review bypass without deleting work or enabling a new schedule.
5. **OpenCode is an automation Provider.** The Provider Registry gives OpenCode its T3 driver and binary, the effective `t3.models` catalog declares `opencode-go/deepseek-v4.1-flash` as **OpenCode Go · DeepSeek V4.1 Flash 1214** with the `variant` option (`low`, `high`, `max`; default `high`), and the dashboard offers the existing saved OpenCode Go Sign-in. The runtime stages that one key only as a private Docker env-file for T3; the settings file, API responses, logs, and browser never receive it. Missing, unchecked, or rejected Sign-ins make the selection unavailable, and neither review nor implementation silently substitutes another Provider or model. A one-time additive amendment appends the model to a Customized `t3` section without changing its driver order, favorites, or other model choices.
6. **The agreed names are user-facing.** **Issues** holds **List** and **Dependencies**; an Issue opens **Review issue**, whose saved questions are **Questions** and whose executable verification is **Checks**. Reusable work is **Saved tasks**, and history is **Runs**. The internal Issue Verification Session and Verification Round keep their precise names in history, contracts, and this ADR so analysis is never confused with implementation.
7. **Execution guarantees are unchanged.** Review alone never mutates GitHub. Update and Close still apply exactly the reviewed payload after an explicit confirmation and freshness checks. Implement still requires a ready review, an open Issue, resolved native blockers, a checked runtime with declared required checks, the atomic per-Issue claim, no active run, and no open automation PR. The run-scoped Orchestrator and Subagent Models, direct-child authority, paused budgets, cancellation/restart recovery, host-owned checks and publication, `Refs #<n>`, and idempotent PR and completion-comment receipts are preserved.

## Alternatives rejected

- **Keeping the Inbox Run beside the Issue Workspace.** Rejected: two authorization policies for one Issue cannot be kept equivalent, and a hidden second path defeats the review guarantees.
- **Deriving the List from a separate fetch but reusing the same timestamp.** Rejected: the list and graph could then disagree while appearing fresh. One stored snapshot is the only way a failed refresh can honestly retain one complete result.
- **Making repository settings another saved task with a hidden flag.** Rejected for the operator interface: configuration would still appear in runnable work and could be scheduled or run. Hidden revision storage is an implementation detail, not a second public entity.
- **Deleting legacy issue-label tasks.** Rejected: their instructions and history are operator work. Clearing the filter and pausing them removes the bypass while preserving the record.
- **A second OpenCode credential store or a browser copy of the key.** Rejected: the existing host Sign-in is verified and the runtime can consume it directly.
- **Silently falling back when OpenCode is unavailable.** Rejected by the existing run-scoped authority rule: an unavailable selected role pauses for the operator.

## Migration and compatibility

- The retained graph record is the retained List-and-Dependencies snapshot; older records load with an empty Issue summary list until their next successful refresh, and the graph nodes remain visible.
- The repository-settings mapping is unchanged in storage. Its task revision is excluded from the Saved tasks list and scheduler, and the public API returns the settings shape. An existing checked image and readiness remain attached to the hidden revision.
- The legacy-task migration is idempotent and runs when the Automations schema is registered. It does not create runs, duplicate tasks, or enable schedules.
- Old `/api/automation-issue-graph` clients continue to read and refresh the unified snapshot. Old `/api/automation-issues` and `/api/automation-issues/run` clients receive `404`; the dashboard has no replacement for direct execution outside the Issue Workspace.
- An OpenCode-less Customized `t3` section gains exactly one catalog entry. All other customized sections and operator choices stay untouched.

## Verification record

Python tests exercise the authenticated routes with temporary SQLite and controlled GitHub collaborators: shared settings persistence and hidden-task behavior, required Sign-in readiness, snapshot read/refresh and failed-refresh retention, retired routes, idempotent task-backed migration, label-task refusal, and OpenCode credential staging, missing-Sign-in failure, env-file handling, and variant dispatch. Dashboard tests cover the one snapshot module, one Refresh action, List/Dependencies rendering, repository settings payloads, OpenCode Sign-in and variant choices, and the renamed Review flow. This evidence does not establish live GitHub writes, live OpenCode inference, or hosted Docker/T3 execution.
