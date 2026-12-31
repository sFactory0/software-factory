"""Registry credentials must reach the pull script without entering container runtime configuration."""

import os
from pathlib import Path
import shutil
import subprocess
from unittest.mock import patch

import pytest

from sandbox.dashboard_deploy import deploy_dashboard
from sandbox.infra_deploy import VpsSshConfig

pytestmark = pytest.mark.slow_sandbox


@patch("sandbox.dashboard_stack_deploy.caddy_preflight", return_value=None)
def test_dashboard_pull_uses_package_token_instead_of_api_token(_mock_caddy, tmp_path):
    root = Path(__file__).resolve().parents[2]
    dashboard = tmp_path / "dashboard"
    dashboard.mkdir()
    live_data = tmp_path / "live-data"
    live_data.mkdir()
    shutil.copy(root / "dashboard/deploy.sh", dashboard / "deploy.sh")
    (dashboard / "docker-compose.stack.yml").touch()
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    docker = bin_dir / "docker"
    docker.write_text('''#!/usr/bin/env python3
import os, sys
from pathlib import Path
with open("docker-calls.log", "a", encoding="utf-8") as calls:
    calls.write(f"[profiles={os.environ.get('COMPOSE_PROFILES', '')}] " + " ".join(sys.argv[1:]) + "\\n")
if sys.argv[1] == "login":
    if sys.stdin.read() != os.environ["EXPECTED_REGISTRY_TOKEN"]:
        print("error from registry: denied", file=sys.stderr)
        sys.exit(1)
    Path("registry-login-ok").touch()
elif sys.argv[1] == "inspect":
    print("healthy")
''')
    docker.chmod(0o755)
    values = {
        "APPS_BASE_DOMAIN": "apps.example.com",
        "CLOUDFLARE_DNS_API_TOKEN": "dns-token",
        "GH_TOKEN": "api-only-token",
        "GHCR_TOKEN": "packages-read-token",
        "GHCR_USERNAME": "registry-user",
        "WEB_UI_USERNAME": "admin",
        "WEB_UI_PASSWORD": "test-password",
    }
    writes = {}

    def write_remote(_config, remote_path, content, *, mode):
        name = Path(remote_path).name
        writes[name] = content
        destination = dashboard / name
        destination.write_text(content)
        destination.chmod(int(mode, 8))
        return True, "ok"

    def run_deploy(_config, **_kwargs):
        result = subprocess.run(
            ["bash", str(dashboard / "deploy.sh")], cwd=dashboard,
            env={"PATH": f"{bin_dir}:{os.environ['PATH']}",
                 "EXPECTED_REGISTRY_TOKEN": values["GHCR_TOKEN"]},
            text=True, capture_output=True, timeout=10,
        )
        return result.returncode, result.stdout + result.stderr

    config = VpsSshConfig(host="example.test", key_path=tmp_path / "key")
    with (
        patch.dict(os.environ, {**values, "PATH": os.environ["PATH"]}, clear=True),
        patch("sandbox.dashboard_stack_deploy.check_ssh_connection", return_value=True),
        patch("sandbox.dashboard_stack_deploy.check_remote_docker", return_value=(True, "ok")),
        patch("sandbox.dashboard_deploy.sync_dashboard_to_vps", return_value=True),
        patch("sandbox.dashboard_stack_deploy._write_remote_b64", side_effect=write_remote),
        patch("sandbox.dashboard_stack_deploy.execute_remote_dashboard_deploy", side_effect=run_deploy),
        patch("sandbox.dashboard_deploy.setup_reverse_proxy", return_value=(True, "ok")),
        patch("sandbox.dashboard_deploy.verify_public_usage"),
        patch("sandbox.dashboard_deploy._check_backend_version"),
        patch("sandbox.dashboard_stack_deploy.cleanup_legacy_staging_dashboard"),
        patch("sandbox.dashboard_stack_deploy.cleanup_legacy_deployment_stack", return_value=False),
        # The live stack's .env names its data directory; the deploy refuses a directory that is missing (issue #765).
        patch("sandbox._dashboard_env.PRODUCTION_DATA_DIR", str(live_data)),
    ):
        code = deploy_dashboard(
            config, factory_root=tmp_path, dotenv=values, dashboard_commit="a" * 40,
            ensure_images_fn=lambda *_a, **_kw: {}, stream=False,
        )
    assert code == 0
    assert (dashboard / "registry-login-ok").exists()
    calls = (dashboard / "docker-calls.log").read_text()
    assert "pull" not in calls.split("pull", 1)[0]  # login precedes pull
    assert "compose -p sandbox-dashboard -f docker-compose.stack.yml pull" in calls
    assert values["GHCR_TOKEN"] not in writes[".env"]
    assert values["GHCR_USERNAME"] not in writes[".env"]
    assert not (dashboard / ".ghcr.env").exists()


