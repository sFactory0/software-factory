from datetime import datetime, timezone

import pytest

from sandbox.apps import FactoryStateStore
from sandbox.apps._github_repos import CachedGitHubRepo, RepositoryCatalogCache
from sandbox.automation_runtime._checks import RuntimeCheckQueue
from sandbox.automation_runtime._worker import AutomationWorker
from sandbox.automations import AutomationService, AutomationStore, Readiness, Task

pytestmark = pytest.mark.slow_sandbox


class FakeExecutor:
    def __init__(self):
        self.checked = []
        self.executed = []
        self.recovered = []

    def check(self, task):
        self.checked.append((task.id, task.revision))
        return {"readiness": {"ready": True, "detail": "all tools present", "checks": []},
                "image_digest": f"sha256:{task.revision}"}

    def execute(self, task, run, *, fence):
        self.executed.append((task.id, run.id, fence))
        return {"status": "completed", "finished_at": datetime.now(timezone.utc).isoformat(), "summary": "done"}

    def recover(self, task, run, *, fence):
        self.recovered.append((task.id, run.id, fence))
        return {"status": "interrupted", "finished_at": datetime.now(timezone.utc).isoformat(),
                "error": "Runtime container was lost"}


def _task():
    return Task(id="task", name="Nightly", repo="acme/widgets")


def _worker(tmp_path):
    factory = FactoryStateStore(db_path=tmp_path / "factory.db")
    store = AutomationStore(factory.db_path)
    executor = FakeExecutor()
    return factory, store, executor, AutomationWorker(factory, store, executor)


def test_revision_scoped_check_queue_never_pins_stale_digest(tmp_path):
    factory, store, executor, worker = _worker(tmp_path)
    task = store.create_task(_task())
    queue = RuntimeCheckQueue(factory.db_path)
    queue.enqueue(task)
    edited = store.save_task(task.model_copy(update={"name": "Edited"}), expected_revision=1)
    assert queue.enqueue(edited)["readiness"]["ready"] is False

    assert worker._process_check()
    assert store.get_task(task.id).revision == 2
    assert store.get_task(task.id).image_digest is None
    assert worker._process_check()
    checked = store.get_task(task.id)
    assert checked.revision == 2 and checked.image_digest == "sha256:2"
    assert executor.checked == [(task.id, 2)]


def test_worker_claims_one_run_executes_and_releases_fenced_lease(tmp_path):
    _factory, store, executor, worker = _worker(tmp_path)
    task = store.create_task(_task().model_copy(update={
        "readiness": Readiness(ready=True, detail="checked"),
        "image_digest": "sha256:abc",
    }))
    run = store.create_run(task, "manual")
    assert worker.run_once(datetime.now(timezone.utc))
    completed = store.get_run(run.id)
    assert completed.status == "completed"
    assert executor.executed == [(task.id, run.id, 1)]
    assert store.claim_host_lease("different-run", "other", datetime.now(timezone.utc).timestamp()) is not None


def test_worker_queries_all_queued_runs_and_claims_oldest_first(tmp_path):
    _factory, store, executor, worker = _worker(tmp_path)
    task = store.create_task(_task())
    runs = [store.create_run(task, "manual") for _ in range(305)]

    assert worker._process_run(datetime.now(timezone.utc))

    assert executor.executed[0][1] == runs[0].id


def test_restart_recovery_uses_new_fence_and_preserves_lost_run(tmp_path):
    _factory, store, executor, worker = _worker(tmp_path)
    task = store.create_task(_task())
    run = store.create_run(task, "manual")
    claimed = store.claim_worker_run(run.id, "old-worker", datetime.now(timezone.utc))
    assert claimed

    worker.recover_active()

    recovered = store.get_run(run.id)
    assert recovered.status == "interrupted"
    assert executor.recovered == [(task.id, run.id, 2)]


def test_backend_mount_keeps_scoped_registration_auth_and_sign_in_accounts_basic(monkeypatch, tmp_path):
    from fastapi.testclient import TestClient
    from sandbox import web

    monkeypatch.setenv("WEB_UI_USERNAME", "dashboard")
    monkeypatch.setenv("WEB_UI_PASSWORD", "secret")
    store = AutomationStore(tmp_path / "factory.db")
    catalog = RepositoryCatalogCache(org="acme", repos=[CachedGitHubRepo(
        full_name="acme/widgets", name="widgets", owner="acme", default_branch="main")])
    service = AutomationService(store, repo_catalog=catalog, allowed_org="acme")
    monkeypatch.setattr(web, "_automation_service", lambda: service)
    client = TestClient(web.create_app())

    scoped = client.post("/api/automations", json={"name": "Nightly", "repo": "widgets"}, headers={
        "X-Automation-Credential-Id": "bad", "X-Automation-Credential": "bad",
    })
    assert scoped.status_code == 403
    assert client.get("/api/sign-in-accounts").status_code == 401



def _verification_session(state="queued"):
    import uuid

    from sandbox.automations import ModelSelection
    from sandbox.issue_workspace import (
        IssueVersion,
        VerificationSession,
    )

    return VerificationSession(
        id=uuid.uuid4().hex,
        repo="acme/widgets",
        number=9,
        state=state,
        issue_version=IssueVersion(
            title="Verify", body="Body", labels=[], fingerprint="fingerprint",
            updated_at="2026-12-07T00:00:00Z",
        ),
        model=ModelSelection(
            provider="codex", sign_in_id="fixture", model="verification"
        ),
    )


