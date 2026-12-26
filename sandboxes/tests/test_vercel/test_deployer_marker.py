"""The Deployment Dashboard's marker is written before its deployment (issue #946; ADR 0215).

The Deployment Dashboard's /api/health reports FACTORY_DEPLOYER_VERCEL_FINGERPRINT. The real Vercel client sends
each write through a fake transport that stands in for api.vercel.com, and one event log records every write and upload.
A call that would change the saved marker of a release at the same commit, with no deployment to carry it, is refused
(issue #977; ADR 0200 and ADR 0215).
"""

from __future__ import annotations

import urllib.parse

import pytest

from sandbox.provider_snapshots import ProviderSnapshotStore
from sandbox.vercel._client import VercelApi
from sandbox.vercel._dashboards import DATASET, SCOPE, VercelDashboardsService
from sandbox.vercel._service import VercelError
from sandbox.vercel._source import SourceDeployment

COMMIT = "c" * 40
OTHER = "d" * 40
MARKER = "e" * 64
CHANGED = "9" * 64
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
    """Records each REST write as ("env", project, key, value); refuses the deployer marker when asked, as a 403.

    A GET lists the production deployments in `rows` for its project, or returns one deployment from `states`; a read
    is recorded in `calls` but not as an event.
    """

    def __init__(self, events: list, *, refuse_marker: bool = False):
        self.events = events
        self.refuse_marker = refuse_marker
        self.calls: list[dict] = []
        self.rows: dict[str, list[dict]] = {}
        self.states: dict[str, dict] = {}

    def __call__(self, method, url, *, json=None, headers=None):
        self.calls.append({"method": method, "url": url, "json": json})
        if method == "GET" and "/v13/deployments/" in url:
            return 200, self.states[urllib.parse.urlsplit(url).path.rsplit("/", 1)[1]]
        if method == "GET":
            project = urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)["projectId"][0]
            return 200, {"deployments": self.rows.get(project, [])}
        project = url.split("/projects/", 1)[1].split("/", 1)[0]
        self.events.append(("env", project, json["key"], json["value"]))
        if self.refuse_marker and json["key"] == MARKER_KEY:
            return 403, {"error": {"message": "marker write refused by the test transport"}}
        return 200, {"key": json["key"]}


class FakeSource:
    """The Vercel CLI upload seam; each upload is recorded in the same event log as the writes, and `errors` fail it."""

    def __init__(self, events: list, errors: dict | None = None):
        self.events = events
        self.errors = errors or {}
        self.calls: list[tuple[str, str]] = []

    def __call__(self, commit: str, project_id: str) -> SourceDeployment:
        self.calls.append((commit, project_id))
        self.events.append(("deploy", project_id))
        if project_id in self.errors:
            raise self.errors[project_id]
        return SourceDeployment(
            id=f"dpl-{project_id}-{len(self.calls)}", url=f"{project_id}.vercel.app", state="QUEUED",
        )


def make_service(tmp_path, events: list, *, refuse_marker: bool = False, upload_errors: dict | None = None):
    transport = FakeTransport(events, refuse_marker=refuse_marker)
    source = FakeSource(events, upload_errors)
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


def production_row(project_id: str, commit: str) -> dict:
    return {
        "uid": f"dpl-{project_id}-{commit[:4]}", "url": f"{project_id}.vercel.app", "readyState": "READY",
        "meta": {"factoryCommit": commit},
    }


def saved_row(tmp_path):
    return ProviderSnapshotStore(tmp_path / "factory.db").read(DATASET, SCOPE)


def test_a_changed_deployer_marker_on_an_unchanged_release_is_refused_without_a_vercel_write(tmp_path):
    events: list = []
    service, transport, _source = make_service(tmp_path, events)
    service.deploy(COMMIT, kinds=["deployer"], input_fingerprints={"deployer": MARKER})
    before = (list(events), len(transport.calls), saved_row(tmp_path))

    with pytest.raises(VercelError) as error:
        service.deploy(COMMIT, kinds=["deployer"], input_fingerprints={"deployer": CHANGED})

    assert error.value.status == 409
    assert (events, len(transport.calls), saved_row(tmp_path)) == before