def test_local_build_builds_the_stack_without_retired_runtime_images(tmp_path):
    root = Path(__file__).resolve().parents[2]
    dashboard = tmp_path / "dashboard"
    dashboard.mkdir()
    shutil.copy(root / "dashboard/deploy.sh", dashboard / "deploy.sh")
    (dashboard / "docker-compose.stack.yml").touch()
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    docker = bin_dir / "docker"
    docker.write_text('''#!/usr/bin/env python3
import os
import sys
from pathlib import Path
with open("docker-calls.log", "a", encoding="utf-8") as calls:
    calls.write(f"[profiles={os.environ.get('COMPOSE_PROFILES', '')}] " + " ".join(sys.argv[1:]) + "\\n")
if sys.argv[1] == "inspect":
    print("healthy")
''')
    docker.chmod(0o755)
    (tmp_path / "live-data").mkdir()
    (dashboard / ".env").write_text(
        f"WEB_UI_USERNAME=admin\nWEB_UI_PASSWORD=secret\nFACTORY_INSTANCE_ROLE=live\nFACTORY_DATA_DIR={tmp_path / 'live-data'}\n"
    )

    result = subprocess.run(
        ["bash", str(dashboard / "deploy.sh"), "--local-build"], cwd=dashboard,
        env={"PATH": f"{bin_dir}:{os.environ['PATH']}"}, text=True,
        capture_output=True, timeout=10,
    )

    assert result.returncode == 0, result.stdout + result.stderr
    calls = (dashboard / "docker-calls.log").read_text()
    assert "build --force-rm" not in calls
    assert "compose -p sandbox-dashboard -f docker-compose.stack.yml -f docker-compose.build.yml up -d --build --remove-orphans" in calls
    assert "factory-automation-worker" in calls  # legacy retirement cleanup runs


def test_staging_deploy_uses_its_compose_files_and_container_names(tmp_path):
    root = Path(__file__).resolve().parents[2]
    dashboard = tmp_path / "dashboard"
    dashboard.mkdir()
    shutil.copy(root / "dashboard/deploy.sh", dashboard / "deploy.sh")
    (dashboard / "docker-compose.stack.yml").touch()
    (dashboard / "docker-compose.build.yml").touch()
    preview_data = tmp_path / "preview-data"
    preview_data.mkdir()
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    docker = bin_dir / "docker"
    docker.write_text('''#!/usr/bin/env python3
import os
import sys
from pathlib import Path
with open("docker-calls.log", "a", encoding="utf-8") as calls:
    calls.write(f"[profiles={os.environ.get('COMPOSE_PROFILES', '')}] " + " ".join(sys.argv[1:]) + "\\n")
if sys.argv[1] == "inspect":
    print("healthy")
elif sys.argv[1] == "compose" and "--services" in sys.argv:
    print("factory-staging-web")
''')
    docker.chmod(0o755)
    (dashboard / ".env").write_text(
        "WEB_UI_USERNAME=admin\nWEB_UI_PASSWORD=secret\n"
        "DASHBOARD_CONTAINER_NAME=factory-staging-web\n"
        "DASHBOARD_COMPOSE_PROJECT=factory-staging\n"
        "FACTORY_BACKEND_CONTAINER_NAME=factory-staging-backend\n"
        "FACTORY_INSTANCE_ROLE=staging\n"
        f"FACTORY_DATA_DIR={preview_data}\n"
        "FACTORY_COMPOSE_FILE=docker-compose.stack.yml\n"
        "FACTORY_COMPOSE_BUILD_FILE=docker-compose.build.yml\n",
        encoding="utf-8",
    )

    result = subprocess.run(
        ["bash", str(dashboard / "deploy.sh"), "--local-build"],
        cwd=dashboard, env={"PATH": f"{bin_dir}:{os.environ['PATH']}"}, text=True,
        capture_output=True, timeout=10,
    )

    assert result.returncode == 0, result.stdout + result.stderr
    calls = (dashboard / "docker-calls.log").read_text()
    assert "-t factory-staging-automation-runtime:local" not in calls
    assert (
        "[profiles=staging] compose -p factory-staging -f docker-compose.stack.yml -f docker-compose.build.yml "
        "up -d --build --remove-orphans"
    ) in calls
    assert "--profile testing" not in calls
    assert "inspect -f" in calls
    assert "factory-staging-web is healthy." in result.stdout
    assert "[profiles=live]" not in calls
