"""Tests for the private host Deployment Backend HTTP boundary."""

from fastapi.testclient import TestClient

from sandbox.deployment_host import _server
from sandbox.deployment_host._commits import CommitComparison, CommitLookupNotConfigured


class Store:
    def __init__(self):
        self.queued = []

    def control_status(self):
        return {"enabled": True, "submissions": True, "active_config": "factory-config-" + "a" * 40}

    def list_jobs(self, _kind=None):
        return []

    def enqueue(self, kind, commit=None):
        value = {
            "kind": kind,
            "commit": commit,
            "deploy_id": "job-1",
            "config_id": "factory-config-private-reference",
            "claimed_by": "private-worker-id",
        }
        self.queued.append(value)
        return value


def test_authenticated_enqueue_uses_active_snapshot(monkeypatch):
    store = Store()
    monkeypatch.setattr(_server, "_store", lambda: store)
    monkeypatch.setenv("WEB_UI_USERNAME", "operator")
    monkeypatch.setenv("WEB_UI_PASSWORD", "secret")
    response = TestClient(_server.app).post(
        "/api/docs/deploy", auth=("operator", "secret"), json={"commit": "1" * 40}
    )
    assert response.status_code == 202
    assert store.queued[0]["config_id"] == "factory-config-private-reference"
    assert "config_id" not in response.json()
    assert "claimed_by" not in response.json()


def test_enqueue_rejects_unpinned_short_commit(monkeypatch):
    monkeypatch.setattr(_server, "_store", Store)
    monkeypatch.setenv("WEB_UI_USERNAME", "operator")
    monkeypatch.setenv("WEB_UI_PASSWORD", "secret")
    response = TestClient(_server.app).post(
        "/api/resources/deploy", auth=("operator", "secret"), json={"commit": "abc"}
    )
    assert response.status_code == 422


def test_authentication_is_required(monkeypatch):
    monkeypatch.setenv("WEB_UI_USERNAME", "operator")
    monkeypatch.setenv("WEB_UI_PASSWORD", "secret")
    response = TestClient(_server.app).get("/api/docs/deploy")
    assert response.status_code == 401


class Comparisons:
    def __init__(self, fail=None):
        self.calls = []
        self.fail = fail

    def current(self):
        self.calls.append("current")
        return CommitComparison(repository="acme/software-factory")

    def refresh(self, live_commit):
        self.calls.append(("refresh", live_commit))
        if self.fail:
            raise self.fail
        return CommitComparison(repository="acme/software-factory", last_success_at="2026-12-01T11:00:00Z")


def _auth(monkeypatch):
    monkeypatch.setenv("WEB_UI_USERNAME", "operator")
    monkeypatch.setenv("WEB_UI_PASSWORD", "secret")


def test_reading_commit_comparison_only_reads_saved_state(monkeypatch):
    comparisons = Comparisons()
    monkeypatch.setattr(_server, "_commits", lambda: comparisons)
    _auth(monkeypatch)
    response = TestClient(_server.app).get("/api/commits", auth=("operator", "secret"))
    assert response.status_code == 200
    assert response.json()["repository"] == "acme/software-factory"
    assert comparisons.calls == ["current"]


def test_refresh_passes_the_live_commit_to_the_lookup(monkeypatch):
    comparisons = Comparisons()
    monkeypatch.setattr(_server, "_commits", lambda: comparisons)
    _auth(monkeypatch)
    response = TestClient(_server.app).post(
        "/api/commits/refresh", auth=("operator", "secret"), json={"live_commit": "abc1234*"}
    )
    assert response.status_code == 200
    assert response.json()["last_success_at"] == "2026-12-01T11:00:00Z"
    assert comparisons.calls == [("refresh", "abc1234*")]


def test_refresh_without_a_body_still_looks_up_main(monkeypatch):
    comparisons = Comparisons()
    monkeypatch.setattr(_server, "_commits", lambda: comparisons)
    _auth(monkeypatch)
    assert TestClient(_server.app).post("/api/commits/refresh", auth=("operator", "secret")).status_code == 200
    assert comparisons.calls == [("refresh", None)]


def test_refresh_reports_missing_organization_as_unavailable(monkeypatch):
    monkeypatch.setattr(_server, "_commits", lambda: Comparisons(fail=CommitLookupNotConfigured("GH_ORG_NAME is not configured")))
    _auth(monkeypatch)
    response = TestClient(_server.app).post("/api/commits/refresh", auth=("operator", "secret"))
    assert response.status_code == 503
    assert "GH_ORG_NAME" in response.json()["detail"]


def test_commit_comparison_routes_require_authentication(monkeypatch):
    _auth(monkeypatch)
    client = TestClient(_server.app)
    assert client.get("/api/commits").status_code == 401
    assert client.post("/api/commits/refresh").status_code == 401
