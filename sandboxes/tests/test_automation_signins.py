"""Automation Runs and Sign-in leases: waiting for a Sign-in, releasing on every exit, and never writing shared ones back."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest

from sandbox.agent_config._core import load_default
from sandbox.apps import FactoryStateStore
from sandbox.automation_runtime import _sink
from sandbox.automation_runtime._credentials import OrchestrationSpecUnavailable, RuntimeCredentials
from sandbox.automation_runtime._execute import RuntimeExecutor
from sandbox.automation_runtime._interaction import pause_run
from sandbox.automation_runtime._run_leases import SignInWait, required_waits
from sandbox.automation_runtime._worker import WAIT_RETRY_SECONDS, AutomationWorker
from sandbox.automations import AutomationStore, Readiness, Task
from sandbox.sign_in_consumers import live_leases
from sandbox.sign_ins import SignIns

CODEX_FILES = {"auth.json": b'{"tokens":{"access_token":"a","refresh_token":"r"}}'}
OPENCODE_KEY = b"synthetic-opencode-key-0001"
NOW = datetime(2026, 12, 15, 12, 0, tzinfo=timezone.utc)


def _signs(tmp_path) -> SignIns:
    return SignIns(str(tmp_path / "factory.db"))


def _codex(signs, identity="user@example.test", name="Work") -> str:
    account = signs.create_account("codex", name)
    sign_in_id = account["sign_ins"][0]["id"]
    attempt = signs.begin_login(sign_in_id)
    signs.publish_login(sign_in_id, attempt["id"], CODEX_FILES, identity, identity)
    return sign_in_id


def _factory(tmp_path, spec=None):
    return SimpleNamespace(
        root_dir=tmp_path,
        db_path=str(tmp_path / "factory.db"),
        get_agent_config=lambda: (spec if spec is not None else load_default(), []),
    )


def _task(*models):
    return SimpleNamespace(id="task", models=list(models),
                           readiness=SimpleNamespace(ready=True), image_digest="sha256:abc")


def _run(run_id="run-1", **fields):
    defaults = {"id": run_id, "resume_of": None, "issue": None, "deadline_at": None,
                "orchestrator": None, "subagent": None}
    return SimpleNamespace(**{**defaults, **fields})


def _model(provider, sign_in_id, model="m"):
    return {"provider": provider, "sign_in_id": sign_in_id, "model": model, "options": {}}


def _eligible(signs, provider="codex") -> bool:
    return all(row["eligible"] for row in signs.eligibility(provider))


# -- Worker: a waiting run is retried by the existing dispatch loop, and it does not block others ----------

class WaitingExecutor:
    def __init__(self):
        self.attempts = 0

    def check(self, task):
        return {"readiness": {"ready": True, "detail": "ok", "checks": []}, "image_digest": "sha256:x"}

    def execute(self, task, run, *, fence):
        self.attempts += 1
        return {"status": "queued", "summary": "Waiting for an eligible Codex Sign-in"}

    def recover(self, task, run, *, fence):
        return {"status": "interrupted"}


def test_a_waiting_run_stays_queued_and_the_loop_retries_it_after_about_a_minute(tmp_path):
    factory = FactoryStateStore(db_path=tmp_path / "factory.db")
    store = AutomationStore(factory.db_path)
    executor = WaitingExecutor()
    worker = AutomationWorker(factory, store, executor)
    task = store.create_task(Task(id="task", name="Nightly", repo="acme/widgets").model_copy(update={
        "readiness": Readiness(ready=True, detail="checked"), "image_digest": "sha256:abc"}))
    waiting = store.create_run(task, "manual")

    assert worker.run_once(NOW)
    run = store.get_run(waiting.id)
    assert (run.status, run.summary) == ("queued", "Waiting for an eligible Codex Sign-in")
    assert executor.attempts == 1

    assert not worker.run_once(NOW + timedelta(seconds=WAIT_RETRY_SECONDS - 30))
    assert executor.attempts == 1
    assert worker.run_once(NOW + timedelta(seconds=WAIT_RETRY_SECONDS + 1))
    assert executor.attempts == 2


# -- Executor: a required Provider with no eligible Sign-in waits before any workspace is prepared -------------

class _Store:
    def __init__(self):
        self.row = SimpleNamespace(status="queued", logs=[], summary=None)

    def get_run(self, _run_id):
        return self.row

    def update_run(self, run_id, *, fence=None, **values):
        assert fence == 7
        for key, value in values.items():
            setattr(self.row, key, value)
        return self.row


class _Container:
    def __init__(self):
        self.started = False
        self.state = Path("/tmp/automation-signin-state")
        self.workspace = Path("/tmp/automation-signin-workspace")
        self.name = "factory-automation-signin"

    def prepare(self):
        pass

    def inspect(self):
        return None

    def start(self, *_args):
        self.started = True


class _GitHub:
    def __init__(self, *_args):
        self.deadline = None

    def open_pr_guard(self, *_args, **_kwargs):
        return None


def test_a_required_provider_without_an_eligible_sign_in_waits_before_the_container_starts(tmp_path):
    signs = _signs(tmp_path)
    codex = _codex(signs)
    holder_task = _task(_model("codex", codex))
    holder = RuntimeCredentials(_factory(tmp_path), holder_task, "holder", tmp_path / "holder", 300).__enter__()
    assert holder.selection(holder_task.models[0])["instanceId"] == "host-" + codex

    store = _Store()
    containers: list[_Container] = []

    def docker(_root, _run_id):
        containers.append(_Container())
        return containers[-1]

    executor = RuntimeExecutor(_factory(tmp_path), store, docker_factory=docker, github_factory=_GitHub,
                               checker_factory=lambda root: None)
    outcome = executor.execute(_task(_model("codex", codex)), _run("waiting"), fence=7)

    assert outcome == {"status": "queued", "summary": "Waiting for an eligible Codex Sign-in"}
    assert any(line.endswith("Waiting for an eligible Codex Sign-in") for line in store.row.logs)
    assert containers and not containers[0].started
    holder.settle()


def test_only_a_required_selection_waits_and_a_selection_that_can_never_lease_is_not_waited_for(tmp_path):
    signs = _signs(tmp_path)
    codex = _codex(signs)
    holder_task = _task(_model("codex", codex))
    holder = RuntimeCredentials(_factory(tmp_path), holder_task, "holder", tmp_path / "holder", 300).__enter__()

    assert required_waits(_factory(tmp_path), _task(_model("codex", codex)), None) == ("codex", "all_in_use")
    assert required_waits(_factory(tmp_path), _task(_model("claude", "no-such-sign-in")), None) is None
    assert required_waits(_factory(tmp_path), _task(_model("codex", codex)), _run(orchestrator=None)) == (
        "codex", "all_in_use")
    holder.settle()

    # A fallback that cannot lease is recorded and skipped; the required primary still leases.
    primary = _codex(signs, identity="second@example.test", name="Second")
    task = _task(_model("codex", primary), _model("claude", "no-such-sign-in"))
    with RuntimeCredentials(_factory(tmp_path), task, "run-9", tmp_path / "state", 300) as creds:
        assert creds.unavailable == [{"provider": "claude", "sign_in_id": "no-such-sign-in",
                                      "reason": "Saved Sign-in is unavailable"}]
        creds.save()


def test_a_required_selection_raises_the_wait_and_leaves_nothing_leased(tmp_path):
    signs = _signs(tmp_path)
    codex = _codex(signs)
    holder = RuntimeCredentials(_factory(tmp_path), _task(_model("codex", codex)), "holder",
                                tmp_path / "holder", 300).__enter__()

    with pytest.raises(SignInWait) as waited:
        RuntimeCredentials(_factory(tmp_path), _task(_model("codex", codex)), "run-2",
                           tmp_path / "state", 300).__enter__()

    assert (waited.value.provider, waited.value.reason) == ("codex", "all_in_use")
    assert [lease.external_ref for _, lease in live_leases(
        signs, consumer_kind="automation_run", external_ref="holder")] == ["holder"]
    assert live_leases(signs, consumer_kind="automation_run", external_ref="run-2") == []
    holder.settle()


# -- Awaiting input releases the Sign-in; the answer resumes the run with a fresh lease -----------------------

def test_pausing_for_input_releases_the_sign_in_and_the_resumed_run_leases_it_again(tmp_path):
    signs = _signs(tmp_path)
    codex = _codex(signs)
    task = _task(_model("codex", codex))
    run = _run("run-1")
    state = tmp_path / "state"
    credentials = RuntimeCredentials(_factory(tmp_path), task, "run-1", state, 300, run=run).__enter__()
    executor = RuntimeExecutor.__new__(RuntimeExecutor)
    persisted: list[dict] = []
    sink = SimpleNamespace(
        quiesce=lambda container, creds: _sink.RunSinkMixin._quiesce(executor, container, creds),
        persist=lambda _run, _fence, **updates: persisted.append(updates),
        remaining_seconds=lambda _run: 120.0,
    )
    container = SimpleNamespace(stop=lambda: None, remove=lambda: None)

    updates = pause_run(sink, container, run, 1, credentials, [{"id": "question-1"}])

    assert updates["status"] == "awaiting_input"
    assert persisted[-1]["status"] == "awaiting_input"
    assert live_leases(signs, consumer_kind="automation_run", external_ref="run-1") == []
    assert _eligible(signs)  # no other consumer is blocked while the run waits for its answer

    resumed = RuntimeCredentials(_factory(tmp_path), task, "run-1", state, 300, run=run).__enter__()
    assert resumed.selection(task.models[0])["instanceId"] == "host-" + codex
    resumed.settle()
    assert live_leases(signs, consumer_kind="automation_run", external_ref="run-1") == []


# -- Shared Sign-ins: staged into the run, never written back ----------------------------------------------

def test_a_shared_sign_in_is_staged_into_the_run_and_never_written_back(tmp_path):
    signs = _signs(tmp_path)
    opencode = signs.create_account("opencode", "Go")["sign_ins"][0]["id"]
    signs.set_credentials(opencode, {"key": OPENCODE_KEY})
    task = _task(_model("opencode", opencode, model="opencode-go/x"))
    state = tmp_path / "state"

    with RuntimeCredentials(_factory(tmp_path), task, "run-1", state, 300) as credentials:
        assert credentials.selection(task.models[0])["instanceId"] == "opencode"
        (state / "opencode.env").write_text("OPENCODE_GO_API_KEY=changed-inside-the-run\n")
        credentials.save()

    lease = signs.lease("opencode", consumer_kind="quota_refresher", consumer_label="check",
                        selection=opencode, ttl_seconds=60)
    try:
        assert lease.files["key"] == OPENCODE_KEY
    finally:
        lease.release()


# -- No lease leaks when opening the run fails ------------------------------------------------------------

def test_a_failed_open_releases_the_leases_it_took_so_the_sign_in_is_not_stranded(tmp_path):
    signs = _signs(tmp_path)
    codex = _codex(signs)

    def broken_spec():
        raise RuntimeError("no effective spec")

    factory = _factory(tmp_path)
    factory.get_agent_config = broken_spec
    with pytest.raises(OrchestrationSpecUnavailable):
        RuntimeCredentials(factory, _task(_model("codex", codex)), "run-3", tmp_path / "state", 300).__enter__()

    assert live_leases(signs, consumer_kind="automation_run", external_ref="run-3") == []
    assert _eligible(signs)


def test_a_clean_exit_without_a_settlement_holds_the_sign_in_rather_than_risk_a_stale_copy(tmp_path):
    signs = _signs(tmp_path)
    codex = _codex(signs)
    with RuntimeCredentials(_factory(tmp_path), _task(_model("codex", codex)), "run-4", tmp_path / "state", 300):
        pass

    rows = live_leases(signs, consumer_kind="automation_run", external_ref="run-4")
    assert [state for state, _ in rows] == ["held"]
    assert signs.sign_in(codex)["state"] == "unknown"
