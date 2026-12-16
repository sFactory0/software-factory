"""Docker Cloud launch: identity, staging, startup environment, and cleanup."""

from __future__ import annotations

import base64
import json
import re
from types import SimpleNamespace

import pytest

from sandbox.core import LaunchRequest
from sandbox.docker._client import DockerExecResult
from sandbox.docker._errors import DockerError
from sandbox.docker._launch import DockerRunning, launch, terminate
from sandbox.docker._launch_request import NAME_PATTERN
from sandbox.docker._launch_store import DockerLaunchRecord
from sandbox.github_app import GitHubAppError
from sandbox.openshell._image import DEFAULT_LAYERS, published_repository, published_tag
from sandbox.sign_ins import ProviderLeases

DIGEST = "sha256:" + "a" * 64
UID = "sbx-uid-1"
HANDLE = f"sandboxes/{UID}"
REPOSITORY = "docker.io/example-owner/software-factory-environment"
T3_URL = "https://sbx-uid-1-3775.docker.example"
REASONS = {"antigravity": "none_configured", "opencode": "none_configured", "claude": "none_configured"}


class FakeLease:
    def __init__(self, sign_in_id: str = "sign-in-1", account_name: str = "Work", files: dict | None = None) -> None:
        self.provider = "codex"
        self.sign_in_id = sign_in_id
        self.sign_in_name = "Codex"
        self.account_id = f"account-{sign_in_id}"
        self.account_name = account_name
        self.sharing = "exclusive"
        self.files = files or {"auth.json": b'{"token":"host"}'}
        self.saved = None
        self.released = 0
        self.held = 0
        self.bound: list[str] = []

    def bind(self, external_ref: str) -> None:
        self.bound.append(external_ref)

    def save(self, files) -> None:
        self.saved = dict(files)
        self.files = dict(files)

    def release(self) -> None:
        self.released += 1

    def hold(self, reason=None) -> None:
        self.held += 1


def _leases(*leases: FakeLease) -> ProviderLeases:
    """The launch's leases: Codex holds the given accounts, primary first, and the other Providers hold none."""
    return ProviderLeases(
        order=("antigravity", "opencode", "claude", "codex"),
        leases={"codex": list(leases)},
        reasons=dict(REASONS),
    )


class FakeClient:
    def __init__(self, *, ready: bool = True, create_error: Exception | None = None) -> None:
        self.ready = ready
        self.create_error = create_error
        self.create_body = None
        self.create_calls = 0
        self.deleted: list[str] = []
        self.used: list[str] = []
        self.execs: list[tuple[str, list[str], dict, str | None]] = []
        self.dirs: list[tuple[str, str]] = []
        self.ops: list[str] = []
        self.files: dict[str, tuple[str, bytes, int]] = {
            "/sandbox/.t3/userdata/server-runtime.json": ("seed", b'{"pid": 1, "devUrl": ""}', 0o644),
        }
        self.resource = {
            "name": HANDLE,
            "uid": UID,
            "core": {"status": "running"},
            "effectiveFeatures": {"timeouts": {"expiresAt": "2026-12-15T00:00:00Z"}},
        }

    def create_sandbox(self, **kwargs):
        self.create_calls += 1
        self.create_body = kwargs
        if self.create_error:
            raise self.create_error
        return dict(self.resource)

    def wait_running(self, sandbox, *, on_status=None, **kwargs):
        self.used.append(sandbox)
        if on_status:
            on_status("running")
        return dict(self.resource)

    def create_port(self, sandbox, number, **kwargs):
        self.used.append(sandbox)
        return {"number": number, "protocol": "tcp", "url": T3_URL}

    def exec(self, sandbox, cmd, *, env=None, working_dir=None, **kwargs):
        self.used.append(sandbox)
        self.execs.append((sandbox, list(cmd), dict(env or {}), working_dir))
        script = cmd[-1]
        if script.startswith("test -f /sandbox/.factory-ready"):
            self.ops.append("ready")
            return DockerExecResult(0 if self.ready else 1, "", "")
        if "touch /sandbox/.factory-providers-ready" in script:
            self.ops.append("providers-ready")
            return DockerExecResult(0, "", "")
        if cmd[0].endswith("/t3"):
            self.ops.append("pair")
            return DockerExecResult(0, json.dumps({"credential": "pair-token"}), "")
        if script.startswith("tail"):
            return DockerExecResult(0, "factory: still starting", "")
        if "nohup" in script:
            self.ops.append("startup")
        return DockerExecResult(0, "", "")

    def mkdir(self, sandbox, path, *, parents=True, mode=None):
        self.used.append(sandbox)
        self.dirs.append((sandbox, path))

    def write_file(self, sandbox, path, content, *, mode=0o600):
        self.used.append(sandbox)
        self.files[path] = (sandbox, bytes(content), mode)

    def read_file(self, sandbox, path):
        self.used.append(sandbox)
        if path not in self.files:
            from sandbox.docker._errors import DockerNotFound

            raise DockerNotFound("missing")
        return self.files[path][1]

    def delete_sandbox(self, sandbox, **kwargs):
        self.used.append(sandbox)
        self.deleted.append(sandbox)
        return True

    def startup_env(self) -> dict:
        for sandbox, cmd, env, _ in self.execs:
            if "nohup" in cmd[-1]:
                return env
        raise AssertionError("startup was never executed")


