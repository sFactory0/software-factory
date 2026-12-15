"""Durable executor guards: an unusable effective spec, final-attempt recovery, and shared quota."""

from types import SimpleNamespace

import pytest

from sandbox.automation_runtime import RuntimeExecutor
from sandbox.automation_runtime._credentials import RuntimeCredentials

from automation_executor_support import (
    BASE,
    Store,
    Container,
    Credentials,
    GitHub,
    model,
    task,
    run,
    projection,
    executor,
)


def test_unavailable_effective_spec_stops_run_with_needs_decision(tmp_path, monkeypatch):
    from sandbox.automation_runtime import _execute

    class RunContainer:
        def __init__(self, *_):
            self.name = "factory-automation-test"
            self.state = tmp_path / "state"
            self.workspace = tmp_path / "workspace"

        def prepare(self):
            pass

        def inspect(self):
            return None

    class RuntimeGithub:
        def __init__(self, *_):
            pass

        def open_pr_guard(self, _):
            return None

        def prepare_checkout(self, *_):
            return BASE

        def eligible_issues(self, _):
            return None

    class Checker:
        def __init__(self, *_):
            pass

        def preflight(self, *_):
            return {"readiness": {"ready": True}}

    def unavailable_spec():
        raise OSError("backend unavailable")

    store = Store()
    factory_store = SimpleNamespace(root_dir=tmp_path, db_path=tmp_path / "factory.db",
                                    get_agent_config=unavailable_spec)
    runtime = RuntimeExecutor(factory_store, store, docker_factory=RunContainer,
                              github_factory=RuntimeGithub, credentials_factory=RuntimeCredentials,
                              checker_factory=Checker)
    runtime._check = lambda *_: None
    runtime._persist = lambda *_args, **_kwargs: None
    runtime._load_meta = lambda *_: {}
    runtime._save_meta = lambda *_args, **_kwargs: None
    runtime._quiesce = lambda *_: None
    monkeypatch.setattr(_execute, "copy_resume", lambda *_: None)
    monkeypatch.setattr(_execute, "stage_task_inputs", lambda *_args, **_kwargs: None)

    result = runtime.execute(task(), run(), fence=7)
    assert result["status"] == "needs_decision"
    assert result["summary"].startswith("Needs decision:")
    assert "effective Orchestration Spec" in result["summary"]


@pytest.mark.parametrize(("status", "quota", "expected"), [("completed", False, "completed"), ("failed", True, "quota_blocked")])
def test_recovery_after_recording_final_attempt_never_starts_another_model(monkeypatch, status, quota, expected):
    value = executor()
    container = Container([projection(status, failure="usage_limit" if quota else None)])
    metadata = {"attempts": [{"run_id": "t3-1", "index": 1, "status": status, "quota_exhausted": quota}],
                "thread_id": "thread-1", "active_run_id": None, "active_index": 0, "history_count": 0}
    value._load_meta = lambda *_: dict(metadata)
    value._save_meta = lambda _, changes: metadata.update(changes)
    value._quiesce = lambda *_: None
    value._complete = lambda *_: {"status": "completed"}
    monkeypatch.setattr("sandbox.automation_runtime._execute.dispatch", lambda *_: pytest.fail("Recorded terminal work must not be redispatched"))
    result = value._attempts(task(), run(), 7, container, Credentials(), "project", GitHub(), BASE, True)
    assert result["status"] == expected


def test_known_exhausted_shared_quota_skips_model_selection(monkeypatch):
    value, container = executor(), Container([])
    metadata = {"attempts": []}
    value._load_meta = lambda *_: dict(metadata)
    value._save_meta = lambda _, changes: metadata.update(changes)
    value._quiesce = lambda *_: None
    creds = Credentials()
    creds.exhausted_quotas = {("codex", "codex")}
    monkeypatch.setattr("sandbox.automation_runtime._execute.dispatch", lambda *_: pytest.fail("Exhausted shared quota must be skipped"))
    result = value._attempts(task(models=[model("codex")]), run(), 7, container, creds, "project", GitHub(), BASE, False)
    assert result["status"] == "quota_blocked"
    assert metadata["attempts"][0]["failure_code"] == "shared_quota_exhausted"
