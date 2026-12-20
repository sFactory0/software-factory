from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
import json

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from sandbox.apps._github_repos import CachedGitHubRepo, RepositoryCatalogCache
from sandbox.apps import FactoryStateStore
from sandbox.automations import AutomationConflict, AutomationService, AutomationStore, Readiness, TaskCreate, TaskUpdate, create_router, dispatch_due
from sandbox.automations._scheduler import AUTOMATION_TIMEZONE
from sandbox.automation_runtime._integration import make_service

pytestmark = pytest.mark.slow_sandbox


MODELS = [
    {"provider": "codex", "model": "gpt", "option_key": "reasoningEffort", "options": ["low", "high"]},
    {"provider": "claude", "model": "claude-subagent", "option_key": "effort", "options": ["low", "high"]},
]


def setup(tmp_path, *, checker=None, clock=None, model_catalog=lambda: MODELS):
    store = AutomationStore(tmp_path / "factory.db", clock=clock)
    catalog = RepositoryCatalogCache(org="acme", repos=[CachedGitHubRepo(full_name="acme/widgets", name="widgets", owner="acme", default_branch="trunk")])
    service = AutomationService(store, repo_catalog=catalog, allowed_org="acme", checker=checker,
                                sign_in_ready=lambda provider, sign_in: True, model_catalog=model_catalog)
    return store, service


def draft(service):
    return service.create(TaskCreate(name="Nightly", repo="widgets", prompt="Inspect"))


def ready(service, task):
    task = service.store.get_task(task.id)
    return service.store.set_task(type(task).model_validate({**task.model_dump(), "readiness": {"ready": True, "detail": "ok", "checks": []}, "image_digest": "sha256:abc", "models": [{"provider": "codex", "sign_in_id": "main", "model": "gpt", "options": {}}]}))


def test_standalone_service_uses_builtin_model_catalog(tmp_path):
    from sandbox.agent_config._core import load_default

    _, service = setup(tmp_path, model_catalog=None)
    assert service.model_catalog is None
    assert service.list()["models"] == load_default()["t3"]["models"]


def test_list_reports_authoritative_automation_timezone_even_when_empty(tmp_path):
    _, service = setup(tmp_path)
    empty = service.list()
    assert empty["tasks"] == []
    assert empty["timezone"] == AUTOMATION_TIMEZONE

    app = FastAPI()
    app.include_router(create_router(lambda: service, management_permission=lambda request: True))
    client = TestClient(app)
    assert client.get("/api/automations").json()["timezone"] == AUTOMATION_TIMEZONE

    draft(service)
    populated = service.list()
    assert len(populated["tasks"]) == 1
    assert populated["timezone"] == AUTOMATION_TIMEZONE


def test_composed_service_uses_effective_model_catalog_and_fails_closed(tmp_path):
    factory = FactoryStateStore(root_dir=tmp_path / "factory")
    factory.save_repo_catalog(RepositoryCatalogCache(
        org="acme",
        repos=[CachedGitHubRepo(full_name="acme/widgets", name="widgets", owner="acme", default_branch="trunk")],
    ))
    store = AutomationStore(factory.db_path)
    service = make_service(factory, store)
    expected = factory.get_agent_config()[0]["t3"]["models"]
    assert service.list()["models"] == expected

    def unavailable():
        raise RuntimeError("Orchestration Spec unavailable")

    factory.get_agent_config = unavailable
    with pytest.raises(RuntimeError, match="Orchestration Spec unavailable"):
        service.list()
    app = FastAPI()
    app.include_router(create_router(lambda: service, management_permission=lambda request: True))
    response = TestClient(app, raise_server_exceptions=False).get("/api/automations")
    assert response.status_code == 500


def test_catalog_scope_revision_and_immutable_run_snapshot(tmp_path):
    store, svc = setup(tmp_path)
    with pytest.raises(ValueError, match="organization"):
        svc.create(TaskCreate(name="bad", repo="other/widgets"))
    task = draft(svc)
    assert task.repo == "acme/widgets" and task.branch == "trunk"
    ready(svc, task)
    run = svc.run_now(task.id)
    saved = svc.update(task.id, TaskUpdate(name="Changed", repo="widgets", expected_revision=1))
    assert saved.revision == 2 and not saved.enabled
    assert store.get_run_snapshot(run.id).revision == 1
    with pytest.raises(AutomationConflict): svc.update(task.id, TaskUpdate(name="Stale", repo="widgets", expected_revision=1))


