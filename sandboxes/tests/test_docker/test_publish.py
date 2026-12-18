"""Publishing the environment image from the Factory Host: each step gates the next, and a failure saves nothing (ADR 0210)."""

from __future__ import annotations

from dataclasses import replace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from sandbox.docker import _auth, _login_routes, _publish
from sandbox.docker._errors import DockerAuthError, DockerError
from sandbox.docker._publish import PublishRefused

DIGEST = "sha256:" + "a" * 64
OTHER_DIGEST = "sha256:" + "b" * 64
TAG = "env-test"
SOURCE = "ghcr.io/example-owner/software-factory-environment"
SAVED = "docker.io/example-user/software-factory-environment"


class Store:
    """The Host Configuration seam: a dict that records every save."""

    def __init__(self, repository: str | None = None) -> None:
        self.values = {"docker_image_repository": repository} if repository else {}
        self.saves: list[tuple[str, str]] = []

    def resolve(self, name: str):
        return self.values.get(name)

    def save(self, name: str, value: str, *, verify: bool = True) -> dict:
        self.saves.append((name, value))
        self.values[name] = value
        return {}


class Registry:
    def __init__(self, granted=frozenset({"pull", "push"})) -> None:
        self._granted = granted

    def granted(self, path: str):
        return self._granted


class Harness:
    """Stubs for every network edge, recording the order the publication calls them."""

    def __init__(self, monkeypatch) -> None:
        self.calls: list[str] = []
        self.store = Store()
        self.granted = frozenset({"pull", "push"})
        self.copy_digest = DIGEST
        self.public_digest = DIGEST
        self.source_digest: str | None = DIGEST
        self.connection = _connection("example-user")
        self.basic_auth: tuple[str, str] | None = None
        self.repository_token: str | None = None
        monkeypatch.setattr(_publish, "HostConfig", lambda: self.store)
        monkeypatch.setattr(_publish, "owner", lambda: "example-owner")
        monkeypatch.setattr(_publish._auth, "load_connection", lambda: self.connection)
        monkeypatch.setattr(_publish._hub_auth, "ensure_registry_token", self._registry_token)
        monkeypatch.setattr(_publish._hub_auth, "hub_api_token", lambda username, pat, *, client=None: "hub-api-token")
        monkeypatch.setattr(_publish, "ghcr_digest", lambda repository, tag: self.source_digest)
        monkeypatch.setattr(_publish, "docker_digest", lambda repository, tag: self.public_digest)
        monkeypatch.setattr(_publish, "published_tag", lambda: TAG)
        monkeypatch.setattr(_publish, "current", lambda repository: True)
        monkeypatch.setattr(_publish._hub, "ensure_public_repository", self._ensure)
        monkeypatch.setattr(_publish._copy, "open_registry", self._open)
        monkeypatch.setattr(_publish._copy, "copy_image", self._copy)

    def _registry_token(self, connection, *, client=None):
        self.calls.append("registry token")
        return replace(connection, registry_token="hub-pat")

    def _ensure(self, namespace, name, token, *, client):
        self.repository_token = token
        self.calls.append(f"repository {namespace}/{name}")

    def _open(self, endpoint, path, *, actions, client, bearer=None, basic_auth=None):
        self.calls.append(f"open {endpoint.host} {actions}")
        if basic_auth is not None:
            self.basic_auth = basic_auth
        return Registry(self.granted) if "push" in actions else Registry(None)

    def _copy(self, source, source_path, reference, destination, destination_path, tag, *, progress=None):
        self.calls.append("copy")
        if progress is not None:
            progress("Copied 3 layers; 0 were already on Docker Hub.")
        return self.copy_digest


def _connection(account: str):
    return _auth.DockerConnection(account=account, access_token="hub-session", refresh_token="", expires_at=4_000_000_000.0)


@pytest.fixture(autouse=True)
def reset_job():
    _publish._JOB.update(state="idle", phase="", lines=[], error=None)
    yield
    _publish._JOB.update(state="idle", phase="", lines=[], error=None)


@pytest.fixture
def harness(monkeypatch) -> Harness:
    return Harness(monkeypatch)


def _run(**kwargs):
    phases: list[str] = []
    published = _publish.publish_image(progress=phases.append, **kwargs)
    return published, phases


def test_a_publication_creates_the_repository_copies_verifies_and_only_then_saves(harness):
    published, phases = _run()

    assert harness.calls == [
        "registry token",
        "open registry-1.docker.io pull,push",
        "repository example-user/software-factory-environment",
        "open ghcr.io pull",
        "copy",
    ]
    assert harness.basic_auth == ("example-user", "hub-pat")
    assert harness.repository_token == "hub-api-token"
    assert harness.store.saves == [("docker_image_repository", SAVED)]
    assert published.repository == SAVED and published.digest == DIGEST and published.tag == TAG
    assert phases[0].startswith("Reading the environment image")
    assert any("Confirming that Docker Hub serves" in line for line in phases)
    assert phases[-1] == "Saving the repository that Docker launches use."