class RecordingRecorder:
    def __init__(self) -> None:
        self.lines: list[str] = []
        self.phases: list[str] = []
        self.failure = ""
        self.sandbox_ids: list[str] = []
        self.sandboxes: list[tuple[str, int | None, str | None]] = []
        self.leases: list[dict] = []
        self.success = None

    def log(self, line: str) -> None:
        self.lines.append(line)

    def phase(self, phase: str, label: str, *, transport: str | None = None) -> None:
        self.phases.append(phase)
        self.log(label)

    def sandbox_id(self, sandbox_id: str) -> None:
        self.sandbox_ids.append(sandbox_id)

    def sandbox(self, name: str, port: int | None = None, *, sandbox_id: str | None = None) -> None:
        self.sandboxes.append((name, port, sandbox_id))

    def provider_leases(self, leases: list[dict]) -> None:
        self.leases = leases

    def succeed(self, response) -> None:
        self.success = response

    def fail(self, detail: str) -> None:
        self.failure = detail

    def cancelled(self, detail: str = "Launch cancelled.") -> None:
        return None

    def cleanup_pending(self, detail: str) -> None:
        return None


def _plan(lease: FakeLease):
    return SimpleNamespace(
        env={"FACTORY_PROVIDER_STAGE": "1", "OPENCODE_ENV_PATH": "/sandbox/.config/opencode/opencode.env"},
        plan={"files": {".config/opencode/opencode.json": base64.b64encode(b'{"theme":"dark"}').decode("ascii")}},
        accounts=[(0, lease)],
        staged=[(0, lease)],
        waits_for_staging=True,
        access=lambda: {"codex": "host-sign-in"},
    )


def _wire(monkeypatch, *, client=None, lease=None, digest=DIGEST, issue=None):
    client = client or FakeClient()
    lease = lease or FakeLease()
    calls: dict[str, list] = {"revoked": [], "claimed": [], "issued": []}

    def acquire(store, **kwargs):
        calls["claimed"].append(kwargs)
        return _leases(lease)

    def issue_for(repository, sandbox_id, *, backend="openshell"):
        calls["issued"].append((repository, sandbox_id, backend))
        if issue is not None:
            return issue(repository, sandbox_id)
        return {"FACTORY_GITHUB_TOKEN_URL": "https://factory.example/api/device-access/github-token", "FACTORY_GITHUB_CAPABILITY": "cap.secret"}

    monkeypatch.setattr("sandbox.docker._launch._image_repository", lambda: REPOSITORY)
    monkeypatch.setattr("sandbox.docker._launch.published_digest", lambda repository, tag: digest)
    monkeypatch.setattr("sandbox.docker._launch.issue_for_launch", issue_for)
    monkeypatch.setattr("sandbox.docker._launch.revoke_launch", lambda sandbox_id: calls["revoked"].append(sandbox_id) or {"pending": 0})
    monkeypatch.setattr("sandbox.docker._launch._provider_environment", lambda repository, log: {"OPENCODE_GO_API_KEY": "key"})
    monkeypatch.setattr("sandbox.docker._providers.acquire", acquire)
    monkeypatch.setattr("sandbox.docker._providers.build_plan", lambda **kwargs: _plan(lease))
    monkeypatch.setattr("sandbox.docker._providers.reattach", lambda *args, **kwargs: [(0, lease)])
    return client, lease, calls


