# Retire Builder and Model Fallback From the Core Factory Stack

**Status**: Accepted (operator decision, 2026-12-22); implementation pending in the #727 retirement slices. Supersedes [ADR 0146](0146-explicit-conversation-model-fallback.md) and amends [ADR 0089](0089-prompt-homepage-and-t3-launch-coordinator.md), [ADR 0091](0091-github-repo-picker-and-opt-in-web-app-mode.md), [ADR 0097](0097-shared-repo-worktrees-and-dashboard-defaults.md), [ADR 0115](0115-unified-writing-model-and-default-repository.md), [ADR 0119](0119-dashboard-domain-modules.md), [ADR 0121](0121-explicit-sandbox-selection-replaces-prime-sandbox.md), [ADR 0123](0123-scratchpad-issue-selection-and-work-on-issues-template.md), [ADR 0129](0129-removing-a-builder-workspace-settles-its-thread.md), [ADR 0132](0132-settings-export-and-credentials-transfer.md), [ADR 0150](0150-launch-options-are-declared-once.md), [ADR 0152](0152-t3-code-is-part-of-every-development-sandbox.md), [ADR 0153](0153-provisioning-has-one-path-and-staging-credentials-have-one-home.md), and [ADR 0155](0155-the-orchestration-spec-declares-how-agents-and-subagents-work.md). **Amended 2026-12-27**: `models.builder` is retired now that #1025 removed the Projects integration launcher (see [Retire models.builder](#amendment-retire-modelsbuilder-2026-12-27)). **Amended 2026-12-29**: for the Factory Dashboard, the `openFactoryApp` and `requestRelaunch` callers of decision 3's `integration_apps` open and relaunch flow are superseded, because the Projects page that called them was removed by #1025 under [ADR 0246](0246-remove-project-adoption-and-factory-feature-ownership.md) decision 1. The backend open and relaunch routes stay, and #727 option A removes the dashboard callers (see [Dashboard callers](#amendment-dashboard-callers-2026-12-29)).

## Context

The Core Factory Stack carries a **Builder** section. The Factory Dashboard `/` page and its navigation tab create and host **Builder Workspaces** (shown as Factory Apps) through the `sandbox.apps` launch coordinator, and their records sit in the `apps` table of `factory.db`. [ADR 0146](0146-explicit-conversation-model-fallback.md) added **Model Fallback** to that section: an enrolled conversation continues on an operator-configured alternative after a confirmed quota limit.

