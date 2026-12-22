"""Authenticated existing-thread adoption and frozen fallback configuration."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from unittest.mock import Mock

from fastapi.testclient import TestClient
import pytest

from sandbox.apps import FactoryStateStore, LaunchCoordinator, set_coordinator_factory
from sandbox.apps._features import SandboxFeatures
from sandbox.apps._retire import owned_directory
from sandbox.model_fallback import EnrollmentRequest, Policy
from sandbox.model_fallback import _runtime
from sandbox.model_fallback._service import Service
from sandbox.web import app


@pytest.fixture
def configured(tmp_path, monkeypatch):
    monkeypatch.setenv("WEB_UI_USERNAME", "operator")
    monkeypatch.setenv("WEB_UI_PASSWORD", "password")
    store = FactoryStateStore(root_dir=tmp_path)
    store.record_sandbox_features(SandboxFeatures(sandbox_id="sb-existing", t3=True, t3_url="https://t3.example", profile="profile-a"))
    coordinator = LaunchCoordinator(store=store, env={})
    coordinator._get_running_sandbox = Mock(return_value=object())
    coordinator.launch_fn = Mock(side_effect=AssertionError("Import must not launch a sandbox"))
    set_coordinator_factory(lambda: coordinator)
    snapshot = {
        "environment_id": "environment", "server_version": "0.1.11",
        "providers": [{"instance_id": "codex", "provider": "codex", "label": "Codex", "ready": True,
                       "enabled": True, "installed": True, "models": [{"slug": "primary"}, {"slug": "secondary"}]}],
        "projects": [{"id": "project", "workspaceRoot": "/root/repository", "title": "Repository"}],
        "threads": [{"id": "thread", "projectId": "project", "title": "Existing conversation", "status": "failed",
                     "lastErrorClass": "usage_limit", "latestRunId": "run-limited", "providerInstanceId": "codex",
                     "modelSelection": {"instanceId": "codex", "model": "primary"},
                     "worktreePath": "/root/.t3/worktrees/repository/work", "branch": "work"}],
    }
    monkeypatch.setattr(_runtime, "inspect", lambda sb: deepcopy(snapshot))
    install = Mock(return_value={"enabled": True})
    monkeypatch.setattr(_runtime, "apply", install)
    monkeypatch.setattr(_runtime, "state", Mock(return_value=None))
    yield store, Service(coordinator), snapshot, install
    set_coordinator_factory(None)


def test_routes_require_auth_and_do_not_read_any_sandbox_without_it(configured):
    _, service, _, _ = configured
    client = TestClient(app)
    for method, path in [("get", "/api/model-fallback"), ("put", "/api/model-fallback"),
                         ("get", "/api/sandboxes/sb-existing/t3-threads"),
                         ("post", "/api/sandboxes/sb-existing/t3-threads/thread"),
                         ("get", "/api/apps/app/fallback")]:
        assert getattr(client, method)(path).status_code == 401
    service.coordinator._get_running_sandbox.assert_not_called()


def test_import_keeps_thread_and_worktree_without_launch_or_prompt(configured):
    store, service, _, install = configured
    client = TestClient(app, headers={"Authorization": "Basic b3BlcmF0b3I6cGFzc3dvcmQ="})
    result = client.post("/api/sandboxes/sb-existing/t3-threads/thread", json={"mode": "off"})
    assert result.status_code == 200
    record = result.json()["app"]
    assert result.json()["created"] is True
    assert record["thread_id"] == "thread" and record["project_id"] == "project"
    assert record["workspace_path"] == "/root/.t3/worktrees/repository/work"
    assert record["repo_base_path"] == "/root/repository" and record["prompt"] == ""
    assert record["status"] == "ready" and record["workspace_ready"] and record["imported"]
    assert owned_directory(store.get_app(record["app_id"])) is None
    assert record["latest_request_id"] is None
    service.coordinator.launch_fn.assert_not_called()
    install.assert_not_called()


def test_concurrent_registration_is_idempotent_by_sandbox_and_thread(configured):
    store, service, _, _ = configured
    with ThreadPoolExecutor(max_workers=4) as executor:
        results = list(executor.map(lambda _: service.register("sb-existing", "thread", EnrollmentRequest(mode="off")), range(4)))
    assert sum(r["created"] for r in results) == 1
    assert len({r["app"]["app_id"] for r in results}) == 1
    assert len(store.list_apps()) == 1


def test_import_filters_explicit_waits_but_keeps_quota_failures(configured):
    _, service, snapshot, _ = configured
    base = snapshot["threads"][0]
    snapshot["threads"] += [dict(base, id="waiting", pendingRuntimeRequest={"kind": "approval"}),
                            dict(base, id="settled", settledOverride="settled"),
                            dict(base, id="child", lineage={"relationshipToParent": "subagent"}),
                            dict(base, id="idle", status="completed")]
    assert {t["id"] for t in service.discover("sb-existing")["threads"]} == {"thread", "idle"}
    snapshot["threads"][0]["pendingRuntimeRequest"] = {"kind": "user_input"}
    with pytest.raises(ValueError, match="no longer eligible"):
        service.register("sb-existing", "thread", EnrollmentRequest(mode="off"))


def test_saved_defaults_do_not_change_existing_enrollment(configured, monkeypatch):
    store, service, _, install = configured
    policy = Policy.model_validate({"enabled": True, "rules": [{"provider": "codex", "model": "primary", "sequence": [
        {"provider": "codex", "instance_id": "codex", "model": "secondary"}]}]})
    current = {"policy": policy}
    # Policy saves are refused (ADR 0239), so the default is changed at the read seam.
    monkeypatch.setattr(store, "get_fallback_policy", lambda: current["policy"])
    result = service.register("sb-existing", "thread", EnrollmentRequest())
    record = store.get_app(result["app"]["app_id"])
    assert record.fallback_sequence[0].model == "secondary"
    install.assert_called_once()
    assert install.call_args.args[2]["origin"]["model"] == "primary"
    current["policy"] = Policy()
    assert store.get_app(record.app_id).fallback_sequence[0].model == "secondary"
    assert not service.register("sb-existing", "thread", EnrollmentRequest(mode="off"))["created"]
    assert store.get_app(record.app_id).fallback_sequence[0].model == "secondary"


def test_unknown_sandbox_or_stopped_sandbox_is_not_imported(configured):
    _, service, _, _ = configured
    with pytest.raises(ValueError, match="recorded running"):
        service.discover("sb-unknown")
    service.coordinator._get_running_sandbox.return_value = None
    with pytest.raises(ValueError, match="no longer running"):
        service.register("sb-existing", "thread", EnrollmentRequest(mode="off"))


def test_policy_saves_are_refused_because_model_fallback_is_retired(configured):
    client = TestClient(app, headers={"Authorization": "Basic b3BlcmF0b3I6cGFzc3dvcmQ="})
    response = client.put("/api/model-fallback", json={"enabled": True, "rules": []})
    assert response.status_code == 409
    assert "retired" in response.json()["detail"]
    assert client.get("/api/model-fallback").json() == {"enabled": False, "rules": []}


def test_invalid_policy_and_custom_enrollment_are_rejected(configured):
    client = TestClient(app, headers={"Authorization": "Basic b3BlcmF0b3I6cGFzc3dvcmQ="})
    response = client.put("/api/model-fallback", json={"enabled": True, "rules": [
        {"provider": "codex", "model": "primary", "sequence": []}]})
    assert response.status_code == 422
    assert client.post("/api/sandboxes/sb-existing/t3-threads/thread", json={"mode": "custom"}).status_code == 422


def test_explicit_default_update_retains_starting_rule_after_an_automatic_switch(configured, monkeypatch):
    store, service, snapshot, install = configured
    original = {"instanceId": "codex", "model": "primary"}
    current = {"instanceId": "codex", "model": "secondary"}
    result = service.register("sb-existing", "thread", EnrollmentRequest(mode="off"))
    snapshot["threads"][0]["modelSelection"] = current
    monkeypatch.setattr(_runtime, "state", Mock(return_value={"origin": original, "current": current}))
    policy = Policy.model_validate({"enabled": True, "rules": [
        {"provider": "codex", "model": "primary", "sequence": [{"provider": "codex", "instance_id": "codex", "model": "third"}]},
        {"provider": "codex", "model": "secondary", "sequence": [{"provider": "codex", "instance_id": "codex", "model": "wrong-rule"}]},
    ]})
    monkeypatch.setattr(store, "get_fallback_policy", lambda: policy)
    service.apply(result["app"]["app_id"], EnrollmentRequest())
    payload = install.call_args.args[2]
    assert payload["origin"] == original and payload["current"] == current
    assert [choice["model"] for choice in payload["sequence"]] == ["third"]
