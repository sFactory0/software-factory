"""Host-side Shared Agent Skill injection before services start on every fresh backend (ADR 0253)."""

from __future__ import annotations

import base64
import json
import re
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from sandbox._sandbox_startup import decode_startup_payload
from sandbox.core import LaunchRequest
from sandbox.docker._launch import launch as docker_launch
from sandbox.openshell._launch import launch as openshell_launch
from sandbox.skills import SkillsSnapshot, SkillsUnavailableError
from sandbox.trusted_devices._models import DeviceRecord, DeviceState

pytestmark = pytest.mark.slow_sandbox

DIGEST = "sha256:" + "a" * 64
REPOSITORY = "docker.io/example-owner/software-factory-environment"
SKILL_MD = b"---\nname: run-project\ndescription: Run a project.\n---\n\n# Run Project\n"
SKILL_GUIDE = b"# Guide\n"
BUNDLE = SkillsSnapshot(
    repository="acme/config",
    branch="main",
    head_sha="head-1",
    files={"run-project/SKILL.md": SKILL_MD, "run-project/guide.md": SKILL_GUIDE},
)


def _device() -> DeviceRecord:
    return DeviceRecord(
        id="device-1",
        name="operator-laptop",
        environment_id="env-1",
        origin="https://device.example",
        platform={"os": "Linux", "arch": "x86_64"},
        device={"hostname": "laptop", "tools": {
            "docker": True, "dockerRunning": True, "openshell": True, "tailscaleSsh": True,
        }},
        identity={"publicKey": "pk"},
        session={"httpBaseUrl": "https://device.example"},
        access_state="installed",
        status="ready",
    )


class OpenShellClient:
    def __init__(self):
        self.commands: list[str] = []
        self.stdins: list[str | None] = []
        self.touched: list[str] = []

    def run(self, origin, identity, session, command, **kwargs):
        self.commands.append(command)
        self.stdins.append(kwargs.get("stdin"))
        if "touch /sandbox/.factory-providers-ready" in command:
            self.touched.append("ready")
        if "/sandbox/.agents/skills/" in command and "base64 -d >" in command:
            self.touched.append("skill")
        if "__SF_OPENSHELL_CREATE_BEGIN__" in command:
            name = re.search(r"openshell sandbox create --name (\S+)", command).group(1)
            return {"output": (
                "\n__SF_OPENSHELL_CREATE_BEGIN__\n"
                + json.dumps({"name": name, "service_urls": {"": "https://sandbox.example"}})
                + "\n__SF_OPENSHELL_CREATE_END__\n"
            )}
        if "__SF_OPENSHELL_PAIR_BEGIN__" in command:
            return {"output": (
                "__SF_OPENSHELL_PAIR_BEGIN__\n"
                '{"credential":"pair-token","url":"https://sandbox.example/pair#token=pair-token"}\n'
                "__SF_OPENSHELL_PAIR_END__\n"
            )}
        return {"output": ""}


