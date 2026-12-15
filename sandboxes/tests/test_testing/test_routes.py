from fastapi import FastAPI
from fastapi.testclient import TestClient

from sandbox.apps._store import FactoryStateStore
from sandbox.testing import TestRunStore, create_router
from sandbox.testing._artifacts import ArtifactStore
from .testing_support import seed_opencode


def test_routes_require_basic_auth_and_return_prerequisite_details(tmp_path, monkeypatch):
    monkeypatch.setenv("WEB_UI_USERNAME", "operator")
    monkeypatch.setenv("WEB_UI_PASSWORD", "secret")
    factory = FactoryStateStore(db_path=tmp_path / "factory.db")
    seed_opencode(factory)
    prerequisites = {key: (lambda: True) for key in ("opencode_sign_in", "github_access", "fixture_repository", "testing_worker", "runner_image")}
    app = FastAPI()
    app.include_router(create_router(store=TestRunStore(factory.database), prerequisite_checks=prerequisites, artifact_store=ArtifactStore(tmp_path), factory_store=factory))
    client = TestClient(app)
    assert client.get("/api/testing/components").status_code == 401
    response = client.get("/api/testing/components", auth=("operator", "secret"))
    assert response.status_code == 200
    assert response.json()["components"][0]["suites"][0]["can_start"] is True
    created = client.post("/api/testing/runs", auth=("operator", "secret"), json={"component":"automations", "suite":"live-issues", "client_request_id":"request_123"})
    assert created.status_code == 201
    repeated = client.post("/api/testing/runs", auth=("operator", "secret"), json={"component":"automations", "suite":"live-issues", "client_request_id":"request_123"})
    assert repeated.status_code == 200 and repeated.json()["id"] == created.json()["id"]
    conflict = client.post("/api/testing/runs", auth=("operator", "secret"), json={"component":"automations", "suite":"live-issues", "client_request_id":"request_456"})
    assert conflict.status_code == 409 and conflict.json()["detail"]["active_run"]["id"] == created.json()["id"]
    run_id = created.json()["id"]
    client.post("/api/testing/worker/claim", auth=("operator", "secret"), json={"worker_id":"worker", "lease_seconds":60, "runner_image":"runner:v1"})
    run_store = TestRunStore(factory.database)
    run_store.finish(run_id, "worker", {"outcome":"failed", "artifacts":["video.mp4"]})
    artifact_path = tmp_path / "testing-reports" / run_id / "video.mp4"
    artifact_path.parent.mkdir(parents=True)
    artifact_path.write_bytes(b"recording")
    served = client.get(f"/api/testing/runs/{run_id}/artifacts/video.mp4", auth=("operator", "secret"))
    assert served.status_code == 200 and served.content == b"recording"
    assert client.get(f"/api/testing/runs/{run_id}/artifacts/other.txt", auth=("operator", "secret")).status_code == 404


def test_create_returns_412_for_unmet_prerequisite(tmp_path, monkeypatch):
    monkeypatch.setenv("WEB_UI_USERNAME", "operator")
    monkeypatch.setenv("WEB_UI_PASSWORD", "secret")
    factory = FactoryStateStore(db_path=tmp_path / "factory.db")
    checks = {key: (lambda: False) for key in ("opencode_sign_in", "github_access", "fixture_repository", "testing_worker", "runner_image")}
    app = FastAPI()
    app.include_router(create_router(store=TestRunStore(factory.database), prerequisite_checks=checks, artifact_store=ArtifactStore(tmp_path), factory_store=factory))
    response = TestClient(app).post("/api/testing/runs", auth=("operator", "secret"), json={"component":"automations", "suite":"live-issues", "client_request_id":"request_321"})
    assert response.status_code == 412
    assert {item["key"] for item in response.json()["detail"]["missing"]} == set(checks)


def test_finish_without_report_is_recorded_as_a_failed_outcome(tmp_path, monkeypatch):
    monkeypatch.setenv("WEB_UI_USERNAME", "operator")
    monkeypatch.setenv("WEB_UI_PASSWORD", "secret")
    factory = FactoryStateStore(db_path=tmp_path / "factory.db")
    seed_opencode(factory)
    checks = {key: (lambda: True) for key in ("opencode_sign_in", "github_access", "fixture_repository", "testing_worker", "runner_image")}
    app = FastAPI()
    app.include_router(create_router(store=TestRunStore(factory.database), prerequisite_checks=checks, artifact_store=ArtifactStore(tmp_path), factory_store=factory))
    client = TestClient(app)
    auth = ("operator", "secret")
    run_id = client.post("/api/testing/runs", auth=auth, json={"component":"automations", "suite":"live-issues", "client_request_id":"request_555"}).json()["id"]
    client.post("/api/testing/worker/claim", auth=auth, json={"worker_id":"worker", "lease_seconds":60, "runner_image":"runner:v1"})
    response = client.post(f"/api/testing/runs/{run_id}/finish", auth=auth, json={"worker_id":"worker", "outcome":"error", "error":"setup failed"})
    assert response.status_code == 200
    assert response.json()["status"] == "error" and response.json()["active_slot"] is None
