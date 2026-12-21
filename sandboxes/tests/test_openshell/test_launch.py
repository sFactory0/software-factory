from __future__ import annotations

import json
import re
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from sandbox.core import LaunchRequest, validate_launch_request
from sandbox.openshell._image import DEFAULT_LAYERS, published_tag
from sandbox.openshell._launch import OpenShellError, launch, terminate
from sandbox.openshell._output import forward
from sandbox.openshell._registry import RegistryError
from sandbox.trusted_devices._models import DeviceRecord, DeviceState
from sandbox.workstation import Resources

pytestmark = pytest.mark.slow_sandbox


DIGEST = "sha256:" + "a" * 64
REPOSITORY = "docker.io/example-owner/software-factory-environment"


class FakeStore:
    def __init__(self, device: DeviceRecord):
        self.device = device


def _device(*, docker=True, openshell=True, arch="x86_64") -> DeviceRecord:
    return DeviceRecord(
        id="device-1",
        name="operator-laptop",
        environment_id="env-1",
        origin="https://device.example",
        platform={"os": "Linux", "arch": arch},
        device={"hostname": "laptop", "tools": {"docker": docker, "dockerRunning": docker, "openshell": openshell, "tailscaleSsh": True}},
        identity={"publicKey": "pk"},
        session={"httpBaseUrl": "https://device.example"},
        access_state="installed",
        status="ready",
    )


class FakeClient:
    def __init__(self, *, progress: bool = False, loopback: bool = False, startup_logs: str = ""):
        self.commands: list[str] = []
        self.progress = progress
        self.loopback = loopback
        self.startup_logs = startup_logs

    def run(self, origin, identity, session, command, **kwargs):
        self.commands.append(command)
        if "__SF_OPENSHELL_LOGS__" in command:
            return {"output": f"__SF_OPENSHELL_LOGS__\n{self.startup_logs}"}
        if "__SF_OPENSHELL_CREATE_BEGIN__" in command:
            match = re.search(r"openshell sandbox create --name (\S+)", command)
            name = match.group(1) if match else "box-1234"
            progress = "Provisioning sandbox (structured output on stdout)...\n" if self.progress else ""
            url = "http://default--sandbox.openshell.localhost:17670/" if self.loopback else "https://sandbox.example"
            return {"output": (
                "build log\n__SF_OPENSHELL_CREATE_BEGIN__\n"
                + progress
                + json.dumps({"name": name, "service_urls": {"": url}})
                + "\n__SF_OPENSHELL_CREATE_END__\n"
            )}
        return {"output": (
            "__SF_OPENSHELL_PAIR_BEGIN__\n"
            '{"credential":"pair-token","url":"https://sandbox.example/pair#token=pair-token"}\n'
            "__SF_OPENSHELL_PAIR_END__\n"
        )}


class RecordingRecorder:
    def __init__(self) -> None:
        self.lines: list[str] = []
        self.failure = ""

    def log(self, line: str) -> None:
        self.lines.append(line)

    def phase(self, phase: str, label: str, *, transport: str | None = None) -> None:
        self.log(label)

    def sandbox(self, name: str, port: int | None = None, *, sandbox_id: str | None = None) -> None:
        return None

    def provider_leases(self, leases: list[dict]) -> None:
        return None

    def succeed(self, response) -> None:
        return None

    def fail(self, detail: str) -> None:
        self.failure = detail


def _request(name="box", **kwargs) -> LaunchRequest:
    return LaunchRequest(backend="openshell", backend_device="device-1", name=name, **kwargs)


def test_launch_pulls_the_published_digest_and_returns_the_t3_pairing_url(monkeypatch):
    monkeypatch.setenv("DOCKERHUB_OWNER", "Example-Owner")
    store = FakeStore(_device())
    client = FakeClient()
    with (
        patch("sandbox.openshell._launch._state.read", return_value=DeviceState(devices=[_device()])),
        patch("sandbox.openshell._launch.published_digest", return_value=DIGEST) as lookup,
    ):
        running = launch(_request(repo="sFactory0/software-factory"), store=store, client=client)

    assert running.response.backend == "openshell"
    assert running.response.device_name == "operator-laptop"
    assert running.response.sandbox_id.startswith("openshell-device-1-")
    assert running.response.t3_url == "https://sandbox.example"
    assert running.response.t3_pair_url.endswith("#token=pair-token")
    lookup.assert_called_once()
    assert lookup.call_args.args[0] == REPOSITORY
    assert lookup.call_args.args[1] == published_tag(layers=DEFAULT_LAYERS)
    create = next(command for command in client.commands if "openshell sandbox create" in command)
    assert f"docker pull {REPOSITORY}@{DIGEST}" in create
    assert f"docker tag {REPOSITORY}@{DIGEST} software-factory-environment:{'a' * 64}" in create
    assert "--from software-factory-environment:" + "a" * 64 in create
    assert "docker build" not in create
    assert "t3-0.1.15-linux-x64.tar.gz" not in create
    assert "--expose 3775" in create
    assert "--policy" in create and "openshell-policy.yaml" in create
    assert "openshell forward service --target-port 3775" in create
    assert "--env" in create
    assert "WORKSTATION_KIND=openshell-sandbox" in create
    assert "HOME=/sandbox" in create
    assert "openshell sandbox delete" not in create