def _request(name="box", **kwargs) -> LaunchRequest:
    return LaunchRequest(backend="docker", name=name, repo="sFactory0/software-factory", **kwargs)


def test_launch_creates_publishes_stages_and_pairs(monkeypatch):
    monkeypatch.setenv("GHCR_OWNER", "Example-Owner")
    monkeypatch.setenv("GH_ORG_NAME", "sFactory0")
    client, lease, calls = _wire(monkeypatch)
    recorder = RecordingRecorder()

    running = launch(_request(), store=object(), client=client, recorder=recorder)

    assert isinstance(running, DockerRunning)
    assert running.sandbox["name"] == HANDLE
    response = running.response
    assert response.backend == "docker"
    assert response.sandbox_id == f"docker-{UID}"
    assert response.sandbox_name == client.create_body["display_name"]
    assert NAME_PATTERN.fullmatch(response.sandbox_name)
    assert re.fullmatch(r"[A-Za-z0-9_-]+-[0-9a-f]{6}", response.sandbox_name)
    assert response.t3_port == 3775
    assert response.t3_url == T3_URL
    assert response.t3_pair_url == f"{T3_URL}/pair#token=pair-token"
    assert response.expires_at == "2026-12-15T00:00:00Z"
    assert response.providers == {"codex": "host-sign-in"}
    assert [row for row in response.sign_ins if row["sign_in_id"]] == [
        {
            "provider": "codex", "sign_in_id": "sign-in-1", "name": "Codex", "reason": None,
            "account_id": "account-sign-in-1", "account_name": "Work", "primary": True, "instance_id": "codex",
        },
    ]
    assert response.cloudflare_enabled is False

    body = client.create_body
    assert body["image_ref"] == f"{REPOSITORY}@{DIGEST}"
    assert body["timeout_seconds"] == 86400
    assert body["labels"] == {
        "factory": "software-factory",
        "backend": "docker",
        "repository": "sFactory0/software-factory",
    }

    # Every later call uses the Docker resource name, never the display label.
    assert {value for value in client.used if value} == {HANDLE}
    assert recorder.sandbox_ids == [f"docker-{UID}"]
    assert recorder.sandboxes == [(response.sandbox_name, None, f"docker-{UID}")]
    assert [row for row in recorder.leases if row["sign_in_id"]] == [
        {
            "provider": "codex", "sign_in_id": "sign-in-1", "name": "Codex", "reason": None,
            "account_id": "account-sign-in-1", "account_name": "Work", "primary": True, "instance_id": "codex",
        },
    ]
    assert calls["issued"] == [("sFactory0/software-factory", f"docker-{UID}", "docker")]
    assert calls["claimed"][0]["ttl_seconds"] == 7 * 24 * 60 * 60

    env = client.startup_env()
    assert env["HOME"] == "/sandbox"
    assert env["T3_PORT"] == "3775"
    assert env["T3_PUBLIC_URL"] == T3_URL
    assert env["GH_REPO"] == "sFactory0/software-factory"
    assert env["GITHUB_BRANCH"] == "main"
    assert env["FACTORY_GITHUB_CAPABILITY"] == "cap.secret"
    assert env["FACTORY_PROVIDER_STAGE"] == "1"
    context = json.loads(base64.b64decode(env["WORKSTATION_CONTEXT_B64"]))
    assert context["kind"] == "docker-sandbox"
    assert context["backend"] == "docker"
    assert context["isolation"] == "container"
    assert context["sandbox_id"] == response.sandbox_name
    assert {"browser", "docker-cloud", "t3"} <= set(context["capabilities"])

    # Provider files land at Docker paths with explicit modes.
    assert client.files["/sandbox/.codex-profile/auth.json"][1] == b'{"token":"host"}'
    assert client.files["/sandbox/.codex-profile/auth.json"][2] == 0o600
    assert client.files["/sandbox/.config/opencode/opencode.json"][1] == b'{"theme":"dark"}'
    assert client.files["/sandbox/.config/opencode/opencode.json"][2] == 0o644
    assert any("touch /sandbox/.factory-providers-ready" in cmd[-1] for _, cmd, _, _ in client.execs)
    assert client.files["/sandbox/.t3/public_url"][1] == (T3_URL + "\n").encode()
    assert json.loads(client.files["/sandbox/.t3/userdata/server-runtime.json"][1])["devUrl"] == T3_URL

    pairing = next(cmd for _, cmd, _, _ in client.execs if cmd[0].endswith("/t3"))
    assert pairing[0] == "/usr/local/bin/t3"
    assert pairing[1:4] == ["auth", "pairing", "create"]
    assert "--ttl" in pairing and "24h" in pairing
    assert pairing[pairing.index("--base-url") + 1] == T3_URL
    assert pairing[-1] == "--json"
    pairing_env = next(env for _, cmd, env, _ in client.execs if cmd[0].endswith("/t3"))
    assert pairing_env["HOME"] == "/sandbox"
    assert "/usr/local/bin" in pairing_env["PATH"]

    # The startup script blocks until the Provider marker exists, so staging must precede it.
    assert client.ops.index("providers-ready") < client.ops.index("startup") < client.ops.index("ready")
    assert recorder.phases.index("providers") < recorder.phases.index("startup") < recorder.phases.index("ready")
    assert client.ops.index("ready") < client.ops.index("pair")
    assert lease.released == 0 and lease.held == 0
    assert recorder.success is response
    assert "create" in recorder.phases and "providers" in recorder.phases and "pair" in recorder.phases


