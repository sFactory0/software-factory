"""Tests for the private host Deployment Backend HTTP boundary."""

from fastapi.testclient import TestClient

from sandbox.deployment_host import _server
from sandbox.deployment_host._commits import (
    CommitComparison, CommitLookupNotConfigured, CommitTarget, Comparison, DeployedSide,
)


class Store:
    def __init__(self):
        self.queued = []

    def control_status(self):
        return {"enabled": True, "submissions": True, "active_config": "factory-config-" + "a" * 40}

    def list_jobs(self, _kind=None):
        return []

    def worker_status(self):
        return {
            "dashboard": {"alive": True, "pid": "pid-dash",
                          "last_seen": "2026-12-13T12:00:00+00:00", "free_bytes": 40 * 1024**3},
            "resources": {"alive": False, "pid": "pid-res",
                          "last_seen": "2026-12-13T11:00:00+00:00", "free_bytes": 2 * 1024**3},
            "docs": {"alive": True, "pid": "pid-docs",
                     "last_seen": "2026-12-13T12:00:00+00:00", "free_bytes": 40 * 1024**3},
        }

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


def test_status_reports_worker_liveness_and_live_free_space(monkeypatch):
    monkeypatch.setattr(_server, "_store", Store)
    monkeypatch.setenv("WEB_UI_USERNAME", "operator")
    monkeypatch.setenv("WEB_UI_PASSWORD", "secret")
    response = TestClient(_server.app).get("/api/status", auth=("operator", "secret"))

    assert response.status_code == 200
    body = response.json()
    assert body["enabled"] is True
    assert body["workers"]["dashboard"]["alive"] is True
    assert body["workers"]["resources"]["alive"] is False
    # A dead worker's last reading is not presented as the current disk state.
    assert body["disk_free_bytes"] == 40 * 1024**3
    assert body["min_free_bytes"] == 8 * 1024**3
    assert "active_config" not in body


def test_status_requires_authentication(monkeypatch):
    monkeypatch.setenv("WEB_UI_USERNAME", "operator")
    monkeypatch.setenv("WEB_UI_PASSWORD", "secret")
    assert TestClient(_server.app).get("/api/status").status_code == 401


def test_authentication_is_required(monkeypatch):
    monkeypatch.setenv("WEB_UI_USERNAME", "operator")
    monkeypatch.setenv("WEB_UI_PASSWORD", "secret")
    response = TestClient(_server.app).get("/api/docs/deploy")
    assert response.status_code == 401


class Comparisons:
    def __init__(self, fail=None):
        self.calls = []
        self.fail = fail
        self.record = CommitComparison(repository="acme/software-factory")

    def current(self):
        self.calls.append("current")
        return self.record

    def refresh(self, live_commits):
        self.calls.append(("refresh", live_commits))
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


def test_refresh_accepts_the_legacy_dashboard_only_body(monkeypatch):
    comparisons = Comparisons()
    monkeypatch.setattr(_server, "_commits", lambda: comparisons)
    _auth(monkeypatch)
    response = TestClient(_server.app).post(
        "/api/commits/refresh", auth=("operator", "secret"), json={"live_commit": "abc1234*"}
    )
    assert response.status_code == 200
    assert response.json()["last_success_at"] == "2026-12-01T11:00:00Z"
    assert comparisons.calls == [("refresh", {"dashboard": "abc1234*"})]


def test_refresh_passes_every_deploy_kind_to_the_lookup(monkeypatch):
    comparisons = Comparisons()
    monkeypatch.setattr(_server, "_commits", lambda: comparisons)
    _auth(monkeypatch)
    live = {"dashboard": "a" * 40, "resources": "b" * 40, "docs": "c" * 40}
    response = TestClient(_server.app).post(
        "/api/commits/refresh", auth=("operator", "secret"),
        json={"live_commit": live["dashboard"], "live_commits": live},
    )
    assert response.status_code == 200
    assert comparisons.calls == [("refresh", live)]


def test_refresh_without_a_body_still_looks_up_main(monkeypatch):
    comparisons = Comparisons()
    monkeypatch.setattr(_server, "_commits", lambda: comparisons)
    _auth(monkeypatch)
    assert TestClient(_server.app).post("/api/commits/refresh", auth=("operator", "secret")).status_code == 200
    assert comparisons.calls == [("refresh", {"dashboard": None})]