def test_fail_closed_check_and_activation_requires_digest_and_signin(tmp_path):
    _, svc = setup(tmp_path)
    task = draft(svc)
    checked = svc.check(task.id)
    assert not checked.readiness.ready
    with pytest.raises(ValueError, match="runtime checks"):
        svc.enable(task.id, True)
    _, working = setup(tmp_path / "good", checker=lambda task: {"readiness": {"ready": True, "detail": "all tools present", "checks": []}, "image_digest": "sha256:abc"})
    active = draft(working)
    active = working.check(active.id)
    active = working.store.set_task(type(active).model_validate({**active.model_dump(), "models": [{"provider": "codex", "sign_in_id": "primary", "model": "gpt", "options": {}}]}))
    assert working.enable(active.id, True).enabled


def test_repository_scoped_hashed_registration_credential_and_router(tmp_path):
    store, svc = setup(tmp_path)
    credential_id, token = store.issue_credential(["acme/widgets"])
    assert store.authorize_credential(credential_id, token, "acme/widgets")
    assert not store.authorize_credential(credential_id, token, "acme/other")
    app = FastAPI()
    app.include_router(create_router(lambda: svc, management_permission=lambda request: True))
    client = TestClient(app)
    response = client.post("/api/automations", json={"name": "Nightly", "repo": "widgets"}, headers={"X-Automation-Credential-Id": credential_id, "X-Automation-Credential": token})
    assert response.status_code == 200
    denied = client.post("/api/automations", json={"name": "Other", "repo": "other/widgets"}, headers={"X-Automation-Credential-Id": credential_id, "X-Automation-Credential": token})
    assert denied.status_code == 400


def test_registration_routes_accept_dashboard_auth_and_fail_closed_on_bad_scope(tmp_path):
    store, svc = setup(tmp_path)
    checked = []
    app = FastAPI()
    app.include_router(create_router(lambda: svc, management_permission=lambda request: checked.append(request.url.path)))
    client = TestClient(app)
    dashboard = client.post("/api/automations", json={"name": "Dashboard task", "repo": "widgets"})
    assert dashboard.status_code == 200
    assert checked == ["/api/automations"]
    task_id = dashboard.json()["id"]
    dashboard_check = client.post(f"/api/automations/{task_id}/check")
    assert dashboard_check.status_code == 200
    assert checked[-1] == f"/api/automations/{task_id}/check"
    invalid_scope = client.post("/api/automations", json={"name": "No fallback", "repo": "widgets"}, headers={
        "X-Automation-Credential-Id": "missing", "X-Automation-Credential": "invalid",
        "Authorization": "Basic dashboard-injected",
    })
    assert invalid_scope.status_code == 403
    assert checked == ["/api/automations", f"/api/automations/{task_id}/check"]


def test_dashboard_can_issue_catalog_scoped_credential_once_and_revoke(tmp_path):
    store, svc = setup(tmp_path)
    app = FastAPI()
    app.include_router(create_router(lambda: svc, management_permission=lambda request: True))
    client = TestClient(app)
    issued = client.post("/api/automations/credentials", json={"repositories": ["widgets"]})
    assert issued.status_code == 200
    secret = issued.json()["credential"]
    cid = issued.json()["id"]
    assert store.authorize_credential(cid, secret, "acme/widgets")
    listing = client.get("/api/automations/credentials")
    assert listing.status_code == 200
    assert listing.json() == {"credentials": [{"id": cid, "repositories": ["acme/widgets"], "revoked": False}]}
    assert secret not in listing.text and "digest" not in listing.text
    assert client.delete(f"/api/automations/credentials/{cid}").json() == {"revoked": True}
    assert not store.authorize_credential(cid, secret, "acme/widgets")
    import sqlite3
    with sqlite3.connect(store.db_path) as connection:
        stored = connection.execute("SELECT digest FROM automation_credentials WHERE id=?", (cid,)).fetchone()[0]
    assert stored != secret
    assert client.post("/api/automations/credentials", json={"repositories": ["other/repo"]}).status_code == 400