def test_launch_refuses_an_unconfigured_docker_hub_mirror_before_checking_or_creating(monkeypatch):
    client = FakeClient()
    looked: list[tuple[str, str]] = []
    recorder = RecordingRecorder()
    monkeypatch.setattr("sandbox.host_config.resolve", lambda name: None)
    monkeypatch.setattr(
        "sandbox.docker._launch.published_digest",
        lambda repository, tag: looked.append((repository, tag)) or DIGEST,
    )

    with pytest.raises(DockerError, match="Docker image repository is not set") as caught:
        launch(_request(), store=object(), client=client, recorder=recorder)

    assert "Development Sandbox Environment Image workflow" in str(caught.value)
    assert looked == [] and client.create_calls == 0
    assert "Docker image repository is not set" in recorder.failure


def test_launch_refuses_an_unpublished_image_and_never_creates_a_sandbox(monkeypatch):
    monkeypatch.setenv("GHCR_OWNER", "Example-Owner")
    client, lease, calls = _wire(monkeypatch, digest=None)

    with pytest.raises(DockerError, match="not published in the configured Docker Hub mirror") as caught:
        launch(_request(), store=object(), client=client)

    assert "DOCKERHUB_USERNAME" in str(caught.value) and "DOCKERHUB_TOKEN" in str(caught.value)
    assert "GHCR" not in str(caught.value)
    assert "A launch never builds it" in str(caught.value)
    assert client.create_calls == 0
    assert calls["issued"] == [] and calls["claimed"] == []
    assert lease.released == 0


def test_launch_reports_a_docker_hub_registry_failure_against_the_configured_mirror(monkeypatch):
    from sandbox.openshell._registry import RegistryError

    client, lease, _calls = _wire(monkeypatch)
    recorder = RecordingRecorder()

    def fail(repository, tag):
        raise RegistryError("Docker Hub could not be reached (ConnectTimeout).")

    monkeypatch.setattr("sandbox.docker._launch.published_digest", fail)
    with pytest.raises(DockerError, match="configured Docker Hub mirror") as caught:
        launch(_request(), store=object(), client=client, recorder=recorder)

    assert "GHCR" not in str(caught.value) and client.create_calls == 0
    assert lease.released == 0 and lease.held == 0
    assert "configured Docker Hub mirror" in recorder.failure