def test_refresh_reports_missing_organization_as_unavailable(monkeypatch):
    monkeypatch.setattr(_server, "_commits", lambda: Comparisons(fail=CommitLookupNotConfigured("GH_ORG_NAME is not configured")))
    _auth(monkeypatch)
    response = TestClient(_server.app).post("/api/commits/refresh", auth=("operator", "secret"))
    assert response.status_code == 503
    assert "GH_ORG_NAME" in response.json()["detail"]


def test_saved_record_exposes_the_legacy_dashboard_mirror(monkeypatch):
    comparisons = Comparisons()
    comparisons.record = CommitComparison(
        repository="acme/software-factory",
        targets={
            "dashboard": CommitTarget(
                deployed=DeployedSide(requested="a" * 40),
                comparison=Comparison(
                    state="behind", deployed_sha="a" * 40, main_sha="b" * 40,
                    behind_main=2, ahead_of_main=0,
                ),
            ),
        },
    )
    monkeypatch.setattr(_server, "_commits", lambda: comparisons)
    _auth(monkeypatch)
    body = TestClient(_server.app).get("/api/commits", auth=("operator", "secret")).json()
    assert body["targets"]["dashboard"]["comparison"]["state"] == "behind"
    assert body["deployed"]["requested"] == "a" * 40
    assert body["comparison"]["state"] == "behind"


def test_refresh_rejects_an_unknown_deploy_kind(monkeypatch):
    comparisons = Comparisons()
    monkeypatch.setattr(_server, "_commits", lambda: comparisons)
    _auth(monkeypatch)
    response = TestClient(_server.app).post(
        "/api/commits/refresh", auth=("operator", "secret"),
        json={"live_commits": {"nonexistent": "a" * 40}},
    )
    assert response.status_code == 422
    assert comparisons.calls == []


def test_commit_comparison_routes_require_authentication(monkeypatch):
    _auth(monkeypatch)
    client = TestClient(_server.app)
    assert client.get("/api/commits").status_code == 401
    assert client.post("/api/commits/refresh").status_code == 401


def test_a_factory_host_connection_updates_only_the_active_snapshot(monkeypatch, tmp_path):
    from sandbox.deployment_host import DeploymentStore, SnapshotStore

    monkeypatch.setenv("FACTORY_DEPLOYMENT_DIR", str(tmp_path / "state"))
    monkeypatch.setenv("FACTORY_DEPLOYMENT_SNAPSHOT_DIR", str(tmp_path / "snapshots"))
    snapshots = SnapshotStore()
    old = snapshots.put({
        "GH_TOKEN": "token", "GH_ORG_NAME": "acme", "RESOURCE_PLANE_SSH_HOST": "old.example.com",
        "RESOURCE_PLANE_SSH_PRIVATE_KEY": "old-key\n", "FACTORY_HOST_KNOWN_HOSTS": "old-pin\n",
    })
    store = DeploymentStore()
    store.activate_config(old)
    monkeypatch.setenv("WEB_UI_USERNAME", "operator")
    monkeypatch.setenv("WEB_UI_PASSWORD", "secret")
    response = TestClient(_server.app).post(
        "/api/config/connection", auth=("operator", "secret"),
        json={"host": "new.example.com", "user": "deploy", "port": 2222,
              "private_key": "new-key\n", "known_hosts": "new-pin\n"},
    )
    assert response.status_code == 200
    active = store.control_status()["active_config"]
    assert active != old
    values = snapshots.get(active)
    assert values["GH_TOKEN"] == "token" and values["GH_ORG_NAME"] == "acme"
    assert values["FACTORY_HOST_SSH_HOST"] == "new.example.com"
    assert values["FACTORY_HOST_SSH_USER"] == "deploy" and values["FACTORY_HOST_SSH_PORT"] == "2222"
    assert values["FACTORY_HOST_SSH_PRIVATE_KEY"] == "new-key\n"
    assert values["FACTORY_HOST_KNOWN_HOSTS"] == "new-pin\n"
    assert not {"RESOURCE_PLANE_SSH_HOST", "RESOURCE_PLANE_SSH_PRIVATE_KEY", "DEPLOYMENT_HOST_SSH_KEY"} & values.keys()
    # The old snapshot is untouched, so a running job that captured it keeps its configuration.
    assert snapshots.get(old)["RESOURCE_PLANE_SSH_HOST"] == "old.example.com"


