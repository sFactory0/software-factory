"""Automation use cases and repository-scoped registration authorization."""

from __future__ import annotations

import re
import uuid
from typing import Callable, get_args

from ._models import (
    Readiness,
    Run,
    RunStatus,
    TERMINAL,
    Task,
    TaskCreate,
    TaskUpdate,
    now_iso,
    resolve_catalog_repository,
)
from ._scheduler import next_run_at
from ._store import AutomationConflict, AutomationStore

_SANDBOX_REF_RE = re.compile(
    r"(?:^|[\s(\[\"'`@])((?:file://|~/|/(?:root|home|tmp|var/tmp)/)[^\s)\"'`]+)"
)


def _validate_sandbox_references(text: str, files: dict[str, str]) -> None:
    for match in _SANDBOX_REF_RE.finditer(text or ""):
        ref = match.group(1)
        if any(ref == f"/state/task-inputs/{name}" for name in files):
            continue
        raise ValueError(
            f"Task instructions reference authoring-sandbox path {ref!r}; bundle supporting files in `files` "
            "and reference them under `/state/task-inputs/` instead"
        )


class AutomationService:
    """Coordinates validation and durable state; runtime callbacks are deliberately fail-closed."""

    def __init__(
        self,
        store: AutomationStore,
        *,
        repo_catalog=None,
        allowed_org: str | None = None,
        checker: Callable | None = None,
        executor: Callable | None = None,
        sign_in_ready: Callable[[str, str], bool] | None = None,
        model_catalog: Callable[[], list[dict]] | None = None,
        github=None,
    ):
        self.store, self.repo_catalog, self.allowed_org = (
            store,
            repo_catalog,
            allowed_org,
        )
        self.checker, self.executor, self.sign_in_ready = (
            checker,
            executor,
            sign_in_ready,
        )
        self.model_catalog = model_catalog
        self.github = github

    def catalog_repository(self, raw: str) -> tuple[str, str]:
        return resolve_catalog_repository(
            self.repo_catalog, raw, allowed_org=self.allowed_org
        )

    def repository_settings(self, raw: str) -> dict:
        repo, _ = self.catalog_repository(raw)
        task = self.store.repository_task(repo)
        return {"repo": repo, "task": task}

    def save_repository_settings(self, payload: TaskCreate) -> dict:
        data = self._fields(payload)
        current = self.store.repository_task(data["repo"])
        task = Task(id=current.id if current else uuid.uuid4().hex, **data)
        saved = self.store.save_repository_task(task)
        return {"repo": saved.repo, "task": saved}

    def list_automation_issues(self, raw_repo: str, cursor: str | None = None) -> dict:
        repo, branch = self.catalog_repository(raw_repo)
        if self.github is None:
            raise ValueError("GitHub issue access is not configured")
        task = self.store.repository_task(repo) or Task(
            id="inbox-read", name="Issue inbox", repo=repo, branch=branch
        )
        page = self.github.list_ready_issues(task, cursor)
        for issue in page["issues"]:
            run, _proposal = self.store.issue_run_state(repo, issue.number)
            if run:
                issue.status, issue.run_id, issue.pr_url = (
                    run.status,
                    run.id,
                    run.pr_url,
                )
        return {"repo": repo, **page}

    def issue_dependency_graph(self, raw_repo: str) -> dict:
        """Read the retained graph; this never contacts GitHub."""
        repo, _ = self.catalog_repository(raw_repo)
        return {"repo": repo, "graph": self.store.get_issue_graph(repo)}

    def refresh_issue_dependency_graph(self, raw_repo: str) -> dict:
        """Fetch a complete graph before replacing the saved snapshot."""
        repo, branch = self.catalog_repository(raw_repo)
        if self.github is None:
            raise ValueError("GitHub issue access is not configured")
        task = self.store.repository_task(repo) or Task(
            id="graph-read", name="Issue dependency graph", repo=repo, branch=branch
        )
        graph = self.github.issue_dependency_graph(task)
        self.store.save_issue_graph(graph)
        return {"repo": repo, "graph": graph}

    def run_automation_issue(
        self, raw_repo: str, number: int, fingerprint: str
    ) -> dict:
        repo, _ = self.catalog_repository(raw_repo)
        task = self.store.repository_task(repo)
        if task is None:
            raise ValueError(
                "Save automation settings for this repository before running an issue"
            )
        self._validate_actionable(task)
        if self.github is None:
            raise ValueError("GitHub issue access is not configured")
        issue = self.github.issue_snapshot(task, number)
        if issue.status != "ready":
            return {
                "status": "blocked",
                "issue": issue,
                "run": None,
                "detail": "Issue is closed, missing ready-for-agent, has unresolved blockers, or its blockers could not be verified",
            }
        existing, _proposal = self.store.issue_run_state(repo, number)
        if existing:
            issue.status, issue.run_id, issue.pr_url = (
                existing.status,
                existing.id,
                existing.pr_url,
            )
            return {
                "status": "existing",
                "issue": issue,
                "run": existing,
                "detail": "An automation run already exists for this issue",
            }
        try:
            guarded = self.github.open_pr_guard(task, issue=issue)
        except Exception:
            issue.status = "blocked"
            return {
                "status": "blocked",
                "issue": issue,
                "run": None,
                "detail": "Could not verify whether an automation pull request is already open",
            }
        if guarded:
            issue.status = (
                "needs_verification" if guarded == "needs_verification" else "pr_open"
            )
            issue.pr_url = None if guarded == "needs_verification" else guarded
            detail = (
                "Could not reconcile the existing automation pull request"
                if guarded == "needs_verification"
                else "An automation pull request is already open for this issue"
            )
            return {"status": "existing", "issue": issue, "run": None, "detail": detail}
        if fingerprint != issue.fingerprint:
            return {
                "status": "review_required",
                "issue": issue,
                "run": None,
                "detail": "Issue specification changed; review the updated title, body, and labels before running",
            }
        run, existing, proposal = self.store.claim_issue_run(task, issue)
        if existing:
            issue.status, issue.run_id, issue.pr_url = (
                existing.status,
                existing.id,
                existing.pr_url,
            )
            return {
                "status": "existing",
                "issue": issue,
                "run": existing,
                "detail": "An automation run already exists for this issue",
            }
        if proposal:
            issue.status, issue.pr_url = "pr_open", proposal["pr_url"]
            return {
                "status": "existing",
                "issue": issue,
                "run": None,
                "detail": "An automation pull request was recorded while this run was being checked",
            }
        issue.status, issue.run_id = "queued", run.id
        return {"status": "queued", "issue": issue, "run": run, "detail": None}

    def _fields(self, payload: TaskCreate | TaskUpdate) -> dict:
        data = payload.model_dump(exclude={"expected_revision"})
        repo, default_branch = self.catalog_repository(data["repo"])
        data["repo"] = repo
        data["branch"] = data.get("branch") or default_branch
        files = data.get("files", {})
        _validate_sandbox_references(data.get("skill", ""), files)
        _validate_sandbox_references(data.get("prompt", ""), files)
        return data

    def create(self, payload: TaskCreate) -> Task:
        task = Task(id=uuid.uuid4().hex, **self._fields(payload))
        return self.store.create_task(task)

    def update(self, task_id: str, payload: TaskUpdate) -> Task:
        current = self.store.get_task(task_id)
        if current is None:
            raise KeyError(task_id)
        data = self._fields(payload)
        candidate = Task.model_validate({**current.model_dump(), **data})
        return self.store.save_task(candidate, payload.expected_revision)

    def get(self, task_id: str) -> Task:
        task = self.store.get_task(task_id)
        if task is None:
            raise KeyError(task_id)
        return task

    def list(self) -> dict:
        tasks = self.store.list_tasks()
        recent = self.store.list_runs()
        active = self.store.list_runs_by_status(
            tuple(status for status in get_args(RunStatus) if status not in TERMINAL)
        )
        runs = {run.id: run for run in [*recent, *active]}
        return {
            "tasks": tasks,
            "runs": [
                run.model_dump(exclude={"orchestration"}) for run in runs.values()
            ],
            "next_runs": {
                task.id: next_run_at(task, store=self.store) for task in tasks
            },
            "models": self.model_catalog()
            if self.model_catalog is not None
            else self._default_model_catalog(),
        }

    @staticmethod
    def _default_model_catalog() -> list[dict]:
        from sandbox.agent_config._core import load_default

        return load_default()["t3"]["models"]

    def list_credentials(self) -> list[dict]:
        return self.store.list_credentials()

    def issue_credential(self, raw_repositories: list[str]) -> dict:
        repositories: list[str] = []
        for raw in raw_repositories:
            repo, _ = self.catalog_repository(raw)
            if repo not in repositories:
                repositories.append(repo)
        if not repositories:
            raise ValueError("Select at least one catalog repository")
        credential_id, secret = self.store.issue_credential(repositories)
        return {"id": credential_id, "credential": secret, "repositories": repositories}

    def revoke_credential(self, credential_id: str) -> None:
        self.store.revoke_credential(credential_id)

    def verify_credential(self, credential_id: str, token: str) -> set[str] | None:
        return self.store.verify_credential(credential_id, token)

    def check(self, task_id: str) -> Task:
        task = self.get(task_id)
        digest = None
        if self.checker is None:
            result = Readiness(
                ready=False, detail="Runtime checker is not configured", checks=[]
            )
        else:
            checked = self.checker(task.model_copy(deep=True))
            if isinstance(checked, dict) and checked.get("queued"):
                # The queue atomically invalidates readiness before making work visible.
                # Never overwrite a fast worker's completed result with our old snapshot.
                current = self.get(task_id)
                if current.revision != task.revision:
                    raise AutomationConflict(
                        "Task revision changed during runtime check"
                    )
                return current
            if isinstance(checked, dict) and "readiness" in checked:
                result = Readiness.model_validate(checked["readiness"])
                digest = checked.get("image_digest")
            else:
                result = Readiness.model_validate(checked)
        if result.ready and not digest:
            result = result.model_copy(
                update={
                    "ready": False,
                    "detail": "Runtime checker did not return a pinned image digest",
                }
            )
        return self.store.set_task(
            Task.model_validate(
                {
                    **task.model_dump(),
                    "readiness": result.model_dump(),
                    "image_digest": digest,
                }
            )
        )

    def enable(self, task_id: str, enabled: bool) -> Task:
        task = self.get(task_id)
        if enabled:
            self._validate_actionable(task)
        return self.store.set_task(
            Task.model_validate({**task.model_dump(), "enabled": enabled})
        )

    def run_now(self, task_id: str) -> Run:
        task = self.get(task_id)
        self._validate_actionable(task)
        return self.store.create_run(task, "manual")

    def _validate_actionable(self, task: Task) -> None:
        if not task.prompt.strip():
            raise ValueError(
                "Configure a non-empty prompt before activation or running"
            )
        if not task.readiness.ready or not task.image_digest:
            raise ValueError(
                "Task revision must pass runtime checks and pin an image digest before activation or running"
            )
        if not task.models or any(
            not model.model.strip() or not model.sign_in_id.strip()
            for model in task.models
        ):
            raise ValueError(
                "Configure at least one Provider/model selection with a Sign-in before activation or running"
            )
        if self.sign_in_ready is None or any(
            not self.sign_in_ready(model.provider, model.sign_in_id)
            for model in task.models
        ):
            raise ValueError(
                "Every configured Provider Sign-in must be verified before activation or running"
            )

    def cancel(self, run_id: str) -> Run:
        run = self._run(run_id)
        if run.status not in {
            "queued",
            "awaiting_input",
            "preparing",
            "running",
            "checking",
            "publishing",
            "cancel_requested",
        }:
            return run
        if run.status in {"queued", "awaiting_input"}:
            return self.store.update_run(
                run_id, status="cancelled", finished_at=now_iso()
            )
        if run.status == "cancel_requested":
            return run
        return self.store.update_run(run_id, status="cancel_requested")

    def resume(self, run_id: str) -> Run:
        run = self._run(run_id)
        if run.status not in (
            "quota_blocked",
            "interrupted",
            "failed",
            "timed_out",
            "needs_verification",
        ):
            raise ValueError(f"Run in {run.status} state cannot be resumed")
        if (
            run.status in ("failed", "timed_out")
            and not run.base_commit
            and not self.store.get_receipt(run_id)
        ):
            raise ValueError(
                f"Run in {run.status} state has no preserved workspace or publication receipt to resume"
            )
        snapshot = self.store.get_run_snapshot(run_id)
        if snapshot is None:
            raise KeyError(run_id)
        if run.issue is not None:
            if self.github is None:
                raise ValueError(
                    "GitHub issue access is unavailable; the issue run cannot be resumed safely"
                )
            current_issue = self.github.issue_snapshot(snapshot, run.issue.number)
            if current_issue.status != "ready":
                raise ValueError(
                    "The selected issue is no longer ready; review its blockers and ready-for-agent label"
                )
            if current_issue.fingerprint != run.issue.fingerprint:
                raise ValueError(
                    "Issue specification changed; review the updated issue and start a new run"
                )
            guarded = self.github.open_pr_guard(snapshot, issue=current_issue)
            if guarded:
                raise ValueError(
                    "An existing automation pull request must be reconciled before resuming this issue"
                )
            resumed, existing, proposal = self.store.claim_issue_run(
                snapshot, current_issue, source="resume", resume_of=run_id
            )
            if existing:
                return existing
            if proposal:
                raise ValueError(
                    "An automation pull request is already open for this issue"
                )
            return resumed
        return self.store.create_run(snapshot, "resume", resume_of=run_id)

    def get_run(self, run_id: str) -> Run:
        return self._run(run_id)

    def answer_run(self, run_id: str, request_id: str, answers) -> Run:
        """Validate and durably queue one answer for a live Automation Run question."""
        from sandbox.automation_runtime._interaction import normalize_answers

        run = self._run(run_id)
        if run.status != "awaiting_input":
            raise AutomationConflict("Automation Run is not awaiting input")
        questions = [
            item
            for item in run.pending_inputs
            if item.get("id") == request_id and item.get("state") == "pending"
        ]
        if not questions:
            raise AutomationConflict(
                "Input request is stale or does not belong to this run"
            )
        normalized = normalize_answers(questions, answers)
        return self.store.answer_waiting_run(run_id, request_id, normalized)

    def canvas(self, run_id: str) -> dict:
        """Run plus task metadata for the dashboard orchestration canvas."""
        run = self.get_run(run_id)
        task = self.get(run.task_id)
        return {"run": run.model_dump(), "task": task.model_dump()}

    def _run(self, run_id: str) -> Run:
        run = self.store.get_run(run_id)
        if run is None:
            raise KeyError(run_id)
        return run

    def execute(self, run_id: str, *, fence: int) -> Run:
        """Worker hook. No configured executor means an explicit failed state, never fake success."""
        run = self._run(run_id)
        if self.executor is None:
            return self.store.update_run(
                run_id,
                fence=fence,
                status="failed",
                error="Automation executor is not configured",
                finished_at=now_iso(),
            )
        # Executor returns only a declared terminal/update mapping; worker owns persistence.
        updates = self.executor(
            self.store.get_run_snapshot(run_id), run.model_copy(deep=True)
        )
        if not isinstance(updates, dict) or updates.get("status") not in {
            "completed",
            "no_change",
            "needs_decision",
            "quota_blocked",
            "failed",
            "timed_out",
            "interrupted",
            "needs_verification",
        }:
            raise ValueError("Automation executor returned an invalid outcome")
        return self.store.update_run(run_id, fence=fence, **updates)
