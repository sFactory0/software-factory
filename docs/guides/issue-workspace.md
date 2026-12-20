# Issue Workspace

The Issue Workspace is the Factory Dashboard page for one GitHub Issue. It keeps the dashboard context that a direct GitHub link loses: the Issue's dependency picture, a durable verification session against current `main`, saved clarification, and reviewed Close, Update, and Implement actions.

This guide describes the operator workflow. The architectural decisions are recorded in [ADR 0170](../adr/0170-issue-verification-sessions-precede-reviewed-actions.md), with extensions to [ADR 0147](../adr/0147-automation-tasks-outlive-their-authoring-sandboxes.md), [ADR 0155](../adr/0155-the-orchestration-spec-declares-how-agents-and-subagents-work.md), [ADR 0160](../adr/0160-manually-selected-github-issues-drive-automation-runs.md), and [ADR 0164](../adr/0164-manually-refreshed-issue-dependency-graph.md), and [ADR 0176](../adr/0176-one-issues-browser-and-shared-repository-settings.md). The accepted execution-location, committed-artifact-bundle, cleanup, survival-flag, Resume/Restart, and Verification Session Restart contract is recorded in [ADR 0224](../adr/0224-automation-execution-location-and-committed-artifact-bundles.md); the current workflow executes on the Factory Host until the remaining execution-location slices land.

## Open an Issue page

The page URL is stable and shareable:

```text
/automations/issues/<number>?repo=<owner/name>
```

For example, `/automations/issues/42?repo=acme/widgets`. The query carries the repository so the same page can be reopened directly.

Every node in the **Dependencies** view opens this internal page, including open Issues, closed context nodes, and cross-repository blockers. Dependency links inside the page also open internal issue pages. **Open on GitHub** is a secondary action in the page header. If the Issue or its repository is unavailable, inaccessible, or no longer readable, the page shows an in-dashboard error with an optional GitHub link; it never redirects automatically.

**Back to Issues** returns to `/automations?repo=<owner/name>` and restores the originating repository's retained Issues snapshot.

## Read an Issue and understand freshness

The page shows the repository, Issue number, title, open/closed state, labels, full Markdown description, and recorded `Blocked by` and `Blocking` context. Dependency context is GitHub's native blocking relationship, not prose inferred from the description. If the dependency read fails, the Issue itself still renders with a dependency warning.

Two freshness readings are separate:

- **Issue read** is the time the page last read this Issue. **Refresh issue** re-reads only this Issue and its direct dependency context.
- **Issues snapshot** is the last successful manual **Refresh Issues** on the Issues page.

Opening or refreshing the Issue page does **not** refresh the retained Issues snapshot. It stays a retained snapshot until an operator explicitly refreshes it. Closing or updating an Issue through its page also does not make the snapshot claim to be current.

