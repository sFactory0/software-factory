"""The Deployment Dashboard's marker is written before its deployment (issue #946; ADR 0215).

The Deployment Dashboard's /api/health reports FACTORY_DEPLOYER_VERCEL_FINGERPRINT. The real Vercel client sends
each write through a fake transport that stands in for api.vercel.com, and one event log records every write and upload.
"""

from __future__ import annotations

import pytest

from sandbox.provider_snapshots import ProviderSnapshotStore
from sandbox.vercel._client import VercelApi
from sandbox.vercel._dashboards import DATASET, SCOPE, VercelDashboardsService
from sandbox.vercel._service import VercelError
from sandbox.vercel._source import SourceDeployment

COMMIT = "c" * 40
OTHER = "d" * 40
MARKER = "e" * 64
DASHBOARD_MARKER = "f" * 64
MARKER_KEY = "FACTORY_DEPLOYER_VERCEL_FINGERPRINT"
ENV = {
    "FACTORY_DASHBOARD_VERCEL_PROJECT_ID": "prj-dashboard",
    "FACTORY_DEPLOYER_VERCEL_PROJECT_ID": "prj-deployer",
    "APPS_BASE_DOMAIN": "apps.example.test",
}


def env_url(project_id: str) -> str:
    return f"https://api.vercel.com/v10/projects/{project_id}/env?upsert=true"


class FakeTransport:
    """Records each REST write as ("env", project, key, value); refuses the deployer marker when asked, as a 403."""

    def __init__(self, events: list, *, refuse_marker: bool = False):
        self.events = events
        self.refuse_marker = refuse_marker
        self.calls: list[dict] = []

    def __call__(self, method, url, *, json=None, headers=None):
        self.calls.append({"method": method, "url": url, "json": json})
        project = url.split("/projects/", 1)[1].split("/", 1)[0]
        self.events.append(("env", project, json["key"], json["value"]))
        if self.refuse_marker and json["key"] == MARKER_KEY:
            return 403, {"error": {"message": "marker write refused by the test transport"}}
        return 200, {"key": json["key"]}


class FakeSource:
    """The Vercel CLI upload seam; each upload is recorded in the same event log as the writes."""

    def __init__(self, events: list):
        self.events = events
        self.calls: list[tuple[str, str]] = []

    def __call__(self, commit: str, project_id: str) -> SourceDeployment:
        self.calls.append((commit, project_id))
        self.events.append(("deploy", project_id))
        return SourceDeployment(id=f"dpl-{project_id}", url=f"{project_id}.vercel.app", state="QUEUED")


def make_service(tmp_path, events: list, *, refuse_marker: bool = False):
    transport = FakeTransport(events, refuse_marker=refuse_marker)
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


def fingerprint_events_and_deploys(events: list) -> list:
    """The marker writes and the deployments, in the order they happened."""
    return [event for event in events if event[0] == "deploy" or (event[0] == "env" and "FINGERPRINT" in event[2])]


def test_a_release_writes_the_deployer_fingerprint_to_its_project_before_that_deployment(tmp_path):
    events: list = []
    service, transport, _source = make_service(tmp_path, events)

    service.deploy(COMMIT, input_fingerprints={"dashboard": DASHBOARD_MARKER, "deployer": MARKER})

    assert {
        "method": "POST",
        "url": env_url("prj-deployer"),
        "json": {"key": MARKER_KEY, "value": MARKER, "type": "plain", "target": ["production"]},
    } in transport.calls
    # The Factory Dashboard reports no marker, so only the deployer's fingerprint key is ever written.
    assert [event[1:] for event in events if event[0] == "env" and "FINGERPRINT" in event[2]] == [
        ("prj-deployer", MARKER_KEY, MARKER),
    ]
    assert events.index(("env", "prj-deployer", MARKER_KEY, MARKER)) < events.index(("deploy", "prj-deployer"))


def test_an_unmarked_deployer_release_replaces_a_previous_marker_with_an_empty_value(tmp_path):
    events: list = []
    service, _transport, _source = make_service(tmp_path, events)
    service.deploy(COMMIT, kinds=["deployer"], input_fingerprints={"deployer": MARKER})

    service.deploy(OTHER, kinds=["deployer"])

    assert fingerprint_events_and_deploys(events) == [
        ("env", "prj-deployer", MARKER_KEY, MARKER),
        ("deploy", "prj-deployer"),
        ("env", "prj-deployer", MARKER_KEY, ""),
        ("deploy", "prj-deployer"),
    ]


def test_a_refused_deployer_marker_write_creates_no_deployer_deployment_or_attempt(tmp_path):
    events: list = []
    service, _transport, source = make_service(tmp_path, events, refuse_marker=True)

    with pytest.raises(VercelError) as error:
        service.deploy(COMMIT, kinds=["deployer"], input_fingerprints={"deployer": MARKER})

    assert error.value.status == 403
    assert source.calls == []
    assert not [event for event in events if event[0] == "deploy"]
    row = ProviderSnapshotStore(tmp_path / "factory.db").read(DATASET, SCOPE)
    assert row is not None
    assert row["payload"] is None
    assert row["error"] == str(error.value)
