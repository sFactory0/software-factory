"""`deploy-app` and `down` pass the Host Overlay to every compose command (ADR 0144, decision 2)."""

from pathlib import Path

import pytest

from sandbox.app_deploy import deploy_app, teardown_app
from sandbox.app_deploy._compose import HOST_OVERLAY, HOST_OVERLAY_NAME

pytestmark = pytest.mark.slow_sandbox


REPO = Path(__file__).resolve().parents[3]
FILES = ["-f", "docker-compose.yml", "-f", HOST_OVERLAY_NAME]
PORTABLE = (REPO / "app-template/packages/web/payload/docker-compose.yml").read_text(encoding="utf-8")
WEB_1_0_0 = (REPO / "sandboxes/tests/fixtures/web-1.0.0-docker-compose.yml").read_text(encoding="utf-8")


def compose_calls(apps):
    return [args for args in apps.ingress.state()["commands"] if args[0] == "compose" and "-p" in args]


def verb(args):
    after = args[args.index(FILES[-1]) + 1:]
    return next(word for word in after if word in ("build", "pull", "config", "run", "up", "down", "logs"))


@pytest.mark.parametrize("compose", [PORTABLE, WEB_1_0_0], ids=["portable", "1.0.0"])
def test_every_compose_command_of_a_deploy_and_a_teardown_carries_the_overlay(apps, compose):
    local = apps.project("demo")
    (local / "docker-compose.yml").write_text(compose)
    result = deploy_app(apps.request(local), repo_root=apps.factory)
    assert result.migrated, "the compose file's migrate service runs"
    teardown_app(apps.request(local), repo_root=apps.factory)
    calls = compose_calls(apps)
    assert [verb(args) for args in calls] == ["pull", "config", "run", "up", "down"]
    for args in calls:
        assert args[args.index("-p") + 2:args.index("-p") + 2 + len(FILES)] == FILES, args
    migrate = next(args for args in calls if verb(args) == "run")
    assert migrate[-5:] == ["--profile", "migrate", "run", "--rm", "migrate"]


def test_the_overlay_is_written_beside_the_project_files_on_the_host_and_not_into_the_project(apps):
    local = apps.project("demo")
    deploy_app(apps.request(local), repo_root=apps.factory)
    remote = apps.remote_base / "demo"
    assert (remote / HOST_OVERLAY_NAME).read_text(encoding="utf-8") == HOST_OVERLAY
    assert (remote / "docker-compose.yml").read_text() == (local / "docker-compose.yml").read_text()
    assert not (local / HOST_OVERLAY_NAME).exists(), "the project's own checkout never carries the overlay"
    teardown_app(apps.request(local), purge=True, repo_root=apps.factory)
    assert not remote.exists()


def test_a_redeploy_rewrites_an_overlay_that_was_edited_or_deleted_on_the_host(apps):
    local = apps.project("demo")
    apps.seed(local)
    overlay = apps.remote_base / "demo" / HOST_OVERLAY_NAME
    overlay.write_text("services: {}\n")
    deploy_app(apps.request(local, skip_migrate=True), repo_root=apps.factory)
    assert overlay.read_text(encoding="utf-8") == HOST_OVERLAY


def test_the_readiness_failure_reads_the_logs_with_the_overlay(apps):
    local = apps.project("demo")
    apps.ingress.state(app_unhealthy=True)
    (apps.ingress.bin_dir / "sleep").write_text("#!/bin/sh\nexit 0\n")
    (apps.ingress.bin_dir / "sleep").chmod(0o755)
    with pytest.raises(RuntimeError, match="failed readiness check:\nsimulated application log"):
        deploy_app(apps.request(local), repo_root=apps.factory)
    logs = [args for args in compose_calls(apps) if verb(args) == "logs"]
    assert len(logs) == 1 and logs[0][logs[0].index("-p") + 2:][:4] == FILES


def test_a_teardown_of_an_app_deployed_before_the_overlay_existed_writes_it_before_down(apps):
    local = apps.project("demo")
    apps.seed(local)
    overlay = apps.remote_base / "demo" / HOST_OVERLAY_NAME
    overlay.unlink()
    result = teardown_app(apps.request(local), repo_root=apps.factory)
    assert "Stopped Hosted App" in result.message
    assert overlay.read_text(encoding="utf-8") == HOST_OVERLAY
    assert verb(compose_calls(apps)[-1]) == "down"


def test_overlay_selects_the_same_commit_image_for_web_and_migrate(apps):
    assert "image: ${APP_IMAGE:-${APP_CONTAINER_NAME:-app-web}:local}" in HOST_OVERLAY
    assert HOST_OVERLAY.count("image: ${APP_IMAGE:-${APP_CONTAINER_NAME:-app-web}:local}") == 2
