"""Registry credentials must reach the pull script without entering container runtime configuration."""

import os
from pathlib import Path
import shutil
import subprocess
from unittest.mock import patch

from sandbox.dashboard_deploy import deploy_dashboard
from sandbox.infra_deploy import VpsSshConfig


def test_dashboard_pull_uses_package_token_instead_of_api_token(tmp_path):
    root = Path(__file__).resolve().parents[2]
    dashboard = tmp_path / "dashboard"
    dashboard.mkdir()
    shutil.copy(root / "dashboard/deploy.sh", dashboard / "deploy.sh")
    (dashboard / "docker-compose.prod.yml").touch()
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    docker = bin_dir / "docker"
    docker.write_text('''#!/usr/bin/env python3
import os, sys
from pathlib import Path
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
        patch("sandbox.dashboard_deploy.check_ssh_connection", return_value=True),
        patch("sandbox.dashboard_deploy.check_remote_docker", return_value=(True, "ok")),
        patch("sandbox.dashboard_deploy.sync_dashboard_to_vps", return_value=True),
        patch("sandbox.dashboard_deploy._write_remote_b64", side_effect=write_remote),
        patch("sandbox.dashboard_deploy.execute_remote_dashboard_deploy", side_effect=run_deploy),
        patch("sandbox.dashboard_deploy.setup_reverse_proxy", return_value=(True, "ok")),
        patch("sandbox.dashboard_deploy.cleanup_legacy_staging_dashboard"),
    ):
        code = deploy_dashboard(
            config, factory_root=tmp_path, dotenv=values, dashboard_commit="a" * 40,
            ensure_images_fn=lambda *_a, **_kw: {}, stream=False,
        )
    assert code == 0
    assert (dashboard / "registry-login-ok").exists()
    assert values["GHCR_TOKEN"] not in writes[".env"]
    assert values["GHCR_USERNAME"] not in writes[".env"]
    assert not (dashboard / ".ghcr.env").exists()
