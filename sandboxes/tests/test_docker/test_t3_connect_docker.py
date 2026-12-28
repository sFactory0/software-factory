"""T3 Connect for Docker Cloud sandboxes: the Docker adapter's contract, per-sandbox dispatch, the link routes and the
launch's default link (ADR 0114, ADR 0210)."""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from sandbox.docker._client import DockerExecResult
from sandbox.docker._errors import DockerNotFound, DockerUnavailable
from sandbox.sandbox_backend import sandbox_backend
from sandbox.t3_connect import _integration, _routes, _service
from sandbox.t3_connect._dispatch import BackendAdapter
from sandbox.t3_connect._docker_sandbox import DockerSandboxAdapter
from sandbox.t3_connect._sandbox import SandboxAccessError

pytestmark = pytest.mark.slow_sandbox

SANDBOX = "docker-abc123"
RELAY_SECRET = "relay-challenge-secret"


class ScriptedClient:
    """Docker's management and exec calls for one sandbox, scripted and recorded."""

    def __init__(self, *, status="running", error=None, exit_code=0, stdout="null") -> None:
        self.status = status
        self.error = error
        self.exit_code = exit_code
        self.stdout = stdout
        self.files: dict[str, tuple[bytes, int]] = {}
        self.commands: list[tuple[list[str], dict]] = []

    def get_sandbox(self, uid: str) -> dict:
        if self.error is not None:
            raise self.error
        return {"core": {"status": self.status}}

    def exec(self, uid: str, cmd, *, env=None, working_dir=None, user=None) -> DockerExecResult:
        self.commands.append((list(cmd), dict(env or {})))
        return DockerExecResult(exit_code=self.exit_code, stdout=self.stdout, stderr="")

    def write_file(self, uid: str, path: str, content: bytes, *, mode: int = 0o600) -> None:
        self.files[path] = (content, mode)


class FeatureStore:
    """The one store call backend resolution makes: the recorded Sandbox Features of a sandbox."""

    def __init__(self, backends: dict[str, str]) -> None:
        self._backends = backends

    def get_sandbox_features(self, sandbox_id: str):
        backend = self._backends.get(sandbox_id)
        return SimpleNamespace(backend=backend) if backend else None


def test_a_docker_sandbox_is_running_only_while_docker_reports_it_running():
    assert DockerSandboxAdapter(ScriptedClient()).is_running(SANDBOX) is True
    assert DockerSandboxAdapter(ScriptedClient(status="stopped")).is_running(SANDBOX) is False


def test_a_docker_sandbox_reported_missing_is_not_running():
    assert DockerSandboxAdapter(ScriptedClient(error=DockerNotFound("gone"))).is_running(SANDBOX) is False


def test_a_docker_outage_is_no_verdict_so_a_live_sandbox_is_never_unlinked():
    with pytest.raises(SandboxAccessError):
        DockerSandboxAdapter(ScriptedClient(error=DockerUnavailable("down"))).is_running(SANDBOX)


def test_describe_reads_the_environment_and_port_from_the_sandbox_t3_directory():
    client = ScriptedClient(stdout=json.dumps({"environment_id": "env-1", "port": 3775, "name": "n"}))

    details = DockerSandboxAdapter(client).describe(SANDBOX)

    assert (details["environment_id"], details["port"], details["profile"]) == ("env-1", 3775, None)
    cmd, _ = client.commands[-1]
    assert cmd[:2] == ["python3", "-c"]
    assert cmd[-1] == "/sandbox/.t3"


def test_a_relay_payload_reaches_the_script_through_a_private_file_not_the_command_line():
    client = ScriptedClient(stdout=json.dumps("proof-value"))
    payload = {"challenge": RELAY_SECRET, "relayIssuer": "https://relay.test"}

    assert DockerSandboxAdapter(client).link_proof(SANDBOX, None, payload) == "proof-value"

    (path, (content, mode)), = client.files.items()
    assert path.startswith("/sandbox/.t3/factory-connect-") and path.endswith(".json")
    assert mode == 0o600
    assert json.loads(content) == payload
    cmd, env = client.commands[-1]
    assert cmd[:2] == ["/bin/sh", "-c"]
    assert env["FACTORY_CONNECT_PAYLOAD"] == path
    assert env["FACTORY_CONNECT_OPERATION"] == "proof"
    assert env["FACTORY_CONNECT_BASE"] == "/sandbox/.t3"
    assert RELAY_SECRET not in " ".join(cmd)


def test_a_rejected_script_raises_without_echoing_the_payload():
    client = ScriptedClient(exit_code=1, stdout="")

    with pytest.raises(SandboxAccessError) as rejected:
        DockerSandboxAdapter(client).apply_config(SANDBOX, None, {"challenge": RELAY_SECRET})

    assert "T3 Code Server is unavailable" in str(rejected.value)
    assert RELAY_SECRET not in str(rejected.value)


def test_clearing_the_config_runs_the_unlink_operation():
    client = ScriptedClient(stdout=json.dumps({"ok": True}))

    DockerSandboxAdapter(client).clear_config(SANDBOX, None)

    _, env = client.commands[-1]
    assert env["FACTORY_CONNECT_OPERATION"] == "unlink"


class RecordingAdapter:
    def __init__(self, name: str, calls: list) -> None:
        self.name = name
        self.calls = calls

    def is_running(self, sandbox_id, profile):
        self.calls.append((self.name, sandbox_id, profile))
        return True