class DockerClient:
    def __init__(self):
        self.ops: list[str] = []
        self.dirs: list[str] = []
        self.files: dict[str, bytes] = {}
        self.execs: list[tuple[list[str], dict]] = []
        self.create_calls = 0
        self.deleted: list[str] = []
        self.runtime = {"pid": 1, "devUrl": ""}

    def create_sandbox(self, **kwargs):
        self.create_calls += 1
        self.create_body = kwargs
        return {"name": "sandboxes/uid-1", "uid": "uid-1", "core": {"status": "running"},
                "effectiveFeatures": {"timeouts": {"expiresAt": "2026-12-15T00:00:00Z"}}}

    def wait_running(self, sandbox, *, on_status=None, **kwargs):
        if on_status:
            on_status("running")
        return {"name": sandbox, "uid": "uid-1"}

    def create_port(self, sandbox, number, **kwargs):
        return {"number": number, "protocol": "tcp", "url": "https://uid-1-3775.docker.example"}

    def exec(self, sandbox, cmd, *, env=None, working_dir=None, **kwargs):
        script = cmd[-1]
        self.execs.append((list(cmd), dict(env or {})))
        if script.startswith("test -f /sandbox/.factory-ready"):
            self.ops.append("ready")
            return SimpleNamespace(exit_code=0, output="", stderr="")
        if "touch /sandbox/.factory-providers-ready" in script:
            self.ops.append("providers-ready")
            return SimpleNamespace(exit_code=0, output="", stderr="")
        if "rm -rf /sandbox/.agents/skills" in script:
            self.ops.append("clear-skills")
            return SimpleNamespace(exit_code=0, output="", stderr="")
        if "/sandbox/.t3/serve.log" in script:
            return SimpleNamespace(exit_code=0, output="", stderr="")
        if "nohup" in script:
            self.ops.append("startup")
            return SimpleNamespace(exit_code=0, output="", stderr="")
        if cmd and cmd[0].endswith("/t3") and "pairing" in cmd:
            self.ops.append("pair")
            return SimpleNamespace(exit_code=0, output=json.dumps({"credential": "pair-token"}), stderr="")
        return SimpleNamespace(exit_code=0, output="", stderr="")

    def mkdir(self, sandbox, path, *, parents=True, mode=None):
        self.dirs.append(path)

    def write_file(self, sandbox, path, content, *, mode=0o600):
        if "/.agents/skills/" in path:
            self.ops.append("write-skill")
        self.files[path] = bytes(content)

    def read_file(self, sandbox, path):
        if path == "/sandbox/.t3/userdata/server-runtime.json":
            return json.dumps(self.runtime).encode()
        raise FileNotFoundError(path)

    def delete_sandbox(self, sandbox):
        self.deleted.append(sandbox)
        return True


def test_modal_fresh_launch_injects_skills_before_startup_and_snapshot_skips_injection(monkeypatch, tmp_path):
    from sandbox._launcher_secrets import LaunchSecrets
    from sandbox.launcher import SandboxLauncher

    calls: list[str] = []

    def load_skills():
        calls.append("load-skills")
        return BUNDLE

    sandbox = MagicMock(object_id="sb-skills")
    sandbox.poll.return_value = None
    sandbox.tunnels.return_value = {}
    create = MagicMock(side_effect=lambda *args, **kwargs: calls.append("create") or sandbox)
    monkeypatch.setattr("sandbox.launcher.load_skills_for_launch", load_skills)
    monkeypatch.setattr("modal.Sandbox.create", create)
    monkeypatch.setattr("modal.App.lookup", MagicMock())
    monkeypatch.setattr("modal.Image.from_id", MagicMock())
    monkeypatch.setattr("sandbox.launcher.resolve_factory_credentials", lambda **kw: SimpleNamespace(
        gh_token=None, gh_org_name=None, extra_env={},
    ))
    monkeypatch.setattr("sandbox._launcher_secrets.build_sandbox_secrets", lambda _, **kwargs: LaunchSecrets(env={}, secrets=[]))
    launcher = SandboxLauncher(
        repo_root=tmp_path, build_image_fn=MagicMock(), load_pubkey_fn=lambda: "key",
        resolve_provenance_fn=lambda _: {},
    )
    launcher.launch(LaunchRequest(name="skills-fresh"))

    assert calls == ["load-skills", "create"]
    payload = decode_startup_payload(create.call_args.args[3])
    assert payload["/root/.agents/skills/run-project/SKILL.md"] == SKILL_MD.decode()
    assert payload["/root/.agents/skills/run-project/guide.md"] == SKILL_GUIDE.decode()
    assert "secret-config-token" not in json.dumps(payload)

    calls.clear()
    create.reset_mock()
    sandbox2 = MagicMock(object_id="sb-snapshot")
    sandbox2.poll.return_value = None
    sandbox2.tunnels.return_value = {}
    create.return_value = sandbox2
    monkeypatch.setattr(
        "sandbox.snapshots.get_snapshot",
        lambda image_id, **_kw: {
            "image_id": image_id,
            "launch_config": {
                "vm": False, "memory": None, "modal": False, "sops": False,
                "react_native": False, "metro_port": 8081, "no_cloudflare": False,
                "xfce": False, "xfce_port": 3000, "xfce_password": None,
                "testing": False, "repo": None, "github_branch": None,
            },
        },
    )
    launcher.launch(LaunchRequest(name="skills-snapshot", from_snapshot="im-1"))
    assert calls == ["create"]  # a snapshot launch keeps the skills captured in the snapshot
    payload = decode_startup_payload(create.call_args.args[3])
    assert not any(path.startswith("/root/.agents/skills/") for path in payload)


