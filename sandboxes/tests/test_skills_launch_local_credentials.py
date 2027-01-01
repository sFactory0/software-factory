"""Direct local CLI OpenShell and Docker launches load Shared Agent Skills with checkout .env credentials (ADR 0253)."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from sandbox.core import LaunchRequest
from sandbox.docker._launch import launch as docker_launch
from sandbox.openshell._launch import launch as openshell_launch
from sandbox.skills import load_skills_for_launch
from sandbox.trusted_devices._models import DeviceState
from test_skills_launch_injection import (
    DIGEST,
    REPOSITORY,
    SKILL_GUIDE,
    SKILL_MD,
    DockerClient,
    OpenShellClient,
    _device,
)

pytestmark = pytest.mark.slow_sandbox


def _local_cli_github(monkeypatch, tmp_path):
    import shutil

    from sandbox import host_config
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

    real_which = shutil.which
    monkeypatch.setattr(shutil, "which", lambda name: None if name == "gh" else real_which(name))
    monkeypatch.setattr("sandbox.config_store.github_json_request", request)
    monkeypatch.setattr(host_config, "github_org", host_mode_error)
    monkeypatch.setattr(host_config, "github_token", host_mode_error)
    monkeypatch.delenv("FACTORY_BACKEND_LOCAL", raising=False)
    for variable in ("GH_TOKEN", "GITHUB_TOKEN", "GH_ORG_NAME"):
        monkeypatch.delenv(variable, raising=False)
    root = tmp_path / "checkout"
    root.mkdir()
    (root / ".env").write_text("GH_TOKEN=local-cli-token\nGH_ORG_NAME=owner\n")
    return root, tokens


def _build_plan(**kwargs):
    return SimpleNamespace(
        env={"OPENCODE_ENV_PATH": "/sandbox/.config/opencode/opencode.env"},
        plan={"files": {}}, staged=[], waits_for_staging=False,
        access=lambda: {"antigravity": "manual", "opencode": "manual", "claude": "manual", "codex": "manual"},
    )


def test_local_cli_openshell_launch_loads_skills_with_dotenv_github_credentials(monkeypatch, tmp_path):
    from sandbox.openshell import _launch

    root, tokens = _local_cli_github(monkeypatch, tmp_path)
    client = OpenShellClient()
    monkeypatch.setenv("DOCKERHUB_OWNER", "Example-Owner")
    monkeypatch.setattr(_launch, "resolve_factory_root", lambda: root)
    monkeypatch.setattr(_launch, "load_skills_for_launch", load_skills_for_launch)
    monkeypatch.setattr(_launch._state, "read", lambda store: DeviceState(devices=[_device()]))
    monkeypatch.setattr(_launch, "published_digest", lambda *args: DIGEST)
    monkeypatch.setattr(_launch, "issue_for_launch", lambda *args, **kwargs: {})
    monkeypatch.setattr(_launch, "revoke_launch", lambda *args, **kwargs: {"pending": 0})
    monkeypatch.setattr(_launch, "_provider_environment", lambda *args, **kwargs: {})
    monkeypatch.setattr(_launch._providers, "build_plan", _build_plan)

    openshell_launch(
        LaunchRequest(backend="openshell", backend_device="device-1", name="skills-local"),
        store=object(), client=client,
    )

    assert tokens and set(tokens) == {"local-cli-token"}
    assert any("/sandbox/.agents/skills/run-project/SKILL.md" in command for command in client.commands)


def test_local_cli_docker_launch_loads_skills_with_dotenv_github_credentials(monkeypatch, tmp_path):
    from sandbox.docker import _launch
    from sandbox.sign_ins import ProviderLeases

    root, tokens = _local_cli_github(monkeypatch, tmp_path)
    client = DockerClient()
    leases = ProviderLeases(
        order=("antigravity", "opencode", "claude", "codex"),
        leases={}, reasons={"antigravity": "none_configured", "opencode": "none_configured",
                            "claude": "none_configured", "codex": "none_configured"},
    )
    monkeypatch.setenv("DOCKERHUB_OWNER", "Example-Owner")
    monkeypatch.setattr(_launch, "resolve_factory_root", lambda: root)
    monkeypatch.setattr(_launch, "load_skills_for_launch", load_skills_for_launch)
    monkeypatch.setattr(_launch, "_image_repository", lambda: REPOSITORY)
    monkeypatch.setattr(_launch, "_image_tag", lambda req: "env-test")
    monkeypatch.setattr(_launch, "published_digest", lambda *args: DIGEST)
    monkeypatch.setattr(_launch, "issue_for_launch", lambda *args, **kwargs: {})
    monkeypatch.setattr(_launch, "revoke_launch", lambda *args, **kwargs: {"pending": 0})
    monkeypatch.setattr(_launch, "_provider_environment", lambda *args, **kwargs: {})
    monkeypatch.setattr(_launch._providers, "acquire", lambda *args, **kwargs: leases)
    monkeypatch.setattr(_launch._providers, "build_plan", _build_plan)

    docker_launch(
        LaunchRequest(backend="docker", name="skills-local", repo="owner/software-factory"),
        store=object(), client=client,
    )

    assert tokens and set(tokens) == {"local-cli-token"}
    assert client.files["/sandbox/.agents/skills/run-project/SKILL.md"] == SKILL_MD
    assert client.files["/sandbox/.agents/skills/run-project/guide.md"] == SKILL_GUIDE