def test_a_connection_update_requires_an_active_deployment_configuration(monkeypatch, tmp_path):
    monkeypatch.setenv("FACTORY_DEPLOYMENT_DIR", str(tmp_path / "state"))
    monkeypatch.setenv("FACTORY_DEPLOYMENT_SNAPSHOT_DIR", str(tmp_path / "snapshots"))
    monkeypatch.setenv("WEB_UI_USERNAME", "operator")
    monkeypatch.setenv("WEB_UI_PASSWORD", "secret")
    response = TestClient(_server.app).post(
        "/api/config/connection", auth=("operator", "secret"),
        json={"host": "new.example.com", "user": "root", "port": 22,
              "private_key": "new-key\n", "known_hosts": "new-pin\n"},
    )
    assert response.status_code == 409


class JobStore:
    """Holds one dashboard job whose record a test can change between polls."""

    def __init__(self, record):
        self.record = record

    def get(self, _kind, deploy_id):
        return self.record if deploy_id == self.record["deploy_id"] else None


def _job(logs):
    return {
        "deploy_id": "dash-1", "status": "building", "current_label": "Building",
        "logs": logs, "created_at": "2026-12-15T07:00:00+00:00", "updated_at": "2026-12-15T07:00:01+00:00",
    }


def test_unchanged_job_poll_answers_304_without_the_log_tail(monkeypatch):
    logs = [f"line {index}" for index in range(200)]
    monkeypatch.setattr(_server, "_store", lambda: JobStore(_job(logs)))
    monkeypatch.setenv("WEB_UI_USERNAME", "operator")
    monkeypatch.setenv("WEB_UI_PASSWORD", "secret")
    client = TestClient(_server.app)

    first = client.get("/api/dashboard/deploy/dash-1", auth=("operator", "secret"))
    assert first.status_code == 200
    assert first.json()["logs"] == logs
    etag = first.headers["etag"]

    second = client.get("/api/dashboard/deploy/dash-1", auth=("operator", "secret"), headers={"If-None-Match": etag})
    assert second.status_code == 304
    assert second.content == b""
    assert second.headers["etag"] == etag


def test_changed_job_poll_answers_the_new_record_with_a_new_validator(monkeypatch):
    store = JobStore(_job(["line 0"]))
    monkeypatch.setattr(_server, "_store", lambda: store)
    monkeypatch.setenv("WEB_UI_USERNAME", "operator")
    monkeypatch.setenv("WEB_UI_PASSWORD", "secret")
    client = TestClient(_server.app)
    etag = client.get("/api/dashboard/deploy/dash-1", auth=("operator", "secret")).headers["etag"]

    store.record = _job(["line 0", "line 1"])
    changed = client.get("/api/dashboard/deploy/dash-1", auth=("operator", "secret"), headers={"If-None-Match": etag})

    assert changed.status_code == 200
    assert changed.json()["logs"] == ["line 0", "line 1"]
    assert changed.headers["etag"] != etag


def test_stale_validator_never_answers_304_for_a_changed_record(monkeypatch):
    monkeypatch.setattr(_server, "_store", lambda: JobStore(_job(["line 0"])))
    monkeypatch.setenv("WEB_UI_USERNAME", "operator")
    monkeypatch.setenv("WEB_UI_PASSWORD", "secret")

    response = TestClient(_server.app).get(
        "/api/dashboard/deploy/dash-1", auth=("operator", "secret"), headers={"If-None-Match": '"not-the-record"'},
    )
    assert response.status_code == 200
    assert response.json()["logs"] == ["line 0"]


def test_health_and_status_report_the_revision_the_image_was_built_from(monkeypatch):
    monkeypatch.setenv("FACTORY_REVISION", "a" * 40)
    monkeypatch.setattr(_server, "_store", Store)
    monkeypatch.setenv("WEB_UI_USERNAME", "operator")
    monkeypatch.setenv("WEB_UI_PASSWORD", "secret")
    client = TestClient(_server.app)

    assert client.get("/health").json()["revision"] == "a" * 40
    assert client.get("/api/status", auth=("operator", "secret")).json()["revision"] == "a" * 40
