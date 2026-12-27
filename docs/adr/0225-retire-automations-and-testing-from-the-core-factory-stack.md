# Retire Automations and Testing from the Core Factory Stack

**Status**: Accepted and implemented on 2026-12-20. Supersedes the dashboard and runtime requirements of [ADR 0147](0147-automation-tasks-outlive-their-authoring-sandboxes.md), [ADR 0160](0160-manually-selected-github-issues-drive-automation-runs.md), [ADR 0164](0164-manually-refreshed-issue-dependency-graph.md), [ADR 0170](0170-issue-verification-sessions-precede-reviewed-actions.md), [ADR 0176](0176-one-issues-browser-and-shared-repository-settings.md), and [ADR 0183](0183-test-runs-execute-on-a-dedicated-testing-worker.md), and [ADR 0224](0224-automation-execution-location-and-committed-artifact-bundles.md); amends [ADR 0149](0149-one-provider-registry.md), [ADR 0152](0152-t3-code-is-part-of-every-development-sandbox.md), [ADR 0155](0155-the-orchestration-spec-declares-how-agents-and-subagents-work.md), [ADR 0184](0184-a-staging-factory-runs-beside-the-live-factory.md), [ADR 0187](0187-developer-checks-and-prepared-test-run-builds.md), and [ADR 0218](0218-official-release-channel-and-consumer-deployments.md). **Amended by**: [ADR 0226](0226-retire-decisions-from-the-core-factory-stack.md) — Decisions are retired from the Core Factory Stack and no longer remain. **Amended by** [ADR 0247](0247-remove-the-core-deployment-stack.md) (Core Deployment Stack removal).

## Context

The Core Factory Stack carried the Automations area end to end: the Factory Dashboard `/automations` routes (Issues browser, Issue Workspace, Saved tasks, Runs), the Factory Backend `sandbox.automations`, `sandbox.issue_workspace`, and `sandbox.automation_runtime` packages, the `automation-worker` service, the `automation-runtime` image, the `modal-sandbox automations` CLI, and their release, deployment and installer wiring. The Testing section existed to run one live suite (`Automations · Live Issues`) through the `testing-worker` service and `testing-runner` image, which drove the removed `/automations` pages and required the automation runtime.

The operator decided to remove both features from the Core Factory Stack rather than only from the Factory Dashboard.

## Decision

1. **Remove Automations from the Core Factory Stack.** Delete the Factory Dashboard `/automations` UI and its dashboard-only state modules, hooks, components and tests; delete `sandbox.automations`, `sandbox.issue_workspace`, `sandbox.automation_runtime`, `sandbox.automations_cli`, the `automation-worker` service, the `automation-runtime` image, the CLI command, the Provider Registry automation driver metadata, the related environment variables, Compose/staging/local-installer services, image workflows, release and deployment manifest components, and their tests and documentation.
2. **Remove Testing from the Core Factory Stack.** Delete the Factory Dashboard `/testing` UI, `sandbox.testing`, the `testing-worker` service, the `testing-runner` image, the live Issues E2E harness and scripts, the staging/Deployment Dashboard `with_testing_worker` option, the related environment variables, and their tests and documentation. The unrelated Development Sandbox `--testing` launch mode and `apps.testing` field remain.
3. **Delete existing Automations and Testing data on upgrade.** On the first start of the Factory Backend against an existing `factory.db`, drop the retired SQLite tables (`automation_runtime_checks`, `automation_tasks`, `automation_snapshots`, `automation_runs`, `automation_occurrences`, `automation_lease`, `automation_credentials`, `automation_receipts`, `automation_comment_receipts`, `automation_proposals`, `automation_repository_settings`, `automation_issue_graphs`, `issue_verification_sessions`, `issue_verification_action_receipts`, `test_runs`, `test_worker_presence`) and delete the retired host state (`automations/`, `testing-reports/`, `testing-state/`, `automation-worker.heartbeat`, `automation-worker.lock`). Deployment and installer cleanup stop and remove retired worker containers, run containers labeled `software-factory.automation-run*`, retired images, the `automations.enabled` marker, and the configured Testing Worker host state directory. No automatic backup is taken; operators can run `modal-sandbox state backup` before upgrading.
4. **Keep the rest of the factory.** Builder, Sandboxes, Snapshots, Projects, Decisions, Quotas, Usage, Settings, Scratchpad Issue Drafts and Open Issues, Provider Sign-ins, environment images, Host Ingress Proxy, T3 Code in Development Sandboxes, and `t3-host` remain unchanged. The Orchestration Spec still compiles into Development Sandboxes; the run-scoped Automation Run compilation path is removed.

## Rejected alternatives

- Removing only the Factory Dashboard Automations section leaves the automation worker, runtime and APIs deployed with no operator surface.
- Keeping the backend automation stack after removing the dashboard requires preserving hidden maintenance and data-retention surfaces with no consumer.
- Keeping the Testing page while removing only its Automations suite leaves an empty testing scaffold whose worker still needs the removed automation runtime.
- Preserving the retired tables and host directories was rejected; the operator chose deletion, and the retirement migration is idempotent and removes only the named retired tables and paths.

## Consequences

- The Factory Dashboard sidebar has nine sections, with no Automations or Testing.
- The Factory Backend serves no automation, Issue Workspace or Testing routes; `modal-sandbox automations` no longer exists.
- Core Factory Stack plans, release manifests and workflows no longer include `automation-worker`, `automation-runtime` or `testing-runner`.
- Retired data is removed once on upgrade; unrelated Factory state, Sign-ins, Decisions, Repository Catalog, Scratchpad drafts and T3 usage remain intact.
- ADRs 0147, 0160, 0164, 0170, 0176 and 0183 are superseded for the removed features; ADRs 0149, 0152, 0155, 0187 and 0218 are amended where they described the removed components. The Glossary retires the Automations, Issue Verification and Testing terms.
