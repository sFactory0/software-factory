# Agent Feedback Reports Are Submitted Through a Sandbox Credential and Triaged in the Agent Feedback Inbox

**Status**: Superseded by [ADR 0222](0222-agent-feedback-api-files-github-issues.md) on 2026-12-19. Originally accepted and implemented in the repository on 2026-12-16, rollout pending the merge; it amended [ADR 0194](0194-sandbox-access-is-repository-scoped.md) decision 2 for the `agent-feedback` action only. **Amended by**: [ADR 0246](0246-remove-project-adoption-and-factory-feature-ownership.md) — App Template source is project-owned, removed adoption/feature/Vercel-hosting behavior is superseded, and repository environment records remain.

Agents working in Development Sandboxes meet problems the factory could fix, and they have ideas the factory never sees: a CLI tool missing from the environment, changes rewritten by auto-formatting, context too thin or too full, slow tests, oversized uploads, and architectural friction. Those observations were lost when the session ended. This record adds a channel for them. An agent submits an Agent Feedback Report from its sandbox, the Factory Host stores it, and the operator triages it in the Factory Dashboard.

## Decisions

1. **Two report types, one record shape.** An Agent Feedback Report is either a Problem Report (something went wrong or slowed the work) or an Improvement Proposal (a suggested change). Each report records the observation, the expected behaviour where one applies, the impact, a suspected cause kept apart from the observation, supporting evidence, and an optional recommendation. Each report also records its implementation provenance: the feature, fix, or refactor under way when the observation arose; the target repository; the branch; the source revision at observation; whether uncommitted changes were present; the pull request and merge commit when they exist; and the submitting sandbox. The sandbox identity is self-reported. The credential that authorized the submission is recorded by the server.

2. **Submission uses one new sandbox credential action.** Every Modal Development Sandbox launch and snapshot resume mints a credential that carries the `agent-feedback` action. A launch with a Target Repository also carries `project-records`. A standalone launch, which has no Target Repository, receives a feedback-only credential whose repository is stored as the empty string. The credential works only on `POST /api/agent-feedback/submissions` for this action. Every other path keeps the path gate that [ADR 0194](0194-sandbox-access-is-repository-scoped.md) defines. This amends ADR 0194 decision 2 for this action only: that decision limited the credential to `project-records` on `/api/project-records`, and a feedback-only credential has no repository to scope to.

3. **Reports persist before the submission is acknowledged.** Reports live in the Factory State Store. The feature registers its schema through `FactoryDatabase` ([ADR 0175](0175-factory-db-has-one-owner.md)) and follows the one-table-per-domain shape of [ADR 0111](0111-factory-host-backend-and-sqlite-state.md): relational columns for listing and status, and a validated JSON payload. A batch is validated in full and written in one `BEGIN IMMEDIATE` transaction that commits before the response is sent. A batch that fails any check persists nothing.

4. **Retries are idempotent, and deletion is final.** Each report carries a client-generated idempotency key, unique across the factory. A replay with the same content returns the original report id and creation time and writes nothing. Deleting a report removes its content but keeps the key as a receipt, so a retry after deletion never recreates the report. A key reused with different content is a conflict (409) and persists nothing.

5. **Operators triage and delete in the Factory Dashboard.** The Agent Feedback Inbox is operator-only, which follows `VISION.md` principle 11. A report moves from Open to Resolved or Dismissed with a required resolution note, and the operator can delete it. Operator routes refuse sandbox credentials, so a sandbox can never list, triage, or delete a report. The inbox shows three reports per page, newest first.

6. **Sandboxes learn the procedure from a Shared Agent Skill.** The `agent-feedback` skill reaches every Development Sandbox with the other Shared Agent Skills, because a project sandbox does not receive the repository-local `save-changes` skill. `save-changes` tells the agent to submit the batch after a confirmed merge into `main`, and to submit an empty batch when there is nothing to report, which confirms that the API is reachable. A failed submission is reported in the final answer. It never undoes the merge.

7. **Times are stored in UTC and shown in IST.** The API assigns `created_at` when a report first persists. The receipt and the inbox show it in the factory default timezone, `Asia/Kolkata`, labelled IST. `observed_at` is optional and records when the problem occurred.

8. **Bounds and screening.** A batch holds at most 20 reports. Request models are strict, so unknown fields are rejected. Each text field has a length limit. Text that matches the factory's secret screen is refused before anything is written.

## Considered options

- **Filing GitHub issues from the sandbox.** Rejected. Each sandbox would need a repository write credential, and raw agent text would reach the repository before an operator reads it. The operator decides what becomes an issue, and the inbox does not create issues.
- **Storing reports in the repository.** Rejected. Every observation would need a pull request, and the history would keep raw text.
- **A separate credential type for feedback.** Rejected. It would duplicate the store, the revocation route, and the path gate that the sandbox credential already has.
- **Recording the sandbox in the credential table.** Rejected for now. Standalone credentials have no repository, and the sandbox name is provenance rather than authority, so the credential id is the authority.

## Consequences

- The `agent-feedback` skill is a Shared Agent Skill: under [ADR 0253](0253-shared-agent-skills-live-in-the-config-repository.md) it lives in `skills/` in the GitHub `config` repository and is injected on fresh launches, so changing it no longer changes the Development Sandbox environment fingerprint. Originally it lived under `sandboxes/shared` and was baked into the image, so a change required the Development Sandbox Environment Image workflow before OpenShell and Docker launches could use it ([ADR 0201](0201-one-published-environment-image-for-all-development-sandboxes.md)).
- A sandbox launched or resumed before this change holds a credential without `agent-feedback`. Its submissions get 403 until it is relaunched or resumed, and the skill tells the agent to report that failure.
- Only Modal Development Sandboxes mint the credential in this change. OpenShell and Docker sandboxes receive neither `FACTORY_API_URL` nor `FACTORY_API_TOKEN`, so their agents report the submission as not submitted until those backends are extended.
- A feedback-only credential has no repository, so the exact owner/repository rule of ADR 0194 decision 3 does not apply to it. It carries no Factory-scoped privilege.
- Report text is written by agents and is untrusted. The dashboard renders it as escaped text only. The secret screen is a best-effort guard, not a guarantee, so operators treat report text as data.
- The API has no rate limit. Revoking the credential with `DELETE /api/sandbox-credentials/{id}` stops that sandbox's submissions.
- `sandbox_id` is self-reported provenance read from `/etc/factory/workstation.json`. The credential id is the authority.
- The IST label follows the factory default timezone. Changing that default changes the label, so the receipt and the inbox must change with it.
- There is no retention policy. Operators delete reports.

## Verification

Backend and submission contract: `sandboxes/tests/test_agent_feedback_credentials.py`, `test_agent_feedback_submission.py`, `test_agent_feedback_validation.py`, and `test_agent_feedback_operator.py` (feedback-only credentials, atomic batches, idempotency, IST receipts, pagination, triage, deletion, and the secret screen). Launch: `sandboxes/tests/test_feedback_credential_launch.py`. Documentation contracts: `sandboxes/tests/test_documentation_contracts.py` (route rows and the shared skill contract). Dashboard: `dashboard/apps/web/tests/agent-feedback-helpers.test.ts` and `dashboard/apps/web/tests/agent-feedback-page.test.ts`. Live evidence, a Development Sandbox submitting to a Factory Host after a relaunch, is rollout evidence and not a substitute for these tests.