@pytest.mark.parametrize("credential_source", [".env", "environment"])
def test_direct_local_modal_fresh_launch_reads_skills_with_github_credentials(
    monkeypatch, tmp_path, credential_source
):
    from sandbox import host_config
    from sandbox._launcher_secrets import LaunchSecrets
    from sandbox.launcher import SandboxLauncher
    from sandbox.skills import load_skills_for_launch as real_load_skills
    from skills_store_support import MemoryGitHub

    remote = MemoryGitHub(files={
        "skills/run-project/SKILL.md": SKILL_MD,
        "skills/run-project/guide.md": SKILL_GUIDE,
    })
    tokens: list[str] = []

    def request(url, token, **kwargs):
        tokens.append(token)
        return remote(url, token, **kwargs)

    def host_mode_error():
        raise AssertionError("a local CLI launch must not read the Host GitHub connection")

    monkeypatch.setattr("sandbox.config_store.github_json_request", request)
    monkeypatch.setattr("sandbox.launcher.load_skills_for_launch", real_load_skills)
    monkeypatch.delenv("FACTORY_BACKEND_LOCAL", raising=False)
    for variable in ("GH_TOKEN", "GITHUB_TOKEN", "GH_ORG_NAME"):
        monkeypatch.delenv(variable, raising=False)
    monkeypatch.setattr(host_config, "github_org", host_mode_error)
    monkeypatch.setattr(host_config, "github_token", host_mode_error)
    root = tmp_path / "checkout"
    root.mkdir()
    (root / "GLOSSARY.md").touch()
    credentials = "GH_TOKEN=local-cli-token\nGH_ORG_NAME=owner\n"
    if credential_source == ".env":
        (root / ".env").write_text(credentials)
    else:
        monkeypatch.setenv("GH_TOKEN", "local-cli-token")
        monkeypatch.setenv("GH_ORG_NAME", "owner")
    sandbox = MagicMock(object_id="sb-local-skills")
    sandbox.poll.return_value = None
    sandbox.tunnels.return_value = {}
    create = MagicMock(return_value=sandbox)
    monkeypatch.setattr("modal.Sandbox.create", create)
    monkeypatch.setattr("modal.App.lookup", MagicMock())
    monkeypatch.setattr("modal.Image.from_id", MagicMock())
    monkeypatch.setattr(
        "sandbox._launcher_secrets.build_sandbox_secrets",
        lambda *args, **kwargs: LaunchSecrets(env={}, secrets=[]),
    )
    launcher = SandboxLauncher(
        repo_root=root, build_image_fn=MagicMock(), load_pubkey_fn=lambda: "key",
        resolve_git_identity_fn=lambda: {}, resolve_provenance_fn=lambda _: {},
    )
    launcher.launch(LaunchRequest(name="local-skills-fresh"))

    assert tokens and set(tokens) == {"local-cli-token"}
    payload = decode_startup_payload(create.call_args.args[3])
    assert payload["/root/.agents/skills/run-project/SKILL.md"] == SKILL_MD.decode()
    assert payload["/root/.agents/skills/run-project/guide.md"] == SKILL_GUIDE.decode()


