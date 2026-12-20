"""Unit tests for Resources Dashboard routing, WEB_UI_* credential sync, and UI naming."""

from __future__ import annotations

import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from sandbox._remote_token import RemoteTokenResult
from sandbox.caddy_deploy import setup_reverse_proxy
from sandbox.caddy_wildcard import resolve_default_resource_plane_domain
from sandbox.db_host import resolve_db_host_config
from sandbox.infra_deploy import VpsSshConfig, deploy_resource_plane, execute_remote_deploy


class TestResourcesDashboardUnification(unittest.TestCase):
    """Verifies resources.<APPS_BASE_DOMAIN> routing, WEB_UI_* auth sync, and UI naming."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.tmp_path = Path(self.tmp.name)
        self.dummy_key = self.tmp_path / "vps_key"
        self.dummy_key.write_text("dummy", encoding="utf-8")
        self.dummy_key.chmod(0o600)
        self.vps_config = VpsSshConfig(host="1.2.3.4", key_path=self.dummy_key)

    def tearDown(self):
        self.tmp.cleanup()

    @patch("sandbox.caddy_deploy.resolve_wildcard_dashboard_upstream", return_value=(True, "https://ws.modal.run", "Routed"))
    @patch("sandbox.caddy_deploy.ensure_wildcard_caddy", return_value=(True, "Wildcard ready."))
    @patch("sandbox.caddy_deploy.ensure_caddy_network", return_value=(True, "connected"))
    def test_wildcard_caddy_routes_resources_subdomain_when_domain_omitted(
        self,
        _mock_net,
        _mock_wc,
        _mock_dash,
    ):
        with (
            patch.dict(os.environ, {"RESOURCE_PLANE_DOMAIN": "custom.invalid"}, clear=True),
            patch("sandbox.app_deploy._caddy.ensure_app_caddy_route", return_value=(True, "Routed resources")) as mock_route,
        ):
            ok, msg = setup_reverse_proxy(
                self.vps_config,
                domain=None,
                base_domain="apps.example.com",
                cf_dns_token="cf-tok",
                wildcard=True,
            )
        self.assertTrue(ok)
        self.assertIn("Routed resources", msg)
        mock_route.assert_called_once_with(
            self.vps_config,
            "resource-plane",
            "resources.apps.example.com",
            "resources-web:3000",
            caddy_dir="/opt/caddy",
            container_name="caddy",
            network="dbhost-network",
        )

    def test_resolve_default_resource_plane_domain_and_db_client_fallback(self):
        with patch.dict(
            os.environ,
            {"APPS_BASE_DOMAIN": "https://*.Apps.Example.com/", "RESOURCE_PLANE_ADMIN_TOKEN": "tok"},
            clear=True,
        ):
            self.assertEqual(resolve_default_resource_plane_domain(), "resources.apps.example.com")
            cfg = resolve_db_host_config()
            self.assertEqual(cfg.domain, "resources.apps.example.com")
            self.assertEqual(cfg.base_url, "https://resources.apps.example.com")

    @patch("subprocess.run")
    def test_execute_remote_deploy_pipes_web_ui_env_over_stdin(self, mock_run):
        mock_run.return_value = subprocess.CompletedProcess(args=[], returncode=0, stdout="", stderr="")
        code, _ = execute_remote_deploy(
            self.vps_config,
            stream=False,
            env_vars={"WEB_UI_USERNAME": "admin", "WEB_UI_PASSWORD": "p@ss$word"},
        )
        self.assertEqual(code, 0)
        cmd = mock_run.call_args.args[0]
        self.assertNotIn("p@ss$word", " ".join(cmd))
        self.assertIn(".web-ui.env", cmd[-1])
        self.assertIn('WEB_UI_PASSWORD="p@ss$word"', mock_run.call_args.kwargs["input"])

    @patch("sandbox.infra_deploy.check_ssh_connection")
    def test_deploy_resource_plane_requires_web_ui_credentials(self, mock_ssh):
        with (
            patch("sandbox.infra_deploy.resolve_factory_root", return_value=self.tmp_path),
            patch.dict(os.environ, {}, clear=True),
        ):
            code = deploy_resource_plane(self.vps_config, stream=False)
        self.assertEqual(code, 1)
        mock_ssh.assert_not_called()

    @patch("sandbox.infra_deploy.check_ssh_connection", return_value=True)
    @patch("sandbox.infra_deploy.check_remote_docker", return_value=(True, "Docker OK"))
    @patch("sandbox.infra_deploy.sync_resource_plane_to_vps", return_value=True)
    @patch("sandbox.infra_deploy.execute_remote_deploy", return_value=(0, ""))
    @patch("sandbox.infra_deploy.read_remote_admin_token", return_value=RemoteTokenResult("found", token="admin-tok"))
    def test_deploy_resource_plane_syncs_resources_subdomain_when_base_domain_set(
        self,
        _mock_tok,
        mock_exec,
        _mock_sync,
        _mock_docker,
        _mock_ssh,
    ):
        (self.tmp_path / ".env").write_text(
            "APPS_BASE_DOMAIN=apps.example.com\nWEB_UI_USERNAME=op\nWEB_UI_PASSWORD=pw\n",
            encoding="utf-8",
        )
        with (
            patch("sandbox.infra_deploy.resolve_factory_root", return_value=self.tmp_path),
            patch.dict(os.environ, {}, clear=True),
        ):
            code = deploy_resource_plane(self.vps_config, stream=False, sync_env=True)
        self.assertEqual(code, 0)
        self.assertEqual(mock_exec.call_args.kwargs["env_vars"], {"WEB_UI_USERNAME": "op", "WEB_UI_PASSWORD": "pw"})
        content = (self.tmp_path / ".env").read_text(encoding="utf-8")
        self.assertIn('RESOURCE_PLANE_DOMAIN="resources.apps.example.com"', content)
        self.assertIn('RESOURCE_PLANE_ADMIN_TOKEN="admin-tok"', content)

    def test_resources_dashboard_and_deployer_branding_and_no_legacy_auth_fallback(self):
        repo_root = Path(__file__).resolve().parents[2]
        rp_web = repo_root / "resource-plane" / "apps" / "web"
        for rel in ("app/layout.tsx", "components/Header.tsx", "app/dashboard-home.tsx", "middleware.ts"):
            text = (rp_web / rel).read_text(encoding="utf-8")
            self.assertIn("Resources Dashboard", text)
            self.assertNotIn("DB Host Control Plane", text)
            self.assertNotIn("DB Host Cloud Console", text)

        mw_text = (rp_web / "middleware.ts").read_text(encoding="utf-8")
        self.assertIn("WEB_UI_USERNAME", mw_text)
        self.assertIn("WEB_UI_PASSWORD", mw_text)
        self.assertNotIn("CONTROL_PLANE_USERNAME", mw_text)
        self.assertNotIn("BASIC_AUTH_USERNAME", mw_text)

        compose_text = (repo_root / "resource-plane" / "docker-compose.prod.yml").read_text(encoding="utf-8")
        self.assertIn("WEB_UI_USERNAME=${WEB_UI_USERNAME}", compose_text)
        self.assertIn("WEB_UI_PASSWORD=${WEB_UI_PASSWORD}", compose_text)
        self.assertIn("CADDY_DIR=/opt/caddy", compose_text)
        self.assertIn("${CADDY_DIR:-/opt/caddy}:/opt/caddy", compose_text)
        self.assertNotIn("CONTROL_PLANE_USERNAME", compose_text)
        self.assertNotIn("BASIC_AUTH_USERNAME", compose_text)

        deployer_src = (repo_root / "dashboard-deployer" / "components" / "deployer-console.tsx").read_text(
            encoding="utf-8"
        )
        self.assertIn("Factory Dashboard", deployer_src)
        self.assertIn("Resources Dashboard", deployer_src)
        self.assertIn("Factory Docs", deployer_src)
        self.assertIn("Deployment Dashboard", deployer_src)
        self.assertNotIn("Dashboard Deployer", deployer_src)
        self.assertNotIn("Sandbox Web Dashboard", deployer_src)
        self.assertNotIn("Documentation Web App", deployer_src)
