"""FACTORY_INSTANCE_ROLE is declared per Vercel environment before a dashboard deploys (issue #765).

The dashboards fail closed without their role (ADR 0184), so a Production release writes ``live`` to
the production scope before it creates a deployment. A fake transport stands in for api.vercel.com.
"""

from __future__ import annotations

import pytest

from sandbox.provider_snapshots import ProviderSnapshotStore
from sandbox.vercel._client import VercelApi
from sandbox.vercel._dashboards import DATASET, SCOPE, VercelDashboardsService
from sandbox.vercel._service import VercelError
from sandbox.vercel._source import SourceDeployment

COMMIT = "c" * 40
ENV = {
    "FACTORY_DASHBOARD_VERCEL_PROJECT_ID": "prj-dashboard",
    "FACTORY_DEPLOYER_VERCEL_PROJECT_ID": "prj-deployer",
    "APPS_BASE_DOMAIN": "apps.example.test",
}


def env_url(project_id: str) -> str:
    return f"https://api.vercel.com/v10/projects/{project_id}/env?upsert=true"


class FakeTransport:
    """Records each Vercel REST request in order; refuses one project's FACTORY_INSTANCE_ROLE write."""

    def __init__(self, events: list | None = None, *, refuse_project: str | None = None):
        self.events = events if events is not None else []
        self.refuse_project = refuse_project
        self.calls: list[dict] = []

    def __call__(self, method, url, *, json=None, headers=None):
        self.calls.append({"method": method, "url": url, "json": json})
        self.events.append(("env", json["key"], json["target"][0]))
        if json["key"] == "FACTORY_INSTANCE_ROLE" and f"/projects/{self.refuse_project}/env" in url:
            return 403, {"error": {"message": "role write refused by the test transport"}}
        return 200, {"key": json["key"]}


class FakeSource:
    """The Vercel CLI upload seam; each call is a deployment created in the shared event log."""

    def __init__(self, events: list):
        self.events = events
        self.calls: list[tuple[str, str]] = []

    def __call__(self, commit: str, project_id: str) -> SourceDeployment:
        self.calls.append((commit, project_id))
        self.events.append(("deploy", project_id))
        return SourceDeployment(id=f"dpl-{project_id}", url=f"{project_id}.vercel.app", state="QUEUED")


def make_service(tmp_path, events: list, *, refuse_project: str | None = None):
    transport = FakeTransport(events, refuse_project=refuse_project)
    source = FakeSource(events)
    service = VercelDashboardsService(
        ProviderSnapshotStore(tmp_path / "factory.db"),
        lambda: {"team_id": None},
        lambda: "token",
        env=dict(ENV),
        api_factory=lambda token, *, team_id=None: VercelApi(token, team_id=team_id, transport=transport),
        source_upload=source,
        auth=None,
    )
    return service, transport, source


def test_a_production_release_declares_live_in_the_production_scope_before_it_deploys(tmp_path):
    events: list = []
    service, transport, source = make_service(tmp_path, events)

    service.deploy(COMMIT, kinds=["dashboard"])

    assert transport.calls[0] == {
        "method": "POST",
        "url": env_url("prj-dashboard"),
        "json": {"key": "FACTORY_INSTANCE_ROLE", "value": "live", "type": "plain", "target": ["production"]},
    }
    # The commit marker is still written, after the role and before the upload.
    assert [call["json"]["key"] for call in transport.calls] == [
        "FACTORY_INSTANCE_ROLE", "NEXT_PUBLIC_DASHBOARD_COMMIT",
    ]
    assert events == [
        ("env", "FACTORY_INSTANCE_ROLE", "production"),
        ("env", "NEXT_PUBLIC_DASHBOARD_COMMIT", "production"),
        ("deploy", "prj-dashboard"),
    ]
    assert source.calls == [(COMMIT, "prj-dashboard")]


def test_a_preview_scope_declares_staging_and_only_the_preview_target():
    transport = FakeTransport()

    VercelApi("token", transport=transport).set_instance_role("prj-dashboard", "preview")

    assert transport.calls == [{
        "method": "POST",
        "url": env_url("prj-dashboard"),
        "json": {"key": "FACTORY_INSTANCE_ROLE", "value": "staging", "type": "plain", "target": ["preview"]},
    }]


@pytest.mark.parametrize("refused", ["prj-dashboard", "prj-deployer"])
def test_a_refused_role_write_stops_the_release_before_any_deployment(tmp_path, refused):
    events: list = []
    service, _transport, source = make_service(tmp_path, events, refuse_project=refused)

    with pytest.raises(VercelError) as error:
        service.deploy(COMMIT)

    assert error.value.status == 403
    assert "FACTORY_INSTANCE_ROLE" in str(error.value)
    assert "no deployment was created" in str(error.value)
    assert source.calls == []
    assert not [event for event in events if event[0] == "deploy"]
    row = ProviderSnapshotStore(tmp_path / "factory.db").read(DATASET, SCOPE)
    assert row is not None
    assert row["payload"] is None
    assert row["error"] == str(error.value)
    assert row["attempted_at"] is not None
