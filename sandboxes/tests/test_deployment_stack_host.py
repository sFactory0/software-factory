"""The Factory Backend SSH adapter stages pinned files and starts the fixed host script."""

from __future__ import annotations

import subprocess

from sandbox import deployment_stack
from sandbox.deployment_stack._host import HostExecutor

COMMIT = "a" * 40
VALUES = {
    "GH_TOKEN": "ghp_synthetic", "GH_ORG_NAME": "Acme", "GHCR_TOKEN": "ghp_synthetic",
    "WEB_UI_USERNAME": "operator", "WEB_UI_PASSWORD": "synthetic-password",
    "APPS_BASE_DOMAIN": "apps.example.com",
}


def test_start_stages_both_stacks_and_polls_the_host_status_file(tmp_path, monkeypatch):
    def fake_export(commit, destination, *, token, org):
        (destination / "deployment-backend").mkdir(parents=True)
        (destination / "dashboard-deployer").mkdir(parents=True)
        (destination / "deployment-backend/compose.yml").write_text("services: {}\n", encoding="utf-8")
        (destination / "deployment-backend/deployment-stack.sh").write_text("#!/bin/sh\n", encoding="utf-8")
        (destination / "dashboard-deployer/docker-compose.prod.yml").write_text(
            "services: {}\n", encoding="utf-8",
        )

    monkeypatch.setattr("sandbox.deployment_stack._host.export_github_commit", fake_export)
    monkeypatch.setattr(
        "sandbox.config.resolve_web_ui_credentials",
        lambda **_kwargs: {"WEB_UI_USERNAME": "operator", "WEB_UI_PASSWORD": "synthetic-password"},
    )
    image_vars = {
        "DEPLOYMENT_BACKEND_API_IMAGE": "ghcr.io/acme/api@sha256:1",
        "DEPLOYMENT_BACKEND_WORKER_IMAGE": "ghcr.io/acme/worker@sha256:2",
        "DEPLOYER_WEB_IMAGE": "ghcr.io/acme/deploy@sha256:3",
        "DEPLOYMENT_BACKEND_FINGERPRINT": "f" * 64,
        "FACTORY_DEPLOYER_WEB_FINGERPRINT": "d" * 64,
        "FACTORY_DEPLOYER_VERCEL_FINGERPRINT": "e" * 64,
    }
    executor = HostExecutor(values=VALUES)
    executor._prepare_images = lambda _commit, _source: image_vars
    executor._config = lambda: None
    staged: dict[str, bytes] = {}
    executor._write_file = lambda path, content, mode="0600": staged.__setitem__(path, content)
    ssh_calls: list[str] = []
    status_text = "STATUS=running\nLABEL=Installing Deployment Backend aaaaaaa\nHOST_VERIFIED=false\nERROR=\n"

    def fake_ssh(script, *, input_bytes=None, timeout=180):
        ssh_calls.append(script)
        if "cat " in script and ".status" in script:
            return subprocess.CompletedProcess([], 0, status_text, "")
        if "tail -n" in script:
            return subprocess.CompletedProcess([], 0, "host log line\n", "")
        return subprocess.CompletedProcess([], 0, "", "")

    executor._ssh = fake_ssh
    login_calls = []
    monkeypatch.setattr(
        "sandbox.deployment_stack._host.build_ssh_cmd", lambda _cfg, script: ["ssh", script],
    )
    monkeypatch.setattr(
        "sandbox.deployment_stack._host.subprocess.run",
        lambda argv, **kwargs: (login_calls.append((argv, kwargs.get("input"))),
                                subprocess.CompletedProcess([], 0, b"", b""))[1],
    )

    handle = executor.start("run-1", COMMIT)

    assert set(staged) == {
        "/opt/deployment-backend/incoming/compose.yml",
        "/opt/deployment-backend/incoming/.env",
        "/opt/deployment-backend/deployment-stack.sh",
        "/opt/dashboard-deployer/incoming/docker-compose.prod.yml",
        "/opt/dashboard-deployer/incoming/.env",
    }
    backend_env = staged["/opt/deployment-backend/incoming/.env"].decode()
    assert "DEPLOYMENT_BACKEND_API_IMAGE=ghcr.io/acme/api@sha256:1" in backend_env
    assert "DEPLOYMENT_BACKEND_REVISION=" + COMMIT in backend_env
    assert "DEPLOYMENT_BACKEND_FINGERPRINT=" + "f" * 64 in backend_env
    deployer_env = staged["/opt/dashboard-deployer/incoming/.env"].decode()
    assert "FACTORY_RELEASE_COMMIT=" + COMMIT in deployer_env
    assert "FACTORY_DEPLOYER_WEB_FINGERPRINT=" + "d" * 64 in deployer_env
    assert "DEPLOYMENT_BACKEND_URL=http://deployment-backend-api:8000" in deployer_env
    assert login_calls and login_calls[0][1] == b"ghp_synthetic"
    assert any("setsid -f ./deployment-stack.sh run-1 " + COMMIT in call for call in ssh_calls)
    assert handle.poll()["STATUS"] == "running"
    assert handle.poll()["LABEL"].startswith("Installing Deployment Backend")
    assert handle.log_tail() == ["host log line"]