def test_a_refused_deployer_marker_change_writes_nothing_for_the_other_kind_either(tmp_path):
    events: list = []
    service, _transport, _source = make_service(tmp_path, events)
    service.deploy(COMMIT, kinds=["deployer"], input_fingerprints={"deployer": MARKER})
    before = (list(events), saved_row(tmp_path))

    # The dashboard has no release at COMMIT, so it would upload first if the refusal came after the writes.
    with pytest.raises(VercelError) as error:
        service.deploy(COMMIT, input_fingerprints={"deployer": CHANGED})

    assert error.value.status == 409
    assert (list(events), saved_row(tmp_path)) == before


@pytest.mark.parametrize("marker", [None, MARKER], ids=["absent", "equal"])
def test_an_absent_or_equal_deployer_marker_on_an_unchanged_release_is_a_no_op_as_before(tmp_path, marker):
    events: list = []
    service, _transport, _source = make_service(tmp_path, events)
    service.deploy(COMMIT, kinds=["deployer"], input_fingerprints={"deployer": MARKER})
    before_events = list(events)

    saved = service.deploy(
        COMMIT, kinds=["deployer"], input_fingerprints=None if marker is None else {"deployer": marker},
    )

    assert events == before_events
    assert saved["data"]["input_fingerprints"] == {"deployer": MARKER}


def test_a_changed_deployer_marker_is_refused_when_the_saved_marker_is_absent(tmp_path):
    events: list = []
    service, _transport, _source = make_service(tmp_path, events)
    service.deploy(COMMIT, kinds=["deployer"])  # an unmarked release writes an empty marker
    before = (list(events), saved_row(tmp_path))

    with pytest.raises(VercelError) as error:
        service.deploy(COMMIT, kinds=["deployer"], input_fingerprints={"deployer": MARKER})

    assert error.value.status == 409
    assert (list(events), saved_row(tmp_path)) == before


def test_a_changed_deployer_marker_for_a_new_commit_is_released_as_before(tmp_path):
    events: list = []
    service, _transport, _source = make_service(tmp_path, events)
    service.deploy(COMMIT, kinds=["deployer"], input_fingerprints={"deployer": MARKER})

    saved = service.deploy(OTHER, kinds=["deployer"], input_fingerprints={"deployer": CHANGED})

    assert fingerprint_events_and_deploys(events)[-2:] == [
        ("env", "prj-deployer", MARKER_KEY, CHANGED),
        ("deploy", "prj-deployer"),
    ]
    assert saved["data"]["input_fingerprints"] == {"deployer": CHANGED}


def uncertain_deployer_attempt(tmp_path, *, commit: str = COMMIT):
    """A release at `commit` whose upload failed after its marker was written; Vercel then lists that deployment."""
    events: list = []
    service, transport, source = make_service(
        tmp_path, events, upload_errors={"prj-deployer": RuntimeError("the Vercel CLI timed out")},
    )
    with pytest.raises(VercelError):
        service.deploy(commit, kinds=["deployer"], input_fingerprints={"deployer": MARKER})
    source.errors.clear()
    transport.rows["prj-deployer"] = [production_row("prj-deployer", commit)]
    return service, transport, events


def test_a_changed_marker_for_an_uncertain_attempt_found_at_its_commit_is_refused(tmp_path):
    service, _transport, events = uncertain_deployer_attempt(tmp_path)
    before = (list(events), saved_row(tmp_path))

    with pytest.raises(VercelError) as error:
        service.deploy(COMMIT, kinds=["deployer"], input_fingerprints={"deployer": CHANGED})

    assert error.value.status == 409
    assert (list(events), saved_row(tmp_path)) == before


