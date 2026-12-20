"""Durable executor orchestration: publication, fallback, cancellation, and recovery."""

from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest

from sandbox.automation_runtime import RuntimeExecutor
from sandbox.automation_runtime._execute import _Stopped
from sandbox.automations._models import Readiness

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


def test_public_executor_check_and_unready_execute_contract(tmp_path):
    class Checker:
        def __init__(self, root):
            assert root == tmp_path

        def check(self, task_value):
            return {"readiness": {"ready": True, "detail": task_value.id, "checks": []},
                    "image_digest": "sha256:" + "c" * 64}

    class Driver:
        def __init__(self, *_args):
            self.state = tmp_path / "state"

        def prepare(self):
            pass

    class GithubDriver:
        def __init__(self, *_args):
            pass

    store = Store()
    public = RuntimeExecutor(SimpleNamespace(root_dir=tmp_path), store, docker_factory=Driver,
                             github_factory=GithubDriver, checker_factory=Checker)
    checked = public.check(task())
    assert checked["image_digest"].endswith("c" * 64)
    output = public.execute(task().model_copy(update={"readiness": Readiness(ready=False)}), run(), fence=7)
    assert output["status"] == "failed"
    assert store.writes[-1]["status"] == "failed"


def test_successful_implementation_is_published_only_after_independent_checks(tmp_path):
    value, container, github = executor(), Container([projection("completed", text='{"decision":"implement","summary":"Done","verification_commands":[["pass"]]}')]), GitHub()
    value._save_meta = lambda *_args: None
    value._load_meta = lambda *_args: {"attempts": []}
    value._persist = lambda *_args, **_kwargs: None
    value._check = lambda *_args: None
    value._quiesce = lambda *_args: None
    value._bundle = lambda *_args: tmp_path / "bundle"
    outcome = value._complete(task(), run(), 7, container, Credentials(), github, BASE,
                              container.projections[0], "t3-1")
    assert outcome["status"] == "completed"
    assert github.calls == 1
    assert ("stage", ["pass"]) in container.calls


def test_failed_independent_verification_never_publishes():
    value, container, github = executor(), Container([]), GitHub()
    value._quiesce = lambda *_args: None
    value._persist = lambda *_args, **_kwargs: None
    value._check = lambda *_args: None
    outcome = value._complete(task(), run(), 7, container, Credentials(), github, BASE,
                              {"turnItems": [{"type": "assistant_message", "runId": "t3-1", "text": '{"decision":"implement","verification_commands":[["fail-check"]]}'}]}, "t3-1")
    assert outcome["status"] == "failed"
    assert github.calls == 0


@pytest.mark.parametrize(("decision", "expected"), [("no_change", "no_change"), ("needs_decision", "needs_decision")])
def test_nonimplementation_decisions_do_not_publish(decision, expected):
    value, container, github = executor(), Container([]), GitHub()
    value._quiesce = lambda *_args: None
    value._finish = lambda _run, _fence, status, **kw: {"status": status, **kw}
    result = value._complete(task(), run(), 7, container, Credentials(), github, BASE,
                             {"turnItems": [{"type": "assistant_message", "runId": "t3-1", "text": f'{{"decision":"{decision}","summary":"Reviewed"}}'}]}, "t3-1")
    assert result["status"] == expected and github.calls == 0


def test_quota_fallback_keeps_the_same_thread_and_workspace(monkeypatch):
    def dispatch_fixture(container, run, index, project, branch, chosen, prompt, save):
        container.calls.append(("owner_dispatch", {"threadId": "thread-1", "message": prompt}))
        return "thread-1", f"t3-{index+1}"
    monkeypatch.setattr("sandbox.automation_runtime._execute.dispatch", dispatch_fixture)
    value = executor()
    projections = [projection("failed", failure="usage_limit"), projection("completed", run_id="t3-2",
                  text='{"decision":"no_change","summary":"Finished after fallback"}')]
    container = Container(projections)
    saved = {"attempts": [], "thread_id": None}
    value._load_meta = lambda *_args: dict(saved)
    value._save_meta = lambda _container, update: _container.meta.update(update)
    def record(_run, _fence, _container, attempts, index, outcome, run_id, selection=None):
        attempts.append({"index": index + 1, "run_id": run_id, "status": outcome.status,
                         "quota_exhausted": outcome.quota_exhausted})
        saved["attempts"] = attempts
    value._record_attempt = record
    value._check = lambda *_args: None
    value._persist = lambda *_args, **_kwargs: None
    value._complete = lambda *_args: {"status": "no_change"}
    task_value = task(models=[model(), model("claude")])
    output = value._attempts(task_value, run(), 7, container, Credentials(), "project", GitHub(), BASE, False)
    assert output["status"] == "no_change"
    assert [call[0] for call in container.calls].count("owner_dispatch") == 2
    assert all(args["threadId"] == "thread-1" for name, args in container.calls)
    assert "preserve useful edits" in container.calls[-1][1]["message"]
    assert "Commit your completed work" in container.calls[-1][1]["message"]