def test_a_sign_in_without_push_access_stops_before_any_layer_moves(harness):
    harness.granted = frozenset({"pull"})

    with pytest.raises(PublishRefused, match="cannot push to docker.io/example-user") as caught:
        _run()

    assert "copy" not in harness.calls and "repository" not in " ".join(harness.calls)
    assert "Docker granted only pull" in str(caught.value)
    assert harness.store.saves == []


def test_a_copied_digest_that_differs_from_the_source_saves_nothing(harness):
    harness.copy_digest = OTHER_DIGEST

    with pytest.raises(DockerError, match="digest does not match"):
        _run()

    assert harness.store.saves == []


def test_a_repository_that_is_not_publicly_pullable_saves_nothing(harness):
    harness.public_digest = None

    with pytest.raises(DockerError, match="does not serve"):
        _run()

    assert harness.store.saves == []


def test_an_image_missing_on_ghcr_refuses_before_any_docker_call(harness):
    harness.source_digest = None

    with pytest.raises(DockerError, match="not published on GHCR") as caught:
        _run()

    assert harness.calls == []
    assert "Run the Development Sandbox Environment Image workflow" in str(caught.value)


def test_no_connection_refuses_before_reading_anything(harness):
    harness.connection = None

    with pytest.raises(PublishRefused, match="Sign in with Docker before publishing"):
        _run()

    assert harness.calls == []


def test_an_account_without_a_hub_username_is_refused_with_the_fix(harness):
    harness.connection = _connection("Docker account")

    with pytest.raises(PublishRefused, match="did not report a Docker Hub username"):
        _publish.start()


def test_a_refused_repository_call_keeps_the_saved_repository(harness, monkeypatch):
    harness.store.values["docker_image_repository"] = SAVED

    def refuse(namespace, name, token, *, client):
        raise DockerAuthError("Docker Hub refused to create the image repository for this sign-in (HTTP 403).")

    monkeypatch.setattr(_publish._hub, "ensure_public_repository", refuse)
    with pytest.raises(DockerError, match="refused to create"):
        _run()

    assert harness.store.values["docker_image_repository"] == SAVED
    assert harness.store.saves == []


def test_start_runs_in_the_background_and_reports_ready(harness, monkeypatch):
    monkeypatch.setattr(_publish, "start_background", lambda target, label: target())

    view = _publish.start()

    assert view["job"]["state"] == "ready"
    assert view["job"]["error"] is None
    assert view["repository"] == SAVED
    assert view["current"] is True


def test_a_failed_run_records_the_safe_message_and_stays_failed(harness, monkeypatch):
    monkeypatch.setattr(_publish, "start_background", lambda target, label: target())
    harness.copy_digest = OTHER_DIGEST

    view = _publish.start()

    assert view["job"]["state"] == "failed"
    assert "digest does not match" in view["job"]["error"]
    assert harness.store.saves == []


def test_a_second_publication_is_refused_while_one_runs(harness, monkeypatch):
    started: list[str] = []
    monkeypatch.setattr(_publish, "start_background", lambda target, label: started.append(label))

    _publish.start()

    with pytest.raises(_publish.PublishBusy):
        _publish.start()
    assert started == ["Docker image publication"]


def test_status_reports_the_saved_link_and_the_suggestion(harness, monkeypatch):
    harness.store.values["docker_image_repository"] = SAVED
    monkeypatch.setattr(_publish._auth, "load_connection", lambda: _connection("Example-User"))

    view = _publish.status()

    assert view["repository"] == SAVED
    assert view["suggested"] == SAVED
    assert view["tag"] == TAG
    assert view["current"] is True


def test_status_without_a_saved_repository_reads_current_as_unknown(harness):
    view = _publish.status()

    assert view["repository"] is None
    assert view["current"] is None


def test_the_publish_routes_map_busy_and_refusals_to_their_statuses(harness, monkeypatch):
    app = FastAPI()
    app.include_router(_login_routes.router)
    client = TestClient(app)
    monkeypatch.setattr(_publish, "start_background", lambda target, label: None)
    assert client.get("/api/docker-login/publish").status_code == 200

    first = client.post("/api/docker-login/publish")
    second = client.post("/api/docker-login/publish")

    assert first.status_code == 200 and first.json()["job"]["state"] == "running"
    assert second.status_code == 409
    harness.connection = None
    _publish._JOB.update(state="idle")
    refused = client.post("/api/docker-login/publish")
    assert refused.status_code == 422
    assert refused.json()["detail"] == "Sign in with Docker before publishing the sandbox image."