The operator decided on 2026-12-22 to remove the Builder because it is used rarely and provides no value (#727). Model Fallback has no entry point outside the Builder. Its enrollment control, existing-thread picker and recovery status live on `/`, and its routes delegate to the Builder's coordinator, so removing the Builder removes Model Fallback too.

Unlike the Automations, Testing and Decisions retirements ([ADR 0225](0225-retire-automations-and-testing-from-the-core-factory-stack.md), [ADR 0226](0226-retire-decisions-from-the-core-factory-stack.md)), this retirement keeps the Projects integration launcher, which shares the Builder's launch plumbing. The operator decisions in #727 name the shared pieces to keep. The agent decision on #732 Q3 assumed that Builder-only state included a `factory.db` table. The inventory corrects that: no `factory.db` table is Builder-only. `enrollments` is created by the sandbox-side Model Fallback runtime in a file inside each Development Sandbox, not in `factory.db`.

## Decision

1. **Remove the Builder section from the Core Factory Stack.** Delete the Factory Dashboard Builder navigation tab, the `/` Builder page, and the Builder-only components, hooks, state and tests. `/` redirects to `/sandboxes`, and the Setup page's "Open the Builder" and "Skip to Builder" links go to `/sandboxes`. `SetupChecklist` and `LaunchProgressCard` move out of the Builder folder because Setup and the Projects launcher still use them.
2. **Retire Model Fallback with the Builder.** Delete the Factory Settings Model Fallback section, the `model-fallback` UI, the `/api/model-fallback`, `/api/apps/{app_id}/fallback` and `/api/sandboxes/{sandbox_id}/t3-threads*` routes, the Factory Backend Model Fallback package and its service, the sandbox-side runtime installed on enrollment, and its guide. No new enrollment is created. Enrollment files already inside running sandboxes are no longer read by Factory Backend code and end with their sandboxes.
3. **Keep the Projects integration launcher and its plumbing.** The `ProjectIntegrationPanel` model picker, `LaunchProgressCard`, the minimal `sandbox.apps` launch coordinator, store and model catalog, the `integration_apps` open and relaunch flow, and the `create-app` CLI stay. The `apps`, `launches`, `sandbox_features` and `issue_drafts` tables stay. **Amended 2026-12-29**: for the Factory Dashboard, the `openFactoryApp` and `requestRelaunch` callers of the open and relaunch flow are superseded, because their only caller, the Projects page, was removed by #1025 under [ADR 0246](0246-remove-project-adoption-and-factory-feature-ownership.md) decision 1. The backend `POST /api/apps/{app_id}/open` and `POST /api/apps/{app_id}/relaunch` routes stay (see [Dashboard callers](#amendment-dashboard-callers-2026-12-29)).
4. **`models.builder` stays section-level.** [ADR 0235](0235-per-entry-model-catalog-merge.md) decision 1 and its Q1 answer stand: `models.builder` keeps whole-section behavior and gets no per-entry keys. It stays because the retained model catalog reads it (`sandboxes/sandbox/apps/_models.py`). #411 stays open and owns the Orchestration → Models editor and Settings Export schema v4. This ADR implements neither.
5. **Remove the Scratchpad cross-links and `work_on_issues_template`.** Delete the Scratchpad's "Use in Builder →" and "Open in Builder" actions, and the `work_on_issues_template` prompt from the Writing Model, agent config, Settings Export, and the Factory Settings prompts UI and docs. Scratchpad Issue Drafts and Open Issues stay.
6. **The upgrade drops no table.** Builder Workspace rows stay in `apps`, unmodified and inert. Nothing starts, relaunches or settles them except the command in decision 7. The upgrade removes only legacy keys, idempotently: the `model_fallback` singleton, the top-level `fallback` section of the Orchestration Spec (Model Fallback policy defaults), and `work_on_issues_template` from stored settings and agent config. Imports that carry these keys ignore them.
7. **Running Builder Workspaces are settled before the upgrade.** Before upgrading, the operator runs a new `modal-sandbox` command, named by the implementing slice. For each running Builder Workspace it stops the workspace's processes, including any Model Fallback recovery for its thread, then settles its T3 thread through the [ADR 0129](0129-removing-a-builder-workspace-settles-its-thread.md) path. Nothing on disk is deleted: repositories, worktrees, branches and T3 Projects stay.
8. **The state backup is an operator step.** Before upgrading, the operator runs `modal-sandbox state backup` through the procedure in the [deployment backend guide](../guides/deployment-backend.md). As in ADR 0225 and ADR 0226, the upgrade itself takes no automatic backup.
9. **Supersede and amend.** This ADR supersedes ADR 0146. The records listed below are amended where they describe the Builder or Model Fallback. Each gains an **Amended by** entry in its status line and its index row. Records that mention only retained surfaces are unchanged.

## Amended and superseded records

- [ADR 0146](0146-explicit-conversation-model-fallback.md): superseded. Model Fallback is retired with the Builder.
- [ADR 0089](0089-prompt-homepage-and-t3-launch-coordinator.md): the builder homepage and the `/` Builder route are retired. The Launch Coordinator stays only for Projects integration launches.
- [ADR 0091](0091-github-repo-picker-and-opt-in-web-app-mode.md): the Builder's Prime Repo launch and `web app` checkbox are retired with the Builder section.
- [ADR 0097](0097-shared-repo-worktrees-and-dashboard-defaults.md): the Builder defaults and Builder card behavior are retired with the Builder section.
- [ADR 0115](0115-unified-writing-model-and-default-repository.md): the Builder no longer preselects the Default Repository. The Writing Model and Default Repository stay for the retained surfaces.
- [ADR 0119](0119-dashboard-domain-modules.md): the Builder domain module and its Builder Workspace inventory are removed. The other modules keep their boundaries.
- [ADR 0121](0121-explicit-sandbox-selection-replaces-prime-sandbox.md): the Builder's sandbox picker and Builder Workspace hosting are retired. Sandbox Features stay recorded for every launch.
- [ADR 0123](0123-scratchpad-issue-selection-and-work-on-issues-template.md): the Work on Issues Template and the Scratchpad's Builder handoff are removed. Issue selection stays.
- [ADR 0129](0129-removing-a-builder-workspace-settles-its-thread.md): its settlement path is the one decision 7 runs for running Builder Workspaces before the upgrade. The Builder card no longer exists.
- [ADR 0132](0132-settings-export-and-credentials-transfer.md): Settings Export no longer names `work_on_issues_template` or the Model Fallback defaults, and imports ignore them. Its `state backup` hardening still covers the inert Builder rows.
- [ADR 0150](0150-launch-options-are-declared-once.md): the Builder's matching rule is retired. The launch-option table and Sandbox Feature registry stay for the launch paths that remain.
- [ADR 0152](0152-t3-code-is-part-of-every-development-sandbox.md): the Builder and Model Fallback no longer assume a T3 Code Server. T3 Code stays in every Development Sandbox.
- [ADR 0153](0153-provisioning-has-one-path-and-staging-credentials-have-one-home.md): the Builder's scratch-app database is retired with the Builder. Provisioning stays the one path for retained Projects.
- [ADR 0155](0155-the-orchestration-spec-declares-how-agents-and-subagents-work.md): the Model Fallback defaults and the Work on Issues Template leave the Orchestration Spec. `models.builder` stays section-level.

## Rejected alternatives

- **Keep Model Fallback as a Factory Settings feature without the Builder.** Its enrollment, thread picker and recovery status have no entry point outside the Builder, so the section would have no operator surface. ADR 0225 rejected the same arrangement for Automations and Testing.
- **Drop an explicit list of Builder-only tables, starting with `enrollments`.** The agent decision recorded on #727 assumed this. `enrollments` is a per-sandbox file, no `factory.db` table is Builder-only, and `apps` is read by the retained Projects launcher.
- **Delete running Builder Workspaces on upgrade.** [ADR 0129](0129-removing-a-builder-workspace-settles-its-thread.md) settles a removed workspace and never deletes its repository, worktree, branch or T3 Project. The operator chose settlement.
- **Keep a Builder page at `/`.** Operator decision 1 redirects `/` to `/sandboxes`.

## Consequences

- The Factory Dashboard has no Builder tab. `/` redirects to `/sandboxes`, and Setup links there.
- The Factory Backend serves no Model Fallback or Builder routes, and new sandboxes get no Model Fallback runtime.
- `factory.db` keeps every table after the upgrade. Builder Workspace rows stay inert in `apps`.
- Running Builder Workspaces end through the settlement command before the upgrade, with their repositories, worktrees and T3 Projects intact.
- The guides, readme, system map and Glossary are updated by the later #727 slices. This ADR does not change them.
- #411 is unaffected. `models.builder` keeps its section-level behavior, and the Orchestration models editor and Settings Export schema v4 remain open there.

## Amendment: Retire models.builder (2026-12-27)

**Status**: Accepted and implemented under #1038 Slice B; supersedes decision 4 and the `models.builder` retention sentences in the Amended and superseded records and Consequences. #1025 removed the Projects integration launcher, #1038 Slice A moved the settings sections, and the system cleanup in #1028, #1032, and #1038 Slice A left no remaining consumer.

`models.builder`, `BuilderModel`, `BuilderOption`, `BuilderCatalog`, the Builder default factories, and the builder-catalog launch plumbing are removed. `models.writing` is the only model catalog; Settings Export schema version 5 carries only its delta (ADR 0235 Builder catalog retirement amendment; ADR 0132 schema v5 amendment). Stored `models` records and `models.builder` input are dropped or ignored on read, save, and import. Factory App payloads and records no longer default `provider`, `model`, or `thought_level` from the spec catalog: the retained launch plumbing keeps explicit values and treats missing fields as unset. The backend serves no `/api/models` Builder catalog route, and the dashboard loads no Builder model catalog.

## Amendment: Dashboard callers (2026-12-29)

**Status**: Accepted as a routine engineering decision under [ADR 0236](0236-routine-engineering-decisions-belong-to-agents.md) (#727 option A); implementation pending in #1096. For the Factory Dashboard, this supersedes decision 3's `openFactoryApp` and `requestRelaunch` callers.

Decision 3 keeps the `integration_apps` open and relaunch flow for the Projects integration launcher. Its two dashboard callers, `openFactoryApp` and `requestRelaunch`, each had one production caller: the Projects page (`projects-page.tsx`). [ADR 0246](0246-remove-project-adoption-and-factory-feature-ownership.md) decision 1 removed that page with #1025 (commit `fabdf5dc`), so the callers have no reader left.

- **Dashboard (#727 option A):** remove the dead dashboard callers, their tests, and the dashboard code whose only callers are gone. This is a routine engineering decision under ADR 0236, and it changes no backend route.
- **Backend (option B, reserved):** the `POST /api/apps/{app_id}/open` and `POST /api/apps/{app_id}/relaunch` routes stay. Removing them amends decision 3 and is reserved to the operator.

No other decision text changes, and the 2026-12-27 amendment still stands.