@pytest.mark.parametrize(("sandbox_id", "recorded", "expected"), [
    ("docker-1", "docker", "docker"),
    ("sb-2", "modal", "modal"),
    ("sb-3", None, "modal"),
    ("docker-4", None, "docker"),
    ("openshell-5", None, "openshell"),
])
def test_a_sandboxs_backend_comes_from_its_record_and_then_its_id(sandbox_id, recorded, expected):
    store = FeatureStore({sandbox_id: recorded} if recorded else {})

    assert sandbox_backend(store, sandbox_id) == expected


def test_each_link_is_operated_by_the_adapter_of_the_backend_that_launched_it():
    calls: list = []
    store = FeatureStore({"sb-1": "modal", "docker-2": "docker"})
    adapter = BackendAdapter(store, modal=RecordingAdapter("modal", calls), docker=RecordingAdapter("docker", calls))

    adapter.is_running("sb-1", "alpha")
    adapter.is_running("docker-2", None)

    assert calls == [("modal", "sb-1", "alpha"), ("docker", "docker-2", None)]


def _client(store: FeatureStore) -> TestClient:
    app = FastAPI()
    app.include_router(_routes.create_router(store_getter=lambda: store))
    return TestClient(app)


@pytest.fixture
def link_requests(monkeypatch):
    calls: list = []

    def request_link(store, sandbox_id, profile, enabled, name=None):
        calls.append((sandbox_id, profile, enabled))
        return {"sandbox_id": sandbox_id, "status": "linking", "desired": enabled}

    monkeypatch.setattr(_service, "request_link", request_link)
    return calls


def test_turning_on_a_running_docker_sandbox_requests_its_link_without_a_modal_profile(monkeypatch, link_requests):
    monkeypatch.setattr(DockerSandboxAdapter, "is_running", lambda self, sandbox_id, profile=None: True)

    response = _client(FeatureStore({})).post(f"/api/sandboxes/{SANDBOX}/t3-connect", json={"enabled": True})

    assert response.status_code == 200
    assert link_requests == [(SANDBOX, None, True)]


def test_turning_on_a_docker_sandbox_that_is_not_running_is_refused(monkeypatch, link_requests):
    monkeypatch.setattr(DockerSandboxAdapter, "is_running", lambda self, sandbox_id, profile=None: False)

    response = _client(FeatureStore({})).post(f"/api/sandboxes/{SANDBOX}/t3-connect", json={"enabled": True})

    assert response.status_code == 409
    assert link_requests == []


def test_turning_off_a_docker_sandbox_needs_no_running_check(monkeypatch, link_requests):
    def no_check(self, sandbox_id, profile=None):
        raise AssertionError("unlinking must not wait on a running check")

    monkeypatch.setattr(DockerSandboxAdapter, "is_running", no_check)

    response = _client(FeatureStore({})).post(f"/api/sandboxes/{SANDBOX}/t3-connect", json={"enabled": False})

    assert response.status_code == 200
    assert link_requests == [(SANDBOX, None, False)]


def test_a_docker_sandbox_with_a_modal_profile_is_refused(link_requests):
    response = _client(FeatureStore({})).post(
        f"/api/sandboxes/{SANDBOX}/t3-connect", json={"enabled": True, "profile": "alpha"},
    )

    assert response.status_code == 400
    assert link_requests == []


def test_an_unreachable_docker_sandbox_answers_service_unavailable(monkeypatch, link_requests):
    def unreachable(self, sandbox_id, profile=None):
        raise SandboxAccessError("Cannot determine whether the sandbox is running.")

    monkeypatch.setattr(DockerSandboxAdapter, "is_running", unreachable)

    response = _client(FeatureStore({})).post(f"/api/sandboxes/{SANDBOX}/t3-connect", json={"enabled": True})

    assert response.status_code == 503
    assert link_requests == []


@pytest.fixture
def integration(monkeypatch):
    requested: list = []

    def request_link(store, sandbox_id, profile, enabled, name=None):
        requested.append((sandbox_id, profile, enabled))
        return {"sandbox_id": sandbox_id, "status": "linking"}

    monkeypatch.setattr(_integration, "get_default_store", lambda: object())
    monkeypatch.setattr(_integration, "status", lambda store: {"status": "signed_in"})
    monkeypatch.setattr(_integration, "request_link", request_link)
    return requested


def test_a_docker_launch_requests_its_link_with_no_modal_profile_when_signed_in(integration):
    response = SimpleNamespace(sandbox_id=SANDBOX, sandbox_name="n")

    _integration.auto_link_launch(response, enabled=True, profile=None, backend="docker")

    assert integration == [(SANDBOX, None, True)]
    assert response.t3_connect == {"sandbox_id": SANDBOX, "status": "linking"}


def test_a_modal_launch_keeps_its_own_profile_and_a_declined_launch_links_nothing(integration):
    modal = SimpleNamespace(sandbox_id="sb-9", sandbox_name="m")

    _integration.auto_link_launch(modal, enabled=True, profile="alpha", backend="modal")
    _integration.auto_link_launch(SimpleNamespace(sandbox_id=SANDBOX, sandbox_name="n"), enabled=False, profile=None, backend="docker")

    assert integration == [("sb-9", "alpha", True)]