For the List and Dependencies views, repository settings, and Saved tasks, see [Automations and the Factory Dashboard](../guides/control-plane.md) and the [Factory Dashboard README](https://github.com/YoungMahesh/software-factory/blob/main/dashboard/README.md#automations).

## Review issue

Verification is analysis only. It does not edit the Issue, close it, create a pull request, or start implementation.

1. Choose a **Provider**, **Sign-in**, **model**, and supported reasoning option. The choices come from the same model catalog and saved Sign-ins used by Automation Runs.
2. Select **Review issue**. The Factory Host resolves the latest remote `main`, clones the repository's bare cache if it does not exist, fetches it if it does, and creates an isolated checkout at the resolved commit. It never substitutes an automation branch, the repository default branch, or an old workspace.
3. The page records and displays the exact **main commit** and **Issue version**. The Issue version is a fingerprint of the reviewed title, body, and labels. The baseline stays fixed for the session.
4. When analysis completes, the page shows the agent's recommendation (`valid`, `close`, or `update`), a summary, and evidence that references real files or code excerpts.

A missing repository, an unavailable `main`, or a missing repository dependency setup produces a visible preparation failure with the failed stage. The page does not silently review other code. If the selected Sign-in is unavailable or its quota is blocked, the session pauses for a decision instead of substituting another model.

## Answer questions and challenge findings

When the agent needs a decision, it opens a **Questions** round backed by a Verification Round. Each question displays a concrete recommended answer.

- **Yes** accepts the displayed recommendation exactly. It does not store a generic "yes".
- **Custom Answer** records your own nonempty text, including disagreement.

**Submit answers** is disabled until every pending question in the current round has an answer. The backend enforces the same rule, so an incomplete round cannot advance even if the button is bypassed. A submitted round is append-only: earlier questions, recommendations, answers, findings, and evidence remain visible in **Questions** history after later rounds.

Submission continues the same session and checkout, then produces revised findings and any genuinely necessary follow-up questions. Reloading the page or returning later restores the pending round and saved history. Repeated clicks cannot advance the session twice.

When findings are ready, you can also **ask the agent a question or challenge a finding**. The agent replies in the same session and may open another round. An operator question does not restart verification from a new baseline.

## Review Close and Update proposals

Reviewed actions become available when findings are ready and no question round is pending. Nothing is applied until you explicitly confirm.

- **Close issue** shows the exact closing explanation. Confirming posts that explanation and closes the Issue. A retry reuses the same comment marker and reconciles instead of posting a second comment.
- **Update issue** shows the exact reviewed title and body diff. Confirming applies only those changed fields; labels and other GitHub fields are not changed.

Immediately before applying either action, the backend re-reads the Issue and re-resolves remote `main`. If the Issue fingerprint or main commit differs from the reviewed session, the action is refused, the session is marked stale, and nothing is applied. Run **Review issue** again and review new findings before retrying.

Each attempt has a durable **action receipt**. A `needs_verification` receipt means GitHub could not confirm the result; inspect the Issue before retrying. The receipt is saved even when the page shows an error, and a retry reconciles the prior attempt before repeating a mutation.

## Implement an Issue

Implementation is an explicit action, separate from verification. It is available from a ready session with no pending question round, even when the agent recommended closing or updating the Issue. The recommendation never decides for you.

Select **Implement** to reveal the implementation form:

1. Choose an **Orchestrator Model** and a **Subagent Model**. Each requires a supported Provider, Sign-in, model, and reasoning option. The verification model prefills the orchestrator choice and remains editable; you may use the same or different Providers for the two roles.
2. Optionally add an implementation brief for instructions beyond the reviewed findings and answers.
3. **Start implementation** stays disabled until both role selections are valid. The selected models and options are saved with the run and do not change Factory Settings or the shared Orchestration Spec defaults.

Implementation does **not** require the `ready-for-agent` label. It does preserve every other guard: the Issue must be open, its native blockers must be verified and resolved, the repository runtime must be ready with at least one required check, the atomic per-Issue claim must be available, no active run may exist for the Issue, and no automation pull request may already be open. A changed Issue version or main commit blocks dispatch until review is refreshed. This is the only Issue implementation path; `ready-for-agent` only filters the Issues List.

The run's orchestrator plans and manages T3 subagents. Every direct T3 child, including discovery and review work, must use the selected Subagent Model and options. A provider-native subagent or a mismatched child is rejected; the run pauses rather than substituting another model or fallback. An unavailable or quota-blocked selected role also pauses for an operator decision with the work preserved.

Verification and implementation use the same shared `repo-bootstrap` declaration for repository dependencies that Development Sandboxes use, and the Automation Runtime image declares the same Node, pnpm, Python, and bootstrap tool versions as the shared image. Development Sandbox startup always installs Node dependencies and keeps Python `.venv`/`requirements.txt` installation gated on `--modal` (`ENABLE_MODAL=1`), as [ADR 0006](../adr/0006-opt-in-modal-development-tooling-in-sandboxes.md) requires; a gated install failure aborts startup. Host verification explicitly requests the Python part of the shared plan with `repo-bootstrap --directory /workspace --include python`. This is development-tooling and dependency-setup parity, not a claim that the host container equals every optional VM or desktop sandbox service.

## Follow progress and answer implementation questions

The page shows durable progress, including queued, preparing, implementing, awaiting input, checking, publishing, and terminal states. It also shows the plan and subtask states, the selected models, logs, errors, the failed stage, and publication receipts.

If the implementation asks a question, the page opens **Implementation questions** with the options and a free-text answer. Sending the answer continues the same run and workspace; it does not restart verification or create a second run. You can leave the page and return later: host work continues independently of the browser.

Progress reads come from saved Factory state. A progress read failure shows **Progress could not be refreshed** with the last known state; that is a transport problem, not a confirmed run failure. A confirmed failure shows its error and failed stage.

## Checks, pull request, and completion comment

After the orchestrator integrates the plan, the host runs the repository's declared **required checks** in the runtime and records each command, its source, and exit code. These checks are owned by the repository, not by the coding agent: configure them as a JSON list of argv arrays (for example `[["pytest", "-q"], ["pnpm", "lint"]]`) under **Repository settings → Advanced runtime tools → Required verification checks**. The agent's `verification_commands` are not used for an Issue-page run, so a passing `[["true"]]` cannot bypass a failing declared check.

If the repository has no declared required checks, **Implement** is blocked with an actionable error and the publication gate also refuses to create a pull request. Add at least one required check and save the repository settings before implementing. Only passing declared checks permit the trusted publisher to push a branch and create one pull request. The coding agent does not publish, merge, deploy, or edit GitHub itself.

The prompt instructs the agent to commit its completed work. Only commits reachable from `HEAD` relative to the run's base commit are bundled: uncommitted tracked edits are not auto-committed, and untracked files are never included. If the committed change touches an explicit credential path (for example a `.env` file other than `.env.example`, `.git/env-vault`, or a provider credential profile directory), bundle creation fails with a named safe error and nothing is published. Valid bundle bytes and safe metadata (base, head, size, SHA-256, and run identity) are transferred to the host-side run artifact directory `.data/automations/runs/<id>/artifacts/`; host publication validates that artifact and rechecks its changed paths before creating a PR or completion comment. A missing base or `HEAD`, or an empty committed difference, produces an honest failure or No change outcome without publication.

For an issue-page run, publication also posts one completion comment on the Issue containing the implementation summary, check results, and PR link. The Issue stays open: the PR body uses `Refs #<n>`, not `Closes #<n>`, so closure follows the PR's eventual merge. The page reports success with the PR link only after both the PR and the completion comment are confirmed.

Publication is recoverable:

- If required checks fail, no PR is created and the page shows the failed check.
- If PR publication is uncertain, the host reconciles before retrying and does not create a duplicate.
- If the PR exists but the completion comment cannot be confirmed, the run becomes **Partial completion**, retains the PR link and failed stage, and offers **Resume completion comment**.
- Resume posts only the missing comment. It never reruns implementation and never creates another PR or comment.

## Recover from interruption, lost artifacts, or a stopped runtime

Runs and verification sessions persist `checkout_survived`, `conversation_survived`, host artifact references (`artifact_path`, `artifact_head`), and an `abandoned_at` marker where runtime resources were lost or marked abandoned. Stored records from before these fields existed still load with unknown (`not checked`) survival state. Normal completion or cancellation keeps host run artifacts and survival metadata; cleanup stops or removes only that automation's own runtime processes, checkout, or T3 thread, or marks only those automation-owned resources abandoned, leaving operator work and any shared sandbox untouched. Automation cleanup never deletes host run artifacts or operator-owned work.

**Resume** on an implementation run (or `POST /api/automation-runs/<id>/resume`) first verifies the recorded execution location and sandbox identity/profile when applicable, the automation checkout/worktree at its recorded base, and the T3 thread. If every check succeeds it queues a continuation under the same publication identity. If any check fails, no continuation is claimed or queued: the run is reported **Interrupted** with the verification reasons and persisted survival flags, and the page shows the failure and an explicit **Restart** control. **Restart** (`POST /api/automation-runs/<id>/restart`) rebuilds the checkout from the preserved host committed bundle (validated through the same committed-only artifact plumbing) or the recorded base when no committed bundle exists, keeps publication identity, branch markers, PR/comment receipts, and idempotent publication, and never duplicates a PR or comment. Comment-only partial recovery still posts only the missing completion comment.

**Restart** on an Issue Verification Session (`POST /api/issue-workspace/sessions/<id>/restart` and the **Restart verification** button) preserves the same session identity, recorded main baseline, and round history when the host baseline cache can rebuild the recorded commit, recreating the runtime, T3 thread, and checkout honestly. When the recorded baseline cannot be rebuilt, it creates an honest new session that records `previous_session_id` and `history_lost` with a lost-history error instead of pretending the old artifacts survived; old rounds and findings are not carried into that new session. Existing reconnection, `needs_decision`, question-round, and reviewed-action freshness guards remain in force. The page surfaces lost-history notices and the survival state of the current run or session.

## What remains manual

- **PR merge** is always a human review action. Publication does not merge, deploy, or close the Issue.
- **Refresh Issues** is always manual. Issue reads, review, and reviewed actions do not refresh the retained Issues snapshot.
- `ready-for-agent` is a List filter and review aid, not a second execution authorization.
- **Production rollout** of the Factory Backend, dashboard, and Automation Runtime image remains an operator deployment step.

## Verification evidence and limits

The delivered workflow is verified with scripted GitHub, T3, Provider, and Docker collaborators, real temporary SQLite databases, and real temporary git repositories with a controlled remote. The tests cover the authenticated HTTP routes, graph navigation, latest-main clone/fetch and stale-baseline protection, complete-round and duplicate-submission semantics, operator questions, reviewed Close/Update freshness, run-scoped model enforcement, implementation guards, repository-owned checks (passing, failing, agent-command bypass, and missing declaration), committed-only artifact bundles (untracked and credential-path exclusion or refusal, host-side metadata validation, missing-commit and empty-difference behavior), PR and completion-comment receipts, ambiguous-push resume identity (one branch, one PR, one receipt), partial recovery, survival-flag/artifact persistence across store reopen, verified Resume vs lost-artifact reporting, explicit Restart checkout reconstruction from host bundle/base, completion/cancellation cleanup retaining host artifacts and operator work, Issue Verification Session Restart preserving identity/rounds when restorable and creating an honest lost-history session otherwise, and restart durability. Repository checks also pin the T3 protocol with fixture Providers and the shared tooling declarations. A Docker-gated integration test uses the actual Automation Runtime image to run `repo-bootstrap` and the pnpm/npm/uv/repo-bootstrap preflight when Docker and the image are available; it skips honestly otherwise. Dashboard domain tests, typecheck, and lint cover the rendered issue-page and recovery states.

The browser workflow is a manual check, not CI: `pnpm --dir dashboard/apps/web verify:issue-workspace --browser /path/to/chromium`. It starts an isolated local dashboard with synthetic responses and exercises desktop and mobile states. Add `--screenshots /path/to/output` to retain the images manually.

The live automation E2E is also a manual check, not CI: `pnpm --dir dashboard/apps/web verify:automation-e2e --browser /path/to/chromium`. It starts an isolated Local Factory with its own temporary data directory and automation worker, then drives one real Issue through **Refresh Issues**, **Review issue**, question answers, and **Implement** in Chromium. The run requires live GitHub access (`GH_TOKEN` or `GITHUB_TOKEN`), a verified `OPENCODE_GO_API_KEY`, Docker, the factory automation base image, and a reusable fixture repository (default `$GH_ORG_NAME/automation-e2e-fixture`, configurable with `--repo`). It creates a unique Issue, requires one PR and one completion comment, asserts the repository-owned check passed, independently runs the fixture's `unittest` check against the PR branch, inspects T3's child-run state to prove OpenCode Go · DeepSeek V4.1 Flash `max` delegated work, and reloads the Issue page to confirm the publication persisted. On success it closes the test Issue and PR and deletes the branch; on failure it keeps the state directory, screenshots, Issue, and PR as evidence. Add `--screenshots /path/to/output` to retain the images, `--keep-artifacts` to leave the GitHub artifacts, and `--create-fixture`/`--reset-fixture` to manage a missing or altered fixture repository.

These checks do **not** establish a production Factory Host restart, hosted Docker/T3 execution, live Modal sandbox artifact transfer, or live lost-sandbox recovery. The synthetic browser check uses fixture responses and does not contact GitHub. Any live verification must use disposable authorized resources and be reported separately.

## Related API routes

The authenticated Factory Backend routes are listed in the [Factory Backend API reference](control-plane.md#api-routes). The issue-workspace routes cover Issue detail, session creation and reads, round answers, operator questions, reviewed actions, implementation dispatch, progress, and explicit Restart.
