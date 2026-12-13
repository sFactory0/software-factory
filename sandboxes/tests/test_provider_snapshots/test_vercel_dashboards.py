"""Explicit Vercel submissions for the two dashboards."""

from __future__ import annotations

from sandbox.provider_snapshots import ProviderSnapshotStore
from sandbox.vercel._dashboards import VercelDashboardsService


class FakeApi:
    def project(self, project_id):
        return {"id": project_id, "name": project_id, "link": {"repoId": "42", "productionBranch": "main"}}

    def __init__(self):
        self.created: list[dict] = []
        self.deploy_count = 0
        self.states = {
            "d1": {"id": "d1", "url": "dashboard.vercel.app", "readyState": "READY"},
            "d2": {"id": "d2", "url": "deployer.vercel.app", "readyState": "READY"},
        }
        self.fail_refresh = False

    def set_project_env(self, project_id, key, value):
        self.created.append({"kind": "env", "project": project_id, "key": key, "value": value})

    def create_deployment(self, **kwargs):
        self.deploy_count += 1
        self.created.append({"kind": "deploy", **kwargs})
        return {"id": f"d{self.deploy_count}", "url": f"{kwargs['project']['name']}.vercel.app",
                "readyState": "QUEUED"}

    def deployment(self, deployment_id):
        if self.fail_refresh:
            raise RuntimeError("provider unavailable")
        return self.states[deployment_id]


def _service(tmp_path, **kwargs):
    api = FakeApi()
    env = {
        "FACTORY_DASHBOARD_VERCEL_PROJECT_ID": "prj-dashboard",
        "FACTORY_DEPLOYER_VERCEL_PROJECT_ID": "prj-deployer",
    }
    health = kwargs.pop("health", lambda url: {
        "dashboard_commit": "a" * 40, "deployer_commit": "a" * 40,
    })
    return VercelDashboardsService(
        ProviderSnapshotStore(tmp_path / "factory.db"),
        lambda: {"team_id": None},
        lambda: "token",
        env=env,
        api_factory=lambda token, *, team_id=None: api,
        health=health,
        **kwargs,
    ), api


def test_status_is_saved_only_and_deploy_submits_both_projects(tmp_path):
    service, api = _service(tmp_path)
    assert service.status()["available"] is False
    assert service.status()["configured"] is True

    saved = service.deploy("a" * 40)
    assert saved["available"] is True
    assert saved["data"]["commit"] == "a" * 40
    assert saved["data"]["complete"] is False
    assert [item for item in api.created if item["kind"] == "env"] == [
        {"kind": "env", "project": "prj-dashboard", "key": "NEXT_PUBLIC_DASHBOARD_COMMIT", "value": "a" * 40},
        {"kind": "env", "project": "prj-deployer", "key": "NEXT_PUBLIC_DASHBOARD_COMMIT", "value": "a" * 40},
    ]
    assert len([item for item in api.created if item["kind"] == "deploy"]) == 2


def test_refresh_verifies_both_health_commits_before_complete(tmp_path):
    service, _api = _service(tmp_path)
    service.deploy("a" * 40)
    refreshed = service.refresh()
    assert refreshed["data"]["complete"] is True
    assert refreshed["data"]["deployments"]["dashboard"]["verified"] is True
    assert refreshed["data"]["deployments"]["deployer"]["verified"] is True


def test_refresh_health_mismatch_keeps_the_release_incomplete(tmp_path):
    service, _api = _service(tmp_path, health=lambda url: {"dashboard_commit": "b" * 40})
    service.deploy("a" * 40)
    refreshed = service.refresh()
    assert refreshed["data"]["complete"] is False
    assert refreshed["data"]["deployments"]["dashboard"]["verified"] is False


def test_refresh_failure_retains_the_saved_submission(tmp_path):
    service, api = _service(tmp_path)
    service.deploy("a" * 40)
    api.fail_refresh = True
    failed = service.refresh()
    assert failed["available"] is True
    assert failed["data"]["commit"] == "a" * 40
    assert failed["error"]
