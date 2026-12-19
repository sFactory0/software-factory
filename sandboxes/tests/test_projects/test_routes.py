"""GET /api/projects: read-only Factory Project inventory for the dashboard (ADR 0158)."""

from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from sandbox.deployments import _admission
from sandbox.projects import _routes
from sandbox.projects._manifest import ProjectManifest, ProjectManifestError
from sandbox.web import create_app

pytestmark = pytest.mark.slow_sandbox


MANIFEST = ProjectManifest(
    1,
    {
        "web": {"version": "2.0.0", "verified_commit": "a" * 40},
        "database": {"version": "1.2.0", "verified_commit": "b" * 40},
    },
)


class FakeStore:
    def __init__(self, repos=("loan-tracker",), manifests=None, error=None):
        self.repos = list(repos)
        self.manifests = (
            manifests if manifests is not None else {"loan-tracker": MANIFEST}
        )
        self.error = error

    def connected_repos(self):
        if self.error:
            raise self.error
        return self.repos

    def read(self, repo):
        if repo not in self.manifests:
            return None, None
        return SimpleNamespace(content=b"manifest"), self.manifests[repo]


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setenv("WEB_UI_USERNAME", "operator")
    monkeypatch.setenv("WEB_UI_PASSWORD", "private-password")
    monkeypatch.delenv("FACTORY_MAINTENANCE_TRACKING", raising=False)
    monkeypatch.setattr(_routes, "_store", lambda: FakeStore())
    with TestClient(create_app()) as client:
        client.auth = ("operator", "private-password")
        yield client


def test_projects_require_basic_auth(client):
    client.auth = None
    assert client.get("/api/projects").status_code == 401


def test_projects_lists_connected_repositories_and_features(client):
    response = client.get("/api/projects")
    assert response.status_code == 200
    assert response.json() == [
        {
            "repo": "loan-tracker",
            "features": [
                {"id": "web", "version": "2.0.0", "verified_commit": "a" * 40},
                {"id": "database", "version": "1.2.0", "verified_commit": "b" * 40},
            ],
        }
    ]


def test_one_project_can_be_read_by_name(client):
    response = client.get("/api/projects/loan-tracker")
    assert response.status_code == 200
    assert response.json()["repo"] == "loan-tracker"


def test_an_unknown_project_is_404(client):
    assert client.get("/api/projects/missing").status_code == 404


def test_an_invalid_project_name_is_400_and_not_echoed(client):
    response = client.get("/api/projects/..%2Fsecret")
    assert response.status_code in (400, 404)
    assert "secret" not in response.text


def test_a_store_failure_is_reported_without_its_detail(monkeypatch, client):
    monkeypatch.setattr(
        _routes,
        "_store",
        lambda: FakeStore(error=ProjectManifestError("secret-ish detail")),
    )
    response = client.get("/api/projects")
    assert response.status_code == 502
    assert "secret-ish" not in response.text


def test_a_bad_manifest_is_reported_without_its_detail(monkeypatch, client):
    monkeypatch.setattr(
        _routes,
        "_store",
        lambda: FakeStore(repos=("loan-tracker",), manifests={}, error=None),
    )
    response = client.get("/api/projects/loan-tracker")
    assert response.status_code == 404
    assert "traceback" not in response.text.lower()


def test_project_status_reports_host_visible_facts_and_explicit_unknowns(client, monkeypatch, tmp_path):
    monkeypatch.delenv("APPS_BASE_DOMAIN", raising=False)
    monkeypatch.setattr(_routes, "resolve_factory_root", lambda: tmp_path)
    response = client.get("/api/projects/loan-tracker/status")
    assert response.status_code == 200
    data = response.json()
    assert data["repo"] == "loan-tracker"
    keys = [section["key"] for section in data["sections"]]
    assert keys == ["instructions", "recorded", "remote", "deployment"]
    assert "checkout" not in keys and "payload" not in keys
    deployment = next(section for section in data["sections"] if section["key"] == "deployment")
    assert deployment["state"] == "unknown"
    assert "APPS_BASE_DOMAIN" in (deployment["error"] or "")
    assert data["next_action"]


def test_project_reads_stay_available_during_maintenance():
    assert _admission.is_read_only_http_request("GET", "/api/projects")
    assert _admission.is_read_only_http_request("GET", "/api/projects/loan-tracker")
    assert _admission.is_read_only_http_request("GET", "/api/projects/loan-tracker/status")