def test_an_equal_marker_resolves_an_uncertain_attempt_found_at_its_commit_as_before(tmp_path):
    service, _transport, events = uncertain_deployer_attempt(tmp_path)
    before_events = list(events)

    resolved = service.deploy(COMMIT, kinds=["deployer"], input_fingerprints={"deployer": MARKER})

    assert events == before_events
    assert resolved["data"]["submission_attempts"] == {}
    assert resolved["data"]["deployments"]["deployer"]["id"] == f"dpl-prj-deployer-{COMMIT[:4]}"
    assert resolved["data"]["input_fingerprints"] == {"deployer": MARKER}


def test_a_changed_marker_for_an_uncertain_attempt_found_as_a_failed_deployment_is_refused(tmp_path):
    service, transport, events = uncertain_deployer_attempt(tmp_path)
    transport.rows["prj-deployer"] = [{**production_row("prj-deployer", COMMIT), "readyState": "ERROR"}]
    before = (list(events), saved_row(tmp_path))

    with pytest.raises(VercelError) as error:
        service.deploy(COMMIT, kinds=["deployer"], input_fingerprints={"deployer": CHANGED})

    assert error.value.status == 409
    assert (list(events), saved_row(tmp_path)) == before


def test_a_recovered_deploy_uploads_a_changed_marker_after_an_uncertain_attempt_at_another_commit(tmp_path):
    events: list = []
    service, _transport, source = make_service(
        tmp_path, events, upload_errors={"prj-deployer": RuntimeError("the Vercel CLI timed out")},
    )
    with pytest.raises(VercelError):
        service.deploy(OTHER, kinds=["deployer"], input_fingerprints={"deployer": MARKER})
    source.errors.clear()

    # The recovery uploads COMMIT, which submits a deployment, so the held rule is never evaluated on this path. The
    # test pins that the changed marker is written with the new deployment and that the attempt at OTHER is cleared.
    saved = service.deploy(COMMIT, kinds=["deployer"], input_fingerprints={"deployer": CHANGED}, recover=True)

    assert fingerprint_events_and_deploys(events)[-2:] == [
        ("env", "prj-deployer", MARKER_KEY, CHANGED),
        ("deploy", "prj-deployer"),
    ]
    assert saved["data"]["submission_attempts"] == {}
    assert saved["data"]["input_fingerprints"] == {"deployer": CHANGED}


def failed_deployer_release(tmp_path):
    """A release at COMMIT whose marker was written and whose deployment Vercel then reports as ERROR."""
    events: list = []
    service, transport, _source = make_service(tmp_path, events)
    service.deploy(COMMIT, kinds=["deployer"], input_fingerprints={"deployer": MARKER})
    deployment_id = service.status()["data"]["deployments"]["deployer"]["id"]
    transport.states[deployment_id] = {"id": deployment_id, "url": "prj-deployer.vercel.app", "readyState": "ERROR"}
    service.refresh(kinds=["deployer"])
    return service, transport, events


def test_a_deploy_uploads_a_failed_release_at_the_same_commit_again_with_a_changed_marker(tmp_path):
    service, _transport, events = failed_deployer_release(tmp_path)

    saved = service.deploy(COMMIT, kinds=["deployer"], input_fingerprints={"deployer": CHANGED})

    assert fingerprint_events_and_deploys(events)[-2:] == [
        ("env", "prj-deployer", MARKER_KEY, CHANGED),
        ("deploy", "prj-deployer"),
    ]
    assert saved["data"]["deployments"]["deployer"]["id"] == "dpl-prj-deployer-2"
    assert saved["data"]["input_fingerprints"] == {"deployer": CHANGED}


def make_record_service(tmp_path):
    events: list = []
    service, transport, _source = make_service(tmp_path, events)
    transport.rows = {
        project: [production_row(project, COMMIT), production_row(project, OTHER)]
        for project in ("prj-dashboard", "prj-deployer")
    }
    return service, transport