def test_sandbox_name_is_a_dns1123_label_within_openshells_limit(monkeypatch):
    monkeypatch.setenv("DOCKERHUB_OWNER", "Example-Owner")
    store = FakeStore(_device())
    client = FakeClient()
    with (
        patch("sandbox.openshell._launch._state.read", return_value=DeviceState(devices=[_device()])),
        patch("sandbox.openshell._launch.published_digest", return_value=DIGEST),
    ):
        running = launch(_request(name="OpenShell_Smoke"), store=store, client=client)

    create = next(command for command in client.commands if "openshell sandbox create" in command)
    name = re.search(r"openshell sandbox create --name (\S+)", create).group(1)
    assert len(name) <= 19
    assert re.fullmatch(r"[a-z0-9](?:[a-z0-9-]*[a-z0-9])?", name)
    assert running.response.app_name == "OpenShell_Smoke"
    assert running.response.sandbox_name == name


def test_launch_parses_create_json_when_the_cli_writes_progress_to_stderr(monkeypatch):
    monkeypatch.setenv("DOCKERHUB_OWNER", "Example-Owner")
    client = FakeClient(progress=True)
    with (
        patch("sandbox.openshell._launch._state.read", return_value=DeviceState(devices=[_device()])),
        patch("sandbox.openshell._launch.published_digest", return_value=DIGEST),
    ):
        running = launch(_request(), store=FakeStore(_device()), client=client)

    assert running.response.sandbox_name.startswith("box-")


def test_terminate_stops_the_recorded_forward_and_deletes_the_sandbox():
    record = SimpleNamespace(
        sandbox_id="openshell-device-1-box-1234",
        sandbox_name="box-1234",
        device_id="device-1",
        device_port=18001,
    )
    client = FakeClient()
    with (
        patch("sandbox.openshell._launch._state.read", return_value=DeviceState(devices=[_device()])),
    ):
        result = terminate(record, store=FakeStore(_device()), client=client)

    assert result["sandbox_id"] == "openshell-device-1-box-1234"
    assert result["terminated"] is True
    assert result["providers"] == {"saved": [], "held": []}
    commands = "\n".join(client.commands)
    assert "openshell forward stop 18001 box-1234" in commands
    assert "openshell-forwards/box-1234.pid" in commands
    assert "openshell sandbox delete box-1234" in commands


def test_launch_refuses_an_unpublished_image_and_never_creates_a_sandbox(monkeypatch):
    monkeypatch.setenv("DOCKERHUB_OWNER", "Example-Owner")
    client = FakeClient()
    with (
        patch("sandbox.openshell._launch._state.read", return_value=DeviceState(devices=[_device()])),
        patch("sandbox.openshell._launch.published_digest", return_value=None),
    ):
        with pytest.raises(OpenShellError, match="not published on Docker Hub") as caught:
            launch(_request(), store=FakeStore(_device()), client=client)

    assert "A launch never builds it" in str(caught.value)
    assert client.commands == []


def test_launch_reports_a_registry_fault_as_unchecked_not_as_missing(monkeypatch):
    monkeypatch.setenv("DOCKERHUB_OWNER", "Example-Owner")
    client = FakeClient()
    with (
        patch("sandbox.openshell._launch._state.read", return_value=DeviceState(devices=[_device()])),
        patch("sandbox.openshell._launch.published_digest", side_effect=RegistryError("GHCR answered HTTP 503")),
    ):
        with pytest.raises(OpenShellError, match="could not be checked on Docker Hub") as caught:
            launch(_request(), store=FakeStore(_device()), client=client)

    assert "not published" not in str(caught.value)
    assert client.commands == []


def test_launch_refuses_a_device_without_openshell_readiness():
    with (
        patch("sandbox.openshell._launch._state.read", return_value=DeviceState(devices=[_device(docker=False)])),
    ):
        with pytest.raises(OpenShellError, match="Docker"):
            launch(_request(), store=FakeStore(_device(docker=False)), client=FakeClient())