def test_cancel_and_deadline_are_stops():
    store = Store("cancelled")
    with pytest.raises(_Stopped) as stopped:
        executor(store)._check(run(), 7)
    assert stopped.value.status == "cancelled"
    with pytest.raises(_Stopped) as requested:
        executor(Store("cancel_requested"))._check(run(), 7)
    assert requested.value.status == "cancelled"
    expired = run().model_copy(update={"deadline_at": (datetime.now(timezone.utc) - timedelta(seconds=1)).isoformat()})
    with pytest.raises(_Stopped) as timed:
        executor(now=lambda: datetime.now(timezone.utc).timestamp())._check(expired, 7)
    assert timed.value.status == "timed_out"


def test_recovery_uses_saved_active_attempt_without_dispatch():
    value, container = executor(), Container([projection("running")])
    value._load_meta = lambda *_args: {"attempts": [], "thread_id": "thread-1", "active_run_id": "t3-1"}
    value._wait = lambda *_args: (projection("completed"), "t3-1")
    value._record_attempt = lambda _run, _fence, _container, attempts, _index, outcome, run_id: attempts.append(
        {"run_id": run_id, "status": outcome.status, "quota_exhausted": outcome.quota_exhausted})
    value._save_meta = lambda *_args: None
    value._persist = lambda *_args, **_kwargs: None
    value._complete = lambda *_args: {"status": "no_change"}
    result = value._attempts(task(), run(), 7, container, Credentials(), "project", GitHub(), BASE, True)
    assert result["status"] == "no_change"
    assert not any(name in {"t3_thread_launch", "t3_thread_send"} for name, _ in container.calls)


def test_publication_uncertainty_maps_to_needs_verification():
    value, container = executor(), Container([])
    value._quiesce = lambda *_args: None
    value._persist = lambda *_args, **_kwargs: None
    value._check = lambda *_args: None
    value._bundle = lambda *_args: Path("/tmp/result.bundle")
    value._finish = lambda _run, _fence, status, **kw: {"status": status, **kw}
    uncertain = GitHub({"state": "needs_verification"})
    response = '{"decision":"implement","summary":"Done","verification_commands":[["pass"]]}'
    result = value._complete(task(), run(), 7, container, Credentials(), uncertain, BASE,
                             {"turnItems": [{"type": "assistant_message", "runId": "t3-1", "text": response}]}, "t3-1")
    assert result["status"] == "needs_verification"


@pytest.mark.parametrize(("failure", "expected", "dispatches"), [("provider_error", "failed", 1), ("usage_limit", "quota_blocked", 2)])
def test_only_confirmed_quota_can_advance_the_chain(monkeypatch, failure, expected, dispatches):
    value = executor()
    container = Container([projection("failed", failure=failure),
                           projection("failed", failure=failure, run_id="t3-2")])
    metadata = {"attempts": []}
    value._load_meta = lambda *_: dict(metadata)
    value._save_meta = lambda _, changes: metadata.update(changes)
    value._quiesce = lambda *_: None
    calls = []
    def send(container, run, index, *args):
        calls.append(index)
        return "same-thread", f"t3-{index+1}"
    monkeypatch.setattr("sandbox.automation_runtime._execute.dispatch", send)
    result = value._attempts(task(models=[model(), model("claude")]), run(), 7,
                             container, Credentials(), "project", GitHub(), BASE, False)
    assert result["status"] == expected
    assert len(calls) == dispatches