@pytest.mark.parametrize(
    "saved_marker, changed", [(MARKER, CHANGED), (None, MARKER)], ids=["changed", "absent"],
)
def test_a_record_that_changes_a_same_commit_deployer_marker_is_refused_without_a_provider_lookup(
    tmp_path, saved_marker, changed,
):
    service, transport = make_record_service(tmp_path)
    service.record(COMMIT, input_fingerprints=None if saved_marker is None else {"deployer": saved_marker})
    before = (len(transport.calls), saved_row(tmp_path))

    with pytest.raises(VercelError) as error:
        service.record(COMMIT, input_fingerprints={"deployer": changed})

    assert error.value.status == 409
    assert (len(transport.calls), saved_row(tmp_path)) == before


def test_a_first_time_record_saves_its_marker_as_before(tmp_path):
    service, _transport = make_record_service(tmp_path)

    first = service.record(COMMIT, input_fingerprints={"deployer": MARKER})

    assert first["data"]["input_fingerprints"] == {"deployer": MARKER}


def test_a_record_at_a_new_commit_saves_a_changed_marker_as_before(tmp_path):
    service, _transport = make_record_service(tmp_path)
    service.record(COMMIT, input_fingerprints={"deployer": MARKER})

    new_commit = service.record(OTHER, input_fingerprints={"deployer": CHANGED})

    assert new_commit["data"]["input_fingerprints"] == {"deployer": CHANGED}


def test_an_equal_record_at_the_same_commit_saves_its_marker_as_before(tmp_path):
    service, _transport = make_record_service(tmp_path)
    service.record(OTHER, input_fingerprints={"deployer": CHANGED})

    equal = service.record(OTHER, input_fingerprints={"deployer": CHANGED})

    assert equal["data"]["input_fingerprints"] == {"deployer": CHANGED}


def test_a_record_refuses_a_changed_marker_for_a_failed_release_at_the_same_commit(tmp_path):
    service, transport, _events = failed_deployer_release(tmp_path)
    before = (len(transport.calls), saved_row(tmp_path))

    with pytest.raises(VercelError) as error:
        service.record(COMMIT, input_fingerprints={"deployer": CHANGED})

    assert error.value.status == 409
    assert (len(transport.calls), saved_row(tmp_path)) == before


def test_a_record_refuses_a_changed_marker_after_an_uncertain_attempt_at_the_same_commit(tmp_path):
    service, transport, _events = uncertain_deployer_attempt(tmp_path)
    before = (len(transport.calls), saved_row(tmp_path))

    with pytest.raises(VercelError) as error:
        service.record(COMMIT, input_fingerprints={"deployer": CHANGED})

    assert error.value.status == 409
    assert (len(transport.calls), saved_row(tmp_path)) == before


def test_an_uncertain_attempt_at_another_commit_does_not_refuse_a_changed_marker_at_this_commit(tmp_path):
    service, transport, _events = uncertain_deployer_attempt(tmp_path, commit=OTHER)
    transport.rows = {project: [production_row(project, COMMIT)] for project in ("prj-dashboard", "prj-deployer")}

    recorded = service.record(COMMIT, input_fingerprints={"deployer": CHANGED})

    assert recorded["data"]["input_fingerprints"] == {"deployer": CHANGED}
    # The attempt at OTHER is not held at COMMIT, so record keeps it rather than clearing it.
    assert recorded["data"]["submission_attempts"]["deployer"]["commit"] == OTHER


def test_a_record_with_the_same_marker_after_an_uncertain_attempt_records_the_found_deployment(tmp_path):
    service, transport, events = uncertain_deployer_attempt(tmp_path)
    transport.rows["prj-dashboard"] = [production_row("prj-dashboard", COMMIT)]
    before_events = list(events)

    recorded = service.record(COMMIT, input_fingerprints={"deployer": MARKER})

    assert events == before_events
    assert recorded["data"]["submission_attempts"] == {}
    assert recorded["data"]["deployments"]["deployer"]["id"] == f"dpl-prj-deployer-{COMMIT[:4]}"
    assert recorded["data"]["input_fingerprints"] == {"deployer": MARKER}