def test_launch_refuses_arm64_and_snapshots():
    with patch("sandbox.openshell._launch._state.read", return_value=DeviceState(devices=[_device(arch="aarch64")])):
        with pytest.raises(OpenShellError, match="x86_64"):
            launch(_request(), store=FakeStore(_device(arch="aarch64")), client=FakeClient())
    with pytest.raises(OpenShellError, match="snapshot"):
        launch(_request(from_snapshot="im-1"), store=FakeStore(_device()), client=FakeClient())


def test_launch_request_rejects_modal_only_options_for_openshell():
    validate_launch_request(_request())
    for kwargs in ({"vm": True}, {"xfce": True}, {"memory": 2}, {"react_native": True}, {"sops": True}, {"profile": "work"}):
        with pytest.raises(ValueError, match="does not support"):
            validate_launch_request(_request(**kwargs))
    with pytest.raises(ValueError, match="requires"):
        validate_launch_request(LaunchRequest(backend="openshell"))
    with pytest.raises(ValueError, match="only be used"):
        validate_launch_request(LaunchRequest(backend="modal", backend_device="device-1"))


def test_launch_carries_only_a_repository_capability_into_the_sandbox(monkeypatch):
    monkeypatch.setenv("DOCKERHUB_OWNER", "Example-Owner")
    client = FakeClient()
    endpoint = "https://factory.example.com/api/device-access/github-token"
    capability = "abc.xyz"
    with (
        patch("sandbox.openshell._launch._state.read", return_value=DeviceState(devices=[_device()])),
        patch("sandbox.openshell._launch.published_digest", return_value=DIGEST),
        patch("sandbox.openshell._launch._factory_host_environment", return_value={}),
        patch(
            "sandbox.openshell._launch.issue_for_launch",
            return_value={"FACTORY_GITHUB_TOKEN_URL": endpoint, "FACTORY_GITHUB_CAPABILITY": capability},
        ) as issue,
        patch("sandbox.openshell._launch.policy_text", wraps=__import__("sandbox.openshell._image", fromlist=["policy_text"]).policy_text) as policy,
    ):
        launch(_request(repo="sFactory0/software-factory"), store=FakeStore(_device()), client=client)

    issue.assert_called_once()
    assert issue.call_args.args[0] == "sFactory0/software-factory"
    create = next(command for command in client.commands if "openshell sandbox create" in command)
    assert "FACTORY_GITHUB_TOKEN_URL=https://factory.example.com/api/device-access/github-token" in create
    assert "FACTORY_GITHUB_CAPABILITY=abc.xyz" in create
    policy.assert_called_once_with(factory_host="https://factory.example.com")


def test_workstation_context_reports_repository_read_write_access():
    from sandbox.openshell._launch import workstation_context

    with_access = workstation_context(
        _request(repo="sFactory0/software-factory"),
        _device(),
        "box",
        "sFactory0/software-factory",
        repository_access=True,
        factory_host_access=True,
        resources=Resources(),
    )
    without_access = workstation_context(_request(), _device(), "box", None, resources=Resources())

    assert with_access.access["github"] == "repository-read-write"
    assert with_access.access["factory_host"] == "available"
    assert without_access.access["github"] == "none"
    assert without_access.access["factory_host"] == "none"


def test_a_saved_openshell_limit_is_both_the_create_flag_and_the_reported_value(monkeypatch):
    from sandbox.host_config import HostConfig

    monkeypatch.setenv("DOCKERHUB_OWNER", "Example-Owner")
    HostConfig().save("openshell_cpu_limit", "4")
    HostConfig().save("openshell_memory_limit_gib", "6")
    client = FakeClient()
    with (
        patch("sandbox.openshell._launch._state.read", return_value=DeviceState(devices=[_device()])),
        patch("sandbox.openshell._launch.published_digest", return_value=DIGEST),
    ):
        launch(_request(repo="sFactory0/software-factory"), store=FakeStore(_device()), client=client)

    create = next(command for command in client.commands if "openshell sandbox create" in command)
    assert "--cpu 4 --memory 6144Mi" in create
    assert "WORKSTATION_CPU_LIMIT=4" in create
    assert "WORKSTATION_MEMORY_LIMIT_MIB=6144" in create
    assert "WORKSTATION_BURST=unknown" in create


