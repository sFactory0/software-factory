"""Run-scoped Orchestrator and Subagent Model authority at the executor seam."""

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from sandbox.automation_runtime import RuntimeExecutor
from sandbox.automation_runtime._authority import role_selection_stop, subagent_issue
from sandbox.automations._models import ModelSelection, Run, Task

BASE = "a" * 40


def model(provider="codex", model_id="test-model", sign_in=None, options=None):
    return ModelSelection(
        provider=provider,
        sign_in_id=sign_in or provider,
        model=model_id,
        options=options or {},
    )


def task():
    return Task(
        id="task",
        name="Task",
        repo="o/r",
        prompt="Fix the issue",
        image_digest="sha256:" + "b" * 64,
        readiness={"ready": True},
        models=[model()],
    )


def run(*, orchestrator=None, subagent=None):
    if orchestrator is None and subagent is not None:
        orchestrator = model("codex", "orchestrator-default", sign_in="primary")
    elif subagent is None and orchestrator is not None:
        subagent = model("claude", "subagent-default", sign_in="reviewer")
    return Run(
        id="1" * 32,
        task_id="task",
        task_revision=1,
        source="manual",
        status="preparing",
        orchestrator=orchestrator,
        subagent=subagent,
        deadline_at=(datetime.now(timezone.utc) + timedelta(minutes=2)).isoformat(),
    )


class Store:
    def __init__(self, row):
        self.row = row
        self.writes = []

    def get_run(self, _):
        return self.row

    def update_run(self, run_id, *, fence=None, **values):
        assert fence == 7
        self.writes.append(values)
        return self.row


class Container:
    def __init__(self, root):
        self.name = "factory-automation-test"
        self.state = root / "state"
        self.workspace = root / "workspace"
        self.state.mkdir(parents=True, exist_ok=True)
        self.workspace.mkdir(parents=True, exist_ok=True)
        self.started = False
        self.stopped = False

    def prepare(self):
        pass

    def inspect(self):
        return None

    def start(self, _image):
        self.started = True
        return "container-id"

    def stop(self):
        self.stopped = True


class Github:
    def __init__(self, *_args):
        self.deadline = None

    def open_pr_guard(self, *_args, **_kwargs):
        return None

    def prepare_checkout(self, *_args, **_kwargs):
        return BASE

    def eligible_issues(self, _task):
        return None


class Checker:
    def __init__(self, *_args):
        pass

    def preflight(self, *_args):
        return {"readiness": {"ready": True}}


class Credentials:
    def __init__(self, unavailable=(), exhausted=()):
        self.unavailable = list(unavailable)
        self.exhausted_quotas = set(exhausted)

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return None

    def selection(self, entry):
        if any(
            row["provider"] == entry.provider and row["sign_in_id"] == entry.sign_in_id
            for row in self.unavailable
        ):
            raise ValueError("unavailable")
        return {
            "instanceId": "host-" + entry.sign_in_id,
            "model": entry.model,
            "options": dict(entry.options),
        }

    def quota_key(self, entry):
        return entry.provider, entry.sign_in_id

    quiesced = False

    def save(self):
        pass

    def settle(self):
        self.quiesced = True

    def hold_all(self, reason):
        self.quiesced = True


def executor(tmp_path, run_value, credentials, monkeypatch):
    from sandbox.automation_runtime import _execute

    monkeypatch.setattr(_execute, "stage_task_inputs", lambda *_args, **_kwargs: None)
    factory_store = SimpleNamespace(root_dir=tmp_path, db_path=tmp_path / "factory.db")
    containers = []

    def docker(*_args):
        container = Container(tmp_path)
        containers.append(container)
        return container

    value = RuntimeExecutor(
        factory_store,
        Store(run_value),
        docker_factory=docker,
        github_factory=Github,
        credentials_factory=lambda *_args, **_kwargs: credentials,
        checker_factory=Checker,
    )
    value._persist = lambda run, fence, **updates: value.store.writes.append(updates)
    value._save_meta = lambda *_args, **_kwargs: None
    value._load_meta = lambda *_args: {}
    value._quiesce = lambda container, creds: container.stop()
    value.containers = containers
    return value


def test_prompt_carries_the_exact_run_subagent_target():
    from sandbox.automation_runtime._authority import delegate_target
    from sandbox.automation_runtime._state import build_prompt

    target = delegate_target({"instanceId": "host-reviewer", "model": "claude-subagent",
                              "options": {"effort": "high"}})
    assert target == {"providerInstanceId": "host-reviewer", "model": "claude-subagent",
                      "options": {"effort": "high"}}
    prompt = build_prompt(task(), [], delegation_target=target)
    assert '{"providerInstanceId":"host-reviewer","model":"claude-subagent","options":{"effort":"high"}}' in prompt
    assert "provider-native" in prompt
    assert "needs_decision" in prompt
    assert "Run-selected Subagent Model" not in build_prompt(task(), [])


def test_scheduled_and_manual_runs_snapshot_task_role_selections(tmp_path):
    from sandbox.automations import AutomationStore

    store = AutomationStore(tmp_path / "factory.db")
    orchestrator = model("codex", "gpt-orchestrator", options={"reasoningEffort": "high"})
    subagent = model("claude", "claude-subagent", options={"effort": "high"})
    configured = task().model_copy(update={"orchestrator": orchestrator, "subagent": subagent})

    manual = store.create_run(configured, "manual")
    assert manual.orchestrator == orchestrator and manual.subagent == subagent
    snapshot = store.get_run_snapshot(manual.id)
    assert snapshot.orchestrator == orchestrator and snapshot.subagent == subagent

    scheduled = store.claim_occurrence(configured, "2026-12-07", "2026-12-07T03:30:00+00:00")
    assert scheduled is not None
    assert scheduled.orchestrator == orchestrator and scheduled.subagent == subagent
    assert store.get_run(scheduled.id).subagent.options == {"effort": "high"}