def test_registration_cli_posts_task_and_check_with_scoped_headers(tmp_path, monkeypatch, capsys):
    from io import BytesIO
    from sandbox import automations_cli

    spec = tmp_path / "task.json"
    spec.write_text(json.dumps({"name": "Nightly", "repo": "acme/widgets", "prompt": "Inspect"}))
    monkeypatch.setenv("FACTORY_AUTOMATIONS_URL", "https://factory.example/api/automations")
    monkeypatch.setenv("FACTORY_AUTOMATION_CREDENTIAL_ID", "credential-id")
    monkeypatch.setenv("FACTORY_AUTOMATION_CREDENTIAL", "do-not-print-this")
    seen = []

    class Response(BytesIO):
        def __enter__(self): return self
        def __exit__(self, *_args): self.close()

    def fake_urlopen(request, timeout):
        seen.append((request.full_url, request.method, request.get_header("X-automation-credential-id"), request.get_header("X-automation-credential"), timeout))
        payload = {"id": "task-id"} if request.method == "POST" and request.full_url.endswith("/api/automations") else {"readiness": {"ready": False}}
        return Response(json.dumps(payload).encode())

    monkeypatch.setattr(automations_cli, "urlopen", fake_urlopen)
    assert automations_cli.main(["register", str(spec)]) == 0
    output = capsys.readouterr().out
    assert '"id": "task-id"' in output
    assert '"ready": false' in output
    assert "do-not-print-this" not in output
    assert seen == [
        ("https://factory.example/api/automations", "POST", "credential-id", "do-not-print-this", 60),
        ("https://factory.example/api/automations/task-id/check", "POST", "credential-id", "do-not-print-this", 60),
    ]


def test_occurrence_claim_is_atomic_and_grace_expiration_is_durable(tmp_path):
    store, svc = setup(tmp_path)
    task = draft(svc)
    ready(svc, task)
    svc.enable(task.id, True)
    # Due at 09:00 IST, still inside the 30 minute grace period.
    now = datetime.fromisoformat("2026-12-03T09:10:00+05:30")
    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(lambda _: dispatch_due(store, now=now), range(8)))
    all_runs = [run for group in results for run in group]
    assert len(all_runs) == 1 and all_runs[0].status == "queued"
    assert dispatch_due(store, now=datetime.fromisoformat("2026-12-04T09:31:00+05:30"))[0].status == "missed"


def test_fenced_host_wide_lease_and_resume_terminals(tmp_path):
    clock = [100.0]
    store, svc = setup(tmp_path, clock=lambda: clock[0])
    task = draft(svc); ready(svc, task)
    first = svc.run_now(task.id); other = svc.run_now(task.id)
    fence = store.claim_host_lease(first.id, "worker-a", 100.0)
    assert fence is not None
    assert store.claim_host_lease(other.id, "worker-b", 101.0) is None
    with pytest.raises(AutomationConflict, match="fenced"):
        store.update_run(first.id, fence=fence + 1, status="completed")
    store.update_run(first.id, fence=fence, status="quota_blocked")
    assert store.renew_host_lease(first.id, fence, 102.0)
    assert store.append_log(first.id, "Authorization: Bearer topsecret", fence=fence).logs == ["Authorization: Bearer [REDACTED]"]
    store.assert_fence(first.id, fence)
    clock[0] = 162.0
    with pytest.raises(AutomationConflict, match="expired"):
        store.update_run(first.id, fence=fence, status="completed")
    with pytest.raises(AutomationConflict, match="expired"):
        store.assert_fence(first.id, fence)
    from sandbox.automations._recovery import RecoveryInspection

    svc.recovery_verifier = lambda _run: RecoveryInspection(True, True, True)
    assert svc.resume(first.id).resume_of == first.id
    with pytest.raises(ValueError, match="cannot be resumed"):
        svc.resume(other.id)


def test_schedule_time_requires_strict_ist_hhmm_format():
    for value in ("9:00", "24:00", "12:60", " 09:00", "09:00\n"):
        with pytest.raises(ValueError, match="strict HH:MM"):
            TaskCreate(name="Nightly", repo="widgets", schedule_time=value)


def test_activation_and_manual_run_share_actionability_checks(tmp_path):
    _store, svc = setup(tmp_path)
    task = draft(svc)
    task = svc.store.set_task(task.model_copy(update={
        "prompt": "", "readiness": Readiness(ready=True, detail="ok", checks=[]), "image_digest": "sha256:abc",
    }))
    with pytest.raises(ValueError, match="non-empty prompt"):
        svc.run_now(task.id)
    task = svc.store.set_task(task.model_copy(update={
        "prompt": "Inspect", "models": [],
    }))
    with pytest.raises(ValueError, match="Provider/model selection"):
        svc.enable(task.id, True)
    with pytest.raises(ValueError, match="Provider/model selection"):
        svc.run_now(task.id)


def test_cancel_active_run_records_request_for_executor(tmp_path):
    store, svc = setup(tmp_path)
    run = store.create_run(draft(svc), "manual")
    store.update_run(run.id, status="running")
    assert svc.cancel(run.id).status == "cancel_requested"
    assert svc.cancel(run.id).status == "cancel_requested"