def test_a_factory_repository_launch_delivers_the_factory_host_connection_and_ssh_policy(monkeypatch):
    monkeypatch.setenv("DOCKERHUB_OWNER", "Example-Owner")
    client = FakeClient()
    factory_env = {
        "FACTORY_HOST_SSH_HOST": "factory.example.com",
        "FACTORY_HOST_SSH_USER": "root",
        "FACTORY_HOST_SSH_PORT": "2222",
        "FACTORY_HOST_SSH_PRIVATE_KEY": "key-material",
        "FACTORY_HOST_KNOWN_HOSTS": "pin",
        "FACTORY_REPOSITORY_SANDBOX": "1",
    }
    with (
        patch("sandbox.openshell._launch._state.read", return_value=DeviceState(devices=[_device()])),
        patch("sandbox.openshell._launch.published_digest", return_value=DIGEST),
        patch("sandbox.openshell._launch.issue_for_launch", return_value={}),
        patch("sandbox.openshell._launch._factory_host_environment", return_value=factory_env),
        patch(
            "sandbox.openshell._launch.policy_text",
            wraps=__import__("sandbox.openshell._image", fromlist=["policy_text"]).policy_text,
        ) as policy,
    ):
        launch(_request(repo="sFactory0/software-factory"), store=FakeStore(_device()), client=client)

    create = next(command for command in client.commands if "openshell sandbox create" in command)
    assert "FACTORY_REPOSITORY_SANDBOX=1" in create
    assert "FACTORY_HOST_SSH_HOST=factory.example.com" in create
    assert "FACTORY_HOST_SSH_PRIVATE_KEY=key-material" in create
    assert "WORKSTATION_ACCESS_FACTORY_HOST=available" in create
    assert policy.call_args.kwargs == {
        "factory_host": None, "ssh_host": "factory.example.com", "ssh_port": 2222,
    }


def test_a_failed_launch_keeps_github_cleanup_visible(monkeypatch):
    monkeypatch.setenv("DOCKERHUB_OWNER", "Example-Owner")
    client = FakeClient(loopback=True, startup_logs="factory: repository checkout failed")
    with (
        patch("sandbox.openshell._launch._state.read", return_value=DeviceState(devices=[_device()])),
        patch("sandbox.openshell._launch.published_digest", return_value=DIGEST),
        patch(
            "sandbox.openshell._launch.issue_for_launch",
            return_value={
                "FACTORY_GITHUB_TOKEN_URL": "https://factory.example.com/x",
                "FACTORY_GITHUB_CAPABILITY": "a.b",
            },
        ),
        patch("sandbox.openshell._launch.revoke_launch", return_value={"revoked": 0, "pending": 1, "error": "GitHub access is still valid until the token expires"}) as revoke,
    ):
        with pytest.raises(OpenShellError, match="T3 Code did not become ready"):
            launch(_request(repo="sFactory0/software-factory"), store=FakeStore(_device()), client=client)

    revoke.assert_called_once()


def test_terminate_revokes_the_launch_capability(monkeypatch):
    record = SimpleNamespace(
        device_id="device-1",
        sandbox_name="box-1",
        sandbox_id="openshell-device-1-box-1",
        device_port=None,
    )
    revoked: list[str] = []
    monkeypatch.setattr("sandbox.openshell._launch._device", lambda *args, **kwargs: _device())
    monkeypatch.setattr("sandbox.openshell._launch.cleanup", lambda *args, **kwargs: "deleted")
    monkeypatch.setattr("sandbox.openshell._launch._revoke_access", lambda value: revoked.append(value))

    result = terminate(record, store=FakeStore(_device()))

    assert result["sandbox_id"] == "openshell-device-1-box-1"
    assert result["terminated"] is True
    assert revoked == ["openshell-device-1-box-1"]


def test_repository_labels_are_valid_openshell_values(monkeypatch):
    monkeypatch.setenv("DOCKERHUB_OWNER", "Example-Owner")
    client = FakeClient()
    with (
        patch("sandbox.openshell._launch._state.read", return_value=DeviceState(devices=[_device()])),
        patch("sandbox.openshell._launch.published_digest", return_value=DIGEST),
    ):
        launch(_request(repo="sFactory0/software-factory"), store=FakeStore(_device()), client=client)

    create = next(command for command in client.commands if "openshell sandbox create" in command)
    assert "--label repository=sFactory0-software-factory" in create
    assert "repository=sFactory0/software-factory" not in create


