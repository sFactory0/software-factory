"""Dashboard ingress must use its selected checkout in a headless deployment worker."""

import os
import shutil
from unittest.mock import patch

import pytest

from sandbox import dashboard_deploy, dashboard_stack_deploy
from sandbox.caddy_deploy import setup_reverse_proxy

pytestmark = pytest.mark.slow_sandbox


def test_dashboard_ingress_uses_selected_checkout_outside_worker_source(ingress, monkeypatch):
    checkout = ingress.tmp_path / "release"
    dashboard = checkout / "dashboard"
    dashboard.mkdir(parents=True)
    (dashboard / "deploy.sh").touch()
    (dashboard / "docker-compose.stack.yml").touch()
    source = checkout / "resource-plane" / "caddy"
    shutil.copytree(ingress.source, source)
    with (source / "Dockerfile").open("a") as target:
        target.write("\n# selected release\n")
    worker = ingress.tmp_path / "worker"
    worker.mkdir()
    monkeypatch.chdir(worker)

    def missing_worker_source():
        raise FileNotFoundError("Deployment worker has no resource-plane checkout")

    monkeypatch.setattr("sandbox.host_ingress._runtime.find_resource_plane_source_dir", missing_worker_source)
    monkeypatch.setattr(dashboard_stack_deploy, "check_ssh_connection", lambda _: True)
    monkeypatch.setattr(dashboard_stack_deploy, "check_remote_docker", lambda _: (True, "ok"))
    monkeypatch.setattr(dashboard_deploy, "sync_dashboard_to_vps", lambda *_: True)
    monkeypatch.setattr(dashboard_stack_deploy, "_write_remote_b64", lambda *_, **__: (True, "ok"))
    monkeypatch.setattr(dashboard_stack_deploy, "execute_remote_dashboard_deploy", lambda *_, **__: (0, ""))
    monkeypatch.setattr(dashboard_stack_deploy, "cleanup_legacy_staging_dashboard", lambda *_, **__: None)
    monkeypatch.setattr(dashboard_stack_deploy, "cleanup_legacy_deployment_stack", lambda *_, **__: False)
    monkeypatch.setattr(dashboard_deploy, "verify_public_usage", lambda *_, **__: None)
    monkeypatch.setattr(dashboard_deploy, "_check_backend_version", lambda *_, **__: None)
    monkeypatch.setattr(dashboard_deploy, "setup_reverse_proxy", lambda **kwargs:
        setup_reverse_proxy(caddy_config=ingress.config, **kwargs))
    values = {"APPS_BASE_DOMAIN": "apps.example.com", "CLOUDFLARE_DNS_API_TOKEN": "dns-test-token",
              "WEB_UI_USERNAME": "user", "WEB_UI_PASSWORD": "password"}
    with patch.dict(os.environ, values):
        code = dashboard_deploy.deploy_dashboard(ingress.vps, factory_root=checkout, dotenv=values,
            control_plane_url="https://backend.modal.run", dashboard_commit="a" * 40, stream=False)
    assert code == 0
    assert (ingress.root / "Dockerfile").read_text() == (source / "Dockerfile").read_text()
    wildcard = ingress.state()["active"]["conf/sites/apps-wildcard.caddy"]
    assert "@sandbox_dashboard_cli {" in wildcard
    assert "reverse_proxy https://backend.modal.run" in wildcard
    assert "sandbox-dashboard-web:3000" not in wildcard
    host_api = ingress.state()["active"]["conf/apps/factory-host-api.caddy"]
    assert "@factory_host_api host api.apps.example.com" in host_api
    assert "/deployment-api" not in host_api