def test_modal_fresh_launch_fails_before_create_when_skills_cannot_be_loaded(monkeypatch, tmp_path):
    from sandbox.launcher import SandboxLauncher

    def fail():
        raise SkillsUnavailableError(
            "Shared Agent Skills could not be loaded from config repository 'acme/config' at 'skills/': "
            "unreadable. Run the GitHub connection check in Factory Settings → Connections."
        )

    create = MagicMock()
    monkeypatch.setattr("sandbox.launcher.load_skills_for_launch", fail)
    monkeypatch.setattr("modal.Sandbox.create", create)
    monkeypatch.setattr("modal.App.lookup", MagicMock())
    launcher = SandboxLauncher(
        repo_root=tmp_path, build_image_fn=MagicMock(), load_pubkey_fn=lambda: "key",
        resolve_provenance_fn=lambda _: {},
    )
    with pytest.raises(SkillsUnavailableError) as caught:
        launcher.launch(LaunchRequest(name="skills-fail"))
    assert "config repository 'acme/config'" in str(caught.value)
    assert "skills/" in str(caught.value)
    assert "GitHub connection check" in str(caught.value)
    create.assert_not_called()


def test_openshell_fresh_launch_stages_skills_behind_the_startup_gate(monkeypatch):
    client = OpenShellClient()
    monkeypatch.setenv("DOCKERHUB_OWNER", "Example-Owner")
    monkeypatch.setattr("sandbox.openshell._launch.load_skills_for_launch", lambda: BUNDLE)
    monkeypatch.setattr("sandbox.openshell._launch._state.read", lambda store: DeviceState(devices=[_device()]))
    monkeypatch.setattr("sandbox.openshell._launch.published_digest", lambda *args: DIGEST)
    monkeypatch.setattr("sandbox.openshell._launch.issue_for_launch", lambda *args, **kwargs: {})
    monkeypatch.setattr("sandbox.openshell._launch.revoke_launch", lambda *args, **kwargs: {"pending": 0})
    monkeypatch.setattr("sandbox.openshell._launch._provider_environment", lambda *args, **kwargs: {})
    monkeypatch.setattr("sandbox.openshell._launch._providers.build_plan", lambda **kwargs: SimpleNamespace(
        env={"OPENCODE_ENV_PATH": "/sandbox/.config/opencode/opencode.env"},
        plan={"files": {}}, staged=[], waits_for_staging=False,
        access=lambda: {"antigravity": "manual", "opencode": "manual", "claude": "manual", "codex": "manual"},
    ))

    running = openshell_launch(
        LaunchRequest(backend="openshell", backend_device="device-1", name="skills-box"),
        store=object(), client=client,
    )

    create = next(command for command in client.commands if "openshell sandbox create" in command)
    assert "FACTORY_PROVIDER_STAGE=1" in create
    skill_commands = [
        (command, stdin) for command, stdin in zip(client.commands, client.stdins)
        if "/sandbox/.agents/skills/" in command and "base64 -d >" in command
    ]
    assert len(skill_commands) == 2
    assert any("/sandbox/.agents/skills/run-project/SKILL.md" in command for command, _ in skill_commands)
    decoded = {
        re.search(r"base64 -d > (\S+);", command).group(1): base64.b64decode(stdin or "")
        for command, stdin in skill_commands
    }
    assert decoded["/sandbox/.agents/skills/run-project/SKILL.md"] == SKILL_MD
    assert decoded["/sandbox/.agents/skills/run-project/guide.md"] == SKILL_GUIDE
    assert client.touched.index("skill") < client.touched.index("ready")
    assert running.response.backend == "openshell"