@pytest.mark.parametrize("repo", ["software-factory", "sFactory0/software-factory"])
def test_a_bare_repository_name_belongs_to_the_configured_factory_org(monkeypatch, repo):
    monkeypatch.setenv("DOCKERHUB_OWNER", "Example-Owner")
    monkeypatch.setenv("GH_ORG_NAME", "sFactory0")
    client = FakeClient()
    with (
        patch("sandbox.openshell._launch._state.read", return_value=DeviceState(devices=[_device()])),
        patch("sandbox.openshell._launch.published_digest", return_value=DIGEST),
    ):
        launch(_request(repo=repo), store=FakeStore(_device()), client=client)

    create = next(command for command in client.commands if "openshell sandbox create" in command)
    assert "--env GH_REPO=sFactory0/software-factory" in create
    assert "--label repository=sFactory0-software-factory" in create


def test_a_bare_repository_without_a_configured_org_is_refused_before_creating(monkeypatch):
    monkeypatch.setenv("DOCKERHUB_OWNER", "Example-Owner")
    monkeypatch.delenv("GH_ORG_NAME", raising=False)
    monkeypatch.delenv("FACTORY_BACKEND_LOCAL", raising=False)
    client = FakeClient()
    with (
        patch("sandbox.openshell._launch._state.read", return_value=DeviceState(devices=[_device()])),
        patch("sandbox.openshell._launch.published_digest", return_value=DIGEST),
    ):
        with pytest.raises(OpenShellError, match="has no owner prefix"):
            launch(_request(repo="software-factory"), store=FakeStore(_device()), client=client)

    assert not any("openshell sandbox create" in command for command in client.commands)


@pytest.mark.parametrize(
    ("repo", "expected"),
    [
        ("widget", "sFactory0/test-widget"),
        ("test-widget", "sFactory0/test-widget"),
        ("sFactory0/software-factory", "sFactory0/software-factory"),
    ],
)
def test_a_testing_launch_prefixes_the_repository_once(monkeypatch, repo, expected):
    monkeypatch.setenv("DOCKERHUB_OWNER", "Example-Owner")
    monkeypatch.setenv("GH_ORG_NAME", "sFactory0")
    client = FakeClient()
    with (
        patch("sandbox.openshell._launch._state.read", return_value=DeviceState(devices=[_device()])),
        patch("sandbox.openshell._launch.published_digest", return_value=DIGEST),
    ):
        running = launch(_request(name=None, repo=repo, testing=True), store=FakeStore(_device()), client=client)

    create = next(command for command in client.commands if "openshell sandbox create" in command)
    assert f"--env GH_REPO={expected}" in create
    if expected == "sFactory0/software-factory":
        assert running.response.app_name == "test-software-factory"


def test_a_failed_t3_start_reports_the_sandbox_startup_log_and_cleans_up(monkeypatch):
    monkeypatch.setenv("DOCKERHUB_OWNER", "Example-Owner")
    monkeypatch.setenv("GH_ORG_NAME", "sFactory0")
    client = FakeClient(
        loopback=True,
        startup_logs=(
            "factory: cloning software-factory\n"
            "fatal: repository 'https://github.com/software-factory.git/' not found\n"
            "factory: repository checkout failed"
        ),
    )
    recorder = RecordingRecorder()
    with (
        patch("sandbox.openshell._launch._state.read", return_value=DeviceState(devices=[_device()])),
        patch("sandbox.openshell._launch.published_digest", return_value=DIGEST),
    ):
        with pytest.raises(OpenShellError, match="T3 Code did not become ready") as caught:
            launch(
                _request(repo="software-factory"),
                store=FakeStore(_device()),
                client=client,
                recorder=recorder,
            )

    assert "repository checkout failed" in str(caught.value)
    assert "repository checkout failed" in "\n".join(recorder.lines)
    assert "repository checkout failed" in recorder.failure
    assert any("openshell sandbox delete" in command for command in client.commands)


def test_a_loopback_url_without_startup_evidence_keeps_the_gateway_guidance(monkeypatch):
    monkeypatch.setenv("DOCKERHUB_OWNER", "Example-Owner")
    client = FakeClient(loopback=True)
    with (
        patch("sandbox.openshell._launch._state.read", return_value=DeviceState(devices=[_device()])),
        patch("sandbox.openshell._launch.published_digest", return_value=DIGEST),
    ):
        with pytest.raises(OpenShellError, match="device-local T3 URL"):
            launch(_request(repo="sFactory0/software-factory"), store=FakeStore(_device()), client=client)


def test_a_local_gateway_service_is_forwarded_over_the_device_tailnet():
    assert forward("noise\n__SF_OPENSHELL_FORWARD__ 18001 http://100.64.0.5:18001\n") == (
        18001, "http://100.64.0.5:18001",
    )
