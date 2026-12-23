"""Unit tests for modal-sandbox infra dashboard and deployer orchestration."""

from __future__ import annotations

import io
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

from sandbox.dashboard_deploy import (
    DASHBOARD_TARGET,
    STAGING_TARGET,
    build_dashboard_remote_env,
    build_factory_backend_remote_env,
    build_staging_remote_env,
    cleanup_legacy_staging_dashboard,
    deploy_dashboard,
    deploy_staging,
    deployer_main,
    find_dashboard_source_dir,
    teardown_staging,
)
from sandbox._dashboard_env import sync_backend_sources_to_vps
from sandbox.caddy_wildcard import render_dashboard_split_route
from sandbox.host_api import render_preview_api_route
from sandbox.infra_deploy import VpsSshConfig
from sandbox.main import main as sandbox_main


class TestDashboardDeploy(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.tmp_path = Path(self.tmp.name)
        for name in ("dashboard", "dashboard-deployer"):
            source = self.tmp_path / name
            source.mkdir()
            (source / "deploy.sh").touch()
            (source / "docker-compose.stack.yml").touch()
        self.key_file = self.tmp_path / "vps_key"
        self.key_file.write_text("dummy", encoding="utf-8")
        self.key_file.chmod(0o600)
        self.vps_config = VpsSshConfig(
            host="1.2.3.4",
            key_path=self.key_file,
            remote_dir="/opt/sandbox-dashboard",
        )

    def tearDown(self):
        self.tmp.cleanup()

    def test_find_source_dirs_and_env_builder(self):
        dash_dir = find_dashboard_source_dir()
        self.assertTrue((dash_dir / "deploy.sh").is_file())
        self.assertTrue((dash_dir / "docker-compose.stack.yml").is_file())

        env_vars = build_dashboard_remote_env(
            control_plane_url="https://ws.modal.run",
            username="admin",
            password="secret",
            base_domain="apps.example.com",
            container_name="dashboard-deployer-web",
            compose_project="dashboard-deployer",
            dashboard_commit="abc1234",
        )
        self.assertEqual(env_vars["SANDBOX_CONTROL_PLANE_URL"], "https://ws.modal.run")
        self.assertEqual(env_vars["APPS_BASE_DOMAIN"], "apps.example.com")
        self.assertEqual(env_vars["WEB_UI_USERNAME"], "admin")
        self.assertEqual(env_vars["WEB_UI_PASSWORD"], "secret")
        self.assertEqual(env_vars["DASHBOARD_CONTAINER_NAME"], "dashboard-deployer-web")
        self.assertEqual(env_vars["DASHBOARD_COMPOSE_PROJECT"], "dashboard-deployer")
        self.assertEqual(env_vars["NEXT_PUBLIC_DASHBOARD_COMMIT"], "abc1234")

    def test_target_constants(self):
        self.assertEqual(DASHBOARD_TARGET.remote_dir, "/opt/sandbox-dashboard")
        self.assertEqual(DASHBOARD_TARGET.container_name, "factory-backend")
        self.assertEqual(DASHBOARD_TARGET.compose_project, "sandbox-dashboard")
        self.assertEqual(DASHBOARD_TARGET.upstream, "factory-backend:8000")
        self.assertEqual(STAGING_TARGET.remote_dir, "/opt/factory-staging")
        self.assertEqual(STAGING_TARGET.container_name, "factory-staging-web")
        self.assertEqual(STAGING_TARGET.upstream, "factory-staging-web:3000")

    def test_factory_backend_env_does_not_name_a_host_web_container(self):
        env = build_factory_backend_remote_env(
            self.tmp_path,
            {"APPS_BASE_DOMAIN": "apps.example.com"},
            base_domain="apps.example.com",
            control_plane_url="http://factory-backend:8000",
            username="admin",
            password="secret",
            dashboard_commit="a" * 40,
            image_vars={},
        )
        self.assertNotIn("DASHBOARD_CONTAINER_NAME", env)
        self.assertEqual(env["DASHBOARD_COMPOSE_PROJECT"], "sandbox-dashboard")

    @patch("sandbox._dashboard_env.build_ssh_cmd", return_value=["ssh"])
    @patch("sandbox._dashboard_env.stream_source_archive")
    def test_local_build_uploads_every_backend_build_input(self, mock_stream, _mock_ssh):
        root = self.tmp_path / "factory"
        root.mkdir()
        for name in ("pyproject.toml", "GLOSSARY.md"):
            (root / name).write_text("", encoding="utf-8")
        for name in ("sandboxes", "scripts", "app-template"):
            (root / name).mkdir()
        self.assertTrue(sync_backend_sources_to_vps(self.vps_config, root))
        tar_command = mock_stream.call_args.args[0]
        self.assertIn("scripts", tar_command)

    @patch("sandbox.dashboard_stack_deploy.subprocess.run")
    @patch("sandbox.dashboard_stack_deploy.remove_app_caddy_route", return_value=(True, "Removed"))
    def test_cleanup_legacy_staging_dashboard(self, mock_remove_route, mock_run):
        mock_run.return_value = type("CP", (), {"returncode": 0, "stdout": "REMOVED_STAGING\n", "stderr": ""})()
        logs: list[str] = []
        cleanup_legacy_staging_dashboard(self.vps_config, log_cb=logs.append)
        mock_remove_route.assert_called_once_with(self.vps_config, "sandbox-dashboard")
        mock_run.assert_called_once()
        ssh_args = mock_run.call_args.args[0]
        self.assertIn("/opt/sandbox-dashboard-staging", " ".join(ssh_args))
        self.assertEqual(len(logs), 2)

    @patch("sandbox.dashboard_stack_deploy.cleanup_legacy_staging_dashboard")
    @patch("sandbox.staging_deploy.verify_preview_backend")
    @patch("sandbox.staging_deploy.ensure_app_caddy_route", return_value=(True, "Routed"))
    @patch("sandbox.dashboard_stack_deploy.execute_remote_dashboard_deploy", return_value=(0, ""))
    @patch("sandbox.dashboard_stack_deploy._write_remote_b64", return_value=(True, "ok"))
    @patch("sandbox.staging_deploy.sync_dashboard_to_vps", return_value=True)
    @patch("sandbox.dashboard_stack_deploy.check_remote_docker", return_value=(True, "Docker ok"))
    @patch("sandbox.dashboard_stack_deploy.check_ssh_connection", return_value=True)
    @patch("sandbox.dashboard_stack_deploy.caddy_preflight", return_value=None)
    def test_deploy_staging_is_isolated(
        self,
        _mock_caddy,
        _mock_ssh,
        _mock_docker,
        mock_sync,
        mock_write,
        mock_exec,
        mock_route,
        mock_verify,
        mock_cleanup,
    ):
        dotenv = {
            "APPS_BASE_DOMAIN": "apps.example.com",
            "DEPLOYMENT_BACKEND_URL": "https://deployment.modal.run",
            "CLOUDFLARE_DNS_API_TOKEN": "cf-tok",
            "STAGING_WEB_UI_USERNAME": "staging-user",
            "STAGING_WEB_UI_PASSWORD": "staging-secret",
            "WEB_UI_USERNAME": "live-user",
            "WEB_UI_PASSWORD": "live-secret",
            "FACTORY_DASHBOARD_VERCEL_PROJECT_ID": "prj-dashboard",
        }
        with patch.dict(os.environ, dotenv, clear=True):
            code = deploy_staging(
                self.vps_config,
                factory_root=self.tmp_path,
                dotenv=dotenv,
                dashboard_commit="c" * 40,
                ensure_images_fn=lambda *_a, **_kw: {},
                stream=False,
            )
        self.assertEqual(code, 0)
        # The Preview backend deploy starts only its own service, so the web container is never recreated or removed here.
        self.assertEqual(mock_exec.call_args.kwargs["services"], ("factory-staging-backend",))
        self.assertEqual(mock_sync.call_args.args[0].remote_dir, "/opt/factory-staging")
        self.assertEqual(mock_write.call_args.args[1], "/opt/factory-staging/.env")
        written_env = mock_write.call_args.args[2]
        self.assertIn("DASHBOARD_CONTAINER_NAME=factory-staging-web", written_env)
        self.assertIn("DASHBOARD_COMPOSE_PROJECT=factory-staging", written_env)
        self.assertIn("FACTORY_BACKEND_CONTAINER_NAME=factory-staging-backend", written_env)
        self.assertIn("FACTORY_INSTANCE_ROLE=staging", written_env)
        self.assertIn("FACTORY_COMPOSE_FILE=docker-compose.stack.yml", written_env)
        # The Preview Factory names its own data directory and its profile in the shared stack file (issue #765).
        self.assertIn("FACTORY_DATA_DIR=/opt/factory-preview/.data", written_env)
        self.assertIn("COMPOSE_PROFILES=staging", written_env)
        self.assertNotIn("FACTORY_ENABLE_TESTING_WORKER", written_env)
        self.assertIn("SANDBOX_CONTROL_PLANE_URL=http://factory-staging-backend:8000", written_env)
        self.assertIn("MODAL_SANDBOX_ENDPOINT_URL=https://staging.apps.example.com", written_env)
        # Browsers and Agent Session login links reach the Preview backend from its Vercel alias (ADR 0184).
        self.assertIn(
            "FACTORY_DASHBOARD_ORIGINS=https://staging.apps.example.com,https://sf-factory-preview.vercel.app",
            written_env,
        )
        self.assertIn("FACTORY_PUBLIC_URL=https://sf-factory-preview.vercel.app", written_env)
        self.assertIn("T3_HOST_STATE_DIR=/opt/factory-staging/.t3-host", written_env)
        self.assertIn("WEB_UI_USERNAME=staging-user", written_env)
        self.assertIn("WEB_UI_PASSWORD=staging-secret", written_env)
        # The Preview release reads its Vercel project from the Preview backend's environment (issue #774).
        self.assertIn("FACTORY_DASHBOARD_VERCEL_PROJECT_ID=prj-dashboard", written_env)
        self.assertNotIn("STAGING_WEB_UI_USERNAME", written_env)
        self.assertNotIn("DEPLOYMENT_BACKEND_URL", written_env)
        self.assertNotIn("with_testing_worker", mock_exec.call_args.kwargs)
        route_kwargs = mock_route.call_args.kwargs
        self.assertEqual(route_kwargs["route_content"], render_dashboard_split_route(
            "staging.apps.example.com",
            "http://factory-staging-backend:8000",
            "factory-staging-web:3000",
        ) + "\n" + render_preview_api_route("apps.example.com"))
        self.assertFalse(route_kwargs["bootstrap_wildcard"])
        mock_verify.assert_called_once()
        mock_cleanup.assert_not_called()

    def test_staging_credentials_fall_back_to_the_live_pair(self):
        from sandbox.dashboard_stack_deploy import resolve_deploy_credentials

        creds = resolve_deploy_credentials(
            self.tmp_path,
            {"WEB_UI_USERNAME": "live-user", "WEB_UI_PASSWORD": "live-secret"},
            staging=True,
        )
        self.assertEqual(creds, {"WEB_UI_USERNAME": "live-user", "WEB_UI_PASSWORD": "live-secret"})
        creds = resolve_deploy_credentials(
            self.tmp_path,
            {
                "WEB_UI_USERNAME": "live-user",
                "WEB_UI_PASSWORD": "live-secret",
                "STAGING_WEB_UI_USERNAME": "staging-user",
                "STAGING_WEB_UI_PASSWORD": "staging-secret",
            },
            staging=True,
        )
        self.assertEqual(creds, {"WEB_UI_USERNAME": "staging-user", "WEB_UI_PASSWORD": "staging-secret"})

    def test_staging_env_excludes_live_only_settings(self):
        env = build_staging_remote_env(
            self.tmp_path,
            {"APPS_BASE_DOMAIN": "apps.example.com", "GH_TOKEN": "gh", "GH_ORG_NAME": "org",
             "DEPLOYMENT_BACKEND_URL": "https://deployment.modal.run",
             "FACTORY_DASHBOARD_VERCEL_PROJECT_ID": "prj-dashboard"},
            base_domain="apps.example.com",
            username="staging-user",
            password="staging-secret",
            dashboard_commit="d" * 40,
        )
        self.assertNotIn("FACTORY_AUTOMATION_BASE_IMAGE", env)
        self.assertNotIn("FACTORY_TESTING_HOST_STATE_DIR", env)
        self.assertEqual(env["T3_HOST_PUBLIC_URL"], "")
        self.assertNotIn("DEPLOYMENT_BACKEND_URL", env)
        self.assertEqual(env["GH_TOKEN"], "gh")
        self.assertEqual(env["GH_ORG_NAME"], "org")
        self.assertEqual(env["FACTORY_DASHBOARD_VERCEL_PROJECT_ID"], "prj-dashboard")

    def test_staging_env_refuses_a_missing_or_blank_project_id_by_name(self):
        for project_id in (None, "", "   "):
            with self.subTest(project_id=project_id), patch.dict(os.environ, {}, clear=True):
                env_map = {"APPS_BASE_DOMAIN": "apps.example.com"}
                if project_id is not None:
                    env_map["FACTORY_DASHBOARD_VERCEL_PROJECT_ID"] = project_id
                with self.assertRaisesRegex(ValueError, "FACTORY_DASHBOARD_VERCEL_PROJECT_ID"):
                    build_staging_remote_env(
                        self.tmp_path,
                        env_map,
                        base_domain="apps.example.com",
                        username="staging-user",
                        password="staging-secret",
                        dashboard_commit="d" * 40,
                    )

    def test_a_staging_deploy_without_the_project_id_stops_before_the_backend_starts(self):
        dotenv = {
            "APPS_BASE_DOMAIN": "apps.example.com",
            "CLOUDFLARE_DNS_API_TOKEN": "cf-tok",
            "STAGING_WEB_UI_USERNAME": "staging-user",
            "STAGING_WEB_UI_PASSWORD": "staging-secret",
        }
        with (
            patch.dict(os.environ, dotenv, clear=True),
            patch("sandbox.dashboard_stack_deploy.caddy_preflight", return_value=None),
            patch("sandbox.dashboard_stack_deploy.check_ssh_connection", return_value=True),
            patch("sandbox.dashboard_stack_deploy.check_remote_docker", return_value=(True, "Docker ok")),
            patch("sandbox.staging_deploy.sync_dashboard_to_vps", return_value=True) as mock_sync,
            patch("sandbox.dashboard_stack_deploy._write_remote_b64") as mock_write,
            patch("sandbox.dashboard_stack_deploy.execute_remote_dashboard_deploy") as mock_exec,
            patch("sandbox.staging_deploy.ensure_app_caddy_route") as mock_route,
            patch("sandbox.staging_deploy.verify_preview_backend") as mock_verify,
        ):
            code = deploy_staging(
                self.vps_config,
                factory_root=self.tmp_path,
                dotenv=dotenv,
                dashboard_commit="c" * 40,
                ensure_images_fn=lambda *_a, **_kw: {},
                stream=False,
            )
        self.assertEqual(code, 1)
        mock_write.assert_not_called()
        mock_exec.assert_not_called()
        mock_route.assert_not_called()
        mock_verify.assert_not_called()
        self.assertTrue(mock_sync.called)

    def test_the_production_env_does_not_require_the_project_id(self):
        with patch.dict(os.environ, {}, clear=True):
            env = build_factory_backend_remote_env(
                self.tmp_path,
                {"APPS_BASE_DOMAIN": "apps.example.com"},
                base_domain="apps.example.com",
                control_plane_url="http://factory-backend:8000",
                username="admin",
                password="secret",
                dashboard_commit="a" * 40,
                image_vars={},
            )
        self.assertNotIn("FACTORY_DASHBOARD_VERCEL_PROJECT_ID", env)
        self.assertEqual(env["FACTORY_INSTANCE_ROLE"], "live")

    @patch("sandbox.staging_deploy.remove_app_caddy_route", return_value=(True, "Removed"))
    @patch("sandbox.staging_deploy.subprocess.run")
    def test_teardown_staging_preserves_data_unless_purged(self, mock_run, _mock_remove):
        mock_run.return_value = type("CP", (), {"returncode": 0, "stdout": "", "stderr": ""})()
        self.assertEqual(teardown_staging(self.vps_config, stream=False), 0)
        script = mock_run.call_args.args[0][-1]
        self.assertIn("/opt/factory-staging", script)
        self.assertIn("docker-compose.stack.yml", script)
        self.assertIn("label=software-factory.instance=staging", script)
        self.assertNotIn("rm -rf", script)

        self.assertEqual(teardown_staging(self.vps_config, purge_data=True, stream=False), 0)
        script = mock_run.call_args.args[0][-1]
        self.assertIn("rm -rf /opt/factory-staging/.data", script)
        self.assertIn("/opt/factory-staging/.testing-state", script)
        _mock_remove.assert_called_with(self.vps_config, "factory-staging")

    @patch("sandbox.dashboard_deploy.teardown_staging", return_value=0)
    @patch("sandbox.dashboard_deploy.resolve_vps_ssh_config")
    def test_modal_sandbox_infra_dashboard_staging_down(self, mock_cfg, mock_teardown):
        mock_cfg.return_value = self.vps_config
        with (
            patch.object(sys, "argv", [
                "modal-sandbox", "infra", "dashboard", "--staging", "--down", "--purge-data",
            ]),
            self.assertRaises(SystemExit) as ctx,
        ):
            sandbox_main()
        self.assertEqual(ctx.exception.code, 0)
        self.assertEqual(mock_cfg.call_args.kwargs["remote_dir"], "/opt/factory-staging")
        mock_teardown.assert_called_once_with(self.vps_config, purge_data=True)

    def test_staging_flags_require_staging(self):
        from sandbox.dashboard_deploy import main as dashboard_main
        for bad in (["--down"], ["--purge-data"], ["--with-testing-worker"]):
            with self.assertRaises(SystemExit) as ctx:
                dashboard_main(bad)
            self.assertEqual(ctx.exception.code, 2)

    @patch("sandbox.dashboard_stack_deploy.cleanup_legacy_staging_dashboard")
    @patch("sandbox.dashboard_deploy.setup_reverse_proxy", return_value=(True, "Apex ok"))
    @patch("sandbox.dashboard_stack_deploy.execute_remote_dashboard_deploy", return_value=(0, ""))
    @patch("sandbox.dashboard_stack_deploy._write_remote_b64", return_value=(True, "ok"))
    @patch("sandbox.dashboard_deploy.sync_dashboard_to_vps", return_value=True)
    @patch("sandbox.dashboard_stack_deploy.check_remote_docker", return_value=(True, "Docker ok"))
    @patch("sandbox.dashboard_stack_deploy.check_ssh_connection", return_value=True)
    @patch("sandbox.dashboard_stack_deploy.caddy_preflight", return_value=None)
    def test_deploy_dashboard_apex(
        self,
        _mock_caddy,
        _mock_ssh,
        _mock_docker,
        mock_sync,
        mock_write,
        _mock_exec,
        mock_proxy,
        mock_cleanup,
    ):
        dotenv = {
            "APPS_BASE_DOMAIN": "apps.example.com",
            "DEPLOYMENT_BACKEND_URL": "https://deployment.modal.run",
            "CLOUDFLARE_DNS_API_TOKEN": "cf-tok",
            "GH_TOKEN": "ghp_runtime",
            "WEB_UI_USERNAME": "admin",
            "WEB_UI_PASSWORD": "secret",
            "FACTORY_DASHBOARD_VERCEL_PROJECT_ID": "prj-dashboard",
            "FACTORY_DEPLOYER_VERCEL_PROJECT_ID": "prj-deployer",
        }
        with patch.dict(os.environ, dotenv, clear=True):
            code = deploy_dashboard(
                self.vps_config,
                factory_root=self.tmp_path,
                dotenv=dotenv,
                dashboard_commit="a" * 40,
                ensure_images_fn=lambda stack, commit, **_kw: {
                    "FACTORY_BACKEND_IMAGE": f"ghcr.io/youngmahesh/software-factory-factory-backend:sha-{commit}",
                    "DASHBOARD_WEB_IMAGE": f"ghcr.io/youngmahesh/software-factory-dashboard-web:sha-{commit}",
                },
                stream=False,
            )
        self.assertEqual(code, 0)
        self.assertEqual(mock_sync.call_args.args[0].remote_dir, "/opt/sandbox-dashboard")
        self.assertEqual(mock_write.call_args_list[0].args[1], "/opt/sandbox-dashboard/.env")
        written_env = mock_write.call_args_list[0].args[2]
        self.assertIn("SANDBOX_CONTROL_PLANE_URL=http://factory-backend:8000", written_env)
        self.assertIn("GH_TOKEN=ghp_runtime", written_env)
        self.assertIn("MODAL_SANDBOX_ENDPOINT_URL=https://api.apps.example.com", written_env)
        self.assertNotIn("MODAL_SANDBOX_ENDPOINT_URL=https://apps.example.com", written_env)
        self.assertIn("FACTORY_DASHBOARD_VERCEL_PROJECT_ID=prj-dashboard", written_env)
        self.assertIn("FACTORY_DEPLOYER_VERCEL_PROJECT_ID=prj-deployer", written_env)
        # The Production Factory keeps its current data directory until the operator cutover (issue #765).
        self.assertIn("FACTORY_INSTANCE_ROLE=live", written_env)
        self.assertIn("FACTORY_DATA_DIR=/opt/sandbox-dashboard/.data", written_env)
        self.assertIn("COMPOSE_PROFILES=live", written_env)
        self.assertNotIn("FACTORY_AUTOMATION_HOST_STATE_DIR", written_env)
        self.assertIn(f"FACTORY_BACKEND_IMAGE=ghcr.io/youngmahesh/software-factory-factory-backend:sha-{'a' * 40}", written_env)
        self.assertIn(f"NEXT_PUBLIC_DASHBOARD_COMMIT={'a' * 40}", written_env)
        self.assertNotIn("DASHBOARD_CONTAINER_NAME", written_env)
        self.assertNotIn("DASHBOARD_WEB_IMAGE", written_env)
        mock_proxy.assert_called_once()
        self.assertTrue(mock_proxy.call_args.kwargs["wildcard"])
        self.assertTrue(mock_proxy.call_args.kwargs["dashboard"])
        self.assertEqual(mock_proxy.call_args.kwargs["dashboard_upstream"], "factory-backend:8000")
        self.assertNotIn("dashboard_web_upstream", mock_proxy.call_args.kwargs)
        self.assertNotIn("apex_cli_only", mock_proxy.call_args.kwargs)
        self.assertIn("@factory_host_api host api.apps.example.com", mock_proxy.call_args.kwargs["host_api_route"])
        mock_cleanup.assert_called_once()

    def test_modal_sandbox_infra_deployer_is_refused_with_guidance(self):
        import contextlib

        stderr = io.StringIO()
        with patch("sandbox.dashboard_deploy.resolve_vps_ssh_config") as mock_cfg, \
                contextlib.redirect_stderr(stderr):
            code = deployer_main([])
        self.assertEqual(code, 1)
        message = stderr.getvalue()
        self.assertIn("retired", message)
        self.assertIn("Vercel", message)
        self.assertIn("Deploy Core Deployment Stack", message)
        self.assertIn("modal-sandbox infra dashboards", message)
        self.assertNotIn("infra deployer --commit", message)
        mock_cfg.assert_not_called()

    @patch("sandbox.dashboard_deploy.deploy_dashboard", return_value=0)
    @patch("sandbox.dashboard_deploy.resolve_vps_ssh_config")
    def test_modal_sandbox_infra_cli_routing(self, mock_cfg, mock_deploy_dash):
        mock_cfg.return_value = self.vps_config
        with (
            patch.object(sys, "argv", ["modal-sandbox", "infra", "dashboard"]),
            self.assertRaises(SystemExit) as ctx,
        ):
            sandbox_main()
        self.assertEqual(ctx.exception.code, 0)
        mock_deploy_dash.assert_called_once()
        self.assertEqual(mock_cfg.call_args.kwargs["remote_dir"], "/opt/sandbox-dashboard")

        stderr = io.StringIO()
        import contextlib

        with (
            patch.object(sys, "argv", ["modal-sandbox", "infra", "deployer"]),
            contextlib.redirect_stderr(stderr),
            self.assertRaises(SystemExit) as ctx_dep,
        ):
            sandbox_main()
        self.assertEqual(ctx_dep.exception.code, 1)
        self.assertIn("retired", stderr.getvalue())
        mock_deploy_dash.assert_called_once()

        with (
            patch.object(sys, "argv", ["modal-sandbox", "infra"]),
            self.assertRaises(SystemExit) as ctx_bare,
        ):
            sandbox_main()
        self.assertEqual(ctx_bare.exception.code, 2)

if __name__ == "__main__":
    unittest.main()