class FakeVerificationExecutor:
    def __init__(self, state="ready"):
        self.state = state
        self.calls = []
        self.sessions = []

    def execute(self, session, *, fence):
        from sandbox.issue_workspace import (
            VerificationEvidence,
            VerificationResult,
        )

        self.calls.append((session.id, fence))
        self.sessions.append(session)
        findings = VerificationResult(
            recommendation="valid",
            summary="The Issue still applies",
            evidence=[VerificationEvidence(file="src/app.py", lines="10-20")],
        )
        updates = {"findings": findings.model_dump(), "verified_at": "2026-12-07T00:00:00Z"}
        if self.state == "awaiting_answers":
            updates["questions"] = [
                {"id": "q1-1", "round": 1, "text": "Proceed?", "recommended_answer": "Yes"}
            ]
        else:
            updates["finished_at"] = "2026-12-07T00:00:00Z"
        return {"state": self.state, **updates}


def _verification_worker(tmp_path, *, executor_state="ready"):
    from datetime import datetime as _dt
    from datetime import timezone as _tz

    from sandbox.issue_workspace import IssueWorkspaceStore

    now = _dt(2026, 12, 7, tzinfo=_tz.utc)
    factory = FactoryStateStore(db_path=tmp_path / "factory.db")
    store = AutomationStore(factory.db_path)
    verification_store = IssueWorkspaceStore(
        factory.db_path, automations=store, clock=lambda: now.timestamp()
    )
    executor = FakeVerificationExecutor(executor_state)
    worker = AutomationWorker(
        factory, store, FakeExecutor(),
        verification_store=verification_store,
        verification_executor=executor,
    )
    return now, factory, store, verification_store, executor, worker


def test_worker_claims_a_queued_verification_and_releases_the_host_slot(tmp_path):
    now, _factory, store, verification_store, executor, worker = _verification_worker(tmp_path)
    session, _created = verification_store.create_or_active(_verification_session())

    assert worker._process_verification(now)
    ready = verification_store.get(session.id)
    assert ready.state == "ready"
    assert ready.findings.recommendation == "valid"
    assert executor.calls == [(session.id, 1)]
    assert store.claim_host_lease("different", "other", now.timestamp()) is not None


def test_worker_releases_the_slot_while_a_session_awaits_answers(tmp_path):
    now, _factory, store, verification_store, executor, worker = _verification_worker(
        tmp_path, executor_state="awaiting_answers"
    )
    session, _created = verification_store.create_or_active(_verification_session())

    assert worker._process_verification(now)
    waiting = verification_store.get(session.id)
    assert waiting.state == "awaiting_answers"
    assert waiting.finished_at is None
    assert waiting.questions[0].recommended_answer == "Yes"
    assert store.claim_host_lease("different", "other", now.timestamp()) is not None


def test_verification_claim_is_atomic_and_operations_are_fenced(tmp_path):
    now, _factory, _store, verification_store, _executor, _worker = _verification_worker(tmp_path)
    session, _created = verification_store.create_or_active(_verification_session())

    claimed, fence = verification_store.claim_queued("worker-one", now)
    assert claimed.id == session.id and fence == 1
    assert verification_store.claim_queued("worker-two", now) is None
    from sandbox.issue_workspace import SessionConflict

    with __import__("pytest").raises(SessionConflict):
        verification_store.update_session(session.id, fence=99, state="ready")


def test_worker_recovery_requeues_an_interrupted_verification(tmp_path):
    now, _factory, _store, verification_store, _executor, worker = _verification_worker(tmp_path)
    session, _created = verification_store.create_or_active(_verification_session("preparing"))

    worker.recover_active()

    assert verification_store.get(session.id).state == "queued"


def test_worker_claims_a_queued_continuation_with_its_runtime_identity(tmp_path):
    from sandbox.issue_workspace import VerificationRound, VerificationQuestion

    now, _factory, store, verification_store, executor, worker = _verification_worker(tmp_path)
    session, _created = verification_store.create_or_active(_verification_session())
    verification_store.update_session(
        session.id,
        state="awaiting_answers",
        thread_id="t" * 32,
        container_id="factory-automation-" + session.id,
        workspace_path="/workspace/" + session.id,
        remaining_seconds=120,
        deadline_at=None,
        rounds=[
            VerificationRound(
                index=1,
                state="awaiting",
                questions=[
                    VerificationQuestion(
                        id="r1-1",
                        round=1,
                        text="Proceed?",
                        recommended_answer="Yes",
                    )
                ],
            )
        ],
    )
    verification_store.submit_answers(
        session.id, 1, [{"question_id": "r1-1", "mode": "yes"}]
    )

    assert worker._process_verification(now)

    claimed = verification_store.get(session.id)
    assert executor.sessions[0].continue_pending is True
    assert executor.sessions[0].thread_id == "t" * 32
    assert claimed.state == "ready"
    assert store.claim_host_lease("different", "other", now.timestamp()) is not None