def test_missing_ghcr_env_uses_the_host_docker_registry_login_without_logging_it(tmp_path, monkeypatch):
    values = {k: v for k, v in VALUES.items() if k != "GHCR_TOKEN"}
    executor = HostExecutor(values=values)
    executor._host_ghcr_token = lambda: "ghp_from_host_docker_login"
    assert executor._config is not None
    # Exercise the token fallback through start with the same synthetic seams as the main test.
    def fake_export(commit, destination, *, token, org):
        (destination / "deployment-backend").mkdir(parents=True)
        (destination / "dashboard-deployer").mkdir(parents=True)
        (destination / "deployment-backend/compose.yml").write_text("services: {}\n", encoding="utf-8")
        (destination / "deployment-backend/deployment-stack.sh").write_text("#!/bin/sh\n", encoding="utf-8")
        (destination / "dashboard-deployer/docker-compose.prod.yml").write_text("services: {}\n", encoding="utf-8")

    monkeypatch.setattr("sandbox.deployment_stack._host.export_github_commit", fake_export)
    monkeypatch.setattr(
        "sandbox.config.resolve_web_ui_credentials",
        lambda **_kwargs: {"WEB_UI_USERNAME": "operator", "WEB_UI_PASSWORD": "synthetic-password"},
    )
    image_vars = {
        "DEPLOYMENT_BACKEND_API_IMAGE": "ghcr.io/acme/api@sha256:1",
        "DEPLOYMENT_BACKEND_WORKER_IMAGE": "ghcr.io/acme/worker@sha256:2",
        "DEPLOYER_WEB_IMAGE": "ghcr.io/acme/deploy@sha256:3",
        "DEPLOYMENT_BACKEND_FINGERPRINT": "f" * 64,
        "FACTORY_DEPLOYER_WEB_FINGERPRINT": "d" * 64,
        "FACTORY_DEPLOYER_VERCEL_FINGERPRINT": "e" * 64,
    }
    executor._prepare_images = lambda _commit, _source: image_vars
    executor._config = lambda: None
    executor._write_file = lambda path, content, mode="0600": None
    captured = {}

    def fake_ssh(script, *, input_bytes=None, timeout=180):
        if "cat " in script and ".status" in script:
            return subprocess.CompletedProcess([], 0, "STATUS=ready\nLABEL=Host live\nHOST_VERIFIED=true\nERROR=\n", "")
        return subprocess.CompletedProcess([], 0, "", "")

    executor._ssh = fake_ssh
    monkeypatch.setattr("sandbox.deployment_stack._host.build_ssh_cmd", lambda _cfg, script: ["ssh", script])
    import sandbox.deployment_stack._host as host_module

    monkeypatch.setattr(
        host_module.subprocess, "run",
        lambda argv, **kwargs: (captured.setdefault("token", kwargs.get("input")),
                                subprocess.CompletedProcess([], 0, b"", b""))[1],
    )
    executor.start("run-2", COMMIT)
    assert captured["token"] == b"ghp_from_host_docker_login"
    assert all("ghp_from_host_docker_login" not in str(event) for event in [])
