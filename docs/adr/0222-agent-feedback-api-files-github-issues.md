# The Agent Feedback API Files GitHub Issues Directly

**Status**: Accepted (operator decision, 2026-12-19; supersedes [ADR 0216](0216-agent-feedback-reports-are-submitted-through-a-sandbox-credential.md) and preserves the `agent-feedback` credential action added to [ADR 0194](0194-sandbox-access-is-repository-scoped.md) decision 2 by ADR 0216). **Amended 2026-12-20**: issue creation requests only the report's `bug` or `enhancement` label when it exists; `needs-triage` is no longer applied because an AI agent evaluates issues while selecting work. Amended by [ADR 0242](0242-complete-live-verification-deploys-and-verifies.md) for verification findings. **Amended by**: [ADR 0246](0246-remove-project-adoption-and-factory-feature-ownership.md) — App Template source is project-owned, removed adoption/feature/Vercel-hosting behavior is superseded, and repository environment records remain. **Amended by** [ADR 0252](0252-merge-complete-live-verification-into-complete-pending-work.md): `complete-pending-work` files findings in both modes.

Agents working in Development Sandboxes report problems and improvement proposals about the factory. ADR 0216 stored those reports in `factory.db` and gave the operator a separate Agent Feedback Inbox to triage and delete them. That made the factory database and dashboard a second issue tracker. GitHub issues are the record operators already use, so the Agent Feedback API now creates GitHub issues directly and the local report store, Inbox and triage routes are removed.

## Decisions

1. **The Agent Feedback API files issues on the factory repository.** `POST /api/agent-feedback/submissions` validates and secret-screens the batch, then creates one GitHub issue per report through the existing Factory GitHub Organization Connection and `IssueGitHub` creation seam. The target is the factory repository named by `distribution.repository` in `app-template/features.json`, not a report's `target_repository`. The issue title is the report title; the body carries the report fields and provenance; a problem report uses the `bug` label and an improvement proposal uses `enhancement` when that label exists on the repository.

2. **The API name and credential action stay.** The route remains `POST /api/agent-feedback/submissions`, the sandbox credential action remains `agent-feedback`, and the shared skill remains `agent-feedback`. The Agent Feedback API is the API an agent calls to create GitHub issues when it finds issues or improvements. A repository launch still receives `project-records` and `agent-feedback`; a standalone launch receives the feedback-only credential, preserving the path exception of ADR 0216 and ADR 0194 decision 2.

3. **No local report store, receipts or idempotency.** The submission request drops `idempotency_key`. The response is `{"accepted": [...]}` in request order, where each created issue has `title`, `issue_number` and `issue_url`. No SQLite rows, receipts, replay checks, inbox pages, triage actions, or delete routes remain. A retry can create a duplicate GitHub issue; GitHub is the source of truth. Validation and the secret screen apply to the whole batch before any GitHub call, but GitHub issue creation is sequential and cannot roll back a partially created batch. A GitHub failure returns 502 with the already-created issue URLs in `detail.accepted`.

4. **The Agent Feedback Inbox and storage are removed.** The Factory Dashboard `/agent-feedback` route, navigation item, components, client helper, tests and the `agent_feedback_reports` and `agent_feedback_receipts` tables are removed. The old glossary terms Agent Feedback Report, Problem Report, Improvement Proposal, Agent Feedback Inbox and Agent Feedback Receipt are removed; **Agent Feedback API** is defined in the glossary instead. Operators triage, close and delete issues in GitHub.

5. **Existing rows move once, before removal.** A one-off explicit, idempotent command (`sandboxes/scripts/migrate_agent_feedback_to_github.py`) reads existing report rows, creates one issue per row with a hidden source-report marker for safe reruns, and preserves state: open rows become open issues; resolved rows become closed as completed; dismissed rows become closed as not planned; resolution notes become comments. It verifies every row has an issue URL and only then drops both legacy tables, refusing to drop them if report rows changed while it ran. Dry-run is the default; the operator-approved rollout runs it against only the Live Factory before deploying the removal.

