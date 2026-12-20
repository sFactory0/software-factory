"""Automation use cases and repository-scoped registration authorization."""

from __future__ import annotations

import re
import uuid
from typing import Callable

from ._models import (
    ACTIVE_STATUSES,
    ACTIVE_STATUS_ORDER,
    ModelSelection,
    Readiness,
    RepositorySettings,
    RepositorySettingsUpdate,
    Run,
    Task,
    TaskCreate,
    TaskUpdate,
    now_iso,
    repository_settings_from_task,
    resolve_catalog_repository,
)
from ._resume import restart_run, resume_run
from ._scheduler import AUTOMATION_TIMEZONE, next_run_at
from ._selection import (
    MISSING,
    SIGN_IN_NOT_CONFIGURED,
    SIGN_IN_NOT_READY,
    SIGN_IN_UNCHECKED,
    SelectionError,
    default_catalog,
    role_pair,
    validate_selection,
)
from ._store import AutomationConflict, AutomationStore

_SANDBOX_REF_RE = re.compile(
    r"(?:^|[\s(\[\"'`@])((?:file://|~/|/(?:root|home|tmp|var/tmp)/)[^\s)\"'`]+)"
)
_TASK_SELECTION_ERRORS = {
    MISSING: "Configure at least one Provider/model selection with a Sign-in before activation or running",
    SIGN_IN_NOT_CONFIGURED: "Every configured Provider Sign-in must be verified before activation or running",
    SIGN_IN_UNCHECKED: "Every configured Provider Sign-in must be verified before activation or running",
    SIGN_IN_NOT_READY: "Every configured Provider Sign-in must be verified before activation or running",
}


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
        recovery_verifier=None,
        sandbox_verifier=None,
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
        self.recovery_verifier = recovery_verifier
        self.sandbox_verifier = sandbox_verifier

    def catalog_repository(self, raw: str) -> tuple[str, str]:
        return resolve_catalog_repository(
            self.repo_catalog, raw, allowed_org=self.allowed_org
        )

    def repository_settings(self, raw: str) -> dict:
        repo, _ = self.catalog_repository(raw)
        return {
            "repo": repo,
            "settings": self.store.repository_settings(repo),
            "timezone": AUTOMATION_TIMEZONE,
        }

    def save_repository_settings(self, payload: RepositorySettingsUpdate) -> dict:
        repo, default_branch = self.catalog_repository(payload.repo)
        current = self.store.repository_settings(repo)
        data = payload.model_dump(exclude={"repo"})
        data["repo"] = repo
        data["branch"] = data.get("branch") or default_branch
        candidate = RepositorySettings(
            **data, revision=current.revision if current else 1
        )
        self._validate_repository_settings(candidate)
        saved = self.store.save_repository_settings(candidate)
        return {"repo": repo, "settings": saved, "timezone": AUTOMATION_TIMEZONE}

    def check_repository_settings(self, raw: str) -> dict:
        repo, _ = self.catalog_repository(raw)
        task = self.store.repository_task(repo)
        if task is None:
            raise ValueError("Save repository settings before checking the runtime")
        checked = self.check(task.id)
        return {
            "repo": repo,
            "settings": repository_settings_from_task(checked),
            "timezone": AUTOMATION_TIMEZONE,
        }

    def issues_snapshot(self, raw_repo: str) -> dict:
        """Read the one retained repository snapshot; this never contacts GitHub."""
        repo, _ = self.catalog_repository(raw_repo)
        return {"repo": repo, "snapshot": self.store.get_issue_graph(repo)}

    def refresh_issues(self, raw_repo: str) -> dict:
        """Fetch one complete List-and-Dependencies snapshot before replacing it."""
        repo, branch = self.catalog_repository(raw_repo)
        if self.github is None:
            raise ValueError("GitHub issue access is not configured")
        task = self.store.repository_task(repo) or Task(
            id="issues-read", name="Issues", repo=repo, branch=branch
        )
        snapshot = self.github.issue_dependency_graph(task)
        self.store.save_issue_graph(snapshot)
        return {"repo": repo, "snapshot": snapshot}

    def _fields(self, payload: TaskCreate | TaskUpdate) -> dict:
        data = payload.model_dump(exclude={"expected_revision"})
        repo, default_branch = self.catalog_repository(data["repo"])
        data["repo"] = repo
        shared = self.store.repository_settings(repo)
        if shared is not None:
            # Saved tasks reuse the repository configuration unless they override it.
            data["branch"] = data.get("branch") or shared.branch or default_branch
            if not data.get("models"):
                data["models"] = [item.model_dump() for item in shared.models]
            if data.get("orchestrator") is None and data.get("subagent") is None:
                data["orchestrator"] = (
                    shared.orchestrator.model_dump()
                    if shared.orchestrator is not None
                    else None
                )
                data["subagent"] = (
                    shared.subagent.model_dump()
                    if shared.subagent is not None
                    else None
                )
            if not data.get("dockerfile"):
                data["dockerfile"] = shared.dockerfile
            if not data.get("required_tools"):
                data["required_tools"] = [
                    item.model_dump() for item in shared.required_tools
                ]
            if not data.get("required_checks"):
                data["required_checks"] = shared.required_checks
        else:
            data["branch"] = data.get("branch") or default_branch
        files = data.get("files", {})
        if data.get("issue_labels"):
            raise ValueError(
                "Issue-label task workflows are retired; review and implement Issues "
                "from the Issues page"
            )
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
        active = self.store.list_runs_by_status(ACTIVE_STATUS_ORDER)
        runs = {run.id: run for run in [*recent, *active]}
        return {
            "tasks": tasks,
            "runs": [
                run.model_dump(exclude={"orchestration"}) for run in runs.values()
            ],
            "next_runs": {
                task.id: next_run_at(task, store=self.store) for task in tasks
            },
            "timezone": AUTOMATION_TIMEZONE,
            "models": self._catalog(),
        }

    def _catalog(self) -> list[dict]:
        if self.model_catalog is not None:
            return list(self.model_catalog())
        return default_catalog()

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
        for model in task.models:
            self._validate_selection(model)
        orchestrator, subagent = role_pair(None, None, task=task)
        for label, selection in (
            ("Orchestrator Model", orchestrator),
            ("Subagent Model", subagent),
        ):
            if selection is not None:
                self._validate_selection(selection, label=label)

    def _validate_repository_settings(self, settings: RepositorySettings) -> None:
        if not settings.models or any(
            not model.model.strip() or not model.sign_in_id.strip()
            for model in settings.models
        ):
            raise ValueError(
                "Save at least one Provider/model selection with a verified Sign-in "
                "for this repository"
            )
        for model in settings.models:
            self._validate_selection(model)
        orchestrator, subagent = role_pair(None, None, task=settings)
        for label, selection in (
            ("Orchestrator Model", orchestrator),
            ("Subagent Model", subagent),
        ):
            if selection is not None:
                self._validate_selection(selection, label=label)

    def _validate_selection(
        self, selection: ModelSelection, *, label: str | None = None
    ) -> None:
        try:
            validate_selection(
                selection,
                catalog=self._catalog,
                sign_in_ready=self.sign_in_ready,
                label=label,
            )
        except SelectionError as error:
            if label is not None:
                raise ValueError(str(error)) from None
            raise ValueError(
                _TASK_SELECTION_ERRORS.get(error.problem, str(error))
            ) from None

    def cancel(self, run_id: str) -> Run:
        run = self._run(run_id)
        if run.status not in ACTIVE_STATUSES:
            return run
        if run.status in {"queued", "awaiting_input"}:
            return self.store.update_run(
                run_id, status="cancelled", finished_at=now_iso()
            )
        if run.status == "cancel_requested":
            return run
        return self.store.update_run(run_id, status="cancel_requested")

    def resume(self, run_id: str) -> Run:
        return resume_run(self, run_id)

    def restart(self, run_id: str) -> Run:
        return restart_run(self, run_id)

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
        task = self.store.get_task(run.task_id) or self.store.get_run_snapshot(run.id)
        if task is None:
            raise KeyError(run.task_id)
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