def test_publication_receipts_and_declined_proposal_survive_reopen(tmp_path):
    store, svc = setup(tmp_path)
    task = draft(svc); run = store.create_run(task, "manual")
    store.receipt(run.id, "uncertain", branch="automation/task", detail="request timed out")
    store.record_proposal(task.repo, "fingerprint-1", "declined", "https://example.test/pr/1")
    reopened = AutomationStore(tmp_path / "factory.db")
    assert reopened.get_receipt(run.id)["state"] == "uncertain"
    assert reopened.get_proposal(task.repo, "fingerprint-1")["state"] == "declined"
    assert reopened.open_proposal(task.repo) is None


def test_worker_claim_enforces_grace_and_sets_deadline_atomically(tmp_path):
    store, svc = setup(tmp_path)
    task = ready(svc, draft(svc))
    due = "2026-12-03T09:00:00+05:30"
    expired = store.create_run(task, "scheduled", scheduled_at=due)
    assert store.claim_worker_run(expired.id, "worker", datetime.fromisoformat("2026-12-03T09:31:00+05:30")) is None
    assert store.get_run(expired.id).status == "missed"
    on_time = store.create_run(task, "scheduled", scheduled_at=due)
    result = store.claim_worker_run(on_time.id, "worker", datetime.fromisoformat("2026-12-03T09:20:00+05:30"))
    assert result[0].status == "preparing"
    assert result[0].deadline_at == "2026-12-03T10:50:00+05:30"


def test_skill_validation_next_run_and_bad_credential_status(tmp_path):
    from sandbox.automations import next_run_at
    store, svc = setup(tmp_path)
    with pytest.raises(ValueError, match="authoring-sandbox path"):
        svc.create(TaskCreate(name="Bad", repo="widgets", prompt="Inspect", skill="Read ~/secret/SKILL.md"))
    task = svc.create(TaskCreate(name="Good", repo="widgets", prompt="Inspect",
                                 skill="Use /state/task-inputs/skills/SKILL.md",
                                 files={"skills/SKILL.md": "steps"}))
    task = ready(svc, task)
    task = svc.enable(task.id, True)
    assert next_run_at(task, store=store, now=datetime.fromisoformat("2026-12-03T08:00:00+05:30")) == "2026-12-03T09:00:00+05:30"
    listing = svc.list()
    assert listing["next_runs"][task.id]
    assert any(m["provider"] == "claude" for m in listing["models"])

    app = FastAPI()
    app.include_router(create_router(lambda: svc, management_permission=lambda request: True))
    client = TestClient(app)
    bad = client.post("/api/automations", json={"name": "Probe", "repo": "unknown/repo"},
                      headers={"X-Automation-Credential-Id": "bad", "X-Automation-Credential": "bad"})
    assert bad.status_code == 403
    bad_check = client.post("/api/automations/missing-id/check",
                            headers={"X-Automation-Credential-Id": "bad", "X-Automation-Credential": "bad"})
    assert bad_check.status_code == 403



def test_run_list_omits_orchestration_but_canvas_returns_it(tmp_path):
    store, svc = setup(tmp_path)
    task = ready(svc, draft(svc))
    run = svc.run_now(task.id)
    store.update_run(run.id, orchestration={
        "captured_at": "2026-12-05T12:00:00+00:00",
        "subtasks": [{"id": "thread-child", "title": "Inspect", "status": "running"}],
    })

    listed = svc.list()["runs"][0]
    assert "orchestration" not in listed

    canvas = svc.canvas(run.id)
    assert canvas["task"]["name"] == "Nightly"
    assert canvas["run"]["orchestration"]["subtasks"][0]["title"] == "Inspect"


def test_opencode_readiness_uses_the_unified_sign_in_store(tmp_path):
    from sandbox.apps._store import FactoryStateStore
    from sandbox.sign_ins import SignIns

    factory = FactoryStateStore(root_dir=tmp_path / "factory")
    factory.save_repo_catalog(RepositoryCatalogCache(
        org="acme",
        repos=[CachedGitHubRepo(full_name="acme/widgets", name="widgets", owner="acme", default_branch="trunk")],
    ))
    service = make_service(factory, AutomationStore(factory.db_path))
    assert service.sign_in_ready("opencode", "opencode") is False
    signs = SignIns(factory.database)
    sign_in_id = signs.create_account("opencode", "Go")["sign_ins"][0]["id"]
    assert service.sign_in_ready("opencode", sign_in_id) is False
    signs.set_credentials(sign_in_id, {"key": b"sk-go-readiness-key"})
    assert service.sign_in_ready("opencode", sign_in_id) is True
    assert service.sign_in_ready("opencode", None) is True
    assert service.sign_in_ready("opencode", "another") is False
