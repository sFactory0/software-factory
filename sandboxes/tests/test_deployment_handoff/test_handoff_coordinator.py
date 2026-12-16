"""The coordinator's host side: downgrades are refused, staging never touches the running stack, and the upgrade runs detached."""

from pathlib import Path

import httpx
import pytest

from sandbox.deployments import _coordinator
from sandbox.infra_deploy import VpsSshConfig

NEW = "a" * 40
OLD = "b" * 40
VALUES = {
    "GH_TOKEN": "ghp_synthetic", "GH_ORG_NAME": "sFactory0",
    "WEB_UI_USERNAME": "operator", "WEB_UI_PASSWORD": "synthetic-password",
}
IMAGES = {
    "DEPLOYMENT_BACKEND_API_IMAGE": f"ghcr.io/sfactory0/software-factory-deployment-backend-api:sha-{NEW}",
    "DEPLOYMENT_BACKEND_WORKER_IMAGE": f"ghcr.io/sfactory0/software-factory-deployment-backend-worker:sha-{NEW}",
}
CFG = VpsSshConfig(host="factory.example", key_path=Path("/dev/null"), user="root", port=22,
                   remote_dir="/opt/sandbox-dashboard")


def _compare(status):
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == f"/repos/sFactory0/software-factory/compare/{OLD}...{NEW}"
        assert request.headers["authorization"] == "Bearer ghp_synthetic"
        if status is None:
            return httpx.Response(404, json={"message": "Not Found"})
        return httpx.Response(200, json={"status": status})
    return httpx.Client(transport=httpx.MockTransport(handler))


def test_the_running_revision_is_the_one_the_image_was_built_from(monkeypatch):
    monkeypatch.delenv("FACTORY_REVISION", raising=False)
    assert _coordinator.running_revision() == "unknown"
    monkeypatch.setenv("FACTORY_REVISION", NEW)
    assert _coordinator.running_revision() == NEW


@pytest.mark.parametrize("status", ["ahead", "identical"])
def test_a_pinned_commit_ahead_of_or_equal_to_the_running_revision_is_installed(status):
    with _compare(status) as client:
        _coordinator.assert_not_downgrade(VALUES, OLD, NEW, client=client)


@pytest.mark.parametrize("status", ["behind", "diverged"])
def test_a_pinned_commit_that_would_move_the_coordinator_backwards_is_refused(status):
    with _compare(status) as client:
        with pytest.raises(RuntimeError, match="would move backwards"):
            _coordinator.assert_not_downgrade(VALUES, OLD, NEW, client=client)


def test_a_revision_github_cannot_compare_is_refused_rather_than_guessed():
    with _compare(None) as client:
        with pytest.raises(RuntimeError, match="HTTP 404"):
            _coordinator.assert_not_downgrade(VALUES, OLD, NEW, client=client)


def test_an_unknown_running_revision_is_not_compared(monkeypatch):
    monkeypatch.delenv("FACTORY_REVISION", raising=False)
    with httpx.Client(transport=httpx.MockTransport(lambda request: pytest.fail("no request expected"))) as client:
        _coordinator.assert_not_downgrade(VALUES, "unknown", NEW, client=client)


def test_staging_writes_the_pinned_files_beside_the_running_stack_and_changes_nothing_else(tmp_path, monkeypatch):
    source = tmp_path / "release"
    (source / "deployment-backend").mkdir(parents=True)
    (source / "deployment-backend" / "compose.yml").write_text("services: {}\n", encoding="utf-8")
    (source / "deployment-backend" / "upgrade.sh").write_text("#!/usr/bin/env bash\n", encoding="utf-8")
    monkeypatch.setattr(_coordinator, "_registry_login", lambda cfg, values: None)
    calls = []

    def runner(argv, input=None, **_kwargs):
        calls.append((argv[-1], input))
        return type("Done", (), {"returncode": 0, "stderr": b""})()

    _coordinator.stage_handoff(CFG, VALUES, source, images=IMAGES, runner=runner)

    scripts = [script for script, _ in calls]
    assert any("incoming/.env" in script and "chmod 600" in script for script in scripts)
    assert any("incoming/compose.yml" in script for script in scripts)
    assert any("upgrade.sh" in script for script in scripts)
    assert not any("docker" in script or " up -d" in script for script in scripts)
    environment = next(data for script, data in calls if "incoming/.env" in script).decode()
    assert f"DEPLOYMENT_BACKEND_WORKER_IMAGE=ghcr.io/sfactory0/software-factory-deployment-backend-worker:sha-{NEW}" in environment
    assert "GH_ORG_NAME=sFactory0" in environment


def test_the_upgrade_starts_in_its_own_session_so_it_survives_the_container_it_replaces(tmp_path):
    calls = []

    def runner(argv, **_kwargs):
        calls.append(argv[-1])
        return type("Done", (), {"returncode": 0, "stderr": b""})()

    _coordinator.start_detached_upgrade(CFG, job_id="dash-1", commit=NEW, previous=OLD, runner=runner)

    [command] = calls
    assert "setsid -f ./upgrade.sh dash-1" in command
    assert f"{NEW} {OLD}" in command
    assert "upgrade-dash-1.log" in command