def test_openshell_fresh_launch_fails_before_create_when_skills_are_invalid(monkeypatch):
    client = OpenShellClient()

    def fail():
        raise SkillsUnavailableError("config repository 'acme/config' at 'skills/' GitHub connection check")

    monkeypatch.setattr("sandbox.openshell._launch.load_skills_for_launch", fail)
    monkeypatch.setattr("sandbox.openshell._launch._state.read", lambda store: DeviceState(devices=[_device()]))
    with pytest.raises(Exception, match="config repository 'acme/config'"):
        openshell_launch(
            LaunchRequest(backend="openshell", backend_device="device-1", name="skills-invalid"),
            store=object(), client=client,
        )
    assert not any("openshell sandbox create" in command for command in client.commands)


def test_docker_fresh_launch_injects_skills_before_t3_startup(monkeypatch):
    from sandbox.sign_ins import ProviderLeases

    client = DockerClient()
    monkeypatch.setenv("DOCKERHUB_OWNER", "Example-Owner")
    monkeypatch.setenv("GH_ORG_NAME", "sFactory0")
    monkeypatch.setattr("sandbox.docker._launch.load_skills_for_launch", lambda: BUNDLE)
    monkeypatch.setattr("sandbox.docker._launch._image_repository", lambda: REPOSITORY)
    monkeypatch.setattr("sandbox.docker._launch._image_tag", lambda req: "env-test")
    monkeypatch.setattr("sandbox.docker._launch.published_digest", lambda *args: DIGEST)
    monkeypatch.setattr("sandbox.docker._launch.issue_for_launch", lambda *args, **kwargs: {})
    monkeypatch.setattr("sandbox.docker._launch.revoke_launch", lambda *args, **kwargs: {"pending": 0})
    monkeypatch.setattr("sandbox.docker._launch._provider_environment", lambda *args, **kwargs: {})
    leases = ProviderLeases(
        order=("antigravity", "opencode", "claude", "codex"),
        leases={}, reasons={"antigravity": "none_configured", "opencode": "none_configured",
                            "claude": "none_configured", "codex": "none_configured"},
    )
    monkeypatch.setattr("sandbox.docker._launch._providers.acquire", lambda *args, **kwargs: leases)
    monkeypatch.setattr("sandbox.docker._launch._providers.build_plan", lambda **kwargs: SimpleNamespace(
        env={"OPENCODE_ENV_PATH": "/sandbox/.config/opencode/opencode.env"},
        plan={"files": {}}, staged=[], waits_for_staging=False,
        access=lambda: {"antigravity": "manual", "opencode": "manual", "claude": "manual", "codex": "manual"},
    ))

    running = docker_launch(
        LaunchRequest(backend="docker", name="skills-docker", repo="sFactory0/software-factory"),
        store=object(), client=client,
    )

    assert client.create_calls == 1
    startup_env = next(env for cmd, env in client.execs if "nohup" in cmd[-1])
    assert startup_env["FACTORY_PROVIDER_STAGE"] == "1"
    assert client.files["/sandbox/.agents/skills/run-project/SKILL.md"] == SKILL_MD
    assert client.files["/sandbox/.agents/skills/run-project/guide.md"] == SKILL_GUIDE
    assert client.ops.index("clear-skills") < client.ops.index("write-skill")
    assert client.ops.index("write-skill") < client.ops.index("providers-ready")
    assert client.ops.index("providers-ready") < client.ops.index("startup")
    assert running.response.backend == "docker"


def test_docker_fresh_launch_fails_before_create_when_skills_are_invalid(monkeypatch):
    client = DockerClient()

    def fail():
        raise SkillsUnavailableError("config repository 'acme/config' at 'skills/' GitHub connection check")

    monkeypatch.setattr("sandbox.docker._launch.load_skills_for_launch", fail)
    with pytest.raises(Exception, match="config repository 'acme/config'"):
        docker_launch(
            LaunchRequest(backend="docker", name="skills-invalid", repo="sFactory0/software-factory"),
            store=object(), client=client,
        )
    assert client.create_calls == 0