def test_a_github_issue_failure_after_create_releases_leases_and_deletes_the_sandbox(monkeypatch):
    monkeypatch.setenv("GHCR_OWNER", "Example-Owner")

    def fail(repository, sandbox_id):
        raise GitHubAppError("The Factory has no public URL the sandbox can reach.")

    client, lease, calls = _wire(monkeypatch, issue=fail)

    with pytest.raises(DockerError, match="public URL"):
        launch(_request(), store=object(), client=client)

    assert client.create_calls == 1
    assert client.deleted == [HANDLE]
    assert lease.released == 1
    assert lease.held == 0
    assert calls["revoked"] == [f"docker-{UID}"]


def test_a_create_failure_leaves_nothing_to_release_or_revoke(monkeypatch):
    monkeypatch.setenv("GHCR_OWNER", "Example-Owner")
    client = FakeClient(create_error=DockerError("Docker refused the sandbox"))
    client, lease, calls = _wire(monkeypatch, client=client)
    recorder = RecordingRecorder()

    with pytest.raises(DockerError, match="refused"):
        launch(_request(), store=object(), client=client, recorder=recorder)

    assert client.deleted == []
    assert lease.released == 0 and lease.held == 0
    assert calls["issued"] == [] and calls["revoked"] == []
    assert "Docker refused the sandbox" in recorder.failure


def test_launch_validates_backend_options_before_touching_docker(monkeypatch):
    monkeypatch.setenv("GHCR_OWNER", "Example-Owner")
    client, _, _ = _wire(monkeypatch)

    with pytest.raises(ValueError, match="does not support"):
        launch(_request(vm=True), store=object(), client=client)

    assert client.create_calls == 0


def test_terminate_uses_the_uid_and_saves_provider_changes(monkeypatch):
    lease = FakeLease()
    revoked: list[str] = []
    monkeypatch.setattr("sandbox.docker._providers.reattach", lambda *args, **kwargs: [(0, lease)])
    monkeypatch.setattr("sandbox.docker._launch.revoke_launch", lambda sandbox_id: revoked.append(sandbox_id) or {})
    client = FakeClient()
    client.files["/sandbox/.codex-profile/auth.json"] = (HANDLE, b'{"token":"rotated"}', 0o600)
    record = DockerLaunchRecord(
        launch_id="launch-1",
        sandbox_id=f"docker-{UID}",
        sandbox_name="box-abc123",
        provider_leases=[{"provider": "codex", "sign_in_id": "sign-in-1"}],
    )

    result = terminate(record, store=object(), client=client)

    assert client.deleted == [UID]
    assert result == {
        "sandbox_id": f"docker-{UID}",
        "terminated": True,
        "providers": {"saved": ["codex"], "held": []},
    }
    assert revoked == [f"docker-{UID}"]
    assert lease.saved == {"auth.json": b'{"token":"rotated"}'}
    assert lease.released == 1 and lease.held == 0


def test_terminate_accepts_an_older_record_that_stored_the_resource_name(monkeypatch):
    monkeypatch.setattr("sandbox.docker._providers.reattach", lambda *args, **kwargs: [])
    monkeypatch.setattr("sandbox.docker._launch.revoke_launch", lambda sandbox_id: {})
    client = FakeClient()
    record = SimpleNamespace(sandbox_id="legacy-id", sandbox_name="sandboxes/legacy-uid")

    result = terminate(record, store=object(), client=client)

    assert client.deleted == ["sandboxes/legacy-uid"]
    assert result["sandbox_id"] == "legacy-id"


def test_terminate_refuses_a_record_without_a_handle(monkeypatch):
    revoked: list[str] = []
    monkeypatch.setattr("sandbox.docker._providers.reattach", lambda *args, **kwargs: [])
    monkeypatch.setattr("sandbox.docker._launch.revoke_launch", lambda sandbox_id: revoked.append(sandbox_id) or {})
    record = SimpleNamespace(sandbox_id="", sandbox_name="box-abc123")

    with pytest.raises(DockerError, match="missing"):
        terminate(record, store=object(), client=FakeClient())

    assert revoked == ["docker-"]


def test_a_docker_sandbox_is_created_at_the_saved_size(monkeypatch):
    from sandbox.host_config import HostConfig

    HostConfig().save("docker_cloud_size", "medium")
    client, _lease, _calls = _wire(monkeypatch)

    launch(_request(), store=object(), client=client, recorder=RecordingRecorder())

    assert (client.create_body["cpus"], client.create_body["memory_mib"]) == (4, 8192)
