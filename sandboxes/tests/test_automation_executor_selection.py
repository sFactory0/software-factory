"""Durable executor selection and authority: run-scoped roles, quota, and direct child models."""

import pytest

from sandbox.automation_runtime._execute import _Stopped
from sandbox.automations._models import ModelSelection

from automation_executor_support import (
    BASE,
    Container,
    Credentials,
    GitHub,
    model,
    task,
    run,
    projection,
    executor,
)


def test_unavailable_primary_cannot_silently_select_fallback(monkeypatch):
    value, container = executor(), Container([])
    value._load_meta = lambda *_: {"attempts": []}
    value._save_meta = lambda *_: None
    credentials = Credentials()
    credentials.unavailable = [{"provider": "codex", "sign_in_id": "codex"}]
    monkeypatch.setattr("sandbox.automation_runtime._execute.dispatch", lambda *_: pytest.fail("No quota failure authorized fallback"))
    result = value._attempts(task(models=[model(), model("claude")]), run(), 7,
                             container, credentials, "project", GitHub(), BASE, False)
    assert result["status"] == "failed"


def test_run_scoped_orchestrator_replaces_the_task_model_chain(monkeypatch):
    value = executor()
    container = Container([projection("completed", text='{"decision":"no_change","summary":"done"}')])
    metadata = {"attempts": []}
    value._load_meta = lambda *_: dict(metadata)
    value._save_meta = lambda _, changes: metadata.update(changes)
    value._persist = lambda *_args, **_kwargs: None
    value._check = lambda *_args: None
    value._quiesce = lambda *_args: None
    value._complete = lambda *_args: {"status": "no_change"}
    calls = []

    def send(container, run, index, project, branch, chosen, prompt, save):
        calls.append((index, chosen, prompt))
        return "thread-1", f"t3-{index + 1}"

    monkeypatch.setattr("sandbox.automation_runtime._execute.dispatch", send)
    selected = ModelSelection(provider="claude", sign_in_id="reviewer", model="claude-selected",
                              options={"effort": "high"})
    run_value = run().model_copy(update={"orchestrator": selected, "subagent": selected})
    result = value._attempts(task(models=[model(), model("claude")]), run_value, 7,
                             container, Credentials(), "project", GitHub(), BASE, False)
    assert result["status"] == "no_change"
    assert [index for index, _, _ in calls] == [0]
    assert calls[0][1]["model"] == "claude-selected"
    assert calls[0][1]["options"] == {"effort": "high"}
    assert '{"providerInstanceId":"reviewer","model":"claude-selected","options":{"effort":"high"}}' in calls[0][2]


def test_run_scoped_quota_blocks_without_falling_back_to_task_models(monkeypatch):
    value = executor()
    container = Container([projection("failed", failure="usage_limit")])
    metadata = {"attempts": []}
    value._load_meta = lambda *_: dict(metadata)
    value._save_meta = lambda _, changes: metadata.update(changes)
    value._persist = lambda *_args, **_kwargs: None
    value._check = lambda *_args: None
    calls = []

    def send(container, run, index, *args):
        calls.append(index)
        return "thread-1", f"t3-{index + 1}"

    monkeypatch.setattr("sandbox.automation_runtime._execute.dispatch", send)
    run_value = run().model_copy(update={"orchestrator": model("codex")})
    result = value._attempts(task(models=[model(), model("claude")]), run_value, 7,
                             container, Credentials(), "project", GitHub(), BASE, False)
    assert result["status"] == "quota_blocked"
    assert calls == [0]


def test_unavailable_run_selected_orchestrator_pauses_without_substitution(monkeypatch):
    value, container = executor(), Container([])
    value._load_meta = lambda *_: {"attempts": []}
    value._save_meta = lambda *_: None
    credentials = Credentials()
    credentials.unavailable = [{"provider": "codex", "sign_in_id": "codex"}]
    monkeypatch.setattr("sandbox.automation_runtime._execute.dispatch", lambda *_: pytest.fail("No fallback is authorized"))
    run_value = run().model_copy(update={"orchestrator": model("codex")})
    result = value._attempts(task(models=[model(), model("claude")]), run_value, 7,
                             container, credentials, "project", GitHub(), BASE, False)
    assert result["status"] == "needs_decision"
    assert "no substitution" in result["error"]


def test_wait_rejects_a_direct_child_on_a_different_model():
    value = executor()
    value._save_meta = lambda *_args: None
    value._persist = lambda *_args, **_kwargs: None
    value._check = lambda *_args: None
    selected = ModelSelection(provider="claude", sign_in_id="reviewer", model="claude-selected",
                              options={"effort": "high"})
    child = {"id": "child", "providerInstanceId": "host-reviewer",
             "modelSelection": {"instanceId": "host-reviewer", "model": "other-model",
                                "options": [{"id": "effort", "value": "high"}]},
             "lineage": {"parentThreadId": "parent", "relationshipToParent": "subagent"}}
    container = Container([projection("running")], shells=[{"threads": [child]}])
    credentials = Credentials()
    credentials.selection = lambda _entry: {"instanceId": "host-reviewer",
                                            "model": "claude-selected",
                                            "options": {"effort": "high"}}
    with pytest.raises(_Stopped) as stopped:
        value._wait(container, "parent", "t3-1", run().model_copy(update={"subagent": selected}),
                    7, None, credentials)
    assert stopped.value.status == "failed"
    assert "no substitution" in stopped.value.detail


def test_completion_rejects_unverified_child_authority_before_publishing():
    import json

    value, github = executor(), GitHub()
    selected = ModelSelection(provider="claude", sign_in_id="reviewer", model="claude-selected",
                              options={"effort": "high"})
    child = {"id": "child", "providerInstanceId": "host-other",
             "modelSelection": {"instanceId": "host-other", "model": "other-model", "options": []},
             "lineage": {"parentThreadId": "parent", "relationshipToParent": "subagent"}}
    container = Container([], shells=[{"threads": [child]}])
    credentials = Credentials()
    credentials.selection = lambda _entry: {"instanceId": "host-reviewer",
                                            "model": "claude-selected",
                                            "options": {"effort": "high"}}
    value._load_meta = lambda *_: {"thread_id": "parent"}
    value._persist = lambda *_args, **_kwargs: None
    value._check = lambda *_args: None
    value._quiesce = lambda *_args: None
    final = {"decision": "implement", "summary": "Done", "verification_commands": [["pass"]]}
    result = value._complete(task(), run().model_copy(update={"subagent": selected}), 7,
                             container, credentials, github, BASE,
                             {"turnItems": [{"type": "assistant_message", "runId": "t3-1",
                                             "text": json.dumps(final)}]}, "t3-1")
    assert result["status"] == "failed"
    assert github.calls == 0
    assert ("stage", ["pass"]) not in container.calls