6. **The skill and save-changes step describe issue creation.** The shared `agent-feedback` skill keeps its report fields and provenance, submits after a merge into `main`, reports each created issue URL, and treats a network error or 502 as a possibly partial creation rather than blindly resending. `save-changes` step 6 reports created issue URLs instead of receipts and does not submit an empty batch.

### Complete Pending Work verification findings (2026-12-21)

**Amended by [ADR 0242](0242-complete-live-verification-deploys-and-verifies.md)**: the separate verification skill originally filed these findings, writing no fix. [ADR 0252](0252-merge-complete-live-verification-into-complete-pending-work.md) merges it into `complete-pending-work` deploy mode, which files failed-check findings without fixing them, while default delivery mode files the bugs it finds while implementing or testing.

[ADR 0230](0230-complete-pending-work-batches-live-verification.md) adds a bounded workflow exception: at the end of a qualifying Complete Pending Work live verification phase, the orchestrator files distinct verification bugs directly in that invocation's target GitHub repository, or updates matching existing issues, even if the run merged nothing. Each issue records the live observation, any later fix, and pending live retest. The same finding is not submitted again through Agent Feedback. Other Agent Feedback keeps its post-merge submission contract; the API destination, permissions, validation, and runtime behavior are unchanged.

## Considered options

- **Keep the local report store and add a GitHub export.** Rejected. Two records would drift and the Inbox would remain code to maintain.
- **Reuse the existing Scratchpad Issue Draft publication flow.** Rejected. Issue Drafts are operator-authored and carry a local draft, markdown template, improvement model and publication reservation state; agent feedback is submitted from a sandbox in batches without an operator draft.
- **File issues on each report's target repository.** Rejected. Agent feedback is about the factory itself; the target repository is provenance, not the issue destination.
- **Keep idempotency keys and a receipt table.** Rejected for rollout speed. The operator accepted that new submissions create a duplicate when retried; only the one-off migration keeps source markers for safe reruns.
- **Make the batch atomic or queued.** Rejected. GitHub cannot transact across multiple issues, and a queue would reintroduce local state that this decision removes.

## Consequences

- A submission is not retry-safe and a batch can be partially applied. The API returns the created issue URLs, and the skill tells the agent to report the failure rather than resend blindly.
- The target repository must be reachable through the Factory GitHub Organization Connection with Issues write access. An unconfigured connection returns 503; a GitHub rejection or verification failure returns 502.
- Issue text is written by agents and is untrusted. The secret screen is a best-effort guard, not a guarantee, and GitHub issues are visible wherever the factory repository is visible.
- Existing rows were migrated from the Live Factory only: 15 open reports became issues. No staging or other `factory.db` files were migrated, and the old tables were dropped there. Receipts whose reports had been deleted hold no content and could not become issues.
- The shared `agent-feedback` skill is a Shared Agent Skill: under [ADR 0253](0253-shared-agent-skills-live-in-the-config-repository.md) it lives in `skills/` in the GitHub `config` repository and is injected on fresh launches, so changing it no longer changes the Development Sandbox environment fingerprint; a relaunch is needed before new sandboxes receive the updated instructions. Originally it changed content under `sandboxes/shared` and the environment fingerprint; a sandbox still running the old skill sends a retired `idempotency_key` field, which the strict request model refuses with 422.
- The old Inbox routes no longer exist. A sandbox credential retains the narrow `/api/agent-feedback/submissions` path exception, and operator Basic authentication can still submit reports that create issues.

## Verification

- `sandboxes/tests/test_agent_feedback_submission.py` and `test_agent_feedback_validation.py` cover direct issue creation, label selection, issue body fields, authentication, 422 validation and secret screening, max batch size, partial failures, and the absence of Agent Feedback tables.
- `sandboxes/tests/test_agent_feedback_credentials.py` and `test_feedback_credential_launch.py` cover the retained `agent-feedback` credential action, path gates and launch mints.
- `sandboxes/tests/test_migrate_agent_feedback.py` covers dry-run counting, preserving open/resolved/dismissed state and notes, idempotent reruns after a partial failure, the new-row drop guard, and table removal.
- `sandboxes/tests/test_documentation_contracts.py` keeps the control-plane route table and shared skill contract aligned. Live rollout evidence is the migrated Live Factory issues and a submission through the deployed API after relaunch.