def test_unavailable_selected_subagent_pauses_before_the_container_starts(
    tmp_path, monkeypatch
):
    selected = model("claude", "claude-selected", sign_in="missing")
    credentials = Credentials(
        unavailable=[{"provider": "claude", "sign_in_id": "missing"}]
    )
    value = executor(tmp_path, run(subagent=selected), credentials, monkeypatch)

    result = value.execute(task(), value.store.row, fence=7)

    assert result["status"] == "needs_decision"
    assert "Subagent Model Provider Sign-in is unavailable" in result["error"]
    assert "no substitution" in result["error"]
    assert value.containers[0].started is False


def test_quota_blocked_selected_subagent_pauses_before_the_container_starts(
    tmp_path, monkeypatch
):
    selected = model("claude", "claude-selected", sign_in="reviewer")
    credentials = Credentials(exhausted={("claude", "reviewer")})
    value = executor(tmp_path, run(subagent=selected), credentials, monkeypatch)

    result = value.execute(task(), value.store.row, fence=7)

    assert result["status"] == "quota_blocked"
    assert "work is preserved" in result["error"]
    assert "no substitution" in result["error"]
    assert value.containers[0].started is False


def test_partial_role_pair_is_rejected_by_the_contracts():
    from pydantic import ValidationError

    from sandbox.automations import Run, TaskCreate

    with pytest.raises(ValidationError):
        Run(id="2" * 32, task_id="task", task_revision=1, source="manual",
            orchestrator=model())
    with pytest.raises(ValidationError):
        TaskCreate(name="Task", repo="o/r", subagent=model("claude"))


def test_role_guard_accepts_a_ready_pair():
    orchestrator = model(
        "codex",
        "gpt-orchestrator",
        sign_in="primary",
        options={"reasoningEffort": "high"},
    )
    subagent = model(
        "claude", "claude-subagent", sign_in="reviewer", options={"effort": "high"}
    )
    assert (
        role_selection_stop(
            Credentials(), run(orchestrator=orchestrator, subagent=subagent)
        )
        is None
    )


def _child(provider="host-reviewer", model_id="claude-selected", options=None, **extra):
    row = {
        "id": "child",
        "providerInstanceId": provider,
        "modelSelection": {
            "instanceId": provider,
            "model": model_id,
            "options": options if options is not None else [],
        },
        "lineage": {"parentThreadId": "parent", "relationshipToParent": "subagent"},
    }
    row.update(extra)
    return row


def _expected(model_id="claude-selected", options=None):
    return {"instanceId": "host-reviewer", "model": model_id, "options": options or {}}


def test_matching_direct_child_with_record_options_satisfies_authority():
    issue = subagent_issue(
        {"threads": [_child(options={"effort": "high"})]},
        "parent",
        _expected(options={"effort": "high"}),
    )
    assert issue is None


def test_direct_child_on_a_different_model_is_rejected():
    issue = subagent_issue(
        {"threads": [_child(model_id="other")]}, "parent", _expected()
    )
    assert issue is not None and issue[0] == "failed"
    assert "no substitution" in issue[1]


def test_direct_child_without_the_selected_option_is_rejected():
    issue = subagent_issue(
        {"threads": [_child(options=[])]},
        "parent",
        _expected(options={"effort": "high"}),
    )
    assert issue is not None and issue[0] == "failed"


def test_provider_native_direct_child_is_rejected():
    issue = subagent_issue(
        {"threads": [_child(creationSource="provider")]}, "parent", _expected()
    )
    assert issue is not None and issue[0] == "failed"
    assert "provider-native" in issue[1]


def test_unavailable_selected_model_direct_child_pauses_for_decision():
    issue = subagent_issue(
        {"threads": [_child(status="failed", lastErrorCode="model_unavailable")]},
        "parent", _expected(),
    )
    assert issue is not None and issue[0] == "needs_decision"
    assert "no substitution" in issue[1]


def test_quota_limited_direct_child_pauses_with_quota_blocked():
    issue = subagent_issue(
        {"threads": [_child(status="failed", lastErrorClass="usage_limit")]},
        "parent",
        _expected(),
    )
    assert issue is not None and issue[0] == "quota_blocked"


def test_unrelated_or_nested_threads_do_not_trip_authority():
    unrelated = _child()
    nested = _child()
    nested["lineage"] = {"parentThreadId": "child", "relationshipToParent": "subagent"}
    assert (
        subagent_issue({"threads": [unrelated, nested]}, "another-parent", _expected())
        is None
    )


@pytest.mark.parametrize("missing", ["providerInstanceId", "model"])
def test_child_without_a_reported_identity_is_rejected(missing):
    child = _child()
    if missing == "providerInstanceId":
        child.pop("providerInstanceId")
        child["modelSelection"].pop("instanceId")
    else:
        child["modelSelection"].pop("model")
    issue = subagent_issue({"threads": [child]}, "parent", _expected())
    assert issue is not None and issue[0] == "failed"


def test_issue_page_prompt_uses_repository_checks_not_agent_commands():
    from sandbox.automation_runtime._state import build_prompt

    plain = build_prompt(task(), [])
    repository = build_prompt(task(), [], repository_checks=True)
    assert "verification_commands" in plain
    assert "verification_commands" not in repository
    assert '"summary":"..."' in repository
